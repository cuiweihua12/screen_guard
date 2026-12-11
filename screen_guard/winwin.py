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
