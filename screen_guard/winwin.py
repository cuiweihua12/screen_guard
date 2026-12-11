"""Windows 窗口操作封装。

在非 Windows 平台上，这里的所有函数都会安全降级（返回 0 / False），
方便在开发机上看代码逻辑而不至于报错。
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

IS_WINDOWS = sys.platform.startswith("win")

IDEA_PROCESS_NAMES = ("idea64.exe", "idea.exe")

if IS_WINDOWS:
    import ctypes
    from ctypes import wintypes

    import win32api
    import win32con
    import win32gui
    import win32process

    _user32 = ctypes.windll.user32
    _kernel32 = ctypes.windll.kernel32
    _advapi32 = ctypes.windll.advapi32
else:  # pragma: no cover - 非 Windows 分支
    ctypes = None  # type: ignore
    wintypes = None  # type: ignore
    win32api = win32con = win32gui = win32process = None  # type: ignore
    _user32 = _kernel32 = _advapi32 = None


# ---------------------------------------------------------------------------
# 基础数据类型
# ---------------------------------------------------------------------------

@dataclass
class WindowInfo:
    """一个顶层窗口的关键信息。"""

    hwnd: int
    title: str
    pid: int
    exe: str = ""
    iconic: bool = False          # 是否最小化
    foreground: bool = False      # 是否当前前台窗口
    cls: str = ""                 # 窗口类名（如 SunAwtFrame / uem_WindowWaterMark_Wnd）
    ex_style: int = 0             # 扩展样式（判断分层/透明/不可激活窗口）


@dataclass
class ActivateResult:
    ok: bool
    reason: str = ""


# ---------------------------------------------------------------------------
# 透明覆盖层 / 屏幕水印窗口的识别
# ---------------------------------------------------------------------------
# 企业终端管控软件（深信服 UEM / aTrust 等）会在受管进程里注入一个全屏透明的
# "屏幕水印"覆盖窗口，而且它常常**寄宿在目标进程内**（例如 idea64.exe）。于是
# "按进程名找 IDEA 窗口"就会把它当成 IDEA 主窗口切到前台——屏幕却毫无变化，
# 用户看到的现象就是"切了，但什么都没切过去"。
# 下面这些特征用来识别这类窗口，并在打分时重罚、在激活后复核时拒绝。

OVERLAY_CLASS_MARKERS = (
    "watermark", "water_mark", "wndshadow", "screenmark", "screen_mark",
    "uem", "sangfor", "transparentwnd",
)
OVERLAY_TITLE_MARKERS = ("watermark", "water_mark", "uem_", "sangfor")

WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000
GWL_EXSTYLE = -20

# IDEA 真正的顶层框架窗口类名（Java AWT/Swing），不是注入的辅助窗口
MAIN_FRAME_CLASS_MARKERS = ("sunawtframe", "sunawtdialog", "jetbrains", "idea")


def window_class_name(hwnd: int) -> str:
    """窗口类名；取不到返回空串。"""
    if not IS_WINDOWS or not hwnd:
        return ""
    try:
        return win32gui.GetClassName(hwnd) or ""
    except Exception:
        return ""


def window_ex_style(hwnd: int) -> int:
    """窗口扩展样式（GWL_EXSTYLE）；取不到返回 0。"""
    if not IS_WINDOWS or not hwnd:
        return 0
    try:
        return int(_user32.GetWindowLongW(int(hwnd), GWL_EXSTYLE)) & 0xFFFFFFFF
    except Exception:
        return 0


def is_main_frame_class(cls: str) -> bool:
    """类名是否像 IDEA 的真实顶层窗口（而不是注入的辅助窗口）。"""
    lowered = (cls or "").lower()
    return any(marker in lowered for marker in MAIN_FRAME_CLASS_MARKERS)


def is_overlay_window(win: "WindowInfo", extra_keywords: Sequence[str] = ()) -> bool:
    """判断窗口是否是透明覆盖层 / 屏幕水印 / 不可激活的辅助窗口。

    命中任一即为 True：
      1) 类名或标题含"水印/管控软件"特征词（水印窗口的标题常常就是类名）；
      2) 置了 WS_EX_NOACTIVATE：程序化激活它的请求会被系统直接忽略；
      3) 同时置了 WS_EX_LAYERED + WS_EX_TRANSPARENT：鼠标可穿透的透明层；
      4) 置了 WS_EX_TOOLWINDOW：不在任务栏的浮动工具窗，不是主界面；
      5) 命中 config.json 里 action.exclude_title_keywords 自定义的词。
    """
    cls = (getattr(win, "cls", "") or "").lower()
    title = (getattr(win, "title", "") or "").lower()
    if any(marker in cls for marker in OVERLAY_CLASS_MARKERS):
        return True
    if any(marker in title for marker in OVERLAY_TITLE_MARKERS):
        return True
    for keyword in extra_keywords or ():
        keyword = str(keyword or "").strip().lower()
        if keyword and (keyword in cls or keyword in title):
            return True
    ex_style = int(getattr(win, "ex_style", 0) or 0)
    if ex_style & WS_EX_NOACTIVATE:
        return True
    if (ex_style & WS_EX_LAYERED) and (ex_style & WS_EX_TRANSPARENT):
        return True
    if ex_style & WS_EX_TOOLWINDOW:
        return True
    return False


def is_overlay_hwnd(hwnd: int) -> bool:
    """按句柄判断是否是透明覆盖层窗口。"""
    if not IS_WINDOWS or not hwnd:
        return False
    probe = WindowInfo(
        hwnd=int(hwnd),
        title=get_window_title(int(hwnd)),
        pid=_window_pid(int(hwnd)),
        cls=window_class_name(int(hwnd)),
        ex_style=window_ex_style(int(hwnd)),
    )
    return is_overlay_window(probe)


# ---------------------------------------------------------------------------
# 进程快照（Toolhelp32）：拿 PID -> 进程名。低权限进程也能看到高权限进程名。
# ---------------------------------------------------------------------------

if IS_WINDOWS:

    class _PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD),
            ("cntUsage", wintypes.DWORD),
            ("th32ProcessID", wintypes.DWORD),
            ("th32DefaultHeapID", ctypes.POINTER(ctypes.c_ulong)),
            ("th32ModuleID", wintypes.DWORD),
            ("cntThreads", wintypes.DWORD),
            ("th32ParentProcessID", wintypes.DWORD),
            ("pcPriClassBase", ctypes.c_long),
            ("dwFlags", wintypes.DWORD),
            ("szExeFile", ctypes.c_wchar * 260),
        ]


def snapshot_processes() -> Dict[int, str]:
    """返回 {pid: 进程映像名}，如 {1234: 'idea64.exe'}。

    用 Toolhelp32 快照而不是 tasklist 命令：不需要弹黑窗，
    且普通权限就能读到高权限进程的名字（只是读不到完整路径）。
    """
    if not IS_WINDOWS:
        return {}
    TH32CS_SNAPPROCESS = 0x00000002
    try:
        snap = _kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
        if not snap or snap == ctypes.c_void_p(-1).value:
            return {}
        entry = _PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(_PROCESSENTRY32W)
        result: Dict[int, str] = {}
        if _kernel32.Process32FirstW(snap, ctypes.byref(entry)):
            while True:
                result[int(entry.th32ProcessID)] = entry.szExeFile
                if not _kernel32.Process32NextW(snap, ctypes.byref(entry)):
                    break
        _kernel32.CloseHandle(snap)
        return result
    except Exception:
        return {}


def find_idea_processes() -> Dict[int, str]:
    """返回正在运行的 IDEA 主进程 {pid: exe名}。"""
    return {
        pid: name
        for pid, name in snapshot_processes().items()
        if name.lower() in IDEA_PROCESS_NAMES
    }


# ---------------------------------------------------------------------------
# 权限判断
# ---------------------------------------------------------------------------

def current_is_elevated() -> Optional[bool]:
    """当前进程是否以管理员权限运行；查不到返回 None。"""
    if not IS_WINDOWS:
        return None
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return None


def process_is_elevated(pid: int) -> Optional[bool]:
    """指定进程是否以管理员权限运行；查不到（权限不足/进程已退出）返回 None。"""
    if not IS_WINDOWS or not pid:
        return None
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    TOKEN_QUERY = 0x0008
    TokenElevation = 20
    try:
        handle = _kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
        if not handle:
            return None
        try:
            token = wintypes.HANDLE()
            if not _advapi32.OpenProcessToken(handle, TOKEN_QUERY, ctypes.byref(token)):
                return None
            try:
                elevation = wintypes.DWORD()
                returned = wintypes.DWORD()
                ok = _advapi32.GetTokenInformation(
                    token,
                    TokenElevation,
                    ctypes.byref(elevation),
                    ctypes.sizeof(elevation),
                    ctypes.byref(returned),
                )
                return bool(elevation.value) if ok else None
            finally:
                _kernel32.CloseHandle(token)
        finally:
            _kernel32.CloseHandle(handle)
    except Exception:
        return None


# ---------------------------------------------------------------------------
# 窗口枚举与匹配
# ---------------------------------------------------------------------------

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


def _window_pid(hwnd: int) -> int:
    try:
        _tid, pid = win32process.GetWindowThreadProcessId(hwnd)
        return int(pid)
    except Exception:
        return 0


def enumerate_windows(include_hidden: bool = False) -> List[WindowInfo]:
    """枚举顶层窗口。默认只含系统认为"可见"的（最小化也算可见）。

    include_hidden=True 时连 SW_HIDE / 位于其它虚拟桌面的窗口也列出，
    专门用于诊断"IDEA 在跑却找不到窗口"的情况。
    """
    if not IS_WINDOWS:
        return []
    procs = snapshot_processes()
    foreground = get_foreground_window()
    results: List[WindowInfo] = []

    def _callback(hwnd, _extra):
        try:
            if not include_hidden and not win32gui.IsWindowVisible(hwnd):
                return
            title = win32gui.GetWindowText(hwnd)
            if not include_hidden and not title:
                return
            pid = _window_pid(hwnd)
            results.append(
                WindowInfo(
                    hwnd=int(hwnd),
                    title=title or "",
                    pid=pid,
                    exe=procs.get(pid, ""),
                    iconic=bool(win32gui.IsIconic(hwnd)),
                    foreground=(int(hwnd) == foreground),
                    cls=window_class_name(hwnd),
                    ex_style=window_ex_style(hwnd),
                )
            )
        except Exception:
            return

    try:
        win32gui.EnumWindows(_callback, None)
    except Exception:
        return []
    return results


def _match_idea_window(
    windows: Sequence[WindowInfo],
    keywords: Sequence[str],
    exclude_keywords: Sequence[str] = (),
) -> Optional[WindowInfo]:
    """从窗口列表里挑出最该切到前台的 IDEA 窗口。

    两条命中通道，任一即可：
      A. 窗口所属进程名是 idea64.exe / idea.exe（最可靠，标题怎么变都能命中）；
      B. 窗口标题包含配置的关键字（兜底其它发行版/改名场景）。

    打分（越高越优先）：
      +100 进程命中；+20 标题命中；+40 非最小化；
      +60 类名像真实主窗口（SunAwtFrame 等）；+5 有标题；
      -1000 已经是前台窗口（本来就在前台，没必要再"切"一次）；
      -500  透明覆盖层 / 屏幕水印。

    最后那条重罚是关键：企业管控软件的屏幕水印窗口常常**寄宿在 idea64.exe
    进程里**，光看进程名它会命中；若不给它重罚，它会凭"进程命中(+100) +
    非最小化(+40) = 140"压过"最小化中的真实窗口(100+20+0=120)"，
    于是切到一个透明层上，屏幕上什么变化都没有——这就是"切了却没切过去"的根因。
    """
    kws = [k.lower() for k in keywords if k] or ["intellij idea"]
    best: Optional[WindowInfo] = None
    best_score = -(10 ** 9)

    for win in windows:
        is_idea_proc = win.exe.lower() in IDEA_PROCESS_NAMES
        title_hit = any(k in win.title.lower() for k in kws)
        if not is_idea_proc and not title_hit:
            continue
        score = 0
        if is_idea_proc:
            score += 100
        if title_hit:
            score += 20
        if not win.iconic:
            score += 40
        if is_main_frame_class(win.cls):
            score += 60
        if win.title:
            score += 5
        if win.foreground:
            score -= 1000
        if is_overlay_window(win, exclude_keywords):
            score -= 500
        if score > best_score:
            best_score = score
            best = win
    return best


def find_idea_window(
    keywords: Sequence[str],
    exclude_keywords: Sequence[str] = (),
) -> Optional[WindowInfo]:
    """在可见窗口（含最小化）中找 IDEA 主窗口。"""
    if not IS_WINDOWS:
        return None
    return _match_idea_window(
        enumerate_windows(include_hidden=False), keywords, exclude_keywords)


def find_idea_window_anywhere(
    keywords: Sequence[str],
    exclude_keywords: Sequence[str] = (),
) -> Optional[WindowInfo]:
    """连隐藏窗口/其它虚拟桌面一起找，仅用于诊断与最后一搏。"""
    if not IS_WINDOWS:
        return None
    return _match_idea_window(
        enumerate_windows(include_hidden=True), keywords, exclude_keywords)


def find_window_by_keywords(keywords: Sequence[str]) -> int:
    """旧接口：按标题关键字找窗口句柄，找不到返回 0。"""
    win = find_idea_window(keywords)
    return win.hwnd if win else 0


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


# ---------------------------------------------------------------------------
# 前台激活
# ---------------------------------------------------------------------------

def force_foreground(hwnd: int) -> ActivateResult:
    """把窗口拉到前台并抢到焦点。

    Windows 默认不允许后台进程抢焦点（前台锁定），权限不一致时还有 UIPI
    拦截。这里按经验把能用的手段依次上：
      1) 最小化的先还原；
      2) 短暂置顶再取消置顶（topmost 闪提）；
      3) 模拟一次 Alt，让系统认为"用户在交互"，临时放开前台权限；
      4) AttachThreadInput 把本线程挂到当前前台线程的输入队列，
         使 SetForegroundWindow 合法化，再 BringWindowToTop + SetForegroundWindow。
    最后校验前台是否真的变了；没变就把最可能的原因带回去给上层提示。
    """
    if not IS_WINDOWS or not hwnd:
        return ActivateResult(False, "非 Windows 环境")
    try:
        # 1) 还原最小化
        if win32gui.IsIconic(hwnd):
            try:
                win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
                time.sleep(0.08)
            except Exception:
                pass

        # 2) topmost 闪提（不激活，只把窗口拍到 Z 序顶部）
        try:
            HWND_TOPMOST = -1
            HWND_NOTOPMOST = -2
            SWP_NOMOVE = 0x0002
            SWP_NOSIZE = 0x0001
            SWP_NOACTIVATE = 0x0010
            _user32.SetWindowPos(
                hwnd, HWND_TOPMOST, 0, 0, 0, 0,
                SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE,
            )
            _user32.SetWindowPos(
                hwnd, HWND_NOTOPMOST, 0, 0, 0, 0,
                SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE,
            )
        except Exception:
            pass

        # 3) 模拟 Alt 解除前台锁定
        try:
            win32api.keybd_event(win32con.VK_MENU, 0, 0, 0)
            win32api.keybd_event(win32con.VK_MENU, 0, win32con.KEYEVENTF_KEYUP, 0)
        except Exception:
            pass

        # 4) 挂接前台线程输入队列
        foreground = win32gui.GetForegroundWindow()
        fg_thread = win32process.GetWindowThreadProcessId(foreground)[0] if foreground else 0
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
            try:
                win32gui.BringWindowToTop(hwnd)
            except Exception:
                pass
            try:
                win32gui.ShowWindow(hwnd, win32con.SW_SHOW)
            except Exception:
                pass
            try:
                win32gui.SetForegroundWindow(hwnd)
            except Exception as exc:
                return ActivateResult(False, "SetForegroundWindow 被拒：%s" % exc)
            try:
                win32gui.SetActiveWindow(hwnd)
            except Exception:
                pass
        finally:
            if attached:
                try:
                    _user32.AttachThreadInput(
                        ctypes.c_uint(fg_thread), ctypes.c_uint(my_thread), False
                    )
                except Exception:
                    pass

        time.sleep(0.12)
        if get_foreground_window() == hwnd:
            return ActivateResult(True)

        # 没切成功：分析最可能的原因
        pid = _window_pid(hwnd)
        target_elev = process_is_elevated(pid)
        self_elev = current_is_elevated()
        if target_elev is True and self_elev is False:
            return ActivateResult(
                False,
                "IDEA 以管理员身份运行而本程序没有，系统只允许任务栏闪烁；"
                "请右键以管理员身份运行 screen_guard",
            )
        return ActivateResult(
            False,
            "系统拒绝了前台切换（前台锁定）；可尝试以管理员身份运行本程序",
        )
    except Exception as exc:
        return ActivateResult(False, "激活窗口时异常：%s" % exc)


def check_foreground(hwnd: int) -> Tuple[bool, str]:
    """复核"目标窗口是否真的到了前台，且是个可用窗口"。

    返回 (是否通过, 未通过的原因)。除了比对前台句柄，还要拒绝透明覆盖层：
    企业屏幕水印窗口被激活时，前台句柄确实变成了它，可屏幕上看不到任何变化，
    于是出现"日志说切成功了、用户却觉得没切"的错位，所以这里必须再确认一次。
    """
    if not IS_WINDOWS or not hwnd:
        return False, "非 Windows 环境，无法复核前台窗口"
    if get_foreground_window() != int(hwnd):
        return False, "前台窗口不是目标窗口（可能被系统或其它程序抢走了焦点）"
    probe = WindowInfo(
        hwnd=int(hwnd),
        title=get_window_title(int(hwnd)),
        pid=_window_pid(int(hwnd)),
        cls=window_class_name(int(hwnd)),
        ex_style=window_ex_style(int(hwnd)),
        foreground=True,
    )
    if is_overlay_window(probe):
        return False, "目标窗口是透明覆盖层/屏幕水印（类名 %s），切它屏幕上不会有任何变化" % (
            probe.cls or "?")
    return True, ""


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


def wait_for_idea_window(
    keywords: Sequence[str],
    timeout_sec: float,
    exclude_keywords: Sequence[str] = (),
    interval: float = 0.5,
) -> Optional[WindowInfo]:
    """轮询等待 IDEA 窗口出现（冷启动时用）。"""
    deadline = time.time() + max(0.0, timeout_sec)
    while time.time() < deadline:
        win = find_idea_window(keywords, exclude_keywords)
        if win is not None:
            return win
        time.sleep(interval)
    return find_idea_window(keywords, exclude_keywords)


def list_visible_windows() -> List[Tuple[int, str]]:
    """旧接口：列出可见窗口 (hwnd, 标题)。"""
    return [(w.hwnd, w.title) for w in enumerate_windows(include_hidden=False)]
