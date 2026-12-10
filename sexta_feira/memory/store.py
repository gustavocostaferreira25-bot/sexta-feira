"""Memória persistente em SQLite (thread-safe). Conversas, mensagens e memórias com controle de categoria."""
from __future__ import annotations
import re, sqlite3, threading, time
from pathlib import Path
from ..actions.safety import plain

CATEGORIES = {"preferencia", "projeto", "decisao", "instrucao", "fato", "aprendizado"}
# Nunca armazenar credenciais na memória comum.
_SECRET = re.compile(r"(senha|password|token|api[_ -]?key|secret|cart[aã]o)\s*[:=]?", re.I)

SCHEMA = """
CREATE TABLE IF NOT EXISTS conversations(id INTEGER PRIMARY KEY, started REAL);
CREATE TABLE IF NOT EXISTS messages(id INTEGER PRIMARY KEY, conv_id INTEGER, role TEXT, content TEXT, ts REAL);
CREATE TABLE IF NOT EXISTS memories(id INTEGER PRIMARY KEY, category TEXT, content TEXT, ts REAL);
"""


_STOP = set("""a o as os um uma uns umas de do da dos das em no na nos nas por para pra com sem que qual quais quem como onde quando
meu minha meus minhas seu sua seus suas teu tua eu voce me te se ser e ou mas sobre isso isto esse essa este esta tem ter foi era sao estou vai
vou ja nao sim mais muito bem aqui ali la hoje ontem agora tambem pode poderia fale fala diga diz lembra lembre lembrar falei disse conversamos
falamos contei antes vez""".split())


def sig_words(text: str) -> list[str]:
    """Palavras que importam para buscar na memória (sem 'que', 'meu', 'qual'...; sem acentos)."""
    return list(dict.fromkeys(w for w in re.findall(r"\w{3,}", plain(text)) if w not in _STOP))[:10]


class MemoryRejected(ValueError):
    pass


class MemoryStore:
    def __init__(self, path: Path | str, enabled: bool = True):
        self.enabled = enabled
        self._lock = threading.RLock()
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        # a voz usa várias threads (resposta, fala, serviço): acesso serializado pelo lock
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        self.db.executescript(SCHEMA)

    def new_conversation(self) -> int:
        with self._lock:
            cur = self.db.execute("INSERT INTO conversations(started) VALUES(?)", (time.time(),))
            self.db.commit()
            return cur.lastrowid

    def add_message(self, conv_id: int, role: str, content: str) -> None:
        if not self.enabled:
            return
        with self._lock:
            self.db.execute("INSERT INTO messages(conv_id,role,content,ts) VALUES(?,?,?,?)",
                            (conv_id, role, content, time.time()))
            self.db.commit()

    def recent_messages(self, conv_id: int, limit: int) -> list[dict]:
        with self._lock:
            rows = self.db.execute("SELECT role,content FROM messages WHERE conv_id=? ORDER BY id DESC LIMIT ?",
                                   (conv_id, limit)).fetchall()
        return [{"role": r, "content": c} for r, c in reversed(rows)]

    def remember(self, category: str, content: str) -> int:
        if not self.enabled:
            raise MemoryRejected("Memória desativada.")
        if category not in CATEGORIES:
            raise MemoryRejected(f"Categoria inválida: {category}")
        if _SECRET.search(content):
            raise MemoryRejected("Parece conter credenciais; não será salvo na memória comum.")
        with self._lock:
            cur = self.db.execute("INSERT INTO memories(category,content,ts) VALUES(?,?,?)",
                                  (category, content.strip(), time.time()))
            self.db.commit()
            return cur.lastrowid

    def search(self, text: str, limit: int = 5) -> list[tuple[int, str, str]]:
        """Memórias que combinam com as palavras IMPORTANTES de `text`, as mais relevantes primeiro (empate: a mais nova)."""
        words = sig_words(text)
        if not words:
            return []
        with self._lock:
            rows = self.db.execute("SELECT id,category,content,ts FROM memories ORDER BY ts DESC LIMIT 500").fetchall()
        scored = []
        for mid, cat, content, ts in rows:
            c = plain(content)
            score = sum(1 for w in words if w in c)
            if score:
                scored.append((score, ts, mid, cat, content))
        scored.sort(key=lambda x: (-x[0], -x[1]))
        return [(mid, cat, content) for _, _, mid, cat, content in scored[:limit]]

    def recent(self, limit: int = 5) -> list[tuple[int, str, str]]:
        with self._lock:
            return self.db.execute("SELECT id,category,content FROM memories ORDER BY ts DESC LIMIT ?", (limit,)).fetchall()

    def standing(self, limit: int = 3) -> list[tuple[int, str, str]]:
        """Preferências e instruções recorrentes: valem para toda conversa ('gosto de respostas curtas')."""
        with self._lock:
            return self.db.execute("SELECT id,category,content FROM memories WHERE category IN ('preferencia','instrucao') "
                                   "ORDER BY ts DESC LIMIT ?", (limit,)).fetchall()

    def previous_messages(self, conv_id: int, limit: int = 6) -> list[tuple[str, str]]:
        """Últimas mensagens da conversa ANTERIOR à atual (para 'do que conversamos ontem?')."""
        with self._lock:
            rows = self.db.execute("SELECT role,content FROM messages WHERE conv_id = "
                                   "(SELECT MAX(conv_id) FROM messages WHERE conv_id < ?) ORDER BY id DESC LIMIT ?", (conv_id, limit)).fetchall()
        return list(reversed(rows))

    def search_messages(self, text: str, conv_id: int, skip_recent: int = 12, limit: int = 4) -> list[tuple[str, str]]:
        """Mensagens antigas (de qualquer conversa, menos as do contexto atual) que citam as palavras importantes."""
        words = sig_words(text)
        if not words:
            return []
        with self._lock:
            rows = self.db.execute("SELECT id,conv_id,role,content FROM messages ORDER BY id DESC LIMIT 800").fetchall()
        recent_ids, scored = set(), []
        for mid, cid, role, content in rows:
            if cid == conv_id and len(recent_ids) < skip_recent:
                recent_ids.add(mid)                         # já está no contexto da conversa atual
                continue
            c = plain(content)
            score = sum(1 for w in words if w in c)
            if score:
                scored.append((score, mid, role, content))
        scored.sort(key=lambda x: (-x[0], -x[1]))
        return [(role, content) for _, _, role, content in scored[:limit]]

    def update(self, mem_id: int, content: str) -> None:
        if _SECRET.search(content):
            raise MemoryRejected("Parece conter credenciais.")
        with self._lock:
            self.db.execute("UPDATE memories SET content=? WHERE id=?", (content, mem_id))
            self.db.commit()

    def forget(self, mem_id: int) -> None:
        with self._lock:
            self.db.execute("DELETE FROM memories WHERE id=?", (mem_id,))
            self.db.commit()

    def wipe_all(self) -> None:
        with self._lock:
            self.db.executescript("DELETE FROM messages; DELETE FROM memories; DELETE FROM conversations;")
