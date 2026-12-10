"""Segurança das ações: pastas permitidas, nomes válidos, tipos de arquivo que nunca são abertos."""
from __future__ import annotations
import re
from pathlib import Path
import unicodedata


class SafetyError(Exception):
    pass


# Abrir um destes executaria código: nunca é feito por comando de voz.
BLOCKED_EXT = {".exe", ".bat", ".cmd", ".ps1", ".msi", ".vbs", ".vbe", ".js", ".jse", ".wsf", ".scr",
               ".com", ".dll", ".reg", ".lnk", ".hta", ".jar", ".msc", ".cpl", ".pif"}
_RESERVED = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}
_BAD = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def plain(t: str) -> str:
    t = unicodedata.normalize("NFKD", t.lower())
    return "".join(c for c in t if not unicodedata.combining(c)).strip()


def valid_name(name: str) -> str:
    n = name.strip().strip(".").strip()
    if not n or len(n) > 100 or _BAD.search(n) or n.lower().split(".")[0] in _RESERVED:
        raise SafetyError(f"Nome inválido: {name!r}")
    return n


_FOLDERS = {"documentos": ["Documents", "Documentos"], "downloads": ["Downloads"],
            "area de trabalho": ["Desktop", "Área de Trabalho"], "imagens": ["Pictures", "Imagens"],
            "videos": ["Videos", "Vídeos"], "musicas": ["Music", "Músicas"]}
FOLDER_SYNONYMS = {"documentos": "documentos", "documento": "documentos", "downloads": "downloads",
                   "download": "downloads", "baixados": "downloads", "area de trabalho": "area de trabalho",
                   "desktop": "area de trabalho", "imagens": "imagens", "fotos": "imagens", "videos": "videos",
                   "musicas": "musicas", "musica": "musicas"}


def default_roots(home: Path | None = None, extra=()) -> dict[str, Path]:
    """Pastas onde a assistente pode ler/criar/mover. Rótulo (sem acento) -> caminho."""
    home = home or Path.home()
    roots: dict[str, Path] = {}
    for label, names in _FOLDERS.items():
        for base in (home, home / "OneDrive"):
            hit = next((base / n for n in names if (base / n).is_dir()), None)
            if hit:
                roots.setdefault(label, hit)
                break
    for e in extra:
        p = Path(e).expanduser()
        if p.is_dir():
            roots[plain(p.name)] = p
    return roots


def inside(path: str | Path, roots) -> Path:
    p = Path(path).expanduser().resolve()
    for r in roots:
        rr = Path(r).resolve()
        if p == rr or rr in p.parents:
            return p
    raise SafetyError("Isso está fora das pastas permitidas.")


def check_openable(path: Path) -> None:
    if path.suffix.lower() in BLOCKED_EXT:
        raise SafetyError("Por segurança, não abro programas nem scripts por comando de voz.")


_DET = re.compile(r"^(?:(?:o|a|os|as|um|uma|uns|umas|meu|minha|meus|minhas|seu|sua|teu|tua|nosso|nossa|"
                  r"esse|essa|este|esta|aquele|aquela)\s+)+", re.I)
_TRAIL = re.compile(r"(?:[\s,]+(?:para mim|pra mim|agora|a[ií]|l[aá]|rapidinho|rapidamente|pf|por favor|mesmo|"
                    r"de novo|novamente|ent[aã]o|tamb[eé]m))+$", re.I)


def strip_determiners(s: str) -> str:
    """'o meu WhatsApp Web' -> 'WhatsApp Web'."""
    return _DET.sub("", s.strip())


def strip_trailing_fillers(s: str) -> str:
    """'abra o chrome pra mim agora' -> 'abra o chrome'."""
    return _TRAIL.sub("", s.strip())


def fold(s: str) -> str:
    """Forma 'pelo som' para comparar nomes mal reconhecidos: 'WhatsApp'/'uatsapp', 'Chrome'/'krome' ficam iguais."""
    t = re.sub(r"[^a-z0-9 ]", "", plain(s))
    t = t.replace("ph", "f").replace("w", "u").replace("y", "i").replace("k", "c").replace("h", "")
    return re.sub(r"(.)\1+", r"\1", t)
