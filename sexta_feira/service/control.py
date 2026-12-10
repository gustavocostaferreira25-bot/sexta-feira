"""Controle local da assistente (IPC): JSON de uma linha sobre TCP em 127.0.0.1, protegido por token.
A interface gráfica (Etapa 5) e o comando --ctl usam este canal; a interface pode fechar sem afetar o núcleo."""
from __future__ import annotations
import hmac, json, logging, secrets, socket, socketserver, threading
from pathlib import Path
from typing import Callable

log = logging.getLogger("sexta.control")
COMMANDS = ("status", "pause", "resume", "rest", "wake", "mic_on", "mic_off", "silent_on", "silent_off", "power_auto", "power_eco", "power_perf", "quit")


def execute_command(rt, cmd: str, on_quit: Callable[[], None] | None = None) -> dict:
    """Executa um comando de controle (usado pelo --ctl e pela interface gráfica)."""
    if cmd not in COMMANDS:
        return {"ok": False, "error": f"comando desconhecido: {cmd}"}
    if cmd == "status":
        return {"ok": True, "status": rt.status()}
    if cmd == "quit":
        if on_quit:
            threading.Timer(0.2, on_quit).start()   # responde antes de encerrar
        return {"ok": True}
    action = {"pause": rt.pause, "resume": rt.resume, "rest": rt.rest, "wake": rt.wake,
              "mic_on": lambda: rt.set_mic_enabled(True), "mic_off": lambda: rt.set_mic_enabled(False),
              "silent_on": lambda: rt.set_silent(True), "silent_off": lambda: rt.set_silent(False),
              "power_auto": lambda: rt.power and rt.power.set_pref("auto"), "power_eco": lambda: rt.power and rt.power.set_pref("economia"),
              "power_perf": lambda: rt.power and rt.power.set_pref("desempenho")}[cmd]
    threading.Thread(target=action, daemon=True).start()   # rest/wake podem demorar
    return {"ok": True}


class _Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = False   # segunda instância não consegue abrir a mesma porta
    daemon_threads = True


class ControlServer:
    def __init__(self, runtime, port: int, token_path: Path, on_quit: Callable[[], None] | None = None):
        self.rt, self.port, self.token_path, self.on_quit = runtime, port, Path(token_path), on_quit
        self.token = secrets.token_hex(16)
        self._srv: _Server | None = None

    def start(self) -> None:
        outer = self

        class Handler(socketserver.StreamRequestHandler):
            def handle(self):
                try:
                    req = json.loads(self.rfile.readline(4096) or b"{}")
                    resp = outer._dispatch(req)
                except Exception as e:  # nunca derruba o servidor
                    resp = {"ok": False, "error": f"requisição inválida: {e}"}
                self.wfile.write((json.dumps(resp, ensure_ascii=False) + "\n").encode("utf-8"))

        self._srv = _Server(("127.0.0.1", self.port), Handler)   # OSError se já houver outra instância
        self.token_path.parent.mkdir(parents=True, exist_ok=True)
        self.token_path.write_text(self.token, encoding="utf-8")
        threading.Thread(target=self._srv.serve_forever, daemon=True, name="control").start()
        log.info("Controle local em 127.0.0.1:%d", self.port)

    def stop(self) -> None:
        if self._srv:
            self._srv.shutdown(); self._srv.server_close(); self._srv = None
        try:
            self.token_path.unlink()
        except OSError:
            pass

    def _dispatch(self, req: dict) -> dict:
        if not hmac.compare_digest(str(req.get("token", "")), self.token):
            return {"ok": False, "error": "token inválido"}
        return execute_command(self.rt, req.get("cmd"), self.on_quit)


def send(port: int, token_path: Path, cmd: str, timeout: float = 5.0) -> dict:
    try:
        token = Path(token_path).read_text(encoding="utf-8").strip()
        with socket.create_connection(("127.0.0.1", port), timeout=timeout) as s:
            s.sendall((json.dumps({"token": token, "cmd": cmd}) + "\n").encode())
            return json.loads(s.makefile("rb").readline())
    except (OSError, ValueError):
        return {"ok": False, "error": "SEXTA-FEIRA não está rodando em segundo plano."}
