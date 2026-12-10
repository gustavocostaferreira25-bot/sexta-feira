"""Diagnóstico de hardware. Cada coletor falha de forma isolada (campo fica None)."""
from __future__ import annotations
import platform, shutil, subprocess, sys
from dataclasses import dataclass, asdict, field
from pathlib import Path

try:
    import psutil
except ImportError:  # psutil é recomendado, não obrigatório
    psutil = None


def no_window_kwargs() -> dict:
    """No Windows, impede que subprocessos abram uma janela de console piscando na tela."""
    if sys.platform != "win32":
        return {}
    si = subprocess.STARTUPINFO()
    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    si.wShowWindow = 0  # SW_HIDE
    return {"creationflags": 0x08000000, "startupinfo": si}   # CREATE_NO_WINDOW


def _run(cmd: list[str], timeout: int = 15) -> str | None:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, **no_window_kwargs())
        return r.stdout.strip() if r.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


@dataclass
class HardwareReport:
    os: str = ""
    os_version: str = ""
    cpu: str | None = None
    cpu_cores_physical: int | None = None
    cpu_cores_logical: int | None = None
    ram_total_gb: float | None = None
    ram_available_gb: float | None = None
    gpu_name: str | None = None
    vram_total_mb: int | None = None
    vram_free_mb: int | None = None
    cuda_driver: str | None = None
    disk_free_gb: float | None = None
    battery_percent: float | None = None
    plugged_in: bool | None = None
    audio_devices: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


def _gpu(rep: HardwareReport) -> None:
    out = _run(["nvidia-smi", "--query-gpu=name,memory.total,memory.free,driver_version",
                "--format=csv,noheader,nounits"])
    if not out:
        rep.warnings.append("nvidia-smi não encontrado: GPU NVIDIA/CUDA indisponível (instale o driver NVIDIA).")
        return
    name, total, free, drv = [p.strip() for p in out.splitlines()[0].split(",")]
    rep.gpu_name, rep.vram_total_mb, rep.vram_free_mb, rep.cuda_driver = name, int(total), int(free), drv


def _audio(rep: HardwareReport) -> None:
    if platform.system() != "Windows":
        return
    out = _run(["powershell", "-NoProfile", "-Command",
                "Get-CimInstance Win32_SoundDevice | Select-Object -ExpandProperty Name"])
    if out:
        rep.audio_devices = [d.strip() for d in out.splitlines() if d.strip()]
    else:
        rep.warnings.append("Nenhum dispositivo de áudio detectado (refinado na Etapa 2).")


def collect(disk_path: str | Path = ".", include_audio: bool = True) -> HardwareReport:
    rep = HardwareReport(os=platform.system(), os_version=platform.version())
    rep.cpu = platform.processor() or None
    if psutil:
        rep.cpu_cores_physical = psutil.cpu_count(logical=False)
        rep.cpu_cores_logical = psutil.cpu_count(logical=True)
        vm = psutil.virtual_memory()
        rep.ram_total_gb = round(vm.total / 1024**3, 1)
        rep.ram_available_gb = round(vm.available / 1024**3, 1)
        try:
            b = psutil.sensors_battery()
            if b:
                rep.battery_percent, rep.plugged_in = round(b.percent, 1), bool(b.power_plugged)
        except Exception:
            pass
    else:
        rep.warnings.append("psutil ausente: RAM/CPU/bateria não coletados (pip install psutil).")
    rep.disk_free_gb = round(shutil.disk_usage(disk_path).free / 1024**3, 1)
    _gpu(rep)
    if include_audio:
        _audio(rep)
    if rep.ram_total_gb and rep.ram_total_gb < 12:
        rep.warnings.append("RAM abaixo de 12 GB: use apenas modelos pequenos.")
    if rep.disk_free_gb < 20:
        rep.warnings.append("Menos de 20 GB livres: cuidado ao baixar modelos.")
    return rep


def render(rep: HardwareReport) -> str:
    lines = ["=== DIAGNÓSTICO SEXTA-FEIRA ==="]
    lines += [f"{k:22}: {v}" for k, v in rep.to_dict().items() if k != "warnings"]
    lines += [f"AVISO: {w}" for w in rep.warnings]
    return "\n".join(lines)


if __name__ == "__main__":
    print(render(collect()))
