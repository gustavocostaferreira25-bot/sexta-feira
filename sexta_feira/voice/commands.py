"""Interpretação de comandos de voz: palavra de ativação, intenções de controle, limpeza de texto."""
from __future__ import annotations
import re, unicodedata
from enum import Enum


class Intent(str, Enum):
    STOP = "stop"
    CONTINUE = "continue"
    LISTEN = "listen"
    END = "end"
    SILENT_ON = "silent_on"
    SILENT_OFF = "silent_off"


def norm(t: str) -> str:
    t = unicodedata.normalize("NFKD", t.lower())
    t = "".join(c for c in t if not unicodedata.combining(c))
    t = re.sub(r"[^\w\s]", " ", t)
    return re.sub(r"\s+", " ", t).strip()


_WAKE = re.compile(r"\b(?:sext[ao]|sesta)[\s\-]*f[ae]ira\b[\s,.:;!?\-]*", re.I)


_FILLERS = {"oi", "ei", "ola", "hey", "opa", "e", "fala", "bom", "dia", "boa", "tarde", "noite"}


def split_wake(text: str) -> tuple[bool, str]:
    """(achou palavra de ativação no INÍCIO da frase, resto da frase).
    Só aceita interjeições antes dela ("oi, sexta-feira"); "hoje é sexta-feira" não ativa."""
    m = _WAKE.search(text)
    if not m or any(w not in _FILLERS for w in norm(text[: m.start()]).split()):
        return False, text.strip()
    return True, text[m.end():].strip()


_PATTERNS: list[tuple[Intent, re.Pattern]] = [
    (Intent.SILENT_OFF, re.compile(r"^(volte a falar|pode falar|desative o modo silencioso|desativar modo silencioso|saia do modo silencioso|ative a voz)$")),
    (Intent.SILENT_ON, re.compile(r"^(fique em silencio|fica em silencio|modo silencioso|ative o modo silencioso|silencie|nao fale)$")),
    (Intent.END, re.compile(r"^(encerre a conversa|encerrar a conversa|encerrar conversa|encerra a conversa|fim da conversa|tchau|ate logo)$")),
    (Intent.CONTINUE, re.compile(r"^(pode continuar|continue|continua|prossiga)$")),
    (Intent.STOP, re.compile(r"^(pare|para|parar|chega|pera|espere|silencio|cala a boca|cale a boca|pare de falar|para de falar|ja chega|ja deu|calma)$")),
    (Intent.LISTEN, re.compile(r"^(escute|escuta|ouca|estou falando|me escute)$")),
]


def parse_intent(text: str) -> Intent | None:
    t = re.sub(r"\bpor favor\b", "", norm(text)).strip()
    for intent, pat in _PATTERNS:
        if pat.match(t):
            return intent
    return None


# Frases que o Whisper inventa com ruído/silêncio
_JUNK = {"obrigado", "obrigada", "legendas pela comunidade amara org", "amara org", "musica",
         "inscreva se no canal", "tchau tchau", "ate a proxima"}


def is_junk(text: str) -> bool:
    n = norm(text)
    return len(n) < 2 or n in _JUNK


_SENT = re.compile(r"(.+?[.!?…]+)(?:\s+|$)|(.+?\n)", re.S)


def split_sentences(buf: str) -> tuple[list[str], str]:
    """Separa frases completas; o resto (sem pontuação final + espaço) volta como buffer."""
    out, pos = [], 0
    for m in re.finditer(r"[.!?…]+\s+|\n+", buf):
        s = buf[pos:m.end()].strip()
        if s:
            out.append(s)
        pos = m.end()
    return out, buf[pos:]


def clean_for_speech(t: str) -> str:
    t = re.sub(r"```.*?```", " ", t, flags=re.S)
    t = re.sub(r"[*_#`>|]+", "", t)
    t = re.sub(r"https?://\S+", " link ", t)
    return re.sub(r"\s+", " ", t).strip()


_YES = re.compile(r"^(?:sim|pode|pode sim|claro|confirmo|confirmado|isso|isso mesmo|positivo|manda ver|faz isso|pode fazer|ok|okay|certo|com certeza)$")
_NO = re.compile(r"^(?:nao|cancela|cancele|cancelar|deixa|deixa pra la|negativo|melhor nao|nao precisa|pare)$")


def parse_yes_no(text: str) -> bool | None:
    t = re.sub(r"\b(?:por favor|obrigado|obrigada)\b", "", norm(text)).strip()
    if _YES.match(t):
        return True
    if _NO.match(t):
        return False
    return None
