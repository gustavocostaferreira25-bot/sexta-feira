"""Memória e aprendizado por voz: lembrar, consultar, esquecer, revisar aprendizados."""
from __future__ import annotations
import re
from .registry import Registry, ToolResult, ToolSpec
from ..memory.store import MemoryRejected


class MemoryTools:
    def __init__(self, memory, learning):
        self.mem, self.learn = memory, learning

    @staticmethod
    def categorize(text: str) -> str:
        t = text.lower()
        if re.search(r"\b(prefiro|gosto|n[aã]o gosto|odeio|adoro|favorit)", t):
            return "preferencia"
        if re.search(r"\b(sempre|nunca|toda vez|quando eu)\b", t):
            return "instrucao"
        if re.search(r"\b(projeto|trabalho|faculdade|tcc)\b", t):
            return "projeto"
        return "fato"

    def remember(self, a: dict) -> ToolResult:
        text = a["text"].strip()
        try:
            self.mem.remember(self.categorize(text), text)
        except MemoryRejected as e:
            return ToolResult(False, f"Não vou guardar isso: {e}", kind="denied", learn=False)
        return ToolResult(True, "Anotado. Vou lembrar disso.")

    def recall(self, a: dict) -> ToolResult:
        q = (a.get("query") or "").strip()
        rows = self.mem.search(q, 5) if q and q.lower() not in ("mim", "eu", "me") else self.mem.recent(5)
        if not rows:
            return ToolResult(True, "Ainda não tenho nada guardado sobre isso.")
        return ToolResult(True, f"Eu lembro de {len(rows)} coisa{'s' if len(rows) > 1 else ''}: " + "; ".join(r[2] for r in rows) + ".")

    def _matches(self, q: str):
        return self.mem.search(q, 20)

    def forget(self, a: dict) -> ToolResult:
        rows = self._matches(a["query"])
        if not rows:
            return ToolResult(True, "Não achei nada sobre isso na memória.")
        for r in rows:
            self.mem.forget(r[0])
        return ToolResult(True, f"Esqueci {len(rows)} memória{'s' if len(rows) > 1 else ''}.")

    def wipe_memory(self, a: dict) -> ToolResult:
        self.mem.wipe_all()
        return ToolResult(True, "Apaguei toda a memória e o histórico.")

    def learn_alias(self, a: dict) -> ToolResult:
        self.learn.add_alias(a["spoken"], a["target"], validated=False)
        return ToolResult(True, f"Combinado: quando você disser {a['spoken']}, vou usar {a['target']}. Confirmo na primeira vez que funcionar.")

    def list_learnings(self, a: dict) -> ToolResult:
        c, items = self.learn.counts(), self.learn.list_learnings(6)
        if not items:
            return ToolResult(True, "Ainda não aprendi nada novo.")
        als = [f"{i['spoken']} significa {i['target']}" for i in items if i["type"] == "alias"]
        txt = f"Tenho {c['validated']} solução validada e {c['aliases']} apelido, e {c['feedback']} correção sua."
        return ToolResult(True, txt + (" Apelidos: " + "; ".join(als[:4]) + "." if als else ""))

    def forget_learnings(self, a: dict) -> ToolResult:
        self.learn.wipe()
        return ToolResult(True, "Apaguei os aprendizados e os apelidos.")


def register_memory_tools(reg: Registry, m: MemoryTools) -> None:
    for name, risk, fn, desc, sens in [
        ("remember", "safe", m.remember, lambda a: "", True), ("recall", "safe", m.recall, lambda a: "", True),
        ("forget", "confirm", m.forget, lambda a: f"esquecer o que sei sobre {a['query']}", True),
        ("wipe_memory", "confirm", m.wipe_memory, lambda a: "apagar toda a minha memória e o histórico", False),
        ("learn_alias", "safe", m.learn_alias, lambda a: "", False), ("list_learnings", "safe", m.list_learnings, lambda a: "", False),
        ("forget_learnings", "confirm", m.forget_learnings, lambda a: "apagar todos os aprendizados", False),
    ]:
        reg.register(ToolSpec(name, risk, fn, desc, sensitive=sens))
