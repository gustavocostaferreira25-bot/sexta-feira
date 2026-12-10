"""Máquina de conversa por voz: espera -> ativação -> conversa contínua -> espera."""
from __future__ import annotations
import logging, threading, time
import numpy as np
from typing import Callable, Iterable
from ..core.state import State
from .commands import Intent, split_wake, parse_intent, parse_yes_no, is_junk, norm
from .endpointer import Endpointer
from .responder import Responder

log = logging.getLogger("sexta.voice")
GREETING = "À sua disposição."


class VoiceLoop:
    def __init__(self, mic, stt, tts, ask: Callable[[str], Iterable[str]], set_state: Callable,
                 publish: Callable, conversation_timeout: float = 25.0, noise_min_rms: float = 250.0,
                 end_silence_ms: int = 1300, clock: Callable[[], float] = time.monotonic,
                 recover: Callable[[], None] | None = None, actions=None, max_spoken_sentences: int = 0,
                 greeting: str = GREETING):
        self.mic, self.stt, self.ask, self.set_state, self.publish = mic, stt, ask, set_state, publish
        self.timeout, self.clock = conversation_timeout, clock
        self.actions = actions
        self.pending = None                 # ação sensível aguardando 'sim'/'não'
        self._pending_expires = 0.0
        self._action_lock = threading.Lock()
        self._dispatch_lock = threading.RLock()
        self._action_thread: threading.Thread | None = None
        self.conversation = False
        self.silent = False
        self.mode = "active"          # active | paused | rest (controlado pelo Runtime)
        self.last_activity = clock()
        self._last_text, self._last_text_t = "", 0.0
        self.end_silence_ms = end_silence_ms
        self.greeting = greeting
        self.ambient_max_s = 8.0           # em espera, falas maiores que isso são tratadas como conversa de fundo
        self._last_level = 0.0
        self._onset = 0.0
        self.endpointer = Endpointer(min_rms=noise_min_rms, end_ms=end_silence_ms, max_s=12.0)
        self.responder = Responder(tts, publish, set_state, self._on_idle, lambda: self.silent, recover, max_spoken_sentences)

    # ---- estado visível ----
    def rest_state(self) -> State:
        if self.mode == "rest":
            return State.REPOUSO
        if self.mode == "paused":
            return State.PAUSADA
        if not self.mic.active:
            return State.ONLINE       # assistente ligada, mas sem escutar (microfone desligado)
        if self.silent:
            return State.SILENCIOSO
        return State.ESCUTANDO if self.conversation else State.AGUARDANDO

    def _on_idle(self) -> None:
        self.last_activity = self.clock()
        self.set_state(self.rest_state())

    # ---- controles (voz e interface) ----
    def set_silent(self, on: bool) -> None:
        self.silent = on
        self.publish("silent", on=on)
        self.set_state(self.rest_state())

    def set_mic(self, on: bool) -> None:
        if on:
            self.mic.open()
        else:
            self.responder.stop()
            self.mic.close()
            self.conversation = False
        self.publish("mic", on=on)
        self.set_state(self.rest_state())

    # ---- loop principal ----
    def run(self, stop: threading.Event) -> None:
        self.set_state(self.rest_state())
        while not stop.is_set():
            frame = self.mic.read(0.2)
            if frame is not None:
                ft = getattr(self.mic, "frame_time", None) or self.clock()
                if ft - self._last_level >= 0.1:                  # ~10 Hz: nível real do microfone para a interface
                    self._last_level = ft
                    self.publish("level", v=float(np.sqrt(np.mean(frame.astype(np.float32) ** 2))))
                was = self.endpointer.in_speech
                # enquanto ela fala, o fim de fala é mais curto: 'pare' precisa agir rápido
                self.endpointer.set_end_ms(500 if self.responder.busy else self.end_silence_ms)
                seg = self.endpointer.feed(frame)
                if not was and (self.endpointer.in_speech or seg is not None):
                    self._onset = ft - 0.09                       # a detecção atrasa ~3 quadros
                if seg is not None:
                    try:
                        self.handle_segment(seg, (self._onset, ft))
                    except Exception:
                        log.exception("Erro ao tratar fala")
                        self.publish("error", where="voice")
            self._check_timeout()

    def _check_timeout(self) -> None:
        if (self.conversation and not self.responder.busy and not self.endpointer.in_speech
                and self.clock() - self.last_activity > self.timeout):
            self.conversation = False
            self.publish("conversation_end", reason="timeout")
            self.set_state(self.rest_state())

    # ---- tratamento de uma fala ----
    def handle_segment(self, audio, span: tuple[float, float] | None = None) -> None:
        if span and not self.responder.busy and self.responder.overlaps_speech(*span):
            log.info("fala descartada: coincide com a voz da própria assistente (eco)")
            return
        if not self.conversation and not self.pending and len(audio) > self.ambient_max_s * 16000:
            log.info("fala longa (%.1fs) sem conversa ativa ignorada: provável conversa ao fundo", len(audio) / 16000)
            return                 # economiza CPU: o chamado "Sexta-feira, ..." tem poucos segundos
        if self.responder.busy and len(audio) > 3 * 16000:
            return  # fala longa durante a resposta = quase certo eco da própria voz; 'pare' é curto
        if self.conversation and not self.responder.busy:
            self.set_state(State.PROCESSANDO)
        t0 = time.perf_counter()
        text = self.stt.transcribe(audio)
        log.info("reconhecimento levou %.1fs", time.perf_counter() - t0)
        if not text:
            log.info("fala %.1fs detectada, mas o reconhecimento não entendeu nada", len(audio) / 16000)
            self.set_state(self.rest_state()) if not self.responder.busy else None
            return
        n, now = norm(text), self.clock()
        if n == self._last_text and now - self._last_text_t < 2.0:
            return  # transcrição duplicada
        self._last_text, self._last_text_t = n, now

        found, rem = split_wake(text)
        # diagnóstico sem conteúdo: só duração, tamanho e se a palavra de ativação foi reconhecida
        log.info("fala %.1fs, %d caracteres, ativação=%s", len(audio) / 16000, len(text), found)
        if self.responder.busy and not found:
            if parse_intent(text) is Intent.STOP:      # 'pare' sozinho também interrompe
                self._intent(Intent.STOP)
            return  # o resto, sem a palavra de ativação, é provável eco da própria voz
        if not self.conversation and not found:
            self.set_state(self.rest_state())
            return
        if not found and not self.pending and (is_junk(text) or (
                len(norm(text).split()) < 2 and not parse_intent(text) and not parse_yes_no(text))):
            log.info("fala descartada: ruído ou palavra solta sem comando")
            if not self.responder.busy:
                self.set_state(self.rest_state())
            return

        self.publish("transcript", text=text)        # só aparece na tela/log o que foi dirigido a ela (nada de conversa de fundo)
        self.conversation = True
        self.last_activity = now
        body = rem if found else text
        if not body:
            self.set_state(State.ESCUTANDO)
            self.responder.say(self.greeting)
            return
        self._dispatch(body)

    def handle_text(self, text: str, speak: bool = False) -> None:
        """Mensagem DIGITADA no chat da interface: segue o mesmo caminho da voz (confirmações, ações, modelo)."""
        text = (text or "").strip()[:500]
        if not text:
            return
        found, rem = split_wake(text)
        body = rem if (found and rem) else text
        self.publish("transcript", text=text)
        self.last_activity = self.clock()
        self._dispatch(body, speak)

    def _dispatch(self, body: str, speak: bool = True) -> None:
        with self._dispatch_lock:
            self.responder.muted = not speak
            if self.pending:                                    # confirmação de ação sensível
                p, self.pending = self.pending, None
                if self.clock() <= self._pending_expires:
                    yn = parse_yes_no(body)
                    if yn is True:
                        self._run_actions(lambda: self.actions.execute(p.calls, p.utterance, confirmed_first=True))
                        return
                    if yn is False:
                        self.responder.say("Cancelado.")
                        return
            intent = parse_intent(body)
            calls = None
            if not intent and self.actions:
                calls = self.actions.plan(body)
            if intent:
                self._intent(intent)
            elif calls:
                self._run_actions(lambda: self.actions.execute(calls, body))
            else:
                self.set_state(State.PROCESSANDO)
                self.responder.answer(body, self.ask)


    def _run_actions(self, fn) -> None:
        """Executa ações em outra thread (o microfone continua ouvindo) e fala o resultado VERIFICADO."""
        def work():
            if not self._action_lock.acquire(blocking=False):
                self.responder.say("Ainda estou terminando a tarefa anterior.")
                return
            try:
                self.set_state(State.EXECUTANDO)
                t0 = time.perf_counter()
                out = fn()
                log.info("ação levou %.1fs (ok=%s)", time.perf_counter() - t0, out.ok)
                speech = out.speech
                if out.pending:
                    self.pending, self._pending_expires = out.pending, self.clock() + 25
                    speech = (speech + " " if speech else "") + f"Posso {out.pending.description}? Diga sim ou não."
                self.publish("action", ok=out.ok)
                self.responder.say(speech or "Pronto.")
            except Exception:
                log.exception("Erro ao executar ação")
                self.publish("error", where="action")
                self.responder.say("Tive um erro ao executar isso.")
            finally:
                self._action_lock.release()
        self._action_thread = threading.Thread(target=work, daemon=True, name="action")
        self._action_thread.start()

    def wait_actions(self, timeout: float = 15.0) -> None:
        t = self._action_thread
        if t and t.is_alive():
            t.join(timeout)
        self.responder.wait_idle()

    def _intent(self, intent: Intent) -> None:
        r = self.responder
        if intent is Intent.STOP:
            r.stop()
        elif intent is Intent.CONTINUE:
            if not r.resume():
                r.say("Não há nada para continuar.")
        elif intent is Intent.LISTEN:
            r.say("Estou ouvindo.")
        elif intent is Intent.END:
            r.stop(); r.wait_idle(); r.pending.clear()
            self.conversation = False
            self.publish("conversation_end", reason="comando")
            r.say("Até logo.")
        elif intent is Intent.SILENT_ON:
            r.stop(); r.wait_idle()
            self.set_silent(True)
            r.say("Modo silencioso ativado.")
        elif intent is Intent.SILENT_OFF:
            self.set_silent(False)
            r.say("Voz reativada.")
