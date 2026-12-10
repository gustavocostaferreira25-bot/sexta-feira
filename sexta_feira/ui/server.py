"""Interface holográfica: servidor local (127.0.0.1) que serve a página e transmite o estado REAL da assistente.
A interface é independente do núcleo: pode ser aberta, fechada e reaberta sem interromper a assistente."""
from __future__ import annotations
import json, logging, os, queue, secrets, select, shutil, socket, subprocess, sys, threading, time, webbrowser
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from ..service.control import execute_command

try:
    import psutil
except ImportError:
    psutil = None

log = logging.getLogger("sexta.ui")
HTML = Path(__file__).with_name("index.html")
KINDS = {"transcript": "voce", "assistant_text": "sexta"}


class UIServer:
    def __init__(self, runtime, bus, port: int, on_quit=None, address_as: str = ""):
        self.rt, self.bus, self.port, self.on_quit, self.address_as = runtime, bus, port, on_quit, address_as
        self.token = secrets.token_hex(16)
        self.history: deque = deque(maxlen=80)
        self.metrics: dict = {}
        self._clients: list[queue.Queue] = []
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._wake = threading.Event()        # acorda o amostrador de métricas quando uma tela conecta
        self._srv: ThreadingHTTPServer | None = None
        bus.subscribe("*", self._on_event)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/"

    # ---------- eventos do núcleo -> telas abertas ----------
    def broadcast(self, event: str, data) -> None:
        with self._lock:
            for q in self._clients:
                try:
                    q.put_nowait((event, data))
                except queue.Full:
                    pass                      # tela lenta: descarta em vez de acumular

    def _log(self, kind: str, text: str) -> None:
        entry = {"k": kind, "t": time.strftime("%H:%M:%S"), "x": text}
        self.history.append(entry)
        self.broadcast("log", entry)

    def _on_event(self, topic: str, d: dict) -> None:
        if topic == "level":
            self.broadcast("level", {"v": d.get("v", 0.0)})
        elif topic == "state":
            self.broadcast("state", {"state": d["state"], "status": self.rt.status()})
        elif topic in KINDS:
            self._log(KINDS[topic], d.get("text", ""))
        elif topic == "action":
            self._log("acao", "ação concluída" if d.get("ok") else "ação não concluída")
        elif topic in ("error", "fatal"):
            self._log("erro", str(d.get("detail") or d.get("where") or "erro")[:160])
        elif topic in ("mic", "silent", "conversation_end", "power"):
            self.broadcast("flags", {"status": self.rt.status()})

    # ---------- métricas reais ----------
    def _sample(self, net_ok: bool | None, gpu: bool = True) -> dict:
        m: dict = {}
        if psutil:
            m["cpu"] = psutil.cpu_percent(interval=None)
            vm = psutil.virtual_memory(); m["ram"] = vm.percent; m["ram_gb"] = round(vm.used / 1024 ** 3, 1)
            try:
                b = psutil.sensors_battery()
                if b:
                    m["battery"], m["plugged"] = round(b.percent), bool(b.power_plugged)
            except Exception:
                pass
        out = None
        if gpu:                                      # nvidia-smi acorda a placa de vídeo: usa o mínimo possível
            from ..diagnostics.hardware import _run
            out = _run(["nvidia-smi", "--query-gpu=utilization.gpu,memory.used,memory.total,temperature.gpu",
                        "--format=csv,noheader,nounits"], timeout=4)
        if out:
            try:
                g, u, t, tmp = [float(x) for x in out.splitlines()[0].split(",")]
                m.update(gpu=g, vram_used=u, vram_total=t, temp=tmp)
            except ValueError:
                pass
        if net_ok is not None:
            m["net"] = net_ok
        return m

    def _eco(self) -> bool:
        p = getattr(self.rt, "power", None)
        return bool(p and getattr(p, "effective", "") == "economia")

    def _metrics_loop(self) -> None:
        """Só mede quando há uma tela aberta: sem janela, nada de CPU gasta nem de placa de vídeo acordada."""
        n, net, last_net = 0, None, 0.0
        while not self._stop.is_set():
            if not self._clients:
                self._wake.wait(5.0); self._wake.clear()
                continue
            eco = self._eco()
            if time.time() - last_net > 60:                  # só uma conexão TCP por minuto, sem enviar dados
                try:
                    socket.create_connection(("1.1.1.1", 53), timeout=1.5).close(); net = True
                except OSError:
                    net = False
                last_net = time.time()
            self.metrics = {**self.metrics, **self._sample(net, gpu=(n % (3 if eco else 2) == 0))}
            self.broadcast("metrics", self.metrics)
            n += 1
            self._wake.wait(6.0 if eco else 3.0); self._wake.clear()

    # ---------- HTTP ----------
    def start(self) -> None:
        outer = self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"
            def log_message(self, *a): pass

            def _host_ok(self) -> bool:
                return (self.headers.get("Host") or "") in (f"127.0.0.1:{outer.port}", f"localhost:{outer.port}")

            def _token_ok(self) -> bool:
                t = self.headers.get("X-Token") or parse_qs(urlparse(self.path).query).get("token", [""])[0]
                return secrets.compare_digest(t, outer.token)

            def _send(self, code, body: bytes, ctype="application/json"):
                self.send_response(code)
                self.send_header("Content-Type", ctype + "; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("X-Frame-Options", "DENY")
                self.send_header("Content-Security-Policy", "default-src 'self' 'unsafe-inline'; connect-src 'self'; img-src 'self' data:")
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                if not self._host_ok():
                    return self._send(403, b'{"error":"host"}')
                path = urlparse(self.path).path
                if path == "/":
                    html = HTML.read_text(encoding="utf-8").replace("__TOKEN__", outer.token).replace("__ADDRESS__", outer.address_as)
                    return self._send(200, html.encode("utf-8"), "text/html")
                if not self._token_ok():
                    return self._send(403, b'{"error":"token"}')
                if path == "/api/status":
                    return self._send(200, json.dumps({"status": outer.rt.status(), "metrics": outer.metrics,
                                                       "history": list(outer.history)}, ensure_ascii=False).encode())
                if path == "/events":
                    return self._sse()
                self._send(404, b'{"error":"not found"}')

            def do_POST(self):
                path = urlparse(self.path).path
                if not self._host_ok() or not self._token_ok() or path not in ("/api/cmd", "/api/chat"):
                    return self._send(403, b'{"error":"forbidden"}')
                try:
                    data = json.loads(self.rfile.read(min(int(self.headers.get("Content-Length", 0)), 4096)) or b"{}")
                    if path == "/api/cmd":
                        resp = execute_command(outer.rt, data.get("cmd"), outer.on_quit)
                    else:
                        text = data.get("text")
                        if not isinstance(text, str) or not text.strip() or len(text) > 500:
                            resp = {"ok": False, "error": "Mensagem vazia ou longa demais (máx. 500 caracteres)."}
                        else:
                            resp = outer.rt.chat(text.strip(), bool(data.get("speak")))
                except Exception as e:
                    resp = {"ok": False, "error": str(e)}
                self._send(200, json.dumps(resp, ensure_ascii=False).encode())

            def _sse(self):
                q: queue.Queue = queue.Queue(maxsize=300)
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Connection", "close")
                self.end_headers()
                with outer._lock:
                    outer._clients.append(q)
                outer._wake.set()                              # amostra já, para a tela não abrir vazia
                try:
                    self._emit("snapshot", {"status": outer.rt.status(), "metrics": outer.metrics, "history": list(outer.history)})
                    idle = 0
                    while not outer._stop.is_set() and not self._peer_closed():
                        try:
                            ev, data = q.get(timeout=1.0)
                            self._emit(ev, data)
                        except queue.Empty:
                            idle += 1
                            if idle % 15 == 0:
                                self.wfile.write(b": ping\n\n"); self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                    pass
                finally:
                    with outer._lock:
                        if q in outer._clients:
                            outer._clients.remove(q)

            def _peer_closed(self) -> bool:
                """True se a tela (navegador) já fechou a conexão: libera o cliente na hora, sem esperar uma escrita falhar."""
                try:
                    r, _, _ = select.select([self.connection], [], [], 0)
                    return bool(r) and self.connection.recv(1, socket.MSG_PEEK) == b""
                except OSError:
                    return True

            def _emit(self, ev, data):
                self.wfile.write(f"event: {ev}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n".encode("utf-8"))
                self.wfile.flush()

        ThreadingHTTPServer.daemon_threads = True
        self._srv = ThreadingHTTPServer(("127.0.0.1", self.port), H)     # OSError se a porta estiver ocupada
        threading.Thread(target=self._srv.serve_forever, daemon=True, name="ui-http").start()
        threading.Thread(target=self._metrics_loop, daemon=True, name="ui-metrics").start()
        log.info("Interface em %s", self.url)

    def stop(self) -> None:
        self._stop.set()
        if self._srv:
            self._srv.shutdown(); self._srv.server_close(); self._srv = None


def open_window(url: str) -> bool:
    """Abre a interface numa janela própria (modo app do Edge/Chrome: sem abas nem barra de endereço)."""
    pf = [os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles"), os.environ.get("LOCALAPPDATA")]
    cands = [shutil.which("msedge"), shutil.which("chrome")]
    for base in pf:
        if base:
            cands += [str(Path(base) / "Microsoft/Edge/Application/msedge.exe"),
                      str(Path(base) / "Google/Chrome/Application/chrome.exe")]
    for exe in cands:
        if exe and Path(exe).exists():
            subprocess.Popen([exe, f"--app={url}", "--window-size=1360,840"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
    return webbrowser.open(url)
