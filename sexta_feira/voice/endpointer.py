"""Detector de início/fim de fala por energia (local, sem dependências além do numpy)."""
from __future__ import annotations
from collections import deque
import numpy as np


class Endpointer:
    def __init__(self, rate=16000, frame_ms=30, min_rms=250.0, ratio=3.0, start_frames=3,
                 end_ms=700, preroll_ms=300, max_s=20.0, min_speech_ms=240):
        self.rate, self.frame_ms, self.min_rms, self.ratio = rate, frame_ms, min_rms, ratio
        self.start_frames = start_frames
        self.end_frames = end_ms // frame_ms
        self.max_frames = int(max_s * 1000 / frame_ms)
        self.min_voiced = max(1, min_speech_ms // frame_ms)
        self.preroll = deque(maxlen=preroll_ms // frame_ms)
        self.noise = 0.0
        self._reset()

    def _reset(self):
        self.active, self.run, self.silence, self.voiced, self.buf = False, 0, 0, 0, []

    def set_end_ms(self, ms: int) -> None:
        self.end_frames = max(1, ms // self.frame_ms)

    @property
    def in_speech(self) -> bool:
        return self.active

    def feed(self, frame: np.ndarray) -> np.ndarray | None:
        rms = float(np.sqrt(np.mean(frame.astype(np.float32) ** 2)))
        voiced = rms > max(self.min_rms, self.noise * self.ratio)
        if not self.active:
            self.preroll.append(frame)
            if not voiced:
                self.noise = 0.95 * self.noise + 0.05 * rms
                self.run = 0
            else:
                self.run += 1
                if self.run >= self.start_frames:
                    self.active, self.buf, self.silence, self.voiced = True, list(self.preroll), 0, self.run
            return None
        self.buf.append(frame)
        if voiced:
            self.silence, self.voiced = 0, self.voiced + 1
        else:
            self.silence += 1
        if self.silence >= self.end_frames or len(self.buf) >= self.max_frames:
            seg = np.concatenate(self.buf) if self.voiced >= self.min_voiced else None
            self.preroll.clear()
            self._reset()
            return seg
        return None
