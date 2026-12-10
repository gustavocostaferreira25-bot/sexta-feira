"""Entrada do serviço (usada pelo início automático e por start_service.ps1). Rodada com pythonw = sem janela."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from sexta_feira.service.main import run_service  # noqa: E402

sys.exit(run_service())
