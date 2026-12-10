"""Aplicação de voz em console (Etapa 2). A interface gráfica e a bandeja chegam nas Etapas 3 e 5."""
from __future__ import annotations
from ..config import Config
from .mic import Microphone
from .tts import make_tts


def run_voice(cfg: Config) -> int:
    """Modo de voz em console. Usa o mesmo Runtime do serviço em segundo plano."""
    from ..core.events import EventBus
    from ..service.runtime import Runtime
    bus = EventBus()

    def show(topic, d):
        if topic == "state":
            print(f"[ESTADO] {d['state']}")
        elif topic == "transcript":
            print(f"você (voz)> {d['text']}")
        elif topic == "assistant_text":
            print(f"sexta> {d['text']}")
        elif topic == "mic":
            print("[MICROFONE ATIVO]" if d["on"] else "[MICROFONE DESLIGADO]")
        elif topic == "silent":
            print("[MODO SILENCIOSO " + ("ATIVADO]" if d["on"] else "DESATIVADO]"))
        elif topic in ("error", "fatal"):
            print(f"[{topic.upper()}] {d}")
    bus.subscribe("*", show)
    rt = Runtime(cfg, bus)
    print("Iniciando (na primeira vez baixa o modelo de voz, aguarde)...")
    rt.start()
    print("Diga 'SEXTA-FEIRA'. Teclas: m = microfone | s = silencioso | p = pausa | r = repouso | q = sair")
    try:
        while True:
            cmd = input().strip().lower()
            if cmd == "q":
                break
            if cmd == "m":
                rt.set_mic_enabled(not rt.mic_enabled)
            elif cmd == "s":
                rt.set_silent(not (rt.loop and rt.loop.silent))
            elif cmd == "p":
                rt.resume() if rt.mode == "paused" else rt.pause()
            elif cmd == "r":
                rt.wake() if rt.mode == "rest" else rt.rest()
    except (EOFError, KeyboardInterrupt):
        pass
    rt.stop()
    return 0


def list_audio() -> None:
    import sounddevice as sd
    print(sd.query_devices())
    print(f"\nPadrão (entrada, saída): {sd.default.device}")


def mic_test(cfg: Config, seconds: int = 8) -> None:
    import time
    import numpy as np
    m = Microphone(cfg.mic_device)
    m.open()
    print("Fale normalmente e depois fique em silêncio. Níveis (RMS):")
    end = time.time() + seconds
    vals = []
    while time.time() < end:
        f = m.read(0.2)
        if f is not None:
            v = float(np.sqrt(np.mean(f.astype(np.float32) ** 2)))
            vals.append(v)
            print(f"{int(v):6d} " + "#" * min(60, int(v / 50)))
    m.close()
    if vals:
        s = sorted(vals)
        print(f"\nsilêncio (mediana baixa) ~ {int(s[len(s)//5])} | fala (pico) ~ {int(s[-1])}")
        print("Ajuste noise_min_rms em config\\config.toml para ficar entre os dois (mais perto do silêncio).")


def say_test(cfg: Config, text: str) -> None:
    tts = make_tts(cfg)
    print(f"Voz: {tts.name}")
    tts.speak(text)
