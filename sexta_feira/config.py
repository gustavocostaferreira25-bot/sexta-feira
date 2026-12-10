"""Carregamento de configuração (TOML + variáveis de ambiente). Sem dependências externas."""
from __future__ import annotations
import os, tomllib
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_dotenv(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip())


@dataclass
class Config:
    name: str = "SEXTA-FEIRA"
    language: str = "pt-BR"
    host: str = "http://127.0.0.1:11434"
    performance_model: str = ""
    economy_model: str = ""
    keep_alive: str = "30m"
    llm_preload: bool = True            # False = só carrega o modelo de linguagem quando você conversar (libera ~4 GB de VRAM)
    temperature: float = 0.6
    timeout: int = 120
    memory_enabled: bool = True
    db_path: Path = field(default_factory=lambda: ROOT / "data" / "sexta_feira.db")
    context_messages: int = 12
    log_dir: Path = field(default_factory=lambda: ROOT / "logs")
    log_level: str = "INFO"
    # voz
    stt_model: str = "small"
    stt_device: str = "cpu"
    stt_compute: str = "int8"
    mic_device: int | None = None
    output_device: int | None = None
    tts_backend: str = "auto"          # auto | piper | sapi
    piper_model: Path = field(default_factory=lambda: ROOT / "models_local" / "piper" / "pt_BR-faber-medium.onnx")
    tts_volume: float = 1.0
    tts_speed: float = 1.0
    conversation_timeout: float = 25.0
    noise_min_rms: float = 250.0
    end_silence_ms: int = 1000
    stt_threads: int = 4                # núcleos do reconhecimento (4 é o ideal em CPUs com núcleos rápidos+lentos)
    max_spoken_sentences: int = 3       # fala no máximo N frases por resposta; o resto fica para 'pode continuar'
    ipc_port: int = 47615
    ui_port: int = 47616
    ui_enabled: bool = True
    address_as: str = "chefe"
    extra_roots: list = field(default_factory=list)
    scripts_dir: Path = field(default_factory=lambda: ROOT / "user_scripts")
    ollama_autostart: bool = True

    @property
    def data_dir(self) -> Path:
        return self.db_path.parent

    @classmethod
    def load(cls, path: Path | None = None) -> "Config":
        _load_dotenv(ROOT / ".env")
        path = path or ROOT / "config" / "config.toml"
        raw = tomllib.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        a, m, mem, lg, v = (raw.get(k, {}) for k in ("assistant", "models", "memory", "logging", "voice"))
        sv = raw.get("service", {})
        tl = raw.get("tools", {})
        ui = raw.get("ui", {})
        c = cls()
        c.name = a.get("name", c.name)
        c.language = a.get("language", c.language)
        c.host = os.environ.get("OLLAMA_HOST", m.get("host", c.host))
        c.performance_model = m.get("performance_model", "")
        c.economy_model = m.get("economy_model", "")
        c.keep_alive = m.get("keep_alive", c.keep_alive)
        c.llm_preload = bool(m.get("llm_preload", c.llm_preload))
        c.temperature = float(m.get("temperature", c.temperature))
        c.timeout = int(m.get("timeout_seconds", c.timeout))
        c.memory_enabled = bool(mem.get("enabled", True))
        c.db_path = ROOT / mem.get("db_path", "data/sexta_feira.db")
        c.context_messages = int(mem.get("context_messages", 12))
        c.log_dir = ROOT / lg.get("dir", "logs")
        c.log_level = lg.get("level", "INFO")
        c.stt_model = v.get("stt_model", c.stt_model)
        c.stt_device = v.get("stt_device", c.stt_device)
        c.stt_compute = v.get("stt_compute", c.stt_compute)
        c.mic_device = v.get("mic_device")
        c.output_device = v.get("output_device")
        c.tts_backend = v.get("tts_backend", c.tts_backend)
        c.piper_model = ROOT / v.get("piper_model", "models_local/piper/pt_BR-faber-medium.onnx")
        c.tts_volume = float(v.get("volume", c.tts_volume))
        c.tts_speed = float(v.get("speed", c.tts_speed))
        c.conversation_timeout = float(v.get("conversation_timeout", c.conversation_timeout))
        c.noise_min_rms = float(v.get("noise_min_rms", c.noise_min_rms))
        c.end_silence_ms = int(v.get("end_silence_ms", c.end_silence_ms))
        c.stt_threads = int(v.get("stt_threads", c.stt_threads))
        c.max_spoken_sentences = int(v.get("max_spoken_sentences", c.max_spoken_sentences))
        c.extra_roots = list(tl.get("extra_roots", []))
        c.scripts_dir = ROOT / tl.get("scripts_dir", "user_scripts")
        c.ui_port = int(ui.get("port", c.ui_port))
        c.ui_enabled = bool(ui.get("enabled", True))
        c.address_as = str(a.get("address_as", c.address_as))
        c.ipc_port = int(sv.get("ipc_port", c.ipc_port))
        c.ollama_autostart = bool(sv.get("ollama_autostart", True))
        return c
