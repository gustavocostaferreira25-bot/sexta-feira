"""Baixa a voz pt-BR do Piper (~60 MB) para models_local/piper. Rode: python scripts\\download_voice.py"""
import sys, urllib.request
from pathlib import Path

BASE = "https://huggingface.co/rhasspy/piper-voices/resolve/v1.0.0/pt/pt_BR/faber/medium/"
FILES = ["pt_BR-faber-medium.onnx", "pt_BR-faber-medium.onnx.json"]
dest = Path(__file__).resolve().parent.parent / "models_local" / "piper"
dest.mkdir(parents=True, exist_ok=True)

for name in FILES:
    out = dest / name
    if out.exists() and out.stat().st_size > 0:
        print(f"já existe: {name}")
        continue
    print(f"baixando {name} ...")
    try:
        with urllib.request.urlopen(BASE + name, timeout=60) as r, open(out, "wb") as f:
            while chunk := r.read(1 << 20):
                f.write(chunk)
    except Exception as e:
        out.unlink(missing_ok=True)
        print(f"FALHOU: {e}\nA assistente usará a voz do Windows (SAPI) até a voz Piper ser baixada.")
        sys.exit(1)
print("Voz instalada em", dest)
