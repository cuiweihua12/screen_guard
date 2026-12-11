"""打包成 exe 时用的入口脚本。

直接用 `python run_screen_guard.py` 也能运行，等同于 `python -m screen_guard`。
PyInstaller 需要一个顶层脚本作为入口，见 screen_guard.spec。

这个入口额外做了两件事，专为 exe 排查问题：
1) 任何未捕获异常都追加写进 exe 同目录的 screen_guard_crash.log；
2) 如果是双击运行且程序异常结束，暂停等一次按键，避免窗口一闪而过。
"""

import os
import sys
import time
import traceback


def _app_dir() -> str:
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def _write_crash_log(text: str) -> None:
    try:
        path = os.path.join(_app_dir(), "screen_guard_crash.log")
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(text.rstrip() + "\n\n")
    except Exception:
        pass


def _make_output_safe() -> None:
    """让 stdout/stderr 遇到无法编码的字符时替换而不是抛异常。

    打包成 exe 后，控制台编码由系统区域设置决定：中文 Windows 一般是 GBK，
    英文或其它区域可能是 cp1252。程序里有中文提示，编码一旦不匹配，
    print 会直接抛 UnicodeEncodeError 把程序打断。
    """
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except Exception:
            pass


def _run() -> int:
    _make_output_safe()
    _write_crash_log("===== 启动 %s（pid=%d） =====" % (
        time.strftime("%Y-%m-%d %H:%M:%S"), os.getpid()))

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
        print(text)
        _write_crash_log(text)
        code = 1

    if code != 0:
        print("\n程序异常结束，返回码 %d。" % code)
        print("详细信息已写入：%s" % os.path.join(_app_dir(), "screen_guard_crash.log"))
        if interactive:
            try:
                input("按回车键关闭窗口…")
            except Exception:
                time.sleep(15)
        else:
            # 无法交互时也停留一会儿，避免窗口一闪而过看不到报错
            time.sleep(15)
    return code


if __name__ == "__main__":
    sys.exit(_run())
