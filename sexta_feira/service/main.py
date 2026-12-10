"""Ponto de entrada do serviço em segundo plano."""
from __future__ import annotations
import logging, os, sys, threading
from ..config import Config
from ..core.events import EventBus
from ..logging_setup import setup_logging
from . import autostart, tray as tray_mod
from .control import ControlServer
from .runtime import Runtime


def run_service(cfg: Config | None = None) -> int:
    cfg = cfg or Config.load()
    log = setup_logging(cfg)
    console = sys.stdout is not None and getattr(sys.stdout, "isatty", lambda: False)()
    if sys.stdout is None:                       # pythonw: sem console
        sys.stdout = sys.stderr = open(os.devnull, "w")
    sys.excepthook = lambda *a: log.critical("Exceção não tratada", exc_info=a)
    threading.excepthook = lambda a: log.critical("Exceção em thread %s", a.thread.name if a.thread else "?",
                                                  exc_info=(a.exc_type, a.exc_value, a.exc_traceback))

    bus = EventBus()
    rt = Runtime(cfg, bus)
    quit_evt = threading.Event()
    server = ControlServer(rt, cfg.ipc_port, cfg.data_dir / "ipc_token", on_quit=quit_evt.set)
    try:
        server.start()
    except OSError:
        msg = "SEXTA-FEIRA já está em execução (porta de controle ocupada)."
        log.warning(msg)
        if console:
            print(msg)
        return 2

    # log: apenas estados e erros (nunca o conteúdo falado, por privacidade)
    bus.subscribe("state", lambda t, d: log.info("estado: %s", d["state"]))
    bus.subscribe("error", lambda t, d: log.error("erro [%s]: %s", d.get("where"), d.get("detail", "")))
    bus.subscribe("fatal", lambda t, d: log.critical("%s", d.get("detail")))
    if console:
        bus.subscribe("state", lambda t, d: print(f"[ESTADO] {d['state']}"))
        bus.subscribe("transcript", lambda t, d: print(f"você (voz)> {d['text']}"))
        bus.subscribe("assistant_text", lambda t, d: print(f"sexta> {d['text']}"))

    ui = None
    if cfg.ui_enabled:
        from ..ui.server import UIServer
        ui = UIServer(rt, bus, cfg.ui_port, on_quit=quit_evt.set, address_as=cfg.address_as)
        try:
            ui.start()
        except OSError:
            log.warning("Porta %d da interface ocupada; seguindo sem a interface", cfg.ui_port)
            ui = None
        if ui and console:
            print(f"Interface holográfica: {ui.url}")
    rt.start()
    tray = None
    if tray_mod.available():
        from ..ui.server import open_window
        tray = tray_mod.Tray(rt, bus, cfg.log_dir, autostart, quit_evt, (lambda: open_window(ui.url)) if ui else None)
    else:
        log.warning("pystray/Pillow ausentes: sem ícone na bandeja (instale requirements-service.txt)")
        if console:
            print("Sem ícone na bandeja (pystray/Pillow ausentes). Use: python -m sexta_feira --ctl quit")
    try:
        if tray:
            tray.run()
        else:
            quit_evt.wait()
    except KeyboardInterrupt:
        pass
    finally:
        log.info("Encerrando serviço")
        rt.stop()
        server.stop()
        if ui:
            ui.stop()
    return 0
