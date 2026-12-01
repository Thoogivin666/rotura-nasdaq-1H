"""Apertura de las páginas del proyecto en Microsoft Edge."""

import os
from pathlib import Path
import shutil
import subprocess


def _edge_windows():
    """Ventanas principales visibles de Edge (solo Windows)."""
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    found = []

    def callback(hwnd, _):
        name = ctypes.create_unicode_buffer(64)
        user32.GetClassNameW(hwnd, name, 64)
        if name.value == "Chrome_WidgetWin_1" and user32.IsWindowVisible(hwnd):
            title = ctypes.create_unicode_buffer(512)
            user32.GetWindowTextW(hwnd, title, 512)
            if "Edge" in title.value:
                found.append(hwnd)
        return True

    user32.EnumWindows(ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)(callback), 0)
    return found


def _bring_new_edge_window_to_front(before, timeout=6.0):
    """Trae al frente la ventana nueva de Edge.

    Edge suele estar ya en segundo plano y Windows impide que su ventana nueva
    robe el foco al IDE, de modo que queda oculta detrás de VS Code.
    """
    import ctypes
    import time

    user32 = ctypes.windll.user32
    previous = set(before)
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        new = [hwnd for hwnd in _edge_windows() if hwnd not in previous]
        if new:
            hwnd = new[0]
            if user32.IsIconic(hwnd):
                user32.ShowWindow(hwnd, 9)  # SW_RESTORE
            # Una pulsación simulada de Alt permite cambiar el primer plano.
            user32.keybd_event(0x12, 0, 0, 0)
            user32.keybd_event(0x12, 0, 2, 0)
            user32.SetForegroundWindow(hwnd)
            return True
        time.sleep(0.2)
    return False


def open_in_edge(url):
    """Abre una URL en Edge o informa si no se encuentra instalado."""
    executable = shutil.which("msedge")
    if executable is None:
        for variable in ("PROGRAMFILES(X86)", "PROGRAMFILES", "LOCALAPPDATA"):
            root = os.environ.get(variable)
            if root:
                candidate = Path(root) / "Microsoft/Edge/Application/msedge.exe"
                if candidate.is_file():
                    executable = str(candidate)
                    break
    if executable is None:
        raise FileNotFoundError(
            "No se encuentra Microsoft Edge. Instálalo para abrir el dashboard. "
            f"Página generada: {url}"
        )
    arguments = ["--new-window", str(url)]
    if os.name == "nt":
        before = _edge_windows()
        # ShellExecute solicita una ventana normal al escritorio de Windows.
        # No hereda el estado oculto ni los canales de la terminal del IDE.
        os.startfile(
            executable,
            operation="open",
            arguments=subprocess.list2cmdline(arguments),
            show_cmd=1,
        )
        _bring_new_edge_window_to_front(before)
    else:
        subprocess.Popen([executable, *arguments], close_fds=True)
