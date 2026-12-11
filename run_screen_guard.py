"""打包成 exe 时用的入口脚本。

直接用 `python run_screen_guard.py` 也能运行，等同于 `python -m screen_guard`。
PyInstaller 需要一个顶层脚本作为入口，见 screen_guard.spec。

这个入口额外做了几件事，专为 exe 稳定运行与排错：
1) 强制把标准输出/错误设为 UTF-8 且遇到无法编码的字符就替换。
   Windows 上控制台/管道的默认编码常是 cp936、cp1252 之类，且 stdout 的错误
   处理器是 strict，程序一打印中文就会抛 UnicodeEncodeError 并立刻退出，
   表现就是"双击后闪退"。这一步是必需的；
2) 任何未捕获异常都**先**写进 screen_guard_crash.log，再打印，保证即使打印
   本身也失败，日志仍留得下来；
3) 异常结束时暂停一会儿，避免控制台窗口一闪而过看不到报错。
"""

import io
import os
import sys
import time
import traceback


def _app_dir() -> str:
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def _force_utf8_stdio() -> None:
    """把标准输出/错误改成 UTF-8 且容错，中文打印永不因此崩溃。"""
    for name in ("stdout", "stderr"):
        stream = getattr(sys, name, None)
        if stream is None:
            continue
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
        # 原地重配未必生效，确认编码真的是 utf-8，否则用 buffer 重新包一层
        try:
            enc = str(getattr(stream, "encoding", "") or "").replace("-", "").lower()
            if enc != "utf8":
                buffer = getattr(stream, "buffer", None)
                if buffer is not None:
                    setattr(
                        sys,
                        name,
                        io.TextIOWrapper(
                            buffer,
                            encoding="utf-8",
                            errors="replace",
                            line_buffering=True,
                        ),
                    )
        except Exception:
            pass
    if sys.platform.startswith("win"):
        try:
            import ctypes

            ctypes.windll.kernel32.SetConsoleOutputCP(65001)
            ctypes.windll.kernel32.SetConsoleCP(65001)
        except Exception:
            pass


def _safe_print(text: str = "") -> None:
    """打印失败也不抛异常（控制台句柄异常、编码异常等）。"""
    try:
        print(text)
    except Exception:
        try:
            sys.stdout.write(
                str(text).encode("ascii", "replace").decode("ascii") + "\n"
            )
        except Exception:
            pass


def _write_crash_log(text: str) -> None:
    for base in (_app_dir(), None):
        try:
            if base is None:
                import tempfile

                base = tempfile.gettempdir()
            path = os.path.join(base, "screen_guard_crash.log")
            with open(path, "a", encoding="utf-8") as handle:
                handle.write(text.rstrip() + "\n\n")
            return
        except Exception:
            continue


def _run() -> int:
    _force_utf8_stdio()

    _write_crash_log(
        "===== 启动 %s（pid=%d，控制台编码=%s/%s） ====="
        % (
            time.strftime("%Y-%m-%d %H:%M:%S"),
            os.getpid(),
            getattr(sys.stdout, "encoding", "?"),
            getattr(sys.stdout, "errors", "?"),
        )
    )

    try:
        interactive = bool(sys.stdin) and sys.stdin.isatty()
    except Exception:
        interactive = False

    code = 0
    try:
        from screen_guard.app import main as app_main

        code = int(app_main() or 0)
    except SystemExit as exc:
        raw = exc.code
        try:
            code = int(raw or 0)
        except Exception:
            code = 1 if raw else 0
    except BaseException:
        text = "===== 未捕获异常 =====\n" + traceback.format_exc()
        # 先落盘再打印：即使打印失败，日志也已保存
        _write_crash_log(text)
        _safe_print(text)
        code = 1

    if code != 0:
        _write_crash_log("===== 异常结束，返回码 %d =====" % code)
        _safe_print("\n程序异常结束，返回码 %d。" % code)
        _safe_print(
            "详细信息已写入：%s" % os.path.join(_app_dir(), "screen_guard_crash.log")
        )
        if interactive:
            try:
                input("按回车键关闭窗口…")
            except Exception:
                time.sleep(15)
        else:
            time.sleep(15)
    return code


if __name__ == "__main__":
    sys.exit(_run())
