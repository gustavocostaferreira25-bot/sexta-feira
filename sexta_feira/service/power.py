"""Gerenciamento de energia: tomada = desempenho; bateria = economia. Sem prometer economia sem medir."""
from __future__ import annotations
import logging, threading
from ..actions.registry import ToolResult
from ..models.manager import PowerMode

log = logging.getLogger("sexta.power")


def read_battery() -> tuple[int | None, bool]:
    """(porcentagem, na tomada). Sem bateria (desktop) = na tomada."""
    try:
        import psutil
        b = psutil.sensors_battery()
        return (round(b.percent), bool(b.power_plugged)) if b else (None, True)
    except Exception:
        return None, True


class PowerManager:
    ECO_KEEP_ALIVE = "2m"       # na bateria o modelo sai da placa de vídeo logo (a GPU dedicada pode dormir)
    ECO_AMBIENT_S = 5.0         # na bateria, falas longas sem ativação nem são transcritas

    def __init__(self, rt, battery_fn=read_battery, interval: float = 5.0):
        self.rt, self.battery_fn, self.interval = rt, battery_fn, interval
        self.pref = "auto"                    # auto | economia | desempenho
        self.percent: int | None = None
        self.plugged = True
        self.effective = "desempenho"
        self._stop = threading.Event()

    def start(self) -> None:
        threading.Thread(target=self._loop, daemon=True, name="power").start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.poll()
            except Exception:
                log.exception("Falha ao ler a bateria")
            self._stop.wait(self.interval)

    def poll(self) -> None:
        self.percent, self.plugged = self.battery_fn()
        self.update()

    def want(self) -> str:
        if self.pref != "auto":
            return self.pref
        return "desempenho" if self.plugged else "economia"

    def update(self, force: bool = False) -> None:
        eff = self.want()
        if eff != self.effective or force:
            old, self.effective = self.effective, eff
            log.info("Energia: %s -> %s (tomada=%s, bateria=%s%%, preferência=%s)", old, eff, self.plugged, self.percent, self.pref)
            self._apply(old)
            self.rt.bus.publish("power", mode=eff)

    def set_pref(self, pref: str) -> None:
        if pref not in ("auto", "economia", "desempenho"):
            raise ValueError(pref)
        self.pref = pref
        self.update(force=True)

    def _apply(self, old: str) -> None:
        eco = self.effective == "economia"
        loop = self.rt.loop
        if loop:
            loop.ambient_max_s = self.ECO_AMBIENT_S if eco else 8.0
        c = self.rt.c
        if not c:
            return
        mm = getattr(c.assistant, "models", None)
        if mm is None or not hasattr(mm, "set_mode"):
            return
        prev = mm.active_model
        mm.set_mode(PowerMode.ECONOMY if eco else PowerMode.PERFORMANCE)
        client = getattr(mm, "client", None)
        if client is not None:
            client.keep_alive = self.ECO_KEEP_ALIVE if eco else self.rt.cfg.keep_alive
            if mm.active_model != prev:                             # trocou de modelo: libera a VRAM do anterior
                threading.Thread(target=self._unload, args=(client, prev), daemon=True).start()

    @staticmethod
    def _unload(client, model: str) -> None:
        try:
            client.unload(model)
        except Exception:
            log.debug("não consegui descarregar %s", model)

    def info(self) -> dict:
        return {"mode": self.effective, "pref": self.pref, "plugged": self.plugged, "percent": self.percent}


class PowerTools:
    """Ferramentas de voz/chat para o modo de energia (ligadas ao PowerManager quando o serviço inicia)."""
    def __init__(self):
        self.manager: PowerManager | None = None

    def set_mode(self, a: dict) -> ToolResult:
        if not self.manager:
            return ToolResult(False, "O gerenciador de energia ainda não iniciou.", kind="failed", learn=False)
        m = a["mode"]
        pref = {"economia": "economia", "economico": "economia", "desempenho": "desempenho", "automatico": "auto"}.get(m)
        if not pref:
            return ToolResult(False, "Modos disponíveis: economia, desempenho e automático.", kind="invalid", learn=False)
        self.manager.set_pref(pref)
        eff = self.manager.effective
        if pref == "auto":
            return ToolResult(True, f"Modo automático. Agora estou em {eff}, de acordo com a tomada.")
        return ToolResult(True, f"Modo {eff} ativado." + (" Vou usar menos processador e liberar a placa de vídeo mais cedo." if eff == "economia" else ""))

    def status(self, a: dict) -> ToolResult:
        if not self.manager:
            return ToolResult(False, "O gerenciador de energia ainda não iniciou.", kind="failed", learn=False)
        i = self.manager.info()
        src = "na tomada" if i["plugged"] else "na bateria"
        auto = "automático" if i["pref"] == "auto" else "manual"
        return ToolResult(True, f"Estou no modo {i['mode']}, {auto}, {src}" + (f", com {i['percent']} por cento." if i["percent"] is not None else "."))
