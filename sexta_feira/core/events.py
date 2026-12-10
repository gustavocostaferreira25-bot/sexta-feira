"""Barramento de eventos simples: desacopla núcleo e interface (que rodará em processo separado)."""
from __future__ import annotations
from collections import defaultdict
from typing import Callable
import logging

log = logging.getLogger("sexta.events")


class EventBus:
    def __init__(self):
        self._subs: dict[str, list[Callable]] = defaultdict(list)

    def subscribe(self, topic: str, fn: Callable) -> None:
        self._subs[topic].append(fn)

    def publish(self, topic: str, **data) -> None:
        for fn in list(self._subs[topic]) + list(self._subs["*"]):
            try:
                fn(topic, data)
            except Exception:  # um ouvinte com falha não derruba o núcleo
                log.exception("Falha no ouvinte do evento %s", topic)
