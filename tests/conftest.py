import json, threading, sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import pytest
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


class FakeOllama(BaseHTTPRequestHandler):
    last_messages = None
    last_req = None
    reject_think = False
    models = ["qwen2.5:7b-instruct"]

    def log_message(self, *a): pass

    def do_GET(self):
        body = json.dumps({"models": [{"name": m} for m in self.models]}).encode()
        self.send_response(200); self.end_headers(); self.wfile.write(body)

    def do_POST(self):
        n = int(self.headers["Content-Length"]); req = json.loads(self.rfile.read(n))
        FakeOllama.last_messages = req.get("messages")
        FakeOllama.last_req = req
        if FakeOllama.reject_think and "think" in req:
            self.send_response(400); self.end_headers(); self.wfile.write(b'{"error":"does not support thinking"}'); return
        self.send_response(200); self.end_headers()
        for tok in ["À sua ", "disposição."]:
            self.wfile.write((json.dumps({"message": {"content": tok}, "done": False}) + "\n").encode())
        self.wfile.write((json.dumps({"done": True}) + "\n").encode())


@pytest.fixture()
def fake_ollama():
    srv = HTTPServer(("127.0.0.1", 0), FakeOllama)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}", FakeOllama
    srv.shutdown()
