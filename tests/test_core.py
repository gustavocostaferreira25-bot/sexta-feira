import pytest
from sexta_feira.config import Config
from sexta_feira.diagnostics import hardware
from sexta_feira.diagnostics.hardware import HardwareReport
from sexta_feira.models.manager import ModelManager, PowerMode, recommend
from sexta_feira.models.ollama_client import OllamaClient, OllamaError
from sexta_feira.memory.store import MemoryStore, MemoryRejected
from sexta_feira.core.assistant import Assistant
from sexta_feira.core.state import State


def test_hardware_collect_runs():
    rep = hardware.collect(".")
    assert rep.disk_free_gb is not None and rep.os


def test_recommend_rtx4050_6gb():
    rep = HardwareReport(vram_total_mb=6141, ram_total_gb=16)
    perf, eco = recommend(rep)
    assert perf == "qwen2.5:7b-instruct" and eco == "qwen2.5:3b-instruct"


def test_recommend_no_gpu_small():
    perf, eco = recommend(HardwareReport(ram_total_gb=16))
    assert perf == "qwen2.5:3b-instruct" and eco == "qwen2.5:1.5b-instruct"


def test_memory_rejects_secrets_and_bad_category():
    m = MemoryStore(":memory:")
    with pytest.raises(MemoryRejected): m.remember("fato", "minha senha: 1234")
    with pytest.raises(MemoryRejected): m.remember("inexistente", "oi")
    i = m.remember("preferencia", "Prefiro respostas curtas")
    assert m.search("respostas")[0][0] == i
    m.forget(i); assert m.search("respostas") == []


def test_memory_disabled():
    m = MemoryStore(":memory:", enabled=False)
    with pytest.raises(MemoryRejected): m.remember("fato", "x")


def test_full_chat_flow_and_memory_injection(fake_ollama):
    host, handler = fake_ollama
    cfg = Config(); cfg.host = host
    mem = MemoryStore(":memory:")
    mem.remember("preferencia", "Gosto de café sem açúcar")
    mm = ModelManager(cfg, OllamaClient(host))
    a = Assistant(cfg, mm, mem)
    states = []
    a.bus.subscribe("state", lambda t, d: states.append(d["state"]))
    a.start()
    out = "".join(a.ask("Qual café eu gosto?"))
    assert out == "À sua disposição."
    assert "café sem açúcar" in handler.last_messages[0]["content"]
    assert states == ["INICIANDO", "ONLINE", "PROCESSANDO", "ONLINE"]
    assert len(mem.recent_messages(a.conv_id, 10)) == 2


def test_mode_switch_changes_model():
    cfg = Config(); mm = ModelManager(cfg, OllamaClient("http://x"))
    assert mm.active_model == mm.performance_model
    mm.set_mode(PowerMode.ECONOMY); assert mm.active_model == mm.economy_model
    mm.select("outro:modelo"); assert mm.active_model == "outro:modelo"


def test_start_fails_cleanly_without_ollama():
    cfg = Config(); a = Assistant(cfg, ModelManager(cfg, OllamaClient("http://127.0.0.1:1", timeout=1)), MemoryStore(":memory:"))
    with pytest.raises(OllamaError): a.start()
    assert a.state is State.ERRO


def test_ollama_load_preloads_model(fake_ollama):
    host, handler = fake_ollama
    OllamaClient(host, keep_alive="30m").load("qwen2.5:7b-instruct")   # não deve lançar erro


def test_subprocesses_do_not_open_console_windows(monkeypatch=None):
    import sys, subprocess
    from sexta_feira.diagnostics import hardware as hw
    real = sys.platform
    try:
        sys.platform = "linux"
        assert hw.no_window_kwargs() == {}
    finally:
        sys.platform = real


def test_service_hardware_collect_skips_powershell():
    from sexta_feira.diagnostics import hardware as hw
    calls = []
    orig_run, orig_sys = hw._run, hw.platform.system
    hw._run = lambda cmd, timeout=15: calls.append(cmd[0]) or None
    hw.platform.system = lambda: "Windows"
    try:
        hw.collect(".", include_audio=False)
        assert "powershell" not in calls
        hw.collect(".", include_audio=True)
        assert "powershell" in calls
    finally:
        hw._run, hw.platform.system = orig_run, orig_sys


def test_chat_requests_disable_thinking_and_fall_back_if_model_refuses(fake_ollama):
    host, handler = fake_ollama
    c = OllamaClient(host)
    assert "".join(c.chat_stream("m", [{"role": "user", "content": "oi"}])) == "À sua disposição."
    assert handler.last_req["think"] is False                         # modelos que 'pensam' não gastam o limite de tokens
    handler.reject_think = True
    try:
        assert "".join(c.chat_stream("m", [{"role": "user", "content": "oi"}])) == "À sua disposição."   # recusou: tenta sem 'think'
        assert "think" not in handler.last_req
    finally:
        handler.reject_think = False
