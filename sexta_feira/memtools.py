"""Medição de memória: quem usa RAM/VRAM de verdade (para decidir com dados, não por achismo)."""
from __future__ import annotations
import re

GB = 1024 ** 3


def collect_procs(sample_s: float = 1.0) -> list[dict]:
    """Processos com memória e CPU (% do processador inteiro, medido por `sample_s` segundos)."""
    try:
        import psutil, time
    except ImportError:
        return []
    procs = list(psutil.process_iter(["pid", "ppid", "name", "cmdline", "memory_info"]))
    for p in procs:
        try:
            p.cpu_percent(None)
        except Exception:
            pass
    time.sleep(sample_s)
    n = psutil.cpu_count() or 1
    out = []
    for p in procs:
        try:
            out.append({"pid": p.info["pid"], "ppid": p.info.get("ppid"), "name": p.info["name"] or "?",
                        "cmd": " ".join(p.info["cmdline"] or [])[:300],
                        "rss": p.info["memory_info"].rss if p.info["memory_info"] else 0, "cpu": p.cpu_percent(None) / n})
        except Exception:
            continue
    return out


def classify(proc: dict) -> str:
    n, c = proc["name"].lower(), proc["cmd"].lower()
    if n in ("python.exe", "pythonw.exe") and ("sexta_feira" in c or "service_entry" in c):
        return "sexta"
    if n.startswith("ollama") or ("llama" in n and "server" in n):     # ollama.exe, ollama app.exe, llama-server.exe (o motor do modelo)
        return "ollama"
    if n in ("msedge.exe", "chrome.exe") and "--app=http://127.0.0.1" in c:
        return "ui"
    return "other"


def format_report(procs: list[dict], vm: dict | None, running: list[dict], gpu: dict | None) -> list[str]:
    """Texto do relatório. Função pura (testável)."""
    by = {"sexta": 0, "ollama": 0, "ui": 0}
    cpu = {"sexta": 0.0, "ollama": 0.0, "ui": 0.0, "other": 0.0}
    others: dict[str, int] = {}
    others_cpu: dict[str, float] = {}
    ui_pids = {p.get("pid") for p in procs if classify(p) == "ui" and p.get("pid") is not None}
    grew = True
    while grew:                                                      # processos-filho da janela da interface (renderizador, GPU...)
        grew = False
        for p in procs:
            if p.get("ppid") in ui_pids and p.get("pid") not in ui_pids and p["name"].lower() in ("msedge.exe", "chrome.exe"):
                ui_pids.add(p["pid"]); grew = True
    procs = [p for p in procs if p.get("pid") != 0 and p["name"].lower() != "system idle process"]   # "ocioso" não é consumo
    for p in procs:
        k = "ui" if p.get("pid") in ui_pids else classify(p)
        c = p.get("cpu", 0.0)
        if k in by:
            by[k] += p["rss"]; cpu[k] += c
        else:
            others[p["name"]] = others.get(p["name"], 0) + p["rss"]
            others_cpu[p["name"]] = others_cpu.get(p["name"], 0.0) + c
            cpu["other"] += c
    out = []
    if vm:
        out.append(f"RAM: {vm['used'] / GB:.1f} GB usados de {vm['total'] / GB:.1f} GB ({vm['available'] / GB:.1f} GB livres)")
    out.append(f"   SEXTA-FEIRA (serviço, reconhecimento de voz, vozes): {by['sexta'] / GB:.2f} GB")
    out.append(f"   Ollama (processos do modelo de linguagem, na RAM): {by['ollama'] / GB:.2f} GB")
    if by["ui"]:
        out.append(f"   Janela da interface holográfica: {by['ui'] / GB:.2f} GB")
    mine = sum(by.values())
    if vm:
        out.append(f"   => Tudo da SEXTA-FEIRA junto: {mine / GB:.1f} GB ({100 * mine / vm['total']:.0f}% da RAM); o resto é de outros programas")
    top = sorted(others.items(), key=lambda kv: -kv[1])[:6]
    if top:
        out.append("   Maiores consumidores de RAM de fora: " + "; ".join(f"{n} {b / GB:.1f} GB" for n, b in top))
    if any(p.get("cpu") for p in procs):
        topc = sorted(others_cpu.items(), key=lambda kv: -kv[1])[:3]
        out.append(f"CPU agora (média de 1 s, % do processador todo): SEXTA-FEIRA {cpu['sexta']:.0f}%, Ollama {cpu['ollama']:.0f}%, "
                   f"interface {cpu['ui']:.0f}%, outros programas {cpu['other']:.0f}%"
                   + ("  (maiores: " + "; ".join(f"{n} {c:.0f}%" for n, c in topc if c >= 0.5) + ")" if any(c >= 0.5 for _, c in topc) else ""))
    if gpu:
        out.append(f"GPU: {gpu['used']:.0f} de {gpu['total']:.0f} MB de VRAM em uso ({gpu['total'] - gpu['used']:.0f} MB livres)")
    if running:
        for m in running:
            size, vram = m.get("size", 0), m.get("size_vram", 0)
            pct = 100 * vram / size if size else 0
            out.append(f"Modelo carregado: {m.get('name')}  total {size / GB:.1f} GB, na GPU {vram / GB:.1f} GB ({pct:.0f}%)"
                       + ("" if pct >= 99 else "  <-- parte está na CPU/RAM: mais lento"))
    else:
        out.append("Nenhum modelo de linguagem carregado agora (libera a VRAM; o próximo chat demora uns segundos a mais)")
    return out


def report(cfg) -> list[str]:
    from .diagnostics.hardware import _run
    from .models.ollama_client import OllamaClient
    vm = None
    try:
        import psutil
        m = psutil.virtual_memory(); vm = {"used": m.used, "total": m.total, "available": m.available}
    except ImportError:
        pass
    gpu = None
    o = _run(["nvidia-smi", "--query-gpu=memory.used,memory.total", "--format=csv,noheader,nounits"], timeout=4)
    if o:
        try:
            u, t = [float(x) for x in o.splitlines()[0].split(",")]; gpu = {"used": u, "total": t}
        except ValueError:
            pass
    try:
        running = OllamaClient(cfg.host, 5).running()
    except Exception:
        running = []
    return format_report(collect_procs(), vm, running, gpu)
