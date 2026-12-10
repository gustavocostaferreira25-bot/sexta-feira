"""Runtime da SEXTA-FEIRA: dono dos componentes (modelo, voz, microfone) e de seu ciclo de vida.

Modos (todos independentes da interface):
  active  - escutando (se o microfone estiver habilitado)
  paused  - microfone fechado, nada é escutado; modelos continuam carregados (retomada instantânea)
  rest    - como pausa, e ainda descarrega Whisper e o modelo de linguagem da memória/VRAM
  mic_enabled=False - só o microfone fica fechado; o resto segue ligado
"""
from __future__ import annotations
import logging, shutil, subprocess, sys, threading, time
from dataclasses import dataclass
from typing import Callable
from ..config import Config
from ..core.assistant import Assistant
from ..core.events import EventBus
from ..core.state import State
from ..diagnostics import hardware
from ..memory.store import MemoryStore
from ..models.manager import ModelManager, NoModelError
from ..models.ollama_client import OllamaClient, OllamaError
from ..voice.loop import VoiceLoop
from ..voice.mic import Microphone
from ..voice.stt import WhisperSTT
from ..voice.tts import make_tts

log = logging.getLogger("sexta.runtime")


@dataclass
class Components:
    assistant: Assistant
    stt: object
    tts: object
    mic: object
    ensure_backend: Callable[[], None]   # garante que o Ollama responde (lança OllamaError se não)
    unload_llm: Callable[[], None]       # libera a VRAM
    warm_llm: Callable[..., None] = lambda llm=True: None   # pré-carrega a voz e, se llm=True, o modelo
    actions: object = None                        # ActionRunner (ferramentas do Windows, memória, aprendizado)


def _physical_cores() -> int:
    try:
        import psutil
        return max(2, psutil.cpu_count(logical=False) or 4)
    except Exception:
        return 4


def build_actions(cfg: Config, memory):
    from ..actions.audit import AuditLog
    from ..actions.memory_tools import MemoryTools, register_memory_tools
    from ..actions.registry import Registry
    from ..actions.router import Router
    from ..actions.runner import ActionRunner
    from ..actions.safety import default_roots
    from ..actions.system import SystemOps
    from ..actions.windows_tools import WindowsTools, register_windows_tools
    from ..learning.regression import RegressionStore
    from ..learning.store import LearningStore
    learning = LearningStore(memory)
    tools = WindowsTools(SystemOps(), default_roots(extra=cfg.extra_roots), cfg.scripts_dir, learning.get_alias)
    reg = Registry()
    register_windows_tools(reg, tools)
    register_memory_tools(reg, MemoryTools(memory, learning))
    from ..actions.registry import ToolSpec
    from .power import PowerTools
    pt = PowerTools()
    reg.register(ToolSpec("set_power_mode", "safe", pt.set_mode))
    reg.register(ToolSpec("power_status", "safe", pt.status))
    runner = ActionRunner(reg, Router(), tools, learning, AuditLog(cfg.log_dir / "actions.log"),
                          RegressionStore(cfg.data_dir / "regressions.json"))
    runner.power_tools = pt
    return runner


def default_factory(cfg: Config, bus: EventBus) -> Components:
    rep = hardware.collect(cfg.log_dir.parent, include_audio=False)   # sem PowerShell no serviço
    client = OllamaClient(cfg.host, cfg.timeout, cfg.keep_alive)
    mm = ModelManager(cfg, client, rep)
    a = Assistant(cfg, mm, MemoryStore(cfg.db_path, cfg.memory_enabled), bus)
    a.announce_state = False
    launched = {"t": -1e9}

    def ensure():
        if client.is_available():
            return
        exe = shutil.which("ollama")
        if cfg.ollama_autostart and exe and time.monotonic() - launched["t"] > 60:
            launched["t"] = time.monotonic()
            log.info("Ollama não respondeu; iniciando 'ollama serve' em segundo plano")
            flags = (0x08000000 | 0x00000008) if sys.platform == "win32" else 0  # sem janela, desacoplado
            subprocess.Popen([exe, "serve"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             stdin=subprocess.DEVNULL, creationflags=flags)
            for _ in range(20):
                time.sleep(1)
                if client.is_available():
                    return
        raise OllamaError("Ollama indisponível")

    def unload():
        try:
            client.unload(mm.active_model)
        except Exception:
            log.debug("Não foi possível descarregar o modelo (talvez já descarregado)")

    tts_obj = make_tts(cfg)

    def warm_tts():
        if hasattr(tts_obj, "synth"):
            t = time.perf_counter()
            try:
                tts_obj.synth("Olá.")
                log.info("Voz pré-carregada em %.1fs", time.perf_counter() - t)
            except Exception as e:
                log.warning("Não consegui pré-carregar a voz: %s", e)

    def warm(llm: bool = True):
        threading.Thread(target=warm_tts, daemon=True, name="warm-tts").start()
        if not (llm and cfg.llm_preload):
            log.info("llm_preload desligado: o modelo de linguagem só é carregado quando você conversar")
            return
        t = time.perf_counter()
        try:
            client.load(mm.active_model)
            log.info("Modelo %s pré-carregado em %.1fs", mm.active_model, time.perf_counter() - t)
        except Exception as e:
            log.warning("Não consegui pré-carregar o modelo: %s", e)

    actions = build_actions(cfg, a.memory)
    stt = WhisperSTT(cfg.stt_model, cfg.stt_device, cfg.stt_compute, cpu_threads=cfg.stt_threads or 4)
    from ..actions.windows_tools import catalog_names
    learned = [i["spoken"] for i in actions.learning.list_learnings(30) if i["type"] == "alias"]
    stt.set_vocabulary(catalog_names() + learned)
    return Components(a, stt, tts_obj, Microphone(cfg.mic_device), ensure, unload, warm, actions)


class Runtime:
    def __init__(self, cfg: Config, bus: EventBus | None = None, factory=default_factory,
                 backoff: tuple[float, float] = (2.0, 30.0), battery_fn=None):
        self.cfg, self.bus, self.factory = cfg, bus or EventBus(), factory
        self._battery_fn = battery_fn
        self.backoff_min, self.backoff_max = backoff
        self.mode = "starting"           # starting | active | paused | rest | stopped | failed
        self.mic_enabled = True
        self.state = State.DESLIGADA.value
        self.error: str | None = None
        self.c: Components | None = None
        self.loop: VoiceLoop | None = None
        self.power = None
        self.started_at = time.time()
        self._stop = threading.Event()
        self._resume = threading.Event()
        self._lock = threading.RLock()
        self._thread: threading.Thread | None = None
        self.bus.subscribe("state", lambda t, d: setattr(self, "state", d["state"]))

    # ---------- ciclo de vida ----------
    def start(self) -> None:
        self._thread = threading.Thread(target=self._main, daemon=True, name="runtime")
        self._thread.start()

    def _state(self, st: State) -> None:
        if self.c:
            self.c.assistant.set_state(st)
        else:
            self.bus.publish("state", state=st.value)

    def _main(self) -> None:
        self._state(State.INICIANDO)
        delay = self.backoff_min
        while not self._stop.is_set():
            try:
                if self.c is None:
                    self.c = self.factory(self.cfg, self.bus)
                self.c.ensure_backend()
                self.c.assistant.start()
                self.c.stt.load()
                break
            except NoModelError as e:                         # permanente: tentar de novo não resolve
                self._fail(str(e))
                return
            except Exception as e:                            # transitório (Ollama ainda subindo, etc.)
                log.warning("Falha ao iniciar (%s); nova tentativa em %.0fs", e, delay)
                self.error = str(e)
                self._state(State.ERRO)
                self.bus.publish("error", where="boot", detail=str(e))
                if self._stop.wait(delay):
                    return
                delay = min(delay * 2, self.backoff_max)
        else:
            return
        c = self.c
        self.loop = VoiceLoop(c.mic, c.stt, c.tts, c.assistant.ask, c.assistant.set_state,
                              lambda t, **d: self.bus.publish(t, **d), self.cfg.conversation_timeout,
                              self.cfg.noise_min_rms, self.cfg.end_silence_ms,
                              recover=lambda: (c.ensure_backend(), c.warm_llm()), actions=c.actions,
                              max_spoken_sentences=self.cfg.max_spoken_sentences,
                              greeting=(f"À sua disposição, {self.cfg.address_as}." if self.cfg.address_as else "À sua disposição."))
        self.error = None
        self.mode = "active"
        self._apply_mic()
        from .power import PowerManager, read_battery
        self.power = PowerManager(self, battery_fn=self._battery_fn or read_battery)
        try:
            self.power.poll()                               # lê a tomada/bateria já na partida
        except Exception:
            log.exception("Não consegui ler o estado de energia; seguindo em desempenho")
        if c.actions is not None and hasattr(c.actions, "power_tools"):
            c.actions.power_tools.manager = self.power
        self.power.start()
        threading.Thread(target=c.warm_llm, args=(self.power.effective == "desempenho",), daemon=True, name="warm").start()
        self._supervise()

    def _fail(self, msg: str) -> None:
        log.error("Falha permanente: %s", msg)
        self.mode, self.error = "failed", msg
        self._state(State.ERRO)
        self.bus.publish("fatal", detail=msg)

    def _supervise(self) -> None:
        """Mantém o loop de voz vivo: reinicia após exceções; desiste (pausa em ERRO) após 5 falhas em 5 min."""
        fails: list[float] = []
        while not self._stop.is_set():
            try:
                self.loop.run(self._stop)
                return
            except Exception as e:
                log.exception("Loop de voz falhou")
                now = time.monotonic()
                fails = [t for t in fails if now - t < 300] + [now]
                self.error = str(e)
                self.bus.publish("error", where="voice_loop", detail=str(e))
                self._state(State.ERRO)
                try:
                    self.loop.set_mic(False)
                except Exception:
                    pass
                if len(fails) >= 5:
                    self.mode = self.loop.mode = "paused"
                    self.bus.publish("fatal", detail="Muitas falhas seguidas; assistente pausada. Retome manualmente.")
                    self._resume.clear()
                    while not self._stop.is_set() and not self._resume.wait(0.5):
                        pass
                    fails.clear()
                    continue
                if self._stop.wait(self.backoff_min):
                    return
                try:
                    self._apply_mic()
                except Exception:
                    log.exception("Não consegui reabrir o microfone")

    def stop(self) -> None:
        if self.power:
            self.power.stop()
        self._stop.set()
        self._resume.set()
        self.mode = "stopped"
        try:
            if self.loop:
                self.loop.responder.stop()
                self.loop.set_mic(False)
            if self.c:
                self.c.assistant.set_state(State.DESLIGADA)
                self.c.unload_llm()
        except Exception:
            log.exception("Erro ao encerrar")

    # ---------- controles ----------
    def _apply_mic(self) -> None:
        with self._lock:
            if not self.loop:
                return
            want = self.mode == "active" and self.mic_enabled
            self.loop.mode = self.mode if self.mode in ("paused", "rest") else "active"
            self.loop.set_mic(want)

    def pause(self) -> None:
        if self.mode == "active":
            self.mode = "paused"
            self._apply_mic()

    def resume(self) -> None:
        if self.mode == "paused":
            self.mode = "active"
            self.error = None
            self._apply_mic()
            self._resume.set()
        elif self.mode == "rest":
            self.wake()

    def rest(self) -> None:
        if self.mode in ("active", "paused"):
            self.mode = "rest"
            self._apply_mic()
            self.c.stt.unload()
            self.c.unload_llm()
            log.info("Repouso: microfone fechado, Whisper e LLM descarregados")

    def wake(self) -> None:
        if self.mode != "rest":
            return
        self._state(State.INICIANDO)
        try:
            self.c.stt.load()
            threading.Thread(target=self.c.warm_llm, args=((self.power.effective == "desempenho") if self.power else True,), daemon=True, name="warm").start()
        except Exception as e:
            self.bus.publish("error", where="wake", detail=str(e))
        self.mode = "active"
        self._apply_mic()

    def chat(self, text: str, speak: bool = False) -> dict:
        """Mensagem digitada na interface. Funciona com o microfone desligado."""
        if not self.loop or self.mode not in ("active", "paused"):
            return {"ok": False, "error": "Acorde a assistente primeiro (ela está em repouso ou iniciando)."}
        threading.Thread(target=self.loop.handle_text, args=(text, speak), daemon=True, name="chat").start()
        return {"ok": True}

    def set_mic_enabled(self, on: bool) -> None:
        self.mic_enabled = on
        self._apply_mic()

    def set_silent(self, on: bool) -> None:
        if self.loop:
            self.loop.set_silent(on)

    def status(self) -> dict:
        a = self.c.assistant if self.c else None
        return {
            "mode": self.mode, "state": self.state, "mic_enabled": self.mic_enabled,
            "mic_active": bool(self.c and self.c.mic.active),
            "silent": bool(self.loop and self.loop.silent),
            "conversation": bool(self.loop and self.loop.conversation),
            "model": a.models.active_model if a else None,
            "voice": getattr(self.c.tts, "name", None) if self.c else None,
            "error": self.error, "uptime_s": int(time.time() - self.started_at),
            "power": self.power.info() if self.power else {"mode": "desempenho", "pref": "auto", "plugged": True, "percent": None},
        }
