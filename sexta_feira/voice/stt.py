"""Reconhecimento de fala local (faster-whisper)."""
from __future__ import annotations
import logging
import numpy as np

log = logging.getLogger("sexta.stt")
PROMPT = ("SEXTA-FEIRA, abra o Chrome. Feche o Chrome. Abra o YouTube, o Gmail, o WhatsApp, o Bloco de Notas, "
          "o VS Code, a pasta Documentos. Crie uma pasta. Procure o arquivo. Pare. Pode continuar. Sim. Não. "
          "Conversa em português do Brasil.")


def _prepare_cuda_dlls() -> None:
    """Faz o Windows achar as bibliotecas CUDA instaladas por pip (nvidia-cublas-cu12 / nvidia-cudnn-cu12)."""
    import os, site, sys
    seen = set()
    for base in [*site.getsitepackages(), site.getusersitepackages(), *sys.path]:
        for sub in ("cublas", "cudnn", "cuda_runtime", "cuda_nvrtc"):
            p = os.path.join(base, "nvidia", sub, "bin")
            if p not in seen and os.path.isdir(p):
                seen.add(p)
                try:
                    os.add_dll_directory(p)
                except (AttributeError, OSError):
                    pass
                os.environ["PATH"] = p + os.pathsep + os.environ.get("PATH", "")


def normalize_audio(audio_int16: np.ndarray, target_peak: float = 0.8, max_gain: float = 300.0) -> np.ndarray:
    """int16 -> float32 em [-1, 1], com ganho para microfones baixos (o filtro de voz do Whisper
    descarta áudio fraco). O ganho é limitado para não transformar ruído puro em 'fala'."""
    a = audio_int16.astype(np.float32) / 32768.0
    peak = float(np.max(np.abs(a))) if a.size else 0.0
    if peak <= 0.0:
        return a
    return np.clip(a * min(target_peak / peak, max_gain), -1.0, 1.0)


class WhisperSTT:
    def __init__(self, model="small", device="cpu", compute_type="int8", language="pt", cpu_threads: int = 0):
        self.model_name, self.device, self.compute, self.language = model, device, compute_type, language
        self.cpu_threads = cpu_threads
        self.vocabulary = ""
        self._model = None

    def set_vocabulary(self, names: list[str]) -> None:
        """Nomes que você costuma falar (programas, sites, apelidos): ajuda o Whisper a acertar."""
        joined = ", ".join(dict.fromkeys(n.strip() for n in names if n.strip()))[:600]
        self.vocabulary = f"Nomes: {joined}." if joined else ""

    active_device = "cpu"

    def load(self) -> None:
        if self._model is not None:
            return
        from faster_whisper import WhisperModel
        if self.device in ("cuda", "auto"):
            try:
                _prepare_cuda_dlls()
                m = WhisperModel(self.model_name, device="cuda", compute_type="int8_float16")
                list(m.transcribe(np.zeros(16000, dtype=np.float32), language=self.language, beam_size=1)[0])  # força carregar cuBLAS/cuDNN agora
                self._model, self.active_device = m, "cuda"
                log.info("Whisper %s carregado na GPU (int8_float16)", self.model_name)
                return
            except Exception as e:
                log.warning("Whisper na GPU indisponível (%s); usando a CPU", e)
        log.info("Carregando Whisper %s (cpu/%s, %d threads)", self.model_name, self.compute, self.cpu_threads)
        self._model = WhisperModel(self.model_name, device="cpu", compute_type=self.compute, cpu_threads=self.cpu_threads)
        self.active_device = "cpu"

    def unload(self) -> None:
        self._model = None

    def transcribe(self, audio_int16: np.ndarray) -> str:
        try:
            return self._transcribe(audio_int16)
        except Exception as e:
            if self.active_device != "cuda":
                raise
            log.warning("Falha do Whisper na GPU (%s); voltando para a CPU", e)
            self._model, self.device = None, "cpu"
            return self._transcribe(audio_int16)

    def _transcribe(self, audio_int16: np.ndarray) -> str:
        self.load()
        audio = normalize_audio(audio_int16)
        segs, _ = self._model.transcribe(audio, language=self.language, beam_size=1, vad_filter=True,
                                         vad_parameters={"threshold": 0.35, "min_silence_duration_ms": 500},
                                         condition_on_previous_text=False, without_timestamps=True,
                                         initial_prompt=(PROMPT + " " + self.vocabulary).strip())
        parts = []
        for s in segs:
            if s.no_speech_prob > 0.6 and s.avg_logprob < -1.0:
                continue
            parts.append(s.text.strip())
        return " ".join(p for p in parts if p).strip()
