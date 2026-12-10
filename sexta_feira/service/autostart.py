"""Início automático com o Windows (chave HKCU\\...\\Run: só do seu usuário, sem administrador, reversível)."""
from __future__ import annotations
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE = "SEXTA-FEIRA"


def build_command(python_exe: str | None = None, root: Path = ROOT) -> str:
    exe = Path(python_exe or sys.executable)
    w = exe.with_name("pythonw.exe")        # pythonw = sem janela de console
    exe = w if w.exists() else exe
    return f'"{exe}" "{root / "scripts" / "service_entry.py"}"'


def _winreg():
    if sys.platform != "win32":
        raise OSError("Início automático só existe no Windows")
    import winreg
    return winreg


def is_enabled() -> bool:
    try:
        wr = _winreg()
        with wr.OpenKey(wr.HKEY_CURRENT_USER, RUN_KEY) as k:
            wr.QueryValueEx(k, VALUE)
        return True
    except OSError:
        return False


def enable() -> str:
    wr = _winreg()
    cmd = build_command()
    with wr.OpenKey(wr.HKEY_CURRENT_USER, RUN_KEY, 0, wr.KEY_SET_VALUE) as k:
        wr.SetValueEx(k, VALUE, 0, wr.REG_SZ, cmd)
    return cmd


def disable() -> None:
    wr = _winreg()
    try:
        with wr.OpenKey(wr.HKEY_CURRENT_USER, RUN_KEY, 0, wr.KEY_SET_VALUE) as k:
            wr.DeleteValue(k, VALUE)
    except FileNotFoundError:
        pass
