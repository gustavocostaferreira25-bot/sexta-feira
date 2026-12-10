"""Autoteste: verifica cada módulo NO SEU COMPUTADOR e imprime um relatório (OK / AVISO / FALHA)."""
from __future__ import annotations
import importlib, sys, tempfile, time
from pathlib import Path
from .config import Config

OK, WARN, FAIL = "OK   ", "AVISO", "FALHA"


def _deps():
    miss = []
    for m in ("numpy", "sounddevice", "faster_whisper", "piper", "psutil", "pystray", "PIL"):
        try:
            importlib.import_module(m)
        except Exception as e:
            miss.append(f"{m} ({type(e).__name__})")
    return (FAIL, "faltando: " + ", ".join(miss)) if miss else (OK, "todas instaladas")


def live_checks(cfg: Config, ops=None, mem=None) -> list[tuple[str, str, str]]:
    """Testes AO VIVO: abre e fecha um Bloco de Notas de verdade, confere a hora falada e faz um ciclo lembrar/consultar.
    Só roda com --live (abre uma janela por alguns segundos)."""
    from .actions.safety import default_roots
    from .actions.system import SystemOps
    from .actions.windows_tools import WindowsTools
    out: list[tuple[str, str, str]] = []
    ops = ops or SystemOps()
    tools = WindowsTools(ops, default_roots(extra=cfg.extra_roots))

    def add(name, fn):
        try:
            st, det = fn()
        except Exception as e:
            st, det = FAIL, f"{type(e).__name__}: {e}"
        out.append((st, name, det))
        print(f"[{st}] {name}: {det}", flush=True)

    def close_real():
        r = tools.open_app({"name": "bloco de notas"})
        if not r.ok:
            return FAIL, f"não consegui abrir o Bloco de Notas: {r.speech}"
        time.sleep(2.0)
        allw = ops.list_windows()
        mine = [w for w in allw if w.image.lower() == "notepad.exe"]
        if not mine:
            return FAIL, (f"abri o Bloco de Notas, mas não achei a janela dele entre {len(allw)} janelas visíveis "
                          f"({sum(1 for w in allw if w.image)} com o programa identificado). Vejo: {', '.join(tools._visible_apps()) or 'nada'}")
        res = tools.close_app({"name": "bloco de notas"})
        left = [w for w in ops.list_windows() if w.image.lower() == "notepad.exe"]
        if res.ok and "Fechei" in res.speech and not left:
            return OK, f"abriu e fechou o Bloco de Notas de verdade: {res.speech!r}"
        return FAIL, f"NÃO fechou: {res.speech!r}; janelas que sobraram: {len(left)}"

    def hora():
        sp = tools.time_now({}).speech
        n = tools.clock()
        return (OK if (str(n.hour) in sp or "meia-noite" in sp or "meio-dia" in sp or "uma hora" in sp) else FAIL), f"ela diria: {sp!r} (relógio do Windows: {n:%H:%M})"

    def lembrar():
        from .actions.runner import ActionRunner  # noqa: F401
        from .memory.store import MemoryStore
        from .service.runtime import build_actions
        m = mem or MemoryStore(cfg.db_path)
        ar = build_actions(cfg, m)
        a = ar.execute(ar.plan("lembra que o teste ao vivo da sexta-feira funcionou"), "x")
        if not a.ok:
            return FAIL, f"não guardou: {a.speech!r}"
        found = m.search("teste ao vivo sexta-feira")
        b = ar.execute(ar.plan("o que você lembra sobre o teste ao vivo"), "x")
        for mid, _c, _t in found:
            m.forget(mid)                                              # limpa o que o teste criou
        return (OK if found and "teste ao vivo" in b.speech else FAIL), f"guardou e consultou: {b.speech!r}"

    add("AO VIVO: abrir e fechar o Bloco de Notas", close_real)
    add("AO VIVO: hora falada", hora)
    add("AO VIVO: lembrar e consultar", lembrar)
    return out


def run(cfg: Config, audible: bool = False, live: bool = False) -> int:
    results: list[tuple[str, str, str]] = []

    def check(name, fn):
        t = time.time()
        try:
            st, det = fn()
        except Exception as e:
            st, det = FAIL, f"{type(e).__name__}: {e}"
        results.append((st, name, f"{det} ({time.time() - t:.1f}s)"))
        print(f"[{st}] {name}: {det}", flush=True)

    def python():
        v = sys.version_info
        return (OK if (v.major, v.minor) == (3, 12) else WARN), f"Python {v.major}.{v.minor}.{v.micro}" + ("" if v.minor == 12 else " (recomendado 3.12)")

    def config():
        w = []
        if cfg.noise_min_rms > 100: w.append(f"noise_min_rms={cfg.noise_min_rms:g} alto: microfone baixo pode não ser detectado (use ~40)")
        if cfg.keep_alive in ("5m", "0"): w.append(f"keep_alive={cfg.keep_alive}: modelo descarrega cedo (use 30m)")
        return (WARN, "; ".join(w)) if w else (OK, f"noise_min_rms={cfg.noise_min_rms:g}, keep_alive={cfg.keep_alive}, end_silence={cfg.end_silence_ms}ms")

    def hardware():
        from .diagnostics import hardware as hw
        r = hw.collect(cfg.log_dir.parent, include_audio=False)
        det = f"GPU {r.gpu_name} (VRAM livre {r.vram_free_mb}/{r.vram_total_mb} MB; o modelo carregado ocupa boa parte), RAM livre {r.ram_available_gb} GB, disco livre {r.disk_free_gb} GB"
        low = (r.ram_available_gb or 9) < 2 or r.gpu_name is None
        return (WARN if low else OK), det + (" — pouca RAM livre ou sem GPU NVIDIA" if low else "")

    def ollama():
        from .models.ollama_client import OllamaClient
        c = OllamaClient(cfg.host, 60, cfg.keep_alive)
        if not c.is_available():
            return FAIL, f"Ollama não responde em {cfg.host} (abra o Ollama)"
        models = c.list_models()
        if not models:
            return FAIL, "nenhum modelo instalado (ollama pull qwen2.5:7b-instruct)"
        try:
            loaded = [m["name"] for m in c.running()]
        except Exception:
            loaded = []
        model = loaded[0] if loaded else models[0]
        t = time.time(); next(iter(c.chat_stream(model, [{"role": "user", "content": "Diga apenas: ok"}])), None)
        dt = time.time() - t
        if not loaded:                                                   # modelo não estava na memória: a medida inclui a carga
            return (WARN if dt > 40 else OK), f"modelos {models}; {model} não estava carregado: 1ª resposta em {dt:.1f}s INCLUINDO a carga (normal na bateria)"
        return (WARN if dt > 8 else OK), f"modelos {models}; {model} já carregado: resposta em {dt:.1f}s" + (" (lento: rode 'ollama ps' e veja se está 100% GPU)" if dt > 8 else "")

    def whisper():
        import numpy as np
        from .actions.safety import plain
        from .voice.stt import WhisperSTT
        from .voice.tts import make_tts
        s = WhisperSTT(cfg.stt_model, cfg.stt_device, cfg.stt_compute, cpu_threads=cfg.stt_threads or 4)
        t = time.time(); s.load(); lt = time.time() - t
        det = f"modelo {cfg.stt_model} em {s.active_device} carregou em {lt:.1f}s"
        tts = make_tts(cfg)
        if tts.name != "piper":
            return WARN, det + " (sem Piper para medir a velocidade)"
        audio, rate = tts.synth("Sexta-feira, abra o meu WhatsApp Web.")
        a16 = np.interp(np.linspace(0, len(audio), int(len(audio) * 16000 / rate), endpoint=False), np.arange(len(audio)), audio).astype(np.int16)
        t = time.time(); text = s.transcribe(a16); dt = time.time() - t
        ok = "sexta" in plain(text) and "whats" in plain(text).replace("uats", "whats")
        slow = dt > 3.0
        msg = f"{det}; {len(a16) / 16000:.1f}s de áudio reconhecidos em {dt:.1f}s; entendeu: {text!r}"
        if slow:
            msg += " — LENTO (veja stt_threads/stt_model/GPU no config.toml)"
        return (WARN if slow or not ok else OK), msg

    def piper():
        from .voice.tts import make_tts
        tts = make_tts(cfg)
        if tts.name != "piper":
            return WARN, "usando a voz do Windows (SAPI): voz Piper não encontrada (scripts\\download_voice.py)"
        t = time.time(); audio, rate = tts.synth("Teste de voz."); dt = time.time() - t
        if audible:
            tts.speak("Teste de voz da Sexta-Feira.")
        return OK, f"Piper gerou {len(audio) / rate:.1f}s de áudio em {dt:.1f}s" + ("" if audible else " (use --audible para ouvir)")

    def mic():
        import numpy as np
        from .voice.mic import Microphone
        m = Microphone(cfg.mic_device); m.open()
        print("      >>> DAQUI A UM SEGUNDO: diga 'Sexta-feira, teste de microfone' em tom normal (3 s) <<<", flush=True)
        time.sleep(1.0)
        try:
            import winsound; winsound.Beep(880, 250)          # bipe = comece a falar
        except Exception:
            pass
        end, vals = time.time() + 3, []
        while time.time() < end:
            f = m.read(0.2)
            if f is not None:
                vals.append(float(np.sqrt(np.mean(f.astype(np.float32) ** 2))))
        m.close()
        if not vals:
            return FAIL, "nenhum áudio recebido (permissão de microfone? dispositivo?)"
        pk = max(vals)
        return (WARN if pk < 60 else OK), f"pico {pk:.0f}" + (" — se você NÃO falou agora, ignore; se falou, o volume está baixo: suba o volume de entrada do Windows" if pk < 60 else "")

    def memory():
        from .memory.store import MemoryStore, MemoryRejected
        m = MemoryStore(":memory:"); i = m.remember("fato", "teste de memória selftest")
        ok = bool(m.search("selftest")); m.forget(i)
        try:
            m.remember("fato", "minha senha: 123"); return FAIL, "aceitou credencial!"
        except MemoryRejected:
            pass
        d = MemoryStore(cfg.db_path)
        return (OK if ok else FAIL), f"gravar/buscar/esquecer ok; bloqueia senhas; banco em {cfg.db_path}"

    def actions():
        from .actions.safety import default_roots
        from .service.runtime import build_actions
        from .memory.store import MemoryStore
        ar = build_actions(cfg, MemoryStore(":memory:"))
        cases = {"abra o chrome": "open_app", "crie uma pasta chamada X": "create_folder", "apague o arquivo a.txt": "delete_item",
                 "procure o pdf relatório": "find_files", "lembre que gosto de café": "remember", "que horas são": "time_now"}
        bad = [u for u, t in cases.items() if not ar.plan(u) or ar.plan(u)[0].tool != t]
        roots = default_roots(extra=cfg.extra_roots)
        if bad:
            return FAIL, f"comandos não reconhecidos: {bad}"
        return (OK if roots else WARN), f"{len(ar.registry.names())} ferramentas; pastas permitidas: {', '.join(roots) or 'NENHUMA'}"

    def regression():
        from .learning.regression import RegressionStore
        from .service.runtime import build_actions
        from .memory.store import MemoryStore
        mem = MemoryStore(cfg.db_path)
        ar = build_actions(cfg, mem)
        rs = RegressionStore(cfg.data_dir / "regressions.json")
        bad = rs.replay(ar.resolve_utterance)
        return (FAIL, "; ".join(bad)) if bad else (OK, f"{len(rs.cases())} caso(s) de correção reproduzidos sem falhas")

    def service():
        from .service.control import send
        from .service import autostart
        r = send(cfg.ipc_port, cfg.data_dir / "ipc_token", "status")
        try:
            auto = "ativado" if autostart.is_enabled() else "desativado"
        except OSError:
            auto = "n/d"
        if r.get("ok"):
            s = r["status"]
            return OK, f"rodando: modo={s['mode']}, estado={s['state']}, mic={s['mic_active']}; início automático {auto}"
        return WARN, f"serviço não está rodando; início automático {auto}"

    def logs():
        cfg.log_dir.mkdir(parents=True, exist_ok=True)
        import os
        fd, name = tempfile.mkstemp(dir=cfg.log_dir); os.close(fd); Path(name).unlink()
        return OK, f"{cfg.log_dir} gravável"

    for n, f in [("Python", python), ("Dependências", _deps), ("Configuração", config), ("Hardware", hardware),
                 ("Logs", logs), ("Memória", memory), ("Ações e segurança", actions), ("Regressão", regression),
                 ("Ollama", ollama), ("Reconhecimento de voz", whisper), ("Voz", piper), ("Microfone", mic), ("Serviço", service)]:
        check(n, f)
    if live:
        print("\n--- testes AO VIVO (abre uma janela do Bloco de Notas por alguns segundos) ---", flush=True)
        results += live_checks(cfg)
    fails = sum(1 for r in results if r[0] == FAIL)
    warns = sum(1 for r in results if r[0] == WARN)
    print(f"\nResumo: {len(results) - fails - warns} OK, {warns} aviso(s), {fails} falha(s).")
    return fails
