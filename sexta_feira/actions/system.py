"""Operações reais do Windows, isoladas para poderem ser trocadas nos testes."""
from __future__ import annotations
import os, subprocess, sys, time, webbrowser
from dataclasses import dataclass
from pathlib import Path

try:
    import psutil
except ImportError:
    psutil = None


class Unsupported(RuntimeError):
    pass


@dataclass
class Win:
    hwnd: int
    title: str
    pid: int
    cls: str
    image: str


def _hidden() -> dict:
    if sys.platform != "win32":
        return {}
    si = subprocess.STARTUPINFO(); si.dwFlags |= subprocess.STARTF_USESHOWWINDOW; si.wShowWindow = 0
    return {"creationflags": 0x08000000, "startupinfo": si}


class SystemOps:
    def _need_windows(self):
        if sys.platform != "win32":
            raise Unsupported("Esta ação só funciona no Windows.")

    def start(self, target: str) -> None:
        """Abre programa/URI pelo mesmo mecanismo do Win+R (resolve 'chrome', 'code', 'ms-settings:')."""
        self._need_windows()
        subprocess.Popen(["cmd", "/c", "start", "", target], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **_hidden())

    def startfile(self, path: str) -> None:
        self._need_windows()
        os.startfile(path)  # noqa: S606 (caminhos já validados em safety)

    def open_url(self, url: str) -> None:
        webbrowser.open(url)

    def process_running(self, image: str) -> bool:
        if not psutil:
            return False
        want = image.lower()
        return any((p.info["name"] or "").lower() == want for p in psutil.process_iter(["name"]))

    def wait_process(self, image: str, timeout: float = 5.0, gone: bool = False) -> bool:
        end = time.time() + timeout
        while time.time() < end:
            if self.process_running(image) != gone:
                return True
            time.sleep(0.3)
        return self.process_running(image) != gone

    def list_windows(self) -> list["Win"]:
        """Janelas visíveis com título (inclui apps da Loja, que ficam dentro do ApplicationFrameHost)."""
        self._need_windows()
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        out: list[Win] = []
        proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        names: dict[int, str] = {}

        def image_of(pid: int) -> str:
            if pid not in names:
                try:
                    names[pid] = psutil.Process(pid).name() if psutil else ""
                except Exception:
                    names[pid] = ""
            return names[pid]

        def cb(hwnd, _):
            if user32.IsWindowVisible(hwnd):
                n = user32.GetWindowTextLengthW(hwnd)
                if n > 0:
                    buf = ctypes.create_unicode_buffer(n + 1); user32.GetWindowTextW(hwnd, buf, n + 1)
                    cls = ctypes.create_unicode_buffer(256); user32.GetClassNameW(hwnd, cls, 256)
                    pid = wintypes.DWORD(); user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                    out.append(Win(int(hwnd), buf.value, pid.value, cls.value, image_of(pid.value)))
            return True
        user32.EnumWindows(proc(cb), 0)
        return out

    def foreground_window(self) -> "Win | None":
        """A janela que está na frente agora (a que você estava usando ao falar)."""
        self._need_windows()
        import ctypes
        h = int(ctypes.windll.user32.GetForegroundWindow() or 0)
        return next((w for w in self.list_windows() if w.hwnd == h), None)

    def post_close(self, hwnds: list[int]) -> None:
        """Pede (WM_CLOSE) que cada janela feche, como o X: o programa ainda pode perguntar se quer salvar."""
        import ctypes
        for h in hwnds:
            ctypes.windll.user32.PostMessageW(h, 0x0010, 0, 0)

    def alive(self, hwnds: list[int]) -> int:
        import ctypes
        u = ctypes.windll.user32
        return sum(1 for h in hwnds if u.IsWindow(h) and u.IsWindowVisible(h))

    def wait_closed(self, hwnds: list[int], timeout: float = 6.0) -> bool:
        end = time.time() + timeout
        while time.time() < end:
            if self.alive(hwnds) == 0:
                return True
            time.sleep(0.4)
        return self.alive(hwnds) == 0

    def ctrl_w(self, hwnd: int) -> bool:
        """Fecha a aba ativa do navegador (Ctrl+W), só se conseguir trazer ESSA janela para a frente."""
        import ctypes
        u = ctypes.windll.user32
        u.ShowWindow(hwnd, 9)
        u.keybd_event(0x12, 0, 0, 0); u.SetForegroundWindow(hwnd); u.keybd_event(0x12, 0, 2, 0)   # ALT libera o foco
        time.sleep(0.25)
        if u.GetForegroundWindow() != hwnd:
            return False
        for vk, up in ((0x11, 0), (0x57, 0), (0x57, 2), (0x11, 2)):
            u.keybd_event(vk, 0, up, 0)
        return True

    def kill_pids(self, pids: set[int]) -> bool:
        """Só para 'forçar o fechamento'. Perde o que não foi salvo."""
        self._need_windows()
        ok = True
        for pid in pids:
            r = subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True, text=True, timeout=15, **_hidden())
            ok = ok and r.returncode == 0
        return ok

    def recycle(self, path: str) -> None:
        """Envia para a Lixeira (recuperável). Nunca apaga definitivamente."""
        self._need_windows()
        ps = ("Add-Type -AssemblyName Microsoft.VisualBasic; $p=$env:SF_PATH; "
              "if(Test-Path -LiteralPath $p -PathType Container){[Microsoft.VisualBasic.FileIO.FileSystem]::DeleteDirectory($p,'OnlyErrorDialogs','SendToRecycleBin')}"
              "else{[Microsoft.VisualBasic.FileIO.FileSystem]::DeleteFile($p,'OnlyErrorDialogs','SendToRecycleBin')}")
        r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, timeout=60,
                           env={**os.environ, "SF_PATH": path}, **_hidden())
        if r.returncode != 0:
            raise RuntimeError(r.stderr.strip() or "falha ao enviar para a Lixeira")

    def volume_keys(self, key: str, times: int) -> None:
        self._need_windows()
        import ctypes
        vk = {"up": 0xAF, "down": 0xAE, "mute": 0xAD}[key]
        for _ in range(times):
            ctypes.windll.user32.keybd_event(vk, 0, 0, 0)
            ctypes.windll.user32.keybd_event(vk, 0, 2, 0)
            time.sleep(0.01)

    def run_script(self, path: str) -> tuple[int, str]:
        self._need_windows()
        cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", path] if path.lower().endswith(".ps1") \
            else ["cmd", "/c", path]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=120, **_hidden())
        return r.returncode, (r.stdout or r.stderr).strip()[-300:]

    def start_menu_entries(self) -> dict[str, str]:
        """Nome exibido -> caminho do atalho (.lnk) no Menu Iniciar. Só atalhos instalados são abertos."""
        out: dict[str, str] = {}
        for base in (os.environ.get("ProgramData"), os.environ.get("APPDATA")):
            if not base:
                continue
            root = Path(base) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
            if root.is_dir():
                for p in root.rglob("*.lnk"):
                    out.setdefault(p.stem, str(p))
        return out

    def battery(self):
        if psutil:
            try:
                return psutil.sensors_battery()
            except Exception:
                return None
        return None

    def system_usage(self) -> dict:
        if not psutil:
            return {}
        return {"cpu": psutil.cpu_percent(interval=0.5), "ram": psutil.virtual_memory().percent}
