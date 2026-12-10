"""--diag: resume os logs recentes (tempos, descartes, erros) para achar o que está lento ou errando."""
from __future__ import annotations
import re, statistics
from pathlib import Path
from .config import Config

_N = r"([0-9]+(?:[.,][0-9]+)?)"
PATTERNS = {
    "reconhecimento (s)": re.compile(rf"reconhecimento levou {_N}s"),
    "1º trecho do modelo (s)": re.compile(rf"1º trecho do modelo em {_N}s"),
    "início da fala após o pedido (s)": re.compile(rf"início da fala {_N}s"),
    "ações (s)": re.compile(rf"ação levou {_N}s"),
}


def _stats(vals):
    p90 = sorted(vals)[int(0.9 * (len(vals) - 1))]
    return f"n={len(vals):3d}  mediana {statistics.median(vals):4.1f}  90% até {p90:4.1f}  máx {max(vals):4.1f}"


def last_session(lines: list[str]) -> list[str]:
    """Só desde a última vez que a assistente foi iniciada (evita misturar versões antigas)."""
    idx = [i for i, l in enumerate(lines) if "Iniciada com modelo" in l]
    return lines[idx[-1]:] if idx else lines


def summarize(lines: list[str]) -> list[str]:
    out = []
    for name, rx in PATTERNS.items():
        vals = [float(m.group(1).replace(",", ".")) for l in lines if (m := rx.search(l))]
        out.append(f"{name:36s} " + (_stats(vals) if vals else "sem dados"))
    heard = sum("fala " in l and "caracteres" in l for l in lines)
    nothing = sum("não entendeu nada" in l for l in lines)
    echo = sum("coincide com a voz da própria assistente" in l for l in lines)
    noise = sum("ruído ou palavra solta" in l for l in lines)
    errs = [l for l in lines if "[ERROR]" in l or "[CRITICAL]" in l]
    acts_fail = sum("ação levou" in l and "ok=False" in l for l in lines)
    out += ["",
            f"falas reconhecidas: {heard}",
            f"falas detectadas mas sem texto (áudio fraco?): {nothing}",
            f"descartadas como ECO da própria voz: {echo}",
            f"descartadas como ruído/palavra solta: {noise}",
            f"ações que falharam: {acts_fail}",
            f"erros no log: {len(errs)}"]
    for l in errs[-3:]:
        out.append("   " + l[:170])
    tips = []
    rec = [float(m.group(1).replace(",", ".")) for l in lines if (m := PATTERNS["reconhecimento (s)"].search(l))]
    first = [float(m.group(1).replace(",", ".")) for l in lines if (m := PATTERNS["1º trecho do modelo (s)"].search(l))]
    if rec and statistics.median(rec) > 2.5:
        tips.append("reconhecimento lento: use stt_threads = 4, ou stt_model = 'base', ou a placa de vídeo (scripts\\install_gpu_stt.ps1)")
    if first and statistics.median(first) > 4:
        tips.append("modelo lento: rode 'ollama ps' e veja se está 100% GPU; feche programas que usam a placa")
    if nothing > max(3, heard):
        tips.append("muitas falas sem texto: suba o volume de entrada do microfone no Windows")
    if echo > 3:
        tips.append("muito eco da própria voz: use fones de ouvido")
    if tips:
        out += ["", "SUGESTÕES:"] + [" - " + t for t in tips]
    return out


def run(cfg: Config, last: int = 600) -> int:
    log = cfg.log_dir / "sexta_feira.log"
    if not log.exists():
        print("Nenhum log ainda em", log)
        return 1
    lines = last_session(log.read_text(encoding="utf-8", errors="replace").splitlines()[-last:])
    print(f"=== DIAGNÓSTICO DA ÚLTIMA SESSÃO ({len(lines)} linhas do log) ===")
    print(f"config: end_silence_ms={cfg.end_silence_ms}  stt_model={cfg.stt_model}  noise_min_rms={cfg.noise_min_rms:g}  "
          f"max_spoken_sentences={cfg.max_spoken_sentences}  keep_alive={cfg.keep_alive}")
    print("\n".join(summarize(lines)))
    print("\n=== MEMÓRIA (RAM e VRAM) ===")
    try:
        from .memtools import report
        print("\n".join(report(cfg)))
    except Exception as e:
        print(f"(não consegui medir a memória: {e})")
    return 0
