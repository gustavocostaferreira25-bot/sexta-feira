import tempfile, threading, time
from pathlib import Path
import numpy as np
from sexta_feira.config import Config
from sexta_feira.core.events import EventBus
from sexta_feira.memory.store import MemoryStore
from sexta_feira.memtools import format_report
from sexta_feira.models.manager import ModelManager, NoModelError, PowerMode
from sexta_feira.service.power import PowerManager, PowerTools
from sexta_feira.service.runtime import Runtime, Components, build_actions
from tests.test_service import FakeAssistant, FakeMic, FakeSTT, FakeTTS, wait_until
from tests.test_voice import make, hear

GB = 1024 ** 3


class FakeClient:
    def __init__(self, models): self.keep_alive, self.models, self.unloaded = "30m", models, []
    def list_models(self): return self.models
    def unload(self, m): self.unloaded.append(m)


def make_pm(batt=(100, True), models=("qwen2.5:7b-instruct", "qwen2.5:3b-instruct")):
    cfg = Config(); cfg.keep_alive = "30m"
    client = FakeClient(list(models)); mm = ModelManager(cfg, client)
    loop = type("L", (), {"ambient_max_s": 8.0})()
    assistant = type("A", (), {"models": mm})()
    rt = type("RT", (), {})(); rt.bus, rt.cfg, rt.loop, rt.c = EventBus(), cfg, loop, type("C", (), {"assistant": assistant})()
    events = []; rt.bus.subscribe("power", lambda t, d: events.append(d))
    state = {"b": batt}
    return PowerManager(rt, battery_fn=lambda: state["b"]), rt, client, mm, state, events


def test_on_battery_switches_to_economy_frees_the_gpu_and_returns_when_plugged():
    pm, rt, client, mm, state, events = make_pm()
    pm.poll()
    assert pm.effective == "desempenho" and mm.active_model == "qwen2.5:7b-instruct" and rt.loop.ambient_max_s == 8.0
    state["b"] = (60, False); pm.poll()                                   # tirou da tomada
    assert pm.effective == "economia" and mm.active_model == "qwen2.5:3b-instruct"
    assert client.keep_alive == "2m" and rt.loop.ambient_max_s == 5.0
    assert wait_until(lambda: client.unloaded == ["qwen2.5:7b-instruct"])             # liberou a VRAM do modelo grande
    assert events[-1] == {"mode": "economia"}
    state["b"] = (61, True); pm.poll()                                    # voltou para a tomada
    assert pm.effective == "desempenho" and mm.active_model == "qwen2.5:7b-instruct" and client.keep_alive == "30m"
    assert wait_until(lambda: client.unloaded[-1] == "qwen2.5:3b-instruct")
    n = len(events); pm.poll(); assert len(events) == n                   # sem mudança, sem evento nem trabalho repetido


def test_manual_preference_overrides_the_plug_and_auto_returns():
    pm, rt, client, mm, state, events = make_pm(batt=(40, False))
    pm.poll(); assert pm.effective == "economia"
    pm.set_pref("desempenho"); assert pm.effective == "desempenho" and mm.active_model == "qwen2.5:7b-instruct"
    state["b"] = (40, False); pm.poll(); assert pm.effective == "desempenho"          # escolha manual vence a bateria
    pm.set_pref("auto"); assert pm.effective == "economia"
    pm.set_pref("economia"); assert pm.info() == {"mode": "economia", "pref": "economia", "plugged": False, "percent": 40}
    try:
        pm.set_pref("turbo"); assert False
    except ValueError:
        pass


def test_desktop_without_battery_is_always_performance():
    pm, *_ = make_pm(batt=(None, True)); pm.poll()
    assert pm.effective == "desempenho" and pm.info()["percent"] is None


def test_power_voice_commands_route_and_run():
    cfg = Config(); d = Path(tempfile.mkdtemp()); cfg.log_dir, cfg.db_path = d / "logs", d / "data" / "db.sqlite"
    ar = build_actions(cfg, MemoryStore(":memory:"))
    for phrase, mode in (("modo economia", "economia"), ("ative o modo desempenho", "desempenho"), ("entre no modo automático", "automatico"),
                         ("modo economia de energia", "economia"), ("Modo econômico", "economico")):
        c = ar.plan(phrase)[0]; assert (c.tool, c.args["mode"]) == ("set_power_mode", mode), phrase
    assert ar.plan("qual o modo de energia")[0].tool == "power_status" and ar.plan("modo silencioso") is None   # silencioso é outro comando
    assert "ainda não iniciou" in ar.execute(ar.plan("modo economia"), "x").speech                              # antes do serviço ligar
    pm, rt, client, mm, state, events = make_pm(batt=(73, False)); pm.poll()
    ar.power_tools.manager = pm
    o = ar.execute(ar.plan("modo desempenho"), "x"); assert o.ok and pm.pref == "desempenho" and "desempenho" in o.speech
    o = ar.execute(ar.plan("modo economia"), "x"); assert o.ok and "liberar a placa de vídeo" in o.speech and pm.effective == "economia"
    o = ar.execute(ar.plan("modo automático"), "x"); assert o.ok and pm.pref == "auto" and "automático" in o.speech
    s = ar.execute(ar.plan("qual o modo de energia"), "x").speech; assert "economia" in s and "na bateria" in s and "73 por cento" in s


def test_runtime_reads_power_at_start_and_skips_llm_preload_on_battery():
    warmed = []
    bus = EventBus()
    def factory(cfg, bus_):
        return Components(FakeAssistant(bus_), FakeSTT(), FakeTTS(), FakeMic(), ensure_backend=lambda: None, unload_llm=lambda: None,
                          warm_llm=lambda llm=True: warmed.append(llm))
    rt = Runtime(Config(), bus, factory, backoff=(0.01, 0.05), battery_fn=lambda: (50, False)); rt.start()
    try:
        assert wait_until(lambda: rt.mode == "active" and warmed)
        assert warmed == [False]                                          # na bateria: só a voz é aquecida; o modelo espera você conversar
        st = rt.status()["power"]; assert st["mode"] == "economia" and st["plugged"] is False and st["percent"] == 50
    finally:
        rt.stop()
    warmed.clear(); rt2 = Runtime(Config(), EventBus(), factory, backoff=(0.01, 0.05), battery_fn=lambda: (100, True)); rt2.start()
    try:
        assert wait_until(lambda: rt2.mode == "active" and warmed) and warmed == [True]
    finally:
        rt2.stop()


def test_a_broken_battery_reader_never_breaks_startup():
    def boom(): raise RuntimeError("WMI travou")
    def factory(cfg, bus_):
        return Components(FakeAssistant(bus_), FakeSTT(), FakeTTS(), FakeMic(), ensure_backend=lambda: None, unload_llm=lambda: None)
    rt = Runtime(Config(), EventBus(), factory, backoff=(0.01, 0.05), battery_fn=boom); rt.start()
    try:
        assert wait_until(lambda: rt.mode == "active") and rt.power.effective == "desempenho"
    finally:
        rt.stop()


def test_model_fallback_prefers_your_configured_models_never_the_first_in_the_list():
    cfg = Config()
    mm = ModelManager(cfg, FakeClient(["gemma4:e2b", "qwen2.5:7b-instruct"]))
    mm.set_mode(PowerMode.ECONOMY)                                         # o modelo de economia não está instalado
    assert mm.ensure_installed() == "qwen2.5:7b-instruct"                  # antes pegaria "gemma4" só por ser o primeiro da lista
    assert ModelManager(cfg, FakeClient(["gemma4:e2b"])).ensure_installed() == "gemma4:e2b"   # último recurso
    try:
        ModelManager(cfg, FakeClient([])).ensure_installed(); assert False
    except NoModelError:
        pass


def test_background_conversation_is_never_shown_or_recorded_as_something_you_said():
    loop, stt, tts, states, ev, asked = make()
    seen = []; loop.publish = lambda t, **k: seen.append((t, k)); loop.responder.publish = loop.publish
    hear(loop, stt, "uma vez de um dia já, conversa da televisão")
    hear(loop, stt, "e agora vamos ver o que é o que é")
    assert not [1 for t, k in seen if t == "transcript"] and not loop.conversation and asked == []
    hear(loop, stt, "Sexta-feira, qual a capital da França")
    assert [k["text"] for t, k in seen if t == "transcript"] == ["Sexta-feira, qual a capital da França"]
    hear(loop, stt, "e a da Alemanha")                                     # em conversa ativa, dirigido a ela: aparece
    assert [k["text"] for t, k in seen if t == "transcript"][-1] == "e a da Alemanha"


def test_report_counts_the_interface_window_children_and_cpu_by_group():
    procs = [{"pid": 1, "ppid": 0, "name": "pythonw.exe", "cmd": "pythonw.exe C:/x/scripts/service_entry.py", "rss": GB, "cpu": 3.0},
             {"pid": 2, "ppid": 0, "name": "ollama.exe", "cmd": "ollama serve", "rss": GB // 2, "cpu": 0.0},
             {"pid": 10, "ppid": 5, "name": "msedge.exe", "cmd": "msedge.exe --app=http://127.0.0.1:47616/", "rss": GB // 5, "cpu": 2.0},
             {"pid": 11, "ppid": 10, "name": "msedge.exe", "cmd": "msedge.exe --type=renderer", "rss": GB // 4, "cpu": 6.0},   # filho da interface
             {"pid": 12, "ppid": 11, "name": "msedge.exe", "cmd": "msedge.exe --type=gpu-process", "rss": GB // 4, "cpu": 4.0},  # neto
             {"pid": 20, "ppid": 5, "name": "msedge.exe", "cmd": "msedge.exe", "rss": GB, "cpu": 9.0},                          # navegador normal
             {"pid": 30, "ppid": 5, "name": "steam.exe", "cmd": "steam", "rss": GB // 2, "cpu": 5.0}]
    out = "\n".join(format_report(procs, {"used": 8 * GB, "total": 16 * GB, "available": 8 * GB}, [], None))
    assert "SEXTA-FEIRA 3%" in out and "interface 12%" in out and "outros programas 14%" in out      # interface = 2+6+4
    assert "msedge.exe 9%" in out and "steam.exe 5%" in out


def test_report_ignores_the_idle_process_and_counts_the_ollama_engine_as_ollama():
    procs = [{"pid": 0, "ppid": 0, "name": "System Idle Process", "cmd": "", "rss": 8192, "cpu": 98.0},        # tempo OCIOSO, não consumo
             {"pid": 1, "ppid": 0, "name": "pythonw.exe", "cmd": "pythonw.exe service_entry.py", "rss": GB // 2, "cpu": 1.0},
             {"pid": 2, "ppid": 0, "name": "ollama.exe", "cmd": "ollama serve", "rss": GB // 10, "cpu": 0.0},
             {"pid": 3, "ppid": 2, "name": "llama-server.exe", "cmd": "llama-server.exe --model x", "rss": int(0.6 * GB), "cpu": 2.0},
             {"pid": 4, "ppid": 0, "name": "chrome.exe", "cmd": "chrome.exe", "rss": GB, "cpu": 3.0}]
    out = "\n".join(format_report(procs, {"used": 6 * GB, "total": 16 * GB, "available": 10 * GB}, [], None))
    assert "Ollama (processos do modelo de linguagem, na RAM): 0.70 GB" in out                    # 0.1 + 0.6
    assert "SEXTA-FEIRA 1%, Ollama 2%, interface 0%, outros programas 3%" in out                   # nada de "99%" de ociosidade
    assert "System Idle" not in out and "llama-server" not in out.split("Maiores consumidores")[-1]
