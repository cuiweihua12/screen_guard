"""主程序：摄像头监控 → 判定 → 切换窗口。

运行方式：
    python -m screen_guard             正常监控
    python -m screen_guard --preview   开摄像头预览，方便调参
    python -m screen_guard --simulate  不接摄像头，只演示判定逻辑
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
import threading
import time
from typing import List, Optional, Sequence

from . import winwin
from .config import app_dir, default_config_path, load_config
from .decision import DecisionParams, Event, GuardStateMachine
from .detector import create_detector, filter_boxes

LOG = logging.getLogger("screen_guard")

# --simulate 默认喂的模拟序列：先安全，再连续出现人脸，再恢复安全
DEFAULT_SIMULATE_SEQUENCE = [0, 0, 0, 1, 1, 1, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0]


class ScreenGuard:
    def __init__(self, config, simulate_faces: Optional[Sequence[int]] = None):
        self.config = config
        self.camera_cfg = config["camera"]
        self.detector_cfg = config["detector"]
        self.action_cfg = config["action"]
        self.runtime_cfg = config["runtime"]
        self.sm = GuardStateMachine(DecisionParams(**config["decision"]))
        self.detector = None
        self.simulate_faces = list(simulate_faces) if simulate_faces is not None else None
        self._stop = threading.Event()
        self._action_lock = threading.Lock()
        self._prev_hwnd = 0

    # ---------------- 摄像头 ----------------
    def _open_camera(self, cv2):
        """打开摄像头：把几种后端和设备号都试一遍。

        Windows 上不同机器可用的后端差别很大（MSMF 经常打不开而 DSHOW 可以），
        只试一种会直接导致"打不开摄像头"并退出。
        """
        index = int(self.camera_cfg.get("index", 0))
        width = float(self.camera_cfg.get("width", 640))
        height = float(self.camera_cfg.get("height", 480))

        backends = []
        for name in ("CAP_DSHOW", "CAP_MSMF"):
            if hasattr(cv2, name):
                backends.append((name, getattr(cv2, name)))
        backends.append(("默认", None))

        indices = [index] + [i for i in (1, 2) if i != index]
        for idx in indices:
            for name, backend in backends:
                cap = None
                try:
                    cap = cv2.VideoCapture(idx) if backend is None else cv2.VideoCapture(idx, backend)
                    if not cap or not cap.isOpened():
                        raise RuntimeError("打不开设备")
                    ok, _frame = cap.read()
                    if not ok:
                        raise RuntimeError("读不到画面")
                    cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
                    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
                    LOG.info("摄像头已打开：index=%s，backend=%s", idx, name)
                    return cap
                except Exception as exc:  # noqa: BLE001
                    LOG.debug("尝试 index=%s backend=%s 失败：%s", idx, name, exc)
                    if cap is not None:
                        try:
                            cap.release()
                        except Exception:
                            pass
        return None

    # ---------------- 预览 ----------------
    def _draw_preview(self, cv2, frame, boxes) -> None:
        for box in boxes:
            cv2.rectangle(frame, (box.x, box.y), (box.right, box.bottom), (0, 0, 255), 2)
        color = (0, 0, 255) if self.sm.alert else (0, 200, 0)
        cv2.putText(
            frame,
            "%s  faces=%d" % (self.sm.state, len(boxes)),
            (10, 30),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.8,
            color,
            2,
        )
        try:
            cv2.imshow("screen_guard", frame)
            cv2.waitKey(1)
        except Exception as exc:  # headless 版 opencv 不带 GUI
            LOG.warning("预览窗口不可用：%s", exc)

    # ---------------- 事件处理 ----------------
    def _handle_event(self, event: Event) -> None:
        if event == Event.ENTER_ALERT:
            LOG.warning("检测到有人在看屏幕 → 切到工作模式")
            threading.Thread(target=self._on_enter_alert, daemon=True).start()
        elif event == Event.EXIT_ALERT:
            LOG.info("视线离开屏幕 → 解除工作模式")
            threading.Thread(target=self._on_exit_alert, daemon=True).start()

    def _on_enter_alert(self) -> None:
        if not self._action_lock.acquire(blocking=False):
            return
        try:
            keywords = self.action_cfg.get("idea_title_keywords", ["IntelliJ IDEA"])
            hwnd = winwin.find_window_by_keywords(keywords)

            if not hwnd:
                configured = self.action_cfg.get("idea_exe", "")
                exe = winwin.find_idea_exe(configured)
                if exe:
                    if os.path.normcase(os.path.abspath(exe)) != os.path.normcase(
                            os.path.abspath(configured)):
                        LOG.info("配置路径不可用，已自动找到 IDEA：%s", exe)
                    LOG.info("正在启动 IntelliJ IDEA…")
                    if winwin.launch_program(exe):
                        hwnd = winwin.wait_for_window(
                            keywords, float(self.action_cfg.get("launch_timeout_sec", 25))
                        )
                else:
                    LOG.warning(
                        "没找到 idea64.exe（配置的路径也不存在：%s）。"
                        "请在本机打开一次 IDEA（窗口在就能直接切换），"
                        "或用 --find-idea 排查路径",
                        configured or "（空）",
                    )

            if hwnd:
                # 只有确定能切到 IDEA 时，才最小化当前窗口，避免启动失败还把原窗口藏掉
                self._prev_hwnd = winwin.get_foreground_window()
                if self.action_cfg.get("minimize_original") and self._prev_hwnd:
                    winwin.minimize_window(self._prev_hwnd)
                winwin.force_foreground(hwnd)
                LOG.info("已切到 IntelliJ IDEA：%s", winwin.get_window_title(hwnd))
            else:
                LOG.warning(
                    "没找到 IntelliJ IDEA 窗口，请检查 config.json 里的 "
                    "idea_exe 和 idea_title_keywords（可用 --list-windows 查看标题）"
                )
        finally:
            self._action_lock.release()

    def _on_exit_alert(self) -> None:
        if not self._action_lock.acquire(blocking=False):
            return
        try:
            if self.action_cfg.get("restore_on_clear") and self._prev_hwnd:
                if winwin.force_foreground(self._prev_hwnd):
                    LOG.info("已恢复原窗口：%s", winwin.get_window_title(self._prev_hwnd))
            self._prev_hwnd = 0
        finally:
            self._action_lock.release()

    # ---------------- 主循环 ----------------
    def run(self) -> int:
        if self.simulate_faces is not None:
            return self._run_simulated()

        try:
            import cv2
        except ImportError:
            LOG.error("未安装 opencv-python，请先运行 pip install -r requirements.txt")
            return 2

        self.detector = create_detector(
            self.detector_cfg.get("backend", "auto"),
            self.detector_cfg.get("haar"),
            self.detector_cfg.get("mediapipe"),
        )
        LOG.info("人脸检测后端：%s", self.detector.name)

        cap = self._open_camera(cv2)
        if cap is None:
            LOG.error("打不开摄像头（index=%s），请确认设备存在且未被其它程序占用",
                      self.camera_cfg.get("index", 0))
            return 3

        for _ in range(int(self.camera_cfg.get("warmup_frames", 5))):
            cap.read()

        fps = float(self.camera_cfg.get("fps", 8.0)) or 8.0
        interval = 1.0 / fps
        LOG.info("开始监控（%.1f fps），按 Ctrl+C 退出", fps)

        try:
            while not self._stop.is_set():
                started = time.time()
                ok, frame = cap.read()
                if not ok:
                    time.sleep(interval)
                    continue

                height, width = frame.shape[:2]
                boxes = self.detector.detect(frame)
                boxes = filter_boxes(
                    boxes,
                    width,
                    height,
                    self.detector_cfg.get("region", [0.0, 0.0, 1.0, 1.0]),
                    float(self.detector_cfg.get("min_face_width_ratio", 0.0)),
                )
                event = self.sm.update(len(boxes), time.time())
                self._handle_event(event)

                if self.runtime_cfg.get("show_preview"):
                    self._draw_preview(cv2, frame, boxes)

                elapsed = time.time() - started
                if elapsed < interval:
                    time.sleep(interval - elapsed)
        except KeyboardInterrupt:
            LOG.info("收到退出信号，停止监控")
        finally:
            cap.release()
            if self.detector:
                self.detector.close()
            if self.runtime_cfg.get("show_preview"):
                try:
                    cv2.destroyAllWindows()
                except Exception:
                    pass
        return 0

    def _run_simulated(self) -> int:
        sequence = list(self.simulate_faces or DEFAULT_SIMULATE_SEQUENCE)
        step = 0.25
        LOG.info("模拟模式：不接摄像头、不操作窗口，只演示判定逻辑")
        for index, faces in enumerate(sequence):
            event = self.sm.update(faces, index * step)
            LOG.info("t=%5.2fs  人脸数=%d  状态=%-5s  %s",
                     index * step, faces, self.sm.state, event.value)
        LOG.info("模拟结束")
        return 0


def _log_file_path() -> str:
    """日志文件路径：优先 exe 同目录，不可写时退回临时目录。"""
    import tempfile

    for base in (app_dir(), tempfile.gettempdir()):
        try:
            path = os.path.join(base, "screen_guard.log")
            with open(path, "a", encoding="utf-8"):
                pass
            return path
        except Exception:
            continue
    return ""


def run_selftest() -> int:
    """自检：逐个导入关键依赖并初始化检测器，全部通过才算成功。

    这个命令不接摄像头、不切窗口，专门用来判断"程序能不能在这台机器上跑起来"。
    """
    ok = True

    def _report(label: str, func) -> None:
        nonlocal ok
        try:
            value = func()
            _safe_print("  [OK]   %s: %s" % (label, value))
        except Exception as exc:  # noqa: BLE001
            ok = False
            _safe_print("  [FAIL] %s: %s" % (label, exc))

    _safe_print("screen_guard 自检")
    _safe_print("  标准输出：encoding=%s errors=%s type=%s" % (
        getattr(sys.stdout, "encoding", "?"),
        getattr(sys.stdout, "errors", "?"),
        type(sys.stdout).__name__))
    _report("Python", lambda: sys.version.split()[0])
    _report("平台", lambda: sys.platform)
    _report("打包运行", lambda: getattr(sys, "frozen", False))
    _report("程序目录", app_dir)
    _report("配置文件", lambda: "%s（%s）" % (
        default_config_path(),
        "存在" if os.path.exists(default_config_path()) else "不存在",
    ))
    _report("numpy", lambda: __import__("numpy").__version__)
    _report("OpenCV", lambda: __import__("cv2").__version__)
    _report("Haar 分类器", lambda: __import__(
        "screen_guard.detector", fromlist=["HaarFaceDetector"]
    ).HaarFaceDetector().name)
    _report("窗口操作模块", lambda: "IS_WINDOWS=%s" % winwin.IS_WINDOWS)
    _report("IDEA 路径", lambda: (
        lambda p: p if p else "未找到（IDEA 已打开时仍可按窗口标题切换）")(
        winwin.find_idea_exe(load_config(default_config_path())["action"].get("idea_exe", ""))
    ))

    _safe_print("自检结果：%s" % ("全部通过" if ok else "存在失败项"))
    return 0 if ok else 1


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="screen_guard",
        description="检测到有人看屏幕时，自动切到 IntelliJ IDEA 工作模式",
    )
    parser.add_argument("--config", default=None, help="配置文件路径，默认用包目录旁的 config.json")
    parser.add_argument("--preview", action="store_true", help="显示摄像头预览窗口，便于调参")
    parser.add_argument("--simulate", action="store_true", help="模拟模式：不接摄像头、不切窗口")
    parser.add_argument("--list-windows", action="store_true", help="列出可见窗口标题，确认 IDEA 关键字")
    parser.add_argument("--find-idea", action="store_true", help="查找本机 idea64.exe 的真实路径")
    parser.add_argument("--selftest", action="store_true", help="自检：检查依赖与检测器能否正常加载")
    return parser


def force_utf8_stdio() -> None:
    """把标准输出/错误改成 UTF-8 且遇到无法编码的字符就替换。

    Windows 上控制台或管道的默认编码常是 cp936 / cp1252 之类，且 stdout 的错误
    处理器是 strict——程序一打印中文就会抛 UnicodeEncodeError 并直接退出，
    表现就是"双击后闪退"。这里先尝试原地重配，没真正生效再用底层 buffer 重新包一层。
    """
    import io

    for name in ("stdout", "stderr"):
        stream = getattr(sys, name, None)
        if stream is None:
            continue
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
        # 原地重配未必生效，确认编码真的是 utf-8，否则用 buffer 重新包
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
    """打印失败也不抛异常；实在不行退化成纯 ASCII 输出。"""
    try:
        print(text)
    except Exception:
        try:
            sys.stdout.write(
                str(text).encode("ascii", "replace").decode("ascii") + "\n"
            )
        except Exception:
            pass


def main(argv: Optional[Sequence[str]] = None) -> int:
    force_utf8_stdio()
    args = build_arg_parser().parse_args(argv)

    cfg_path = args.config or default_config_path()
    cfg_missing = not os.path.exists(cfg_path)
    config = load_config(args.config)

    level_name = str(config["runtime"].get("log_level", "INFO")).upper()
    handlers = [logging.StreamHandler(sys.stdout)]
    log_path = _log_file_path()
    if log_path:
        try:
            handlers.append(logging.FileHandler(log_path, encoding="utf-8"))
        except Exception:
            pass
    logging.basicConfig(
        level=getattr(logging, level_name, logging.INFO),
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%H:%M:%S",
        handlers=handlers,
    )
    LOG.info(
        "screen_guard 启动：Python %s / %s / frozen=%s",
        sys.version.split()[0],
        sys.platform,
        getattr(sys, "frozen", False),
    )

    if cfg_missing:
        LOG.warning(
            "未找到配置文件 %s，已生成一份默认配置；"
            "请把里面的 idea_exe 和 idea_title_keywords 改成你自己机器的值",
            cfg_path,
        )
    else:
        configured_idea = str(config["action"].get("idea_exe", ""))
        resolved_idea = winwin.find_idea_exe(configured_idea)
        if resolved_idea:
            LOG.info("IDEA 路径：%s", resolved_idea)
        else:
            LOG.warning("暂未找到 idea64.exe；触发时若 IDEA 已开着也能直接切窗口，"
                        "否则请用 --find-idea 排查")

    if args.preview:
        config["runtime"]["show_preview"] = True

    if args.selftest:
        return run_selftest()

    if args.list_windows:
        windows = winwin.list_visible_windows()
        for hwnd, title in windows:
            _safe_print("%10d  %s" % (hwnd, title))
        if not windows:
            _safe_print("（未找到窗口，或当前不在 Windows 环境）")
        return 0

    if args.find_idea:
        configured = str(config["action"].get("idea_exe", ""))
        _safe_print("配置里的路径：%s" % (configured or "（空）"))
        _safe_print("配置路径是否存在：%s" % (
            "是" if configured and os.path.exists(configured) else "否"))
        found = winwin.find_idea_exe(configured)
        if found:
            _safe_print("找到 IDEA：%s" % found)
        else:
            _safe_print("没找到 idea64.exe。请确认已安装 IntelliJ IDEA；"
                        "若装在其它盘的自定义目录，把完整路径填进 config.json。")
        return 0 if found else 1

    guard = ScreenGuard(config)
    if args.simulate:
        guard.simulate_faces = DEFAULT_SIMULATE_SEQUENCE
        return guard._run_simulated()
    return guard.run()


if __name__ == "__main__":
    sys.exit(main())
