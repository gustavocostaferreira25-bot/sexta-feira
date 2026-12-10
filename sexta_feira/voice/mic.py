"""Microfone. Fechar o microfone = fechar o stream de verdade (nada é capturado)."""
from __future__ import annotations
import logging, queue, time
import numpy as np

log = logging.getLogger("sexta.mic")


class Microphone:
    def __init__(self, device: int | None = None, rate: int = 16000, frame_ms: int = 30):
        self.device, self.rate = device, rate
        self.blocksize = rate * frame_ms // 1000
        self._q: queue.Queue = queue.Queue(maxsize=300)
        self._stream = None
        self.frame_time = time.monotonic()    # instante (captura) do último quadro devolvido por read()

    @property
    def active(self) -> bool:
        return self._stream is not None

    def open(self) -> None:
        if self._stream:
            return
        import sounddevice as sd

        def cb(indata, frames, t, status):
            if status:
                log.debug("mic status: %s", status)
            try:
                self._q.put_nowait((time.monotonic(), np.frombuffer(bytes(indata), dtype=np.int16).copy()))
            except queue.Full:
                pass  # descarta o mais novo em vez de crescer sem limite

        self._stream = sd.RawInputStream(samplerate=self.rate, channels=1, dtype="int16",
                                         blocksize=self.blocksize, device=self.device, callback=cb)
        self._stream.start()
        log.info("Microfone ABERTO (dispositivo=%s)", self.device)

    def close(self) -> None:
        if self._stream:
            self._stream.stop(); self._stream.close(); self._stream = None
            with self._q.mutex:
                self._q.queue.clear()
            log.info("Microfone FECHADO")

    def read(self, timeout: float = 0.2) -> np.ndarray | None:
        if not self._stream:
            import time; time.sleep(timeout)
            return None
        try:
            self.frame_time, frame = self._q.get(timeout=timeout)
            return frame
        except queue.Empty:
            return None
