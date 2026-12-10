import threading, time
import numpy as np
from sexta_feira.core.state import State
from sexta_feira.voice.commands import Intent, split_wake, parse_intent, split_sentences, clean_for_speech, is_junk
from sexta_feira.voice.endpointer import Endpointer
from sexta_feira.voice.loop import VoiceLoop


# ---------- comandos ----------
def test_wake_word():
    assert split_wake("Sexta-feira, abra o Chrome.") == (True, "abra o Chrome.")
    assert split_wake("sexta feira") == (True, "")
    assert split_wake("Oi, sexta-feira! pare") == (True, "pare")
    assert split_wake("hoje é sexta-feira e vou sair")[0] is False   # no meio da frase não ativa
    assert split_wake("abra o chrome")[0] is False
    assert split_wake("hoje é sexta-feira")[0] is False


def test_intents():
    assert parse_intent("Pare.") is Intent.STOP
    assert parse_intent("escute") is Intent.LISTEN
    assert parse_intent("pode continuar") is Intent.CONTINUE
    assert parse_intent("Encerre a conversa, por favor") is Intent.END
    assert parse_intent("fique em silêncio") is Intent.SILENT_ON
    assert parse_intent("volte a falar") is Intent.SILENT_OFF
    assert parse_intent("qual a capital da França") is None


def test_sentences_and_cleaning():
    s, rest = split_sentences("Olá. Tudo bem? Estou aqu")
    assert s == ["Olá.", "Tudo bem?"] and rest == "Estou aqu"
    assert "*" not in clean_for_speech("**oi** `x` veja https://a.b/c")
    assert is_junk("Obrigado.") and not is_junk("abra o chrome")


# ---------- endpointer ----------
def _frames(level, n):
    rng = np.random.default_rng(0)
    return [(rng.standard_normal(480) * level).astype(np.int16) for _ in range(n)]


def _run(ep, frames):
    return [s for f in frames if (s := ep.feed(f)) is not None]


def test_endpointer_one_segment():
    segs = _run(Endpointer(), _frames(20, 30) + _frames(3000, 30) + _frames(20, 40))
    assert len(segs) == 1 and 25 * 480 < len(segs[0]) < 70 * 480


def test_endpointer_ignores_noise_and_clicks():
    assert _run(Endpointer(), _frames(60, 100)) == []
    assert _run(Endpointer(), _frames(3000, 2) + _frames(20, 60)) == []   # estalo curto


def test_endpointer_two_segments():
    seq = _frames(3000, 20) + _frames(20, 40) + _frames(3000, 20) + _frames(20, 40)
    assert len(_run(Endpointer(), seq)) == 2


# ---------- loop com fakes ----------
class FakeMic:
    active = True
    def open(self): self.active = True
    def close(self): self.active = False


class FakeSTT:
    def __init__(self): self.script = []
    def transcribe(self, a): return self.script.pop(0)


class FakeTTS:
    name = "fake"
    def __init__(self, block_first=False):
        self.spoken, self.block_first, self._ev, self._n, self.speaking = [], block_first, threading.Event(), 0, False
    def speak(self, text):
        self._n += 1
        self.spoken.append(text)
        if self.block_first and self._n == 1:
            self.speaking = True
            self._ev.wait(3)
            self.speaking = False
    def stop(self):
        if self.speaking:          # como o áudio real: só interrompe se estiver falando
            self._ev.set()


def make(tts=None, answer="Primeira frase. Segunda frase. Terceira frase."):
    states, events, asked = [], [], []
    stt = FakeSTT()
    def ask(t):
        asked.append(t)
        for w in answer.split(" "):
            yield w + " "
    tts = tts or FakeTTS()
    loop = VoiceLoop(FakeMic(), stt, tts, ask, lambda s: states.append(s), lambda t, **d: events.append((t, d)), 25.0)
    return loop, stt, tts, states, events, asked


def hear(loop, stt, text):
    stt.script.append(text)
    loop.handle_segment(np.zeros(480, dtype=np.int16))
    loop.responder.wait_idle()


def test_wake_greeting_conversation_and_end():
    loop, stt, tts, states, ev, asked = make()
    hear(loop, stt, "Sexta-feira.")
    assert tts.spoken == ["À sua disposição."] and loop.conversation
    assert states[-1] is State.ESCUTANDO
    hear(loop, stt, "quantas horas tem um dia")          # sem repetir a palavra de ativação
    assert asked == ["quantas horas tem um dia"]
    assert tts.spoken[1:] == ["Primeira frase.", "Segunda frase.", "Terceira frase."]
    assert State.FALANDO in states and states[-1] is State.ESCUTANDO
    hear(loop, stt, "Sexta-feira, encerre a conversa.")
    assert not loop.conversation and states[-1] is State.AGUARDANDO and tts.spoken[-1] == "Até logo."


def test_ignores_speech_without_wake_word():
    loop, stt, tts, states, ev, asked = make()
    hear(loop, stt, "conversa qualquer na sala")
    assert asked == [] and tts.spoken == [] and not loop.conversation


def test_request_in_same_utterance():
    loop, stt, tts, states, ev, asked = make()
    hear(loop, stt, "Sexta-feira, quantas horas tem um dia?")
    assert asked == ["quantas horas tem um dia?"] and loop.conversation


def test_duplicate_transcript_ignored():
    loop, stt, tts, states, ev, asked = make()
    hear(loop, stt, "Sexta-feira, qual é a capital?")
    hear(loop, stt, "Sexta-feira, qual é a capital?")
    assert len(asked) == 1


def test_silent_mode_does_not_speak():
    loop, stt, tts, states, ev, asked = make()
    hear(loop, stt, "Sexta-feira, fique em silêncio")
    assert loop.silent and tts.spoken == [] and states[-1] is State.SILENCIOSO
    hear(loop, stt, "qual a capital da França")
    assert asked and tts.spoken == []
    assert any(t == "assistant_text" for t, _ in ev)
    hear(loop, stt, "Sexta-feira, volte a falar")
    assert not loop.silent and tts.spoken == ["Voz reativada."]


def test_interrupt_and_resume():
    tts = FakeTTS(block_first=True)
    loop, stt, _, states, ev, asked = make(tts=tts)
    stt.script.append("Sexta-feira, conte algo")
    loop.handle_segment(np.zeros(480, dtype=np.int16))
    for _ in range(100):                      # espera começar a falar
        if tts.spoken: break
        time.sleep(0.02)
    hear(loop, stt, "Sexta-feira, pare.")     # interrompe no meio
    assert loop.responder.pending == ["Primeira frase.", "Segunda frase.", "Terceira frase."]
    tts.block_first = False
    hear(loop, stt, "pode continuar")
    assert tts.spoken[-3:] == ["Primeira frase.", "Segunda frase.", "Terceira frase."]


def test_mic_off_state_and_timeout():
    loop, stt, tts, states, ev, asked = make()
    loop.set_mic(False)
    assert states[-1] is State.ONLINE
    loop.set_mic(True)
    hear(loop, stt, "Sexta-feira")
    assert loop.conversation
    t = [loop.last_activity + 100]
    loop.clock = lambda: t[0]
    loop._check_timeout()
    assert not loop.conversation and states[-1] is State.AGUARDANDO


# ---------- recuperação quando o modelo cai ----------
def test_recovers_when_llm_backend_dies_once():
    calls = {"ask": 0, "recover": 0}
    def ask(t):
        calls["ask"] += 1
        if calls["ask"] == 1:
            raise RuntimeError("conexão recusada")
        yield "Voltei. "
    tts = FakeTTS()
    loop, stt, _, states, ev, asked = make(tts=tts)
    loop.responder.recover = lambda: calls.__setitem__("recover", calls["recover"] + 1)
    loop.ask = ask
    hear(loop, stt, "Sexta-feira, que horas são")
    assert calls == {"ask": 2, "recover": 1} and tts.spoken[-1] == "Voltei."


def test_error_spoken_only_once_in_five_minutes():
    def ask(t):
        raise RuntimeError("ollama fora do ar")
        yield ""
    tts = FakeTTS()
    loop, stt, _, states, ev, asked = make(tts=tts)
    loop.ask = ask
    hear(loop, stt, "Sexta-feira, primeira pergunta")
    hear(loop, stt, "segunda pergunta")
    hear(loop, stt, "terceira pergunta")
    avisos = [t for t in tts.spoken if "não está respondendo" in t]
    assert len(avisos) == 1
    assert [t for t, _ in ev].count("error") == 3      # mas os 3 erros ficam registrados


def test_normalize_audio_boosts_quiet_mic_but_caps_gain():
    from sexta_feira.voice.stt import normalize_audio
    wave = np.sin(np.linspace(0, 200, 16000))
    mid = normalize_audio((wave * 400).astype(np.int16))                         # microfone baixo: vai a ~0.8
    assert mid.dtype == np.float32 and 0.75 < float(np.max(np.abs(mid))) <= 0.8001
    very_low = normalize_audio((wave * 40).astype(np.int16))                     # muito baixo: ganho limitado (300x)
    assert 0.3 < float(np.max(np.abs(very_low))) < 0.4
    assert float(np.max(np.abs(normalize_audio(np.zeros(100, dtype=np.int16))))) == 0.0   # sem divisão por zero
    assert float(np.max(np.abs(normalize_audio(np.array([1, -1, 1], dtype=np.int16))))) < 0.01   # ruído quase nulo não vira fala
    assert float(np.max(np.abs(normalize_audio((wave * 30000).astype(np.int16))))) <= 0.8001


# ---------- interromper a fala ----------
def _start_long_answer():
    tts = FakeTTS(block_first=True)
    loop, stt, _, states, ev, asked = make(tts=tts)
    stt.script.append("Sexta-feira, conte algo")
    loop.handle_segment(np.zeros(480, dtype=np.int16))
    for _ in range(100):
        if tts.spoken: break
        time.sleep(0.02)
    return loop, stt, tts


def test_bare_stop_word_without_wake_word_interrupts():
    loop, stt, tts = _start_long_answer()
    hear(loop, stt, "pare")                              # sem 'Sexta-feira'
    assert loop.responder.pending == ["Primeira frase.", "Segunda frase.", "Terceira frase."]


def test_new_stop_phrases():
    for phrase in ("cala a boca", "para de falar", "já chega", "silêncio"):
        assert parse_intent(phrase) is Intent.STOP
    assert parse_intent("fique em silêncio") is Intent.SILENT_ON      # continua sendo outro comando


def test_long_segment_while_speaking_is_ignored_as_echo():
    loop, stt, tts = _start_long_answer()
    loop.handle_segment(np.zeros(16000 * 4, dtype=np.int16))          # 4 s: eco; FakeSTT vazio => se transcrevesse, daria erro
    assert not loop.responder.pending                                  # nada foi interrompido
    hear(loop, stt, "Sexta-feira, pare")
    assert loop.responder.pending


def test_endpointer_end_ms_can_change():
    ep = Endpointer(); ep.set_end_ms(500)
    assert ep.end_frames == 16
    assert len(_run(ep, _frames(20, 30) + _frames(3000, 30) + _frames(20, 25))) == 1


def test_piper_does_not_play_if_cancelled_during_synthesis():
    import sys, types
    from sexta_feira.voice.tts import PiperTTS
    played = []
    fake_sd = types.SimpleNamespace(play=lambda *a, **k: played.append(1), wait=lambda: None, stop=lambda: None)
    sys.modules["sounddevice"] = fake_sd
    try:
        t = PiperTTS("x.onnx")
        t.synth = lambda text: (np.zeros(100, dtype=np.int16), 22050)
        t.cancel_check = lambda: True
        t.speak("olá"); assert played == []
        t.cancel_check = lambda: False
        t.speak("olá"); assert played == [1]
    finally:
        del sys.modules["sounddevice"]


# ---------- ela não responde à própria voz nem a ruído ----------
def _spoke_recently(loop, t0, t1):
    loop.responder.speech_log = [(t0, t1)]


def test_echo_of_own_voice_after_she_stopped_is_ignored():
    loop, stt, tts, states, ev, asked = make()
    hear(loop, stt, "Sexta-feira")                              # entra em conversa
    asked.clear()
    _spoke_recently(loop, 100.0, 102.0)                         # ela falou de t=100 a t=102
    loop.handle_segment(np.zeros(16000, dtype=np.int16), (101.5, 103.0))   # resto da voz dela captado depois de parar
    assert asked == []                                          # FakeSTT vazio: se transcrevesse, daria erro


def test_user_reply_after_she_finished_is_still_heard():
    loop, stt, tts, states, ev, asked = make()
    hear(loop, stt, "Sexta-feira")
    _spoke_recently(loop, 100.0, 102.0)
    stt.script.append("quantas horas tem um dia")
    loop.handle_segment(np.zeros(16000, dtype=np.int16), (103.0, 104.5))   # você começou a falar 1 s depois dela
    loop.wait_actions()
    assert asked == ["quantas horas tem um dia"]


def test_single_word_noise_in_conversation_is_ignored_but_commands_and_confirmations_are_not():
    loop, stt, tts, states, ev, asked = make()
    hear(loop, stt, "Sexta-feira")
    asked.clear()
    hear(loop, stt, "hm")
    hear(loop, stt, "Tá")
    hear(loop, stt, "horas")
    assert asked == []
    hear(loop, stt, "pare")                                      # comando de uma palavra continua valendo
    hear(loop, stt, "escute")
    assert tts.spoken[-1] == "Estou ouvindo."


def test_overlap_logic():
    from sexta_feira.voice.responder import Responder
    r = Responder(FakeTTS(), lambda *a, **k: None, lambda s: None, lambda: None, lambda: False)
    r.speech_log = [(10.0, 12.0)]
    assert r.overlaps_speech(11.0, 13.0) and r.overlaps_speech(12.3, 14.0) and r.overlaps_speech(9.0, 10.5)
    assert not r.overlaps_speech(12.6, 14.0) and not r.overlaps_speech(5.0, 9.9)


# ---------- respostas curtas: fala poucas frases e oferece continuar ----------
def test_long_answers_are_spoken_in_part_and_offer_to_continue():
    tts = FakeTTS()
    loop, stt, _, states, ev, asked = make(tts=tts, answer="Um. Dois. Três. Quatro. Cinco. Seis.")
    loop.responder.max_spoken = 3
    hear(loop, stt, "Sexta-feira, explique tudo")
    assert tts.spoken == ["Um.", "Dois.", "Três.", "Quer que eu continue?"]
    assert loop.responder.pending == ["Quatro.", "Cinco.", "Seis."]           # o resto ficou guardado
    hear(loop, stt, "pode continuar")
    assert tts.spoken[-3:] == ["Quatro.", "Cinco.", "Seis."]


def test_short_answers_have_no_offer():
    tts = FakeTTS()
    loop, stt, _, *_ = make(tts=tts, answer="Um. Dois.")
    loop.responder.max_spoken = 3
    hear(loop, stt, "Sexta-feira, oi")
    assert tts.spoken == ["Um.", "Dois."]


def test_diag_summarizes_logs():
    from sexta_feira.diag import summarize
    lines = ["2026 [INFO] sexta.voice: reconhecimento levou 3.2s", "2026 [INFO] sexta.voice: reconhecimento levou 2.8s",
             "2026 [INFO] sexta.responder: 1º trecho do modelo em 1.3s", "2026 [INFO] sexta.responder: início da fala 1.8s após o pedido",
             "2026 [INFO] sexta.voice: ação levou 4.0s (ok=True)", "2026 [INFO] sexta.voice: ação levou 1.0s (ok=False)",
             "2026 [INFO] sexta.voice: fala descartada: coincide com a voz da própria assistente (eco)"] * 1
    out = "\n".join(summarize(lines))
    assert "mediana  3.0" in out and "ações que falharam: 1" in out and "ECO da própria voz: 1" in out
    assert "reconhecimento lento" in out        # mediana > 2.5 s => sugestão


# ---------- Whisper: GPU com fallback, métricas, conversa ao fundo ----------
def test_whisper_falls_back_to_cpu_when_gpu_unavailable():
    import sys, types
    from sexta_feira.voice.stt import WhisperSTT
    made = []
    class FakeModel:
        def __init__(self, name, device="cpu", compute_type="int8", cpu_threads=0):
            made.append((device, compute_type, cpu_threads))
            if device == "cuda": raise RuntimeError("cublas64_12.dll not found")
        def transcribe(self, audio, **kw): return iter([]), None
    sys.modules["faster_whisper"] = types.SimpleNamespace(WhisperModel=FakeModel)
    try:
        s = WhisperSTT("small", "cuda", "int8", cpu_threads=4); s.load()
        assert s.active_device == "cpu" and made[0][0] == "cuda" and made[-1] == ("cpu", "int8", 4)
        s2 = WhisperSTT("small", "cpu", "int8", cpu_threads=4); s2.load()
        assert s2.active_device == "cpu" and made[-1][0] == "cpu"             # CPU não tenta GPU
    finally:
        del sys.modules["faster_whisper"]


def test_whisper_gpu_failure_midway_switches_to_cpu_and_retries():
    import sys, types
    from sexta_feira.voice.stt import WhisperSTT
    class Seg: no_speech_prob, avg_logprob, text = 0.0, -0.1, " olá "
    class FakeModel:
        def __init__(self, name, device="cpu", **kw): self.device = device
        def transcribe(self, audio, **kw):
            if self.device == "cuda" and len(audio) > 16000: raise RuntimeError("CUDA out of memory")
            return iter([Seg()]), None
    sys.modules["faster_whisper"] = types.SimpleNamespace(WhisperModel=FakeModel)
    try:
        s = WhisperSTT("small", "cuda"); s.load(); assert s.active_device == "cuda"
        assert s.transcribe(np.ones(32000, dtype=np.int16)) == "olá" and s.active_device == "cpu"
    finally:
        del sys.modules["faster_whisper"]


def test_long_speech_without_conversation_is_ignored_to_save_cpu():
    loop, stt, tts, states, ev, asked = make()
    loop.handle_segment(np.zeros(16000 * 9, dtype=np.int16))               # 9 s sem conversa: não transcreve (FakeSTT vazio daria erro)
    assert not loop.conversation
    hear(loop, stt, "Sexta-feira")
    stt.script.append("explique a teoria da relatividade geral em detalhes para mim")
    loop.handle_segment(np.zeros(16000 * 9, dtype=np.int16))               # em conversa ativa, fala longa é aceita
    loop.wait_actions()
    assert asked


def test_say_resets_the_response_timer_and_diag_uses_last_session_only():
    from sexta_feira.diag import last_session, summarize
    lines = ["[INFO] sexta.voice: reconhecimento levou 90.0s", "[INFO] sexta.core: Iniciada com modelo x",
             "[INFO] sexta.voice: reconhecimento levou 1.0s", "[INFO] sexta.voice: reconhecimento levou 2.0s"]
    out = "\n".join(summarize(last_session(lines)))
    assert "n=  2" in out and "90.0" not in out
    tts = FakeTTS(); loop, stt, *_ = make(tts=tts)
    loop.responder.say("Olá"); loop.responder.wait_idle()
    import time as _t; assert _t.perf_counter() - loop.responder._t0 < 5      # o cronômetro foi zerado (antes dava 40853 s)
