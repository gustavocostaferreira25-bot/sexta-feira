"""Console de teste da Etapa 1 (a interação principal por voz chega na Etapa 2)."""
from __future__ import annotations
import argparse, sys
from .config import Config
from .logging_setup import setup_logging
from .diagnostics import hardware
from .models.manager import ModelManager
from .models.ollama_client import OllamaClient
from .memory.store import MemoryStore, MemoryRejected
from .core.assistant import Assistant


def build(cfg: Config) -> Assistant:
    rep = hardware.collect(cfg.log_dir.parent)
    mm = ModelManager(cfg, OllamaClient(cfg.host, cfg.timeout, cfg.keep_alive), rep)
    return Assistant(cfg, mm, MemoryStore(cfg.db_path, cfg.memory_enabled))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="sexta_feira")
    ap.add_argument("--diagnose", action="store_true", help="mostra o diagnóstico e o modelo recomendado")
    ap.add_argument("--voice", action="store_true", help="modo de voz (palavra de ativação SEXTA-FEIRA)")
    ap.add_argument("--audio-devices", action="store_true", help="lista microfones e saídas de áudio")
    ap.add_argument("--mic-test", action="store_true", help="mostra o nível do microfone (calibração)")
    ap.add_argument("--say", metavar="TEXTO", help="testa a voz da assistente")
    ap.add_argument("--models", nargs="?", const="", metavar="LISTA", help="compara modelos de linguagem (ex.: --models qwen2.5:7b-instruct,gemma4:e2b)")
    ap.add_argument("--ui", action="store_true", help="abre a interface holográfica (a assistente precisa estar rodando)")
    ap.add_argument("--diag", action="store_true", help="resume os logs recentes: tempos, descartes e erros")
    ap.add_argument("--selftest", action="store_true", help="testa todos os módulos e imprime um relatório")
    ap.add_argument("--live", action="store_true", help="no --selftest, abre/fecha um Bloco de Notas de verdade e testa hora e memória")
    ap.add_argument("--audible", action="store_true", help="no --selftest, toca a voz")
    ap.add_argument("--service", action="store_true", help="roda em segundo plano com ícone na bandeja")
    ap.add_argument("--ctl", metavar="CMD", help="controla o serviço: status|pause|resume|rest|wake|mic_on|mic_off|silent_on|silent_off|quit")
    ap.add_argument("--autostart", choices=["on", "off", "status"], help="início automático com o Windows")
    args = ap.parse_args(argv)
    cfg = Config.load()
    setup_logging(cfg)
    if args.models is not None:
        from .modelbench import run as bench; return bench(cfg, [n.strip() for n in args.models.split(",") if n.strip()] or None)
    if args.ui:
        from .service.control import send
        from .ui.server import open_window
        if not send(cfg.ipc_port, cfg.data_dir / "ipc_token", "status").get("ok"):
            print("A SEXTA-FEIRA não está rodando. Inicie com scripts\\start_service.ps1 e tente de novo."); return 1
        url = f"http://127.0.0.1:{cfg.ui_port}/"
        print("Abrindo", url); open_window(url); return 0
    if args.diag:
        from .diag import run as diag; return diag(cfg)
    if args.selftest:
        from .selftest import run as selftest; return 1 if selftest(cfg, args.audible, args.live) else 0
    if args.service:
        from .service.main import run_service; return run_service(cfg)
    if args.ctl:
        import json
        from .service.control import send, COMMANDS
        if args.ctl not in COMMANDS:
            print("Comandos:", ", ".join(COMMANDS)); return 1
        r = send(cfg.ipc_port, cfg.data_dir / "ipc_token", args.ctl)
        print(json.dumps(r, ensure_ascii=False, indent=2)); return 0 if r.get("ok") else 1
    if args.autostart:
        from .service import autostart
        try:
            if args.autostart == "on":
                print("Início automático ATIVADO. Comando registrado:\n ", autostart.enable())
            elif args.autostart == "off":
                autostart.disable(); print("Início automático DESATIVADO.")
            else:
                print("Início automático:", "ATIVADO" if autostart.is_enabled() else "desativado")
        except OSError as e:
            print(e); return 1
        return 0
    if args.audio_devices:
        from .voice.app import list_audio; list_audio(); return 0
    if args.mic_test:
        from .voice.app import mic_test; mic_test(cfg); return 0
    if args.say:
        from .voice.app import say_test; say_test(cfg, args.say); return 0
    if args.voice:
        from .voice.app import run_voice; return run_voice(cfg)
    if args.diagnose:
        rep = hardware.collect(cfg.log_dir.parent)
        print(hardware.render(rep))
        from .models.manager import recommend
        p, e = recommend(rep)
        print(f"Modelo recomendado (desempenho): {p}\nModelo recomendado (economia)  : {e}")
        print(f"Ollama ativo: {OllamaClient(cfg.host).is_available()}")
        return 0
    a = build(cfg)
    try:
        a.start()
    except Exception as ex:
        print(f"Não consegui iniciar: {ex}")
        return 1
    print(f"{cfg.name} online (modelo: {a.models.active_model}). Comandos: /lembrar <categoria> <texto>, /sair")
    while True:
        try:
            t = input("você> ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not t:
            continue
        if t == "/sair":
            break
        if t.startswith("/lembrar "):
            try:
                cat, _, txt = t[9:].partition(" ")
                print(f"salvo #{a.memory.remember(cat, txt)}")
            except MemoryRejected as ex:
                print(f"não salvo: {ex}")
            continue
        print("sexta> ", end="", flush=True)
        for c in a.ask(t):
            print(c, end="", flush=True)
        print()
    a.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
