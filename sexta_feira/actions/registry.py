from __future__ import annotations
from dataclasses import dataclass, field
from typing import Callable


@dataclass
class ToolResult:
    ok: bool
    speech: str
    data: dict = field(default_factory=dict)
    kind: str | None = None        # not_found | not_started | invalid | denied | ambiguous | failed | unsupported
    learn: bool = True             # falhas deste tipo podem entrar no ciclo de aprendizado?


@dataclass
class ToolSpec:
    name: str
    risk: str                                  # "safe" | "confirm"
    fn: Callable[[dict], ToolResult]
    describe: Callable[[dict], str] = lambda a: ""   # frase para a confirmação ("apagar X")
    sensitive: bool = False                    # não grava os argumentos no log


class Registry:
    def __init__(self):
        self._t: dict[str, ToolSpec] = {}

    def register(self, spec: ToolSpec) -> None:
        self._t[spec.name] = spec

    def get(self, name: str) -> ToolSpec:
        return self._t[name]

    def names(self) -> list[str]:
        return sorted(self._t)
