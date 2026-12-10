import socket, tempfile, time, threading
from pathlib import Path
import pytest
from sexta_feira.config import Config
from sexta_feira.core.events import EventBus
from sexta_feira.core.state import State
from sexta_feira.models.manager import NoModelError
from sexta_feira.models.ollama_client import OllamaError
from sexta_feira.service.runtime import Runtime, Components
from sexta_feira.service.control import ControlServer, send
from sexta_feira.service import autostart


def wait_until(cond, timeout=4.0):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.01)
    return False


class FakeModels:
    active_model = "fake:7b"


class FakeAssistant:
    def __init__(self, bus, start_errors=()):
        self.bus, self.state, self.models, self.errors = bus, None, FakeModels(), list(start_errors)
        self.announce_state = False

    def start(self):
        if self.errors:
            raise self.errors.pop(0)
        self.set_state(State.ONLINE)

    def set_state(self, st):
        self.state = st
        self.bus.publish("state", state=st.value)

    def ask(self, t):
        yield "ok. "


class FakeMic:
    def __init__(self):
        self.active, self.fail, self.fail_count = False, False, 0
    def open(self): self.active = True
    def close(self): self.active = False
    def read(self, timeout=0.2):
        time.sleep(0.005)
        if self.active and self.fail:
            if self.fail_count > 0:
                self.fail_count -= 1
                raise RuntimeError("dispositivo de áudio sumiu")
            if self.fail_count < 0:       # -1 = falha sempre
                raise RuntimeError("dispositivo de áudio sumiu")
        return None


class FakeSTT:
    def __init__(self): self.loads = self.unloads = 0
    def load(self): self.loads += 1
    def unload(self): self.unloads += 1
    def transcribe(self, a): return ""


class FakeTTS:
    name = "fake"
    def speak(self, t): pass
    def stop(self): pass


def make_rt(start_errors=()):
    bus = EventBus()
    holder = {}
    def factory(cfg, bus_):
        c = Components(FakeAssistant(bus_, start_errors), FakeSTT(), FakeTTS(), FakeMic(),
                       ensure_backend=lambda: None, unload_llm=lambda: holder.__setitem__("llm_unloads", holder.get("llm_unloads", 0) + 1))
        holder["c"] = c
        return c
    events = []
    bus.subscribe("*", lambda t, d: events.append((t, d)))
    rt = Runtime(Config(), bus, factory, backoff=(0.01, 0.05))
    return rt, holder, events


def up(rt):
    rt.start()
    assert wait_until(lambda: rt.mode == "active" and rt.state == State.AGUARDANDO.value)


def test_boot_and_stop():
    rt, h, ev = make_rt(); up(rt)
    assert h["c"].mic.active and rt.status()["model"] == "fake:7b"
    rt.stop()
    assert rt.state == State.DESLIGADA.value and not h["c"].mic.active


def test_boot_retries_while_ollama_not_ready():
    rt, h, ev = make_rt(start_errors=[OllamaError("não subiu"), OllamaError("ainda não")]); up(rt)
    assert [t for t, _ in ev].count("error") == 2
    rt.stop()


def test_no_model_is_permanent():
    rt, h, ev = make_rt(start_errors=[NoModelError("rode ollama pull")])
    rt.start()
    assert wait_until(lambda: rt.mode == "failed")
    assert rt.state == State.ERRO.value and any(t == "fatal" for t, _ in ev)


def test_pause_resume():
    rt, h, ev = make_rt(); up(rt)
    rt.pause()
    assert rt.state == State.PAUSADA.value and not h["c"].mic.active and rt.mode == "paused"
    assert h["c"].stt.unloads == 0            # pausa NÃO descarrega modelos
    rt.resume()
    assert rt.state == State.AGUARDANDO.value and h["c"].mic.active
    rt.stop()


def test_rest_unloads_models_and_wake_reloads():
    rt, h, ev = make_rt(); up(rt)
    loads = h["c"].stt.loads
    rt.rest()
    assert rt.state == State.REPOUSO.value and not h["c"].mic.active
    assert h["c"].stt.unloads == 1 and h.get("llm_unloads", 0) == 1
    rt.wake()
    assert h["c"].stt.loads == loads + 1 and rt.state == State.AGUARDANDO.value and h["c"].mic.active
    rt.stop()


def test_mic_off_is_not_rest():
    rt, h, ev = make_rt(); up(rt)
    rt.set_mic_enabled(False)
    assert rt.state == State.ONLINE.value and rt.mode == "active" and not h["c"].mic.active
    rt.set_mic_enabled(True)
    assert rt.state == State.AGUARDANDO.value and h["c"].mic.active
    rt.stop()


def test_silent_mode_state():
    rt, h, ev = make_rt(); up(rt)
    rt.set_silent(True)
    assert rt.state == State.SILENCIOSO.value
    rt.stop()


def test_recovers_from_microphone_crash():
    rt, h, ev = make_rt(); up(rt)
    mic = h["c"].mic
    mic.fail, mic.fail_count = True, 2
    assert wait_until(lambda: [t for t, _ in ev].count("error") >= 2)
    assert wait_until(lambda: rt.mode == "active" and mic.active and rt.state == State.AGUARDANDO.value)
    rt.stop()


def test_gives_up_after_repeated_crashes_then_resumes_manually():
    rt, h, ev = make_rt(); up(rt)
    mic = h["c"].mic
    mic.fail, mic.fail_count = True, -1
    assert wait_until(lambda: rt.mode == "paused" and any(t == "fatal" for t, _ in ev))
    mic.fail = False
    rt.resume()
    assert wait_until(lambda: rt.mode == "active" and mic.active and rt.state == State.AGUARDANDO.value)
    rt.stop()


# ---------- controle local ----------
def free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p


def test_control_server_commands_and_security():
    rt, h, ev = make_rt(); up(rt)
    port, tok = free_port(), Path(tempfile.mkdtemp()) / "tok"
    quits = []
    srv = ControlServer(rt, port, tok, on_quit=lambda: quits.append(1)); srv.start()
    try:
        st = send(port, tok, "status")
        assert st["ok"] and st["status"]["mode"] == "active"
        assert send(port, tok, "pause")["ok"]
        assert wait_until(lambda: rt.mode == "paused")
        assert send(port, tok, "resume")["ok"]
        assert wait_until(lambda: rt.mode == "active")
        assert not send(port, tok, "voar")["ok"]
        # token errado é recusado
        wrong = Path(tempfile.mkdtemp()) / "t"; wrong.write_text("x")
        assert send(port, wrong, "status")["error"] == "token inválido"
        # segunda instância não consegue abrir a mesma porta
        with pytest.raises(OSError):
            ControlServer(rt, port, tok).start()
        send(port, tok, "quit")
        assert wait_until(lambda: quits == [1])
    finally:
        srv.stop(); rt.stop()
    assert "não está rodando" in send(port, tok, "status")["error"]


# ---------- autostart e ícone ----------
def test_autostart_command_uses_pythonw():
    d = Path(tempfile.mkdtemp())
    (d / "python.exe").write_text(""); (d / "pythonw.exe").write_text("")
    cmd = autostart.build_command(str(d / "python.exe"), Path("/proj"))
    assert "pythonw.exe" in cmd and "service_entry.py" in cmd and cmd.startswith('"')


def test_tray_icons():
    from sexta_feira.service.tray import make_icon, COLORS
    for st in COLORS:
        im = make_icon(st, True)
        assert im.size == (64, 64) and im.mode == "RGBA"
    assert make_icon("AGUARDANDO ATIVAÇÃO", True).tobytes() != make_icon("AGUARDANDO ATIVAÇÃO", False).tobytes()
    assert make_icon("ESCUTANDO", True).tobytes() != make_icon("ERRO", True).tobytes()
