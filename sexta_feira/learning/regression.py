"""Testes de regressão de correções: cada correção validada vira um caso (frase -> chamada esperada).
O --selftest repete todos os casos para garantir que correções antigas não quebraram."""
from __future__ import annotations
import json, threading
from pathlib import Path


class RegressionStore:
    def __init__(self, path: Path):
        self.path = Path(path)
        self._lock = threading.Lock()

    def cases(self) -> list[dict]:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []

    def add(self, utterance: str, tool: str, args: dict) -> None:
        with self._lock:
            cases = [c for c in self.cases() if c["utterance"] != utterance]
            cases.append({"utterance": utterance, "expect": {"tool": tool, "args": args}})
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(cases, ensure_ascii=False, indent=2), encoding="utf-8")

    def remove_all(self) -> None:
        with self._lock:
            self.path.unlink(missing_ok=True)

    def replay(self, resolve) -> list[str]:
        """resolve(utterance) -> (tool, args) | None. Devolve as falhas (lista vazia = tudo certo)."""
        bad = []
        for c in self.cases():
            got = resolve(c["utterance"])
            exp = c["expect"]
            if got is None or got[0] != exp["tool"] or got[1] != exp["args"]:
                bad.append(f"{c['utterance']!r}: esperado {exp['tool']}{exp['args']}, obtido {got}")
        return bad
