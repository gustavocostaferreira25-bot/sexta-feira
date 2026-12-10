"""Registro de operações (logs/actions.log): o que foi pedido, qual ferramenta, resultado. Sem conteúdo sensível."""
from __future__ import annotations
import json, threading, time
from pathlib import Path


class AuditLog:
    def __init__(self, path: Path):
        self.path = Path(path)
        self._lock = threading.Lock()
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def write(self, tool: str, args: dict, ok: bool, detail: str = "", sensitive: bool = False) -> None:
        rec = {"ts": time.strftime("%Y-%m-%d %H:%M:%S"), "tool": tool, "ok": ok, "detail": detail[:200],
               "args": "<oculto>" if sensitive else {k: str(v)[:120] for k, v in args.items()}}
        with self._lock, open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
