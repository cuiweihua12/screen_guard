"""Windows 窗口操作封装。

在非 Windows 平台上，这里的所有函数都会安全降级（返回 0 / False），
方便在开发机上看代码逻辑而不至于报错。
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from typing import List, Optional, Sequence

IS_WINDOWS = sys.platform.startswith("win")

if IS_WINDOWS:
    import ctypes

    import win32api
    import win32con
    import win32gui
    import win32process

    _user32 = ctypes.windll.user32
else:  # pragma: no cover - 非 Windows 分支
    ctypes = None  # type: ignore
    win32api = win32con = win32gui = win32process = None  # type: ignore
    _user32 = None


def get_foreground_window() -> int:
    if not IS_WINDOWS:
        return 0
    try:
        return int(win32gui.GetForegroundWindow())
    except Exception:
        return 0


def get_window_title(hwnd: int) -> str:
    if not IS_WINDOWS or not hwnd:
        return ""
    try:
        return win32gui.GetWindowText(hwnd)
    except Exception:
        return ""


def find_window_by_keywords(keywords: Sequence[str]) -> int:
    """按标题关键字找窗口，关键字在列表里越靠前优先级越高。"""
    if not IS_WINDOWS:
        return 0

    keywords = [k for k in keywords if k]
    if not keywords:
        return 0

    best_hwnd = 0
    best_rank = len(keywords) + 1

    def _callback(hwnd, _extra):
        nonlocal best_hwnd, best_rank
        try:
            if not win32gui.IsWindowVisible(hwnd):
                return
            title = win32gui.GetWindowText(hwnd)
            if not title:
                return
            low = title.lower()
            for rank, keyword in enumerate(keywords):
                if keyword.lower() in low:
                    if rank < best_rank:
                        best_rank = rank
                        best_hwnd = hwnd
                    break
        except Exception:
            return

    try:
        win32gui.EnumWindows(_callback, None)
    except Exception:
        return 0
    return int(best_hwnd)


def is_minimized(hwnd: int) -> bool:
    if not IS_WINDOWS or not hwnd:
        return False
    try:
        return bool(win32gui.IsIconic(hwnd))
    except Exception:
        return False


def minimize_window(hwnd: int) -> bool:
    if not IS_WINDOWS or not hwnd:
        return False
    try:
        win32gui.ShowWindow(hwnd, win32con.SW_MINIMIZE)
        return True
    except Exception:
        return False


def force_foreground(hwnd: int) -> bool:
    """把窗口拉到前台并抢到焦点。

    Windows 默认不允许后台进程抢焦点，这里用两步绕开：
    1）先模拟一次 Alt 按键，让系统认为"用户正在交互"，临时放开前台权限；
    2）用 AttachThreadInput 把当前线程挂到前台窗口所在线程的消息队列上。
    """
    if not IS_WINDOWS or not hwnd:
        return False
    try:
        if win32gui.IsIconic(hwnd):
            win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)

        try:
            win32api.keybd_event(win32con.VK_MENU, 0, 0, 0)
            win32api.keybd_event(win32con.VK_MENU, 0, win32con.KEYEVENTF_KEYUP, 0)
        except Exception:
            pass

        foreground = win32gui.GetForegroundWindow()
        fg_thread = win32process.GetWindowThreadProcessId(foreground)[0]
        my_thread = win32api.GetCurrentThreadId()

        attached = False
        if fg_thread and fg_thread != my_thread:
            try:
                attached = bool(
                    _user32.AttachThreadInput(
                        ctypes.c_uint(fg_thread), ctypes.c_uint(my_thread), True
                    )
                )
            except Exception:
                attached = False

        try:
            win32gui.BringWindowToTop(hwnd)
            win32gui.SetForegroundWindow(hwnd)
        finally:
            if attached:
                try:
                    _user32.AttachThreadInput(
                        ctypes.c_uint(fg_thread), ctypes.c_uint(my_thread), False
                    )
                except Exception:
                    pass

        return get_foreground_window() == hwnd
    except Exception:
        return False


def launch_program(exe_path: str) -> bool:
    exe_path = (exe_path or "").strip()
    if not exe_path or not os.path.exists(exe_path):
        return False
    try:
        creationflags = 0
        if IS_WINDOWS:
            creationflags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        subprocess.Popen([exe_path], creationflags=creationflags, close_fds=True)
        return True
    except Exception:
        return False


def _registry_idea_candidates() -> List[str]:
    """从注册表 App Paths / 卸载信息里找 idea64.exe 的真实路径。"""
    candidates: List[str] = []
    if not IS_WINDOWS:
        return candidates
    try:
        import winreg
    except Exception:
        return candidates

    # 1）App Paths：不少安装器会注册 idea64.exe
    app_paths_subkeys = ["idea64.exe", "idea.exe"]
    for hive, access in (
        (winreg.HKEY_CURRENT_USER, winreg.KEY_READ),
        (winreg.HKEY_LOCAL_MACHINE, winreg.KEY_READ),
        (winreg.HKEY_LOCAL_MACHINE, winreg.KEY_READ | winreg.KEY_WOW64_32KEY),
    ):
        for sub in app_paths_subkeys:
            key_path = r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\\" + sub
            try:
                with winreg.OpenKey(hive, key_path, 0, access) as key:
                    value, _ = winreg.QueryValueEx(key, None)
                    if value:
                        candidates.append(str(value).strip('"'))
            except OSError:
                pass

    # 2）卸载信息里 IntelliJ IDEA 的 InstallLocation
    uninstall_roots = [
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
    ]
    for hive, root in uninstall_roots:
        try:
            with winreg.OpenKey(hive, root) as parent:
                count = winreg.QueryInfoKey(parent)[0]
                for index in range(count):
                    try:
                        sub_name = winreg.EnumKey(parent, index)
                    except OSError:
                        continue
                    if "intellij" not in sub_name.lower():
                        continue
                    try:
                        with winreg.OpenKey(parent, sub_name) as key:
                            install_loc = ""
                            try:
                                install_loc, _ = winreg.QueryValueEx(key, "InstallLocation")
                            except OSError:
                                pass
                            icon = ""
                            try:
                                icon, _ = winreg.QueryValueEx(key, "DisplayIcon")
                            except OSError:
                                pass
                        for raw in (install_loc, icon):
                            raw = str(raw).strip().strip('"').split(",")[0]
                            if raw.lower().endswith("idea64.exe") or raw.lower().endswith("idea.exe"):
                                candidates.append(raw)
                            elif raw and os.path.isdir(raw):
                                candidates.append(os.path.join(raw, "bin", "idea64.exe"))
                    except OSError:
                        continue
        except OSError:
            continue
    return candidates


def find_idea_exe(configured_path: str = "") -> Optional[str]:
    """找到本机可用的 idea64.exe。

    顺序：配置里写的路径（已自动清洗隐形字符）→ 注册表 → JetBrains Toolbox
    → 常见安装目录 → 各盘符浅搜。找不到返回 None。
    非 Windows 平台只校验配置路径本身。
    """
    configured_path = (configured_path or "").strip()
    if configured_path and os.path.exists(configured_path):
        return configured_path

    if not IS_WINDOWS:
        return None

    import glob

    # 允许配置只写到 IDEA 根目录或 bin 目录
    if configured_path:
        guesses = [
            configured_path,
            os.path.join(configured_path, "bin", "idea64.exe"),
            os.path.join(configured_path, "idea64.exe"),
        ]
        for guess in guesses:
            if os.path.isfile(guess):
                return guess

    env = os.environ
    program_files = env.get("ProgramFiles", r"C:\Program Files")
    program_files_x86 = env.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
    local_app = env.get("LOCALAPPDATA", os.path.expanduser(r"~\AppData\Local"))
    home = os.path.expanduser("~")

    # 这些 glob 都是浅模式，不会全盘递归，避免卡顿
    patterns = []

    # 注册表结果
    for candidate in _registry_idea_candidates():
        if candidate and os.path.isfile(candidate):
            return candidate

    # JetBrains Toolbox（用户级安装，注册表未必有）
    patterns.append(os.path.join(local_app, "JetBrains", "Toolbox", "apps",
                                 "IDEA-U", "ch-0", "*", "bin", "idea64.exe"))
    patterns.append(os.path.join(local_app, "JetBrains", "Toolbox", "apps",
                                 "IDEA-C", "ch-0", "*", "bin", "idea64.exe"))
    patterns.append(os.path.join(local_app, "Programs", "IntelliJ IDEA*",
                                 "bin", "idea64.exe"))
    # 常规安装目录：版本号目录
    for base in (program_files, program_files_x86, r"C:\soft", r"C:\Program Files",
                 r"C:\Program Files (x86)", home, r"D:\\", r"D:\Program Files",
                 r"D:\soft", r"D:\JetBrains", r"C:\JetBrains"):
        patterns.append(os.path.join(base, "IntelliJ IDEA*", "bin", "idea64.exe"))
        patterns.append(os.path.join(base, "JetBrains", "IntelliJ IDEA*", "bin", "idea64.exe"))

    for pattern in patterns:
        try:
            matches = glob.glob(pattern)
        except Exception:
            continue
        if matches:
            # 多个版本时选修改时间最新的
            matches.sort(key=lambda p: os.path.getmtime(p), reverse=True)
            return matches[0]

    # 最后兜底：各盘符顶层两级目录浅搜（限制深度，最多看几十个目录）
    try:
        import string
        drives = ["%s:\\" % d for d in string.ascii_uppercase
                  if os.path.exists("%s:\\" % d)]
        for drive in drives[:6]:
            shallow = os.path.join(drive, "*", "IntelliJ IDEA*", "bin", "idea64.exe")
            try:
                matches = glob.glob(shallow)
            except Exception:
                matches = []
            if matches:
                matches.sort(key=lambda p: os.path.getmtime(p), reverse=True)
                return matches[0]
    except Exception:
        pass

    return None


def wait_for_window(keywords: Sequence[str], timeout_sec: float, interval: float = 0.5) -> int:
    deadline = time.time() + max(0.0, timeout_sec)
    while time.time() < deadline:
        hwnd = find_window_by_keywords(keywords)
        if hwnd:
            return hwnd
        time.sleep(interval)
    return find_window_by_keywords(keywords)


def list_visible_windows() -> List[tuple]:
    """列出一批可见窗口，供调试查看标题。"""
    if not IS_WINDOWS:
        return []
    results: List[tuple] = []

    def _callback(hwnd, _extra):
        try:
            if win32gui.IsWindowVisible(hwnd):
                title = win32gui.GetWindowText(hwnd)
                if title:
                    results.append((hwnd, title))
        except Exception:
            return

    win32gui.EnumWindows(_callback, None)
    return results
