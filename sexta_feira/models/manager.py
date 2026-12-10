"""Escolha de modelo conforme hardware e modo de energia."""
from __future__ import annotations
from enum import Enum
from ..config import Config
from ..diagnostics.hardware import HardwareReport
from .ollama_client import OllamaClient


class NoModelError(RuntimeError):
    """Nenhum modelo instalado no Ollama (erro permanente, não adianta tentar de novo)."""


class PowerMode(str, Enum):
    PERFORMANCE = "desempenho"
    ECONOMY = "economia"


# (VRAM mínima MB, modelo quantizado padrão do Ollama)
_TIERS = [(10_000, "qwen2.5:14b-instruct"), (5_500, "qwen2.5:7b-instruct"),
          (3_000, "qwen2.5:3b-instruct"), (0, "qwen2.5:1.5b-instruct")]


def recommend(rep: HardwareReport) -> tuple[str, str]:
    """Retorna (modelo desempenho, modelo economia). Sem GPU NVIDIA => modelos pequenos em CPU."""
    vram = rep.vram_total_mb or 0
    perf = next(m for v, m in _TIERS if vram >= v)
    if not vram and (rep.ram_total_gb or 0) < 24:
        perf = "qwen2.5:3b-instruct"
    eco = "qwen2.5:3b-instruct" if perf != "qwen2.5:1.5b-instruct" else perf
    if perf == eco and perf != "qwen2.5:1.5b-instruct":
        eco = "qwen2.5:1.5b-instruct"
    return perf, eco


class ModelManager:
    def __init__(self, cfg: Config, client: OllamaClient, report: HardwareReport | None = None):
        self.cfg, self.client = cfg, client
        perf, eco = recommend(report) if report else ("qwen2.5:7b-instruct", "qwen2.5:3b-instruct")
        self.performance_model = cfg.performance_model or perf
        self.economy_model = cfg.economy_model or eco
        self.mode = PowerMode.PERFORMANCE
        self._override: str | None = None
        self._loaded: str | None = None

    @property
    def active_model(self) -> str:
        if self._override:
            return self._override
        return self.performance_model if self.mode is PowerMode.PERFORMANCE else self.economy_model

    def set_mode(self, mode: PowerMode) -> None:
        self.mode = mode

    def select(self, model: str | None) -> None:
        """Troca de modelo em tempo de execução (None volta ao automático)."""
        self._override = model

    def available(self) -> list[str]:
        return self.client.list_models()

    def ensure_installed(self) -> str:
        """Devolve o modelo ativo, ou um instalado como alternativa; nunca baixa sozinho."""
        want = self.active_model
        have = self.available()
        if want in have or f"{want}:latest" in have:
            return want
        for alt in (self.performance_model, self.economy_model):          # o outro modelo configurado vem antes de qualquer outro
            if alt in have:
                return alt
        if have:
            return have[0]
        raise NoModelError(f"Nenhum modelo instalado. Rode: ollama pull {want}")
