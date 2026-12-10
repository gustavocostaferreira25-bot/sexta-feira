"""Síntese de voz local: Piper (preferido) ou voz do Windows (SAPI) como alternativa."""
from __future__ import annotations
import io, logging, subprocess, threading, wave
from pathlib import Path
import numpy as np
from .commands import clean_for_speech

log = logging.getLogger("sexta.tts")


class PiperTTS:
    name = "piper"

    def __init__(self, model_path: Path, volume=1.0, speed=1.0, device: int | None = None):
        self.model_path, self.volume, self.speed, self.device = Path(model_path), volume, speed, device
        self._voice = None
        self.cancel_check = None   # preenchido pelo Responder: True = mandaram parar

    def _load(self):
        if self._voice is None:
            from piper import PiperVoice
            self._voice = PiperVoice.load(str(self.model_path))
        return self._voice

    def synth(self, text: str) -> tuple[np.ndarray, int]:
        v = self._load()
        kwargs = {}
        try:
            from piper import SynthesisConfig
            kwargs["syn_config"] = SynthesisConfig(length_scale=1.0 / max(self.speed, 0.3))
        except ImportError:
            pass
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            v.synthesize_wav(text, wf, **kwargs)
        buf.seek(0)
        with wave.open(buf, "rb") as rf:
            return np.frombuffer(rf.readframes(rf.getnframes()), dtype=np.int16), rf.getframerate()

    def speak(self, text: str) -> None:
        text = clean_for_speech(text)
        if not text:
            return
        import sounddevice as sd
        audio, rate = self.synth(text)
        if self.cancel_check and self.cancel_check():
            return          # mandaram parar enquanto a frase era sintetizada: não toca
        data = np.clip(audio.astype(np.float32) * self.volume, -32768, 32767).astype(np.int16)
        sd.play(data, rate, device=self.device)
        sd.wait()

    def stop(self) -> None:
        try:
            import sounddevice as sd
            sd.stop()
        except Exception:
            pass


class SapiTTS:
    name = "sapi"
    _PS = ("[Console]::InputEncoding=[Text.Encoding]::UTF8; Add-Type -AssemblyName System.Speech; "
           "$s=New-Object System.Speech.Synthesis.SpeechSynthesizer; $s.Volume={vol}; $s.Rate={rate}; "
           "try{{$s.SelectVoiceByHints('NotSet','NotSet',0,[cultureinfo]'pt-BR')}}catch{{}}; "
           "$s.Speak([Console]::In.ReadToEnd())")

    def __init__(self, volume=1.0, speed=1.0, device=None):
        self.volume, self.speed = volume, speed
        self._proc: subprocess.Popen | None = None
        self._lock = threading.Lock()
        self.cancel_check = None

    def speak(self, text: str) -> None:
        text = clean_for_speech(text)
        if not text:
            return
        script = self._PS.format(vol=int(max(0, min(1, self.volume)) * 100),
                                 rate=int(max(-10, min(10, round((self.speed - 1) * 10)))))
        with self._lock:
            if self.cancel_check and self.cancel_check():
                return
            self._proc = subprocess.Popen(["powershell", "-NoProfile", "-Command", script],
                                          stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                          stderr=subprocess.DEVNULL, creationflags=0x08000000)
            p = self._proc
        try:
            p.communicate(text.encode("utf-8"), timeout=120)
        except subprocess.TimeoutExpired:
            p.kill()

    def stop(self) -> None:
        with self._lock:
            if self._proc and self._proc.poll() is None:
                self._proc.kill()


def make_tts(cfg):
    want = cfg.tts_backend
    have_piper = Path(cfg.piper_model).exists()
    if want in ("auto", "piper") and have_piper:
        try:
            import piper  # noqa: F401
            return PiperTTS(cfg.piper_model, cfg.tts_volume, cfg.tts_speed, cfg.output_device)
        except ImportError:
            log.warning("piper-tts não instalado; usando voz do Windows.")
    elif want == "piper":
        log.warning("Voz Piper não encontrada em %s; usando voz do Windows.", cfg.piper_model)
    return SapiTTS(cfg.tts_volume, cfg.tts_speed)
