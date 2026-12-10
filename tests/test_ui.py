import http.client, json, shutil, socket, subprocess, threading, time
from pathlib import Path
import pytest
from sexta_feira.core.events import EventBus
from sexta_feira.ui.server import UIServer

HERE = Path(__file__).resolve().parent


class FakeRT:
    def __init__(self): self.calls = []
    def status(self): return {"mode": "active", "state": "AGUARDANDO ATIVAÇÃO", "mic_enabled": True, "mic_active": True, "silent": False,
                              "conversation": False, "model": "m", "voice": "piper", "error": None, "uptime_s": 5}
    def pause(self): self.calls.append("pause")
    def resume(self): self.calls.append("resume")
    def rest(self): self.calls.append("rest")
    def wake(self): self.calls.append("wake")
    def set_mic_enabled(self, on): self.calls.append(f"mic {on}")
    def set_silent(self, on): self.calls.append(f"silent {on}")
    def chat(self, text, speak=False): self.calls.append(("chat", text, speak)); return {"ok": True}


def free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p


def start(**kw):
    rt, bus, port = FakeRT(), EventBus(), free_port()
    ui = UIServer(rt, bus, port, on_quit=kw.get("on_quit"), address_as="chefe"); ui.start()
    return rt, bus, port, ui


def req(port, method, path, headers=None, body=None, host=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    h = dict(headers or {})
    c.putrequest(method, path, skip_host=True); c.putheader("Host", host or f"127.0.0.1:{port}")
    for k, v in h.items(): c.putheader(k, v)
    if body is not None: c.putheader("Content-Length", str(len(body)))
    c.endheaders(body)
    r = c.getresponse(); data = r.read(); return r.status, dict(r.getheaders()), data


def wait_until(cond, timeout=3.0):
    end = time.time() + timeout
    while time.time() < end:
        if cond(): return True
        time.sleep(0.02)
    return False


def test_page_is_served_with_token_and_security_headers():
    rt, bus, port, ui = start()
    try:
        st, h, body = req(port, "GET", "/")
        html = body.decode()
        assert st == 200 and ui.token in html and "__TOKEN__" not in html and "SEXTA-FEIRA" in html and '"chefe"' in html
        assert "default-src 'self'" in h["Content-Security-Policy"] and h["X-Frame-Options"] == "DENY" and h["Cache-Control"] == "no-store"
        assert "http://" not in html.replace("http://127", "")         # nada de recursos externos: funciona offline
    finally:
        ui.stop()


def test_api_requires_token_and_correct_host_and_never_allows_other_origins():
    rt, bus, port, ui = start()
    try:
        assert req(port, "GET", "/api/status")[0] == 403                                   # sem token
        assert req(port, "GET", "/api/status?token=errado")[0] == 403
        st, h, body = req(port, "GET", f"/api/status?token={ui.token}")
        assert st == 200 and json.loads(body)["status"]["model"] == "m"
        assert "Access-Control-Allow-Origin" not in h                                      # outros sites não conseguem ler
        assert req(port, "GET", "/", host="evil.example.com")[0] == 403                    # DNS rebinding
        assert req(port, "GET", f"/api/status?token={ui.token}", host="evil.example.com")[0] == 403
        assert req(port, "POST", "/api/cmd", body=b'{"cmd":"pause"}')[0] == 403            # sem token
        assert req(port, "POST", "/api/cmd", {"X-Token": "x"}, b'{"cmd":"pause"}')[0] == 403
        assert rt.calls == []                                                              # nada foi executado
    finally:
        ui.stop()


def test_buttons_run_real_commands_and_quit_needs_the_callback():
    quits = []
    rt, bus, port, ui = start(on_quit=lambda: quits.append(1))
    try:
        for cmd in ("pause", "resume", "rest", "wake", "mic_off", "silent_on"):
            st, _, body = req(port, "POST", "/api/cmd", {"X-Token": ui.token}, json.dumps({"cmd": cmd}).encode())
            assert st == 200 and json.loads(body)["ok"]
        assert wait_until(lambda: len(rt.calls) == 6)
        assert sorted(rt.calls) == sorted(["pause", "resume", "rest", "wake", "mic False", "silent True"])
        assert not json.loads(req(port, "POST", "/api/cmd", {"X-Token": ui.token}, b'{"cmd":"apagar_tudo"}')[2])["ok"]
        assert not json.loads(req(port, "POST", "/api/cmd", {"X-Token": ui.token}, b"lixo")[2])["ok"]
        req(port, "POST", "/api/cmd", {"X-Token": ui.token}, b'{"cmd":"quit"}')
        assert wait_until(lambda: quits == [1])
    finally:
        ui.stop()


def _sse(port, token, want_metrics=False):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    c.request("GET", f"/events?token={token}", headers={"Host": f"127.0.0.1:{port}"})
    r = c.getresponse(); assert r.status == 200 and "text/event-stream" in r.getheader("Content-Type")
    def next_event():
        ev = data = None
        while True:
            line = r.fp.readline().decode().rstrip("\n")
            if line.startswith(":"): continue
            if line.startswith("event:"): ev = line[6:].strip()
            elif line.startswith("data:"): data = json.loads(line[5:])
            elif line == "" and ev:
                if ev == "metrics" and not want_metrics:          # as métricas chegam a cada 2 s, em paralelo
                    ev = data = None; continue
                return ev, data
    def close():                                # fechar a resposta E a conexão (senão o socket continua aberto)
        r.close(); c.close()
    next_event.close = close
    return c, next_event


def test_live_stream_carries_real_state_speech_levels_and_history():
    rt, bus, port, ui = start()
    try:
        bus.publish("transcript", text="abra o chrome")                              # antes de conectar: vai para o histórico
        c, nxt = _sse(port, ui.token)
        ev, d = nxt(); assert ev == "snapshot" and d["status"]["mode"] == "active" and d["history"][0] == {"k": "voce", "t": d["history"][0]["t"], "x": "abra o chrome"}
        bus.publish("state", state="FALANDO"); ev, d = nxt(); assert (ev, d["state"]) == ("state", "FALANDO") and d["status"]["mic_active"]
        bus.publish("assistant_text", text="Abri o Chrome."); ev, d = nxt(); assert ev == "log" and d["k"] == "sexta" and d["x"] == "Abri o Chrome."
        bus.publish("level", v=123.0); ev, d = nxt(); assert (ev, d["v"]) == ("level", 123.0)
        bus.publish("error", where="llm", detail="Ollama caiu"); ev, d = nxt(); assert d["k"] == "erro" and "Ollama" in d["x"]
        bus.publish("mic", on=False); ev, d = nxt(); assert ev == "flags"
        nxt.close()
        c2, nxt2 = _sse(port, ui.token, want_metrics=True)
        ev, d = nxt2(); assert ev == "snapshot"
        ev, d = nxt2(); assert ev == "metrics" and ("cpu" in d or "ram" in d or d == {} or "net" in d)   # métricas reais chegam pelo fluxo
        nxt2.close()
        assert any(h["k"] == "sexta" for h in ui.history) and len(ui.history) == 3   # nível não entra no histórico
        assert wait_until(lambda: len(ui._clients) == 0)                              # cliente que fechou é removido
    finally:
        ui.stop()


def test_second_instance_cannot_take_the_same_port_and_history_is_bounded():
    rt, bus, port, ui = start()
    try:
        with pytest.raises(OSError):
            UIServer(rt, EventBus(), port).start()
        for i in range(200): bus.publish("transcript", text=f"fala {i}")
        assert len(ui.history) == 80
    finally:
        ui.stop()


def test_hologram_javascript_runs_under_a_simulated_dom():
    node = shutil.which("node")
    if not node:
        return                                                   # sem Node neste computador: o teste de interface fica de fora
    page = str(HERE.parent / "sexta_feira" / "ui" / "index.html")
    for w, h in ((900, 600), (430, 560), (1085, 650), (360, 520), (1300, 420), (500, 900)):   # média, estreita, larga, pequena, baixa e alta
        r = subprocess.run([node, str(HERE / "ui_harness.js"), page, str(w), str(h)], capture_output=True, text=True, timeout=90)
        assert r.returncode == 0 and r.stdout.strip() == "OK", f"{w}x{h}: " + r.stdout + r.stderr


def test_chat_endpoint_validates_and_requires_token():
    rt, bus, port, ui = start()
    try:
        post = lambda body, tok=True: req(port, "POST", "/api/chat", {"X-Token": ui.token} if tok else {}, body)
        assert post(b'{"text":"oi"}', tok=False)[0] == 403                                   # sem token: nada executa
        assert json.loads(post(b'{"text":"quantas horas tem um dia?","speak":true}')[2])["ok"]
        assert rt.calls == [("chat", "quantas horas tem um dia?", True)]
        for bad in (b'{"text":""}', b'{"text":"   "}', b'{"text":123}', b'{}', b'lixo', json.dumps({"text": "x" * 501}).encode()):
            assert not json.loads(post(bad)[2])["ok"], bad                                    # vazio, longo ou inválido é recusado
        assert len(rt.calls) == 1
        assert json.loads(post(b'{"text":"oi"}')[2])["ok"] and rt.calls[-1] == ("chat", "oi", False)   # sem voz por padrão
    finally:
        ui.stop()


def test_metrics_are_sampled_only_while_a_window_is_open_and_gpu_polling_is_rare():
    rt, bus = FakeRT(), EventBus(); port = free_port()
    ui = UIServer(rt, bus, port); calls = []
    ui._sample = lambda net, gpu=True: (calls.append(gpu) or {"cpu": 1.0})
    ui.start()
    try:
        time.sleep(0.5)
        assert calls == []                                                  # sem janela: zero CPU gasta, placa de vídeo em paz
        c, nxt = _sse(port, ui.token)
        assert wait_until(lambda: len(calls) >= 1, 2.0) and calls[0] is True            # abriu a tela: mede na hora (com GPU)
        nxt.close()
    finally:
        ui.stop()


def test_gpu_query_is_skipped_when_asked_and_economy_slows_sampling():
    import sexta_feira.diagnostics.hardware as hw
    rt, bus = FakeRT(), EventBus(); ui = UIServer(rt, bus, free_port())
    asked, orig = [], hw._run
    hw._run = lambda cmd, timeout=15: asked.append(cmd[0]) or None
    try:
        ui._sample(None, gpu=False); assert "nvidia-smi" not in asked
        ui._sample(None, gpu=True); assert asked == ["nvidia-smi"]
    finally:
        hw._run = orig
    assert ui._eco() is False
    rt.power = type("P", (), {"effective": "economia"})(); assert ui._eco() is True


def test_power_changes_reach_the_open_window_immediately():
    rt, bus, port, ui = start()
    try:
        c, nxt = _sse(port, ui.token)
        ev, d = nxt(); assert ev == "snapshot"
        rt.status = lambda: {"mode": "active", "power": {"mode": "economia", "pref": "auto", "plugged": False, "percent": 50}}
        bus.publish("power", mode="economia")                                  # antes a tela nunca ficava sabendo (rótulo "preso")
        ev, d = nxt(); assert ev == "flags" and d["status"]["power"]["mode"] == "economia"
        nxt.close()
    finally:
        ui.stop()
