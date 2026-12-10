"""Base de experiências: erros, hipóteses, tentativas, correções VALIDADAS e feedback do usuário.
Nada aqui altera pesos do modelo: o aprendizado é por registros, apelidos e testes de regressão."""
from __future__ import annotations
import json, time

SCHEMA = """
CREATE TABLE IF NOT EXISTS experiences(
  id INTEGER PRIMARY KEY, ts REAL, tool TEXT, key TEXT, kind TEXT, message TEXT,
  status TEXT,            -- identified | hypothesis | attempt | validated | feedback
  hypothesis TEXT, solution TEXT, uses INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS aliases(
  spoken TEXT PRIMARY KEY, target TEXT, validated INTEGER DEFAULT 0, uses INTEGER DEFAULT 0, ts REAL);
"""
STATUSES = ("identified", "hypothesis", "attempt", "validated", "feedback")


class LearningStore:
    def __init__(self, memory):
        self.mem = memory            # reaproveita a conexão e o lock do MemoryStore
        with self.mem._lock:
            self.mem.db.executescript(SCHEMA)

    def _x(self, sql, args=()):
        with self.mem._lock:
            cur = self.mem.db.execute(sql, args)
            self.mem.db.commit()
            return cur

    def _q(self, sql, args=()):
        with self.mem._lock:
            return self.mem.db.execute(sql, args).fetchall()

    # --- erro -> hipótese -> tentativa -> validação ---
    def record_error(self, tool: str, key: str, kind: str, message: str) -> int:
        return self._x("INSERT INTO experiences(ts,tool,key,kind,message,status) VALUES(?,?,?,?,?,'identified')",
                       (time.time(), tool, key, kind, message[:300])).lastrowid

    def set_hypothesis(self, exp_id: int, text: str) -> None:
        self._x("UPDATE experiences SET status='hypothesis', hypothesis=? WHERE id=?", (text, exp_id))

    def set_attempt(self, exp_id: int, solution: dict) -> None:
        self._x("UPDATE experiences SET status='attempt', solution=? WHERE id=?", (json.dumps(solution, ensure_ascii=False), exp_id))

    def validate(self, exp_id: int, solution: dict) -> None:
        """Só é chamado depois que a tentativa foi EXECUTADA e VERIFICADA com sucesso."""
        self._x("UPDATE experiences SET status='validated', solution=?, uses=1 WHERE id=?",
                (json.dumps(solution, ensure_ascii=False), exp_id))

    def record_feedback(self, tool: str, key: str, text: str, solution: dict | None = None) -> int:
        return self._x("INSERT INTO experiences(ts,tool,key,kind,message,status,solution) VALUES(?,?,?,?,?,'feedback',?)",
                       (time.time(), tool, key, "user_correction", text[:300],
                        json.dumps(solution, ensure_ascii=False) if solution else None)).lastrowid

    def find_solution(self, tool: str, kind: str, key: str) -> tuple[int, dict] | None:
        rows = self._q("SELECT id, solution FROM experiences WHERE status='validated' AND tool=? AND kind=? AND key=? "
                       "ORDER BY uses DESC, id DESC LIMIT 1", (tool, kind, key))
        return (rows[0][0], json.loads(rows[0][1])) if rows else None

    def bump(self, exp_id: int) -> None:
        self._x("UPDATE experiences SET uses=uses+1 WHERE id=?", (exp_id,))

    # --- apelidos ("quando eu disser X, abra Y") ---
    def add_alias(self, spoken: str, target: str, validated: bool) -> None:
        self._x("INSERT INTO aliases(spoken,target,validated,uses,ts) VALUES(?,?,?,0,?) "
                "ON CONFLICT(spoken) DO UPDATE SET target=excluded.target, validated=excluded.validated, ts=excluded.ts",
                (spoken, target, int(validated), time.time()))

    def get_alias(self, spoken: str) -> str | None:
        r = self._q("SELECT target FROM aliases WHERE spoken=?", (spoken,))
        if r:
            self._x("UPDATE aliases SET uses=uses+1 WHERE spoken=?", (spoken,))
        return r[0][0] if r else None

    def validate_alias(self, spoken: str) -> None:
        self._x("UPDATE aliases SET validated=1 WHERE spoken=?", (spoken,))

    # --- revisão e exclusão ---
    def list_learnings(self, limit: int = 20) -> list[dict]:
        out = []
        for spoken, target, val, uses in self._q("SELECT spoken,target,validated,uses FROM aliases ORDER BY ts DESC LIMIT ?", (limit,)):
            out.append({"type": "alias", "spoken": spoken, "target": target, "validated": bool(val), "uses": uses})
        for r in self._q("SELECT id,tool,key,kind,status,hypothesis,solution,uses FROM experiences ORDER BY id DESC LIMIT ?", (limit,)):
            out.append({"type": "experience", "id": r[0], "tool": r[1], "key": r[2], "kind": r[3], "status": r[4],
                        "hypothesis": r[5], "solution": r[6], "uses": r[7]})
        return out

    def counts(self) -> dict:
        c = {s: 0 for s in STATUSES}
        for s, n in self._q("SELECT status, COUNT(*) FROM experiences GROUP BY status"):
            c[s] = n
        c["aliases"] = self._q("SELECT COUNT(*) FROM aliases")[0][0]
        return c

    def delete_experience(self, exp_id: int) -> None:
        self._x("DELETE FROM experiences WHERE id=?", (exp_id,))

    def wipe(self) -> None:
        self._x("DELETE FROM experiences"); self._x("DELETE FROM aliases")
