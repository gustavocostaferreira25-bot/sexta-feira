"""Gera a resposta em streaming e fala frase a frase. Suporta interrupção e retomada."""
from __future__ import annotations
import logging, queue, threading, time
from typing import Callable, Iterable
from ..core.state import State
from .commands import split_sentences

log = logging.getLogger("sexta.responder")


class Responder:
    def __init__(self, tts, publish: Callable, set_state: Callable, on_idle: Callable, is_silent: Callable[[], bool],
                 recover: Callable[[], None] | None = None, max_spoken: int = 0):
        self.max_spoken, self._count, self._offer = max_spoken, 0, False
        self.muted = False                    # True = resposta só em texto (chat sem voz)
        self.recover, self._last_error_say = recover, -1e9
        self.tts, self.publish, self.set_state, self.on_idle, self.is_silent = tts, publish, set_state, on_idle, is_silent
        self.q: queue.Queue = queue.Queue()
        self.pending: list[str] = []
        self.cancel = threading.Event()
        if hasattr(tts, "cancel_check"):
            tts.cancel_check = self.cancel.is_set
        self._gen_active = threading.Event()
        self._gen_thread: threading.Thread | None = None
        self._t0 = 0.0
        self.speech_log: list[tuple[float, float]] = []     # (início, fim) de cada trecho falado
        self._speaking_since: float | None = None
        self._first_chunk = self._first_speech = True
        threading.Thread(target=self._speaker, daemon=True, name="speaker").start()

    @property
    def busy(self) -> bool:
        return self._gen_active.is_set() or self.q.unfinished_tasks > 0

    # --- thread de fala: único lugar que mexe na fila e em `pending` (preserva a ordem) ---
    def _speaker(self) -> None:
        while True:
            kind, val = self.q.get()
            try:
                if kind == "say":
                    if self.cancel.is_set():
                        self.pending.append(val)
                    elif self.is_silent() or self.muted:
                        pass
                    else:
                        self.set_state(State.FALANDO)
                        if self._first_speech:
                            self._first_speech = False
                            log.info("início da fala %.1fs após o pedido", time.perf_counter() - self._t0)
                        self._speaking_since = time.monotonic()
                        try:
                            self.tts.speak(val)
                        except Exception:
                            log.exception("Falha na síntese de voz")
                            self.publish("error", where="tts")
                        self.speech_log = (self.speech_log + [(self._speaking_since, time.monotonic())])[-30:]
                        self._speaking_since = None
                        if self.cancel.is_set():
                            self.pending.append(val)  # frase interrompida volta para retomada
                elif kind == "hold":                    # frase além do limite: guardada para 'pode continuar'
                    self.pending.append(val)
                elif kind == "end":
                    if self._offer and self.pending and not self.cancel.is_set() and not self.is_silent() and not self.muted:
                        self._offer = False
                        self.set_state(State.FALANDO)
                        try:
                            self.tts.speak("Quer que eu continue?")
                        except Exception:
                            log.exception("Falha na síntese de voz")
                    self._offer = False
                    self.on_idle()
            except Exception:
                log.exception("Erro na thread de fala")
            finally:
                self.q.task_done()

    def _emit(self, sentence: str) -> None:
        self.publish("assistant_text", text=sentence)
        self._count += 1
        held = bool(self.max_spoken) and self._count > self.max_spoken and self._offer and not self.muted
        self.q.put(("hold" if held else "say", sentence))

    def _stream(self, text: str, ask) -> int:
        """Gera e enfileira frases. Retorna quantas frases foram emitidas."""
        emitted, buf = 0, ""
        for chunk in ask(text):
            if self._first_chunk:
                self._first_chunk = False
                log.info("1º trecho do modelo em %.1fs", time.perf_counter() - self._t0)
            if self.cancel.is_set():
                return emitted
            buf += chunk
            sents, buf = split_sentences(buf)
            for s in sents:
                self._emit(s); emitted += 1
        if not self.cancel.is_set() and buf.strip():
            self._emit(buf.strip()); emitted += 1
        return emitted

    def _gen(self, text: str, ask: Callable[[str], Iterable[str]]) -> None:
        try:
            try:
                self._stream(text, ask)
            except Exception as first:
                if self.recover is None or self.cancel.is_set():
                    raise
                log.warning("Falha ao gerar resposta (%s); tentando recuperar o modelo", first)
                self.recover()                      # reinicia o Ollama / recarrega o modelo
                self._first_chunk = True
                self._stream(text, ask)             # segunda (e última) tentativa
        except Exception as e:
            log.error("Erro ao gerar resposta: %s", e)
            self.publish("error", where="llm", detail=str(e))
            now = time.monotonic()
            if now - self._last_error_say > 300:    # avisa em voz alta no máximo 1x a cada 5 min
                self._last_error_say = now
                self._emit("O modelo de linguagem não está respondendo. Verifique se o Ollama está aberto.")
        finally:
            self.q.put(("end", None))
            self._gen_active.clear()

    ECHO_TAIL = 0.5   # s: a voz dela ainda 'sobra' no ambiente depois de parar

    def overlaps_speech(self, start: float, end: float) -> bool:
        """True se o trecho captado [start, end] coincide com a fala da própria assistente (eco)."""
        since = self._speaking_since
        if since is not None and end > since:
            return True
        return any(start < t1 + self.ECHO_TAIL and end > t0 for t0, t1 in self.speech_log)

    # --- API ---
    def answer(self, text: str, ask: Callable[[str], Iterable[str]]) -> None:
        self.stop()
        self.wait_idle()
        self.pending.clear()
        self.cancel.clear()
        self._count, self._offer = 0, bool(self.max_spoken)
        self._t0, self._first_chunk, self._first_speech = time.perf_counter(), True, True
        self._gen_active.set()
        self._gen_thread = threading.Thread(target=self._gen, args=(text, ask), daemon=True, name="gen")
        self._gen_thread.start()

    def say(self, text: str) -> None:
        if self.busy:
            self.stop(); self.wait_idle()
        self.cancel.clear()
        self._t0, self._first_speech = time.perf_counter(), True
        self.publish("assistant_text", text=text)
        self.q.put(("say", text))
        self.q.put(("end", None))

    def stop(self) -> None:
        self.cancel.set()
        self.tts.stop()

    def wait_idle(self, timeout: float = 15.0) -> None:
        t = self._gen_thread
        if t and t.is_alive():
            t.join(timeout)
        self.q.join()

    def resume(self) -> bool:
        self.wait_idle()
        if not self.pending:
            return False
        items, self.pending = self.pending[:], []
        self.cancel.clear()
        for s in items:
            self.q.put(("say", s))
        self.q.put(("end", None))
        return True
