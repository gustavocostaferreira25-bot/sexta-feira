"""Ícone na bandeja do sistema. A cor reflete o estado REAL do runtime; um ponto vermelho indica microfone desligado."""
from __future__ import annotations
import logging, os, sys, threading
from typing import Callable

log = logging.getLogger("sexta.tray")

COLORS = {
    "INICIANDO": (255, 176, 0), "ONLINE": (0, 150, 255), "AGUARDANDO ATIVAÇÃO": (0, 120, 200),
    "ESCUTANDO": (0, 230, 160), "PROCESSANDO": (255, 214, 0), "EXECUTANDO TAREFA": (255, 140, 0),
    "FALANDO": (120, 220, 255), "MODO SILENCIOSO": (160, 120, 255), "ECONOMIA DE ENERGIA": (90, 170, 90),
    "REPOUSO": (110, 110, 120), "PAUSADA": (200, 120, 40), "ERRO": (230, 40, 40), "DESLIGADA": (70, 70, 70),
}


def make_icon(state: str, mic_on: bool):
    from PIL import Image, ImageDraw
    col = COLORS.get(state, (0, 150, 255))
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse((2, 2, 62, 62), fill=(8, 14, 24, 255), outline=col + (255,), width=4)
    d.ellipse((18, 18, 46, 46), fill=col + (255,))
    if not mic_on:
        d.ellipse((38, 38, 62, 62), fill=(230, 40, 40, 255), outline=(255, 255, 255, 255), width=2)
        d.line((44, 56, 56, 44), fill=(255, 255, 255, 255), width=3)
    return img


def available() -> bool:
    try:
        import pystray, PIL  # noqa: F401
        return True
    except Exception:
        return False


class Tray:
    def __init__(self, runtime, bus, log_dir, autostart, quit_event: threading.Event, open_ui=None):
        import pystray
        self.pystray, self.rt, self.log_dir, self.autostart, self.quit_event = pystray, runtime, log_dir, autostart, quit_event
        self.open_ui = open_ui
        P = pystray
        bg = lambda fn: (lambda icon, item: threading.Thread(target=fn, daemon=True).start())
        menu = P.Menu(
            P.MenuItem(lambda i: f"SEXTA-FEIRA — {self.rt.state}", None, enabled=False),
            P.MenuItem("Abrir interface", lambda icon, item: self.open_ui and threading.Thread(target=self.open_ui, daemon=True).start(),
                       default=True, enabled=lambda i: self.open_ui is not None),
            P.Menu.SEPARATOR,
            P.MenuItem(lambda i: "Retomar" if self.rt.mode == "paused" else "Pausar",
                       bg(lambda: self.rt.resume() if self.rt.mode == "paused" else self.rt.pause()),
                       enabled=lambda i: self.rt.mode in ("active", "paused")),
            P.MenuItem(lambda i: "Sair do repouso" if self.rt.mode == "rest" else "Entrar em repouso",
                       bg(lambda: self.rt.wake() if self.rt.mode == "rest" else self.rt.rest()),
                       enabled=lambda i: self.rt.mode in ("active", "paused", "rest")),
            P.MenuItem("Microfone ligado", bg(lambda: self.rt.set_mic_enabled(not self.rt.mic_enabled)),
                       checked=lambda i: self.rt.mic_enabled),
            P.MenuItem("Modo silencioso", bg(lambda: self.rt.set_silent(not (self.rt.loop and self.rt.loop.silent))),
                       checked=lambda i: bool(self.rt.loop and self.rt.loop.silent)),
            P.Menu.SEPARATOR,
            P.MenuItem("Iniciar com o Windows", self._toggle_autostart, checked=lambda i: self._autostart_on()),
            P.MenuItem("Abrir pasta de logs", lambda icon, item: os.startfile(str(self.log_dir))
                       if sys.platform == "win32" else None),
            P.Menu.SEPARATOR,
            P.MenuItem("Encerrar SEXTA-FEIRA", lambda icon, item: self.quit_event.set()),
        )
        self.icon = P.Icon("sexta-feira", make_icon("INICIANDO", True), "SEXTA-FEIRA — INICIANDO", menu)
        bus.subscribe("state", lambda t, d: self.refresh())
        bus.subscribe("mic", lambda t, d: self.refresh())
        bus.subscribe("fatal", lambda t, d: self.notify(d.get("detail", "Erro")))

    def _autostart_on(self) -> bool:
        try:
            return self.autostart.is_enabled()
        except Exception:
            return False

    def _toggle_autostart(self, icon, item) -> None:
        try:
            self.autostart.disable() if self._autostart_on() else self.autostart.enable()
        except Exception as e:
            log.error("Falha ao alterar início automático: %s", e)
            self.notify(f"Não consegui alterar o início automático: {e}")

    def refresh(self) -> None:
        try:
            mic = bool(self.rt.c and self.rt.c.mic.active)
            self.icon.icon = make_icon(self.rt.state, mic or self.rt.mode in ("starting",))
            self.icon.title = f"SEXTA-FEIRA — {self.rt.state}" + (" | mic ligado" if mic else " | mic desligado")
            self.icon.update_menu()
        except Exception:
            log.debug("refresh da bandeja falhou", exc_info=True)

    def notify(self, msg: str) -> None:
        try:
            self.icon.notify(msg, "SEXTA-FEIRA")
        except Exception:
            pass

    def run(self) -> None:
        threading.Thread(target=lambda: (self.quit_event.wait(), self.icon.stop()), daemon=True).start()
        self.icon.run()      # bloqueia até icon.stop()
