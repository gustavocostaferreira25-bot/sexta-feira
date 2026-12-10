import logging
from logging.handlers import RotatingFileHandler
from .config import Config


def setup_logging(cfg: Config) -> logging.Logger:
    cfg.log_dir.mkdir(parents=True, exist_ok=True)
    log = logging.getLogger("sexta")
    if log.handlers:
        return log
    log.setLevel(cfg.log_level)
    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    fh = RotatingFileHandler(cfg.log_dir / "sexta_feira.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8")
    fh.setFormatter(fmt)
    log.addHandler(fh)
    return log
