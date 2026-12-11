"""主程序：摄像头监控 → 判定 → 切换窗口。

运行方式：
    python -m screen_guard             正常监控
    python -m screen_guard --preview   开摄像头预览，方便调参
    python -m screen_guard --simulate  不接摄像头，只演示判定逻辑
"""

from __future__ import annotations

import argparse
import logging
import math
import os
import queue
import sys
import threading
import time
from typing import Callable, List, Optional, Sequence

from . import winwin
from .config import app_dir, default_config_path, load_config
from .decision import Event, GuardStateMachine, params_from_dict
from .detector import create_detector, filter_boxes

LOG = logging.getLogger("screen_guard")


class ScreenGuard:
    def __init__(self, config, simulate_faces: Optional[Sequence[int]] = None):
        self.config = config
        self.camera_cfg = config["camera"]
        self.detector_cfg = config["detector"]
        self.action_cfg = config["action"]
        self.runtime_cfg = config["runtime"]
        self.sm = GuardStateMachine(params_from_dict(config.get("decision")))
        self.detector = None
        self.simulate_faces = list(simulate_faces) if simulate_faces is not None else None
        self._stop = threading.Event()
        self._action_lock = threading.Lock()
        self._prev_hwnd = 0
        # 动作队列必须在任何线程启动前就建好，否则 worker 第一次 get() 就会抛
        # AttributeError（历史版本曾因此一触发就崩）。
        self._action_queue: "queue.Queue" = queue.Queue()
        self._action_worker: Optional[threading.Thread] = None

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

    # ---------------- 事件处理（单线程动作队列） ----------------
    def _start_action_worker(self) -> None:
        # 幂等：队列已在 __init__ 建好，线程只启动一次，重复调用不另开线程。
        if self._action_worker is not None and self._action_worker.is_alive():
            return
        thread = threading.Thread(target=self._action_worker_loop, daemon=True)
        self._action_worker = thread
        thread.start()

    def _stop_action_worker(self) -> None:
        if self._action_worker is None:
            return
        self._action_queue.put(None)
        self._action_worker.join(timeout=2.0)
        self._action_worker = None

    def _action_worker_loop(self) -> None:
        while not self._stop.is_set():
            try:
                # 用超时轮询而不是阻塞 get()，保证退出时线程能及时结束。
                task = self._action_queue.get(timeout=0.5)
            except queue.Empty:
                continue
            if task is None:
                self._action_queue.task_done()
                return
            try:
                task()
            except Exception as exc:  # noqa: BLE001 动作线程不能崩
                LOG.warning("执行窗口动作时出错：%s", exc, exc_info=True)
            finally:
                self._action_queue.task_done()

    def _handle_event(self, event: Event) -> None:
        if event == Event.ENTER_ALERT:
            LOG.warning("检测到有人在看屏幕 → 切到工作模式")
            self._action_queue.put(self._activate_idea)
        elif event == Event.EXIT_ALERT:
            LOG.info("视线离开屏幕 → 解除工作模式")
            self._action_queue.put(self._restore_original)

    def _idea_keywords(self):
        return self.action_cfg.get("idea_title_keywords", ["IntelliJ IDEA"])

    def _exclude_keywords(self):
        return self.action_cfg.get("exclude_title_keywords", [])

    def _find_idea_window(self):
        keywords = self._idea_keywords()
        exclude = self._exclude_keywords()
        win = winwin.find_idea_window(keywords, exclude)
        if win is not None:
            return win
        # 可见窗口里没有，再连隐藏窗口/其它虚拟桌面找一次
        return winwin.find_idea_window_anywhere(keywords, exclude)

    def _activate_idea(self) -> None:
        keywords = self._idea_keywords()
        exclude = self._exclude_keywords()
        timeout = float(self.action_cfg.get("launch_timeout_sec", 25))

        # 1) 已有 IDEA 窗口（含最小化）→ 直接激活，绝不重复启动 exe。
        win = self._find_idea_window()

        # 2) 没找到窗口，但 idea64.exe 进程在跑：窗口可能在别的虚拟桌面，
        #    或程序权限不够枚举不到。再启动 exe 只会让任务栏闪，直接报原因。
        running = winwin.find_idea_processes()

        if win is None and not running:
            # 3) 进程也不在：才真正启动一次 IDEA
            configured = self.action_cfg.get("idea_exe", "")
            exe = winwin.find_idea_exe(configured)
            if exe:
                if os.path.normcase(os.path.abspath(exe)) != os.path.normcase(
                        os.path.abspath(configured)):
                    LOG.info("配置路径不可用，已自动找到 IDEA：%s", exe)
                LOG.info("IDEA 未运行，正在启动：%s", exe)
                if winwin.launch_program(exe):
                    win = winwin.wait_for_idea_window(keywords, timeout, exclude)
            else:
                LOG.warning(
                    "没找到 idea64.exe（配置的路径也不存在：%s）。"
                    "请先手动打开一次 IDEA，或用 --diag 排查",
                    configured or "（空）",
                )

        if win is None:
            if running:
                pids = ", ".join(
                    "pid=%s(%s)" % (pid, name) for pid, name in list(running.items())[:3]
                )
                LOG.warning(
                    "IDEA 正在运行（%s）但枚举不到它的窗口，无法自动切前台。"
                    "常见原因：① IDEA 以管理员身份运行、本程序没有；"
                    "② 窗口在其它虚拟桌面。先跑 screen_guard.exe --diag 确认",
                    pids,
                )
            else:
                LOG.warning("启动后仍没找到 IDEA 窗口，请运行 screen_guard.exe --diag 排查")
            return

        # 4) 先激活 IDEA，成功后才最小化当前窗口（失败就不动用户窗口）
        prev = winwin.get_foreground_window()
        result = winwin.force_foreground(win.hwnd)
        if not result.ok:
            LOG.warning("没能把 IDEA 切到前台：%s", result.reason)
            return

        # 5) 复核：切到前台的必须真的是可用的 IDEA 主窗口。
        #    历史 bug：企业屏幕水印层（透明覆盖窗口）寄宿在 idea64.exe 进程里，
        #    凭"进程命中"被选中，切过去屏幕上毫无变化，看着就是"没切成功"。
        confirmed, reason = winwin.check_foreground(win.hwnd)
        if not confirmed:
            LOG.warning(
                "切到的窗口不是可用的 IDEA 主窗口：%s（标题=%s，类名=%s）。"
                "已跳过本次切换，不动你当前的窗口",
                reason, win.title or "(无标题)", win.cls or "?",
            )
            return

        self._prev_hwnd = prev
        if self.action_cfg.get("minimize_original") and self._prev_hwnd \
                and self._prev_hwnd != win.hwnd \
                and not winwin.is_overlay_hwnd(self._prev_hwnd):
            winwin.minimize_window(self._prev_hwnd)
        LOG.info("已切到 IntelliJ IDEA：%s（类名 %s）",
                 win.title or "(无标题窗口)", win.cls or "?")

    def _restore_original(self) -> None:
        if not self.action_cfg.get("restore_on_clear") or not self._prev_hwnd:
            self._prev_hwnd = 0
            return
        # 原窗口若是透明覆盖层，恢复它没有意义（屏幕上看不到任何变化）
        if winwin.is_overlay_hwnd(self._prev_hwnd):
            self._prev_hwnd = 0
            return
        result = winwin.force_foreground(self._prev_hwnd)
        if result.ok:
            LOG.info("已恢复原窗口：%s", winwin.get_window_title(self._prev_hwnd))
        else:
            LOG.info("未恢复原窗口：%s", result.reason)
        self._prev_hwnd = 0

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
        self._start_action_worker()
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
            self._stop.set()
            cap.release()
            if self.detector:
                self.detector.close()
            self._stop_action_worker()
            if self.runtime_cfg.get("show_preview"):
                try:
                    cv2.destroyAllWindows()
                except Exception:
                    pass
        return 0

    def _run_simulated(self) -> int:
        sequence = list(self.simulate_faces) if self.simulate_faces else self._simulate_sequence()
        step = 0.25
        LOG.info("模拟模式：不接摄像头、不操作窗口，只演示判定逻辑")
        for index, faces in enumerate(sequence):
            event = self.sm.update(faces, index * step)
            LOG.info("t=%5.2fs  人脸数=%d  状态=%-5s  %s",
                     index * step, faces, self.sm.state, event.value)
        LOG.info("模拟结束")
        return 0

    def _simulate_sequence(self):
        """按当前阈值自动生成模拟序列。

        顺序：安全 → 连续命中（触发）→ 短暂丢失（喝水/遮眼级别，**不应**解除）→ 彻底离开（解除）。
        各段帧数由 trigger_sec / clear_sec 算出（按帧配置时退回 trigger_frames / clear_frames），
        所以无论 min_faces 配成 1 还是 2，--simulate 都能完整走一遍"触发 → 解除"，
        在没有摄像头的环境里也能自检判定逻辑。
        """
        params = self.sm.params
        step = 0.25            # 模拟帧间隔（秒），等价 4 fps
        faces_on = max(1, int(params.min_faces))

        def frames_for(seconds: float) -> int:
            return max(2, int(math.ceil(max(0.0, float(seconds)) / step)) + 2)

        trigger_span = max(float(params.trigger_sec or 0.0),
                           float(params.trigger_frames or 0) * step)
        clear_span = max(float(params.clear_sec or 0.0),
                         float(params.clear_frames or 0) * step)

        sequence = [0] * 3                                 # 开局安全
        sequence += [faces_on] * frames_for(trigger_span)   # 连续命中 → 触发
        sequence += [0] * 2                                 # 约 0.5 秒瞬时丢失，不该解除
        sequence += [faces_on] * 2                          # 脸又回来了
        sequence += [0] * frames_for(clear_span)            # 彻底离开 → 解除
        return sequence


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
    _report("MediaPipe 模型", lambda: (
        __import__("screen_guard.detector", fromlist=["find_model_path"]).find_model_path()
        or "未找到（会退回 Haar 后端）"
    ))
    _report("MediaPipe 后端", lambda: __import__(
        "screen_guard.detector", fromlist=["MediaPipeTasksFaceDetector"]
    ).MediaPipeTasksFaceDetector().name)
    _report("窗口操作模块", lambda: "IS_WINDOWS=%s" % winwin.IS_WINDOWS)

    def _snapshot_report() -> str:
        all_procs = winwin.snapshot_processes()
        idea_procs = winwin.find_idea_processes()
        return "共 %d 个进程，IDEA 进程 %d 个" % (len(all_procs), len(idea_procs))

    _report("进程快照", _snapshot_report)
    _report("当前是否管理员", lambda: str(winwin.current_is_elevated()))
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
    parser.add_argument("--diag", action="store_true", help="诊断：为什么切不到 IDEA（进程/窗口/权限）")
    parser.add_argument("--selftest", action="store_true", help="自检：检查依赖与检测器能否正常加载")
    return parser


def run_diagnose(config) -> int:
    """一键排查"检测到了却切不过去"：进程在不在、窗口枚举得到吗、权限一致吗。"""
    keywords = config["action"].get("idea_title_keywords", ["IntelliJ IDEA"])
    configured = str(config["action"].get("idea_exe", ""))
    problems = 0

    _safe_print("======== screen_guard 切换诊断 ========")

    # 1) 本程序权限
    self_elev = winwin.current_is_elevated()
    _safe_print("[本程序] 管理员权限：%s" % self_elev)

    # 2) IDEA 进程
    procs = winwin.find_idea_processes()
    if not procs:
        problems += 1
        _safe_print("[IDEA进程] 没有发现 idea64.exe / idea.exe 在运行")
        found = winwin.find_idea_exe(configured)
        _safe_print("           配置路径：%s" % (configured or "（空）"))
        _safe_print("           自动搜索：%s" % (found or "没找到 idea64.exe"))
    else:
        _safe_print("[IDEA进程] 正在运行：%s" % ", ".join(
            "pid=%s(%s)" % (pid, name) for pid, name in procs.items()))
        # 逐个进程判断权限是否与本程序不一致
        for pid in procs:
            elev = winwin.process_is_elevated(pid)
            if elev is True and self_elev is False:
                problems += 1
                _safe_print("           ⚠ pid=%s 是管理员权限，本程序不是——"
                           "这就是只能闪任务栏、切不到前台的原因。"
                           "请右键 screen_guard.exe → 以管理员身份运行" % pid)

    # 3) 可见窗口匹配
    exclude = config["action"].get("exclude_title_keywords", [])
    visible = winwin.find_idea_window(keywords, exclude)
    anywhere = winwin.find_idea_window_anywhere(keywords, exclude)
    if visible is not None:
        _safe_print("[IDEA窗口] 已找到可切换窗口：%s（类名 %s）" % (
            visible.title or "(无标题)", visible.cls or "?"))
    elif anywhere is not None:
        problems += 1
        _safe_print("[IDEA窗口] 只有隐藏/其它虚拟桌面里才有窗口：%s"
                    "（标题=%s，最小化=%s）" % (
                        anywhere.hwnd, anywhere.title or "(空)", anywhere.iconic))
        _safe_print("           请把 IDEA 窗口挪到当前桌面后再试")
    elif procs:
        problems += 1
        _safe_print("[IDEA窗口] 进程在跑，但枚举不到任何属于它的窗口。"
                    "多为权限不一致（见上），或窗口标题/关键字不匹配")

    # 4) 透明覆盖层（企业屏幕水印）排除情况
    idea_related = [
        w for w in winwin.enumerate_windows(include_hidden=True)
        if "idea" in (w.title or "").lower() or w.exe.lower() in winwin.IDEA_PROCESS_NAMES
    ]
    overlays = [w for w in idea_related if winwin.is_overlay_window(w, exclude)]
    if overlays:
        _safe_print("[覆盖层] 以下 IDEA 进程内的窗口是透明覆盖层/屏幕水印，已自动排除：")
        for w in overlays[:5]:
            _safe_print("             pid=%-6s 类名=%-26s 标题=%s"
                        % (w.pid, (w.cls or "?")[:26], w.title or "(空)"))
        _safe_print("           它常常是企业管控软件注入的水印层，切它屏幕上没有反应，"
                    "排除后才会切到真正的代码窗口")
    else:
        _safe_print("[覆盖层] 未发现 IDEA 进程内的透明覆盖窗口")

    # 5) 标题关键字对照
    _safe_print("[关键字]  当前配置：%s（排除：%s）" % (keywords, exclude or "无"))
    idea_titled = idea_related
    if idea_titled:
        _safe_print("           枚举到的 IDEA 相关窗口：")
        for w in idea_titled[:10]:
            _safe_print("             pid=%-6s exe=%-12s 类名=%-24s 最小化=%-5s 标题=%s"
                        % (w.pid, w.exe or "?", (w.cls or "?")[:24], w.iconic, w.title or "(空)"))
    else:
        _safe_print("[关键字]  没枚举到任何 IDEA 相关窗口（可用 --list-windows 看全部标题）")

    _safe_print("=======================================")
    if problems:
        _safe_print("发现 %d 个问题，按上面的 ⚠ 提示处理" % problems)
    else:
        _safe_print("未发现明显问题，触发时应能正常切换")
    return 0 if not problems else 1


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
        windows = winwin.enumerate_windows(include_hidden=False)
        exclude = config["action"].get("exclude_title_keywords", [])
        for w in windows:
            tag = "  [前台]" if w.foreground else ("  [最小化]" if w.iconic else "")
            if winwin.is_overlay_window(w, exclude):
                tag += "  [覆盖层/水印，已排除]"
            _safe_print("%10d  pid=%-6s %-16s %-26s%s %s" % (
                w.hwnd, w.pid, (w.exe or "?")[:16], (w.cls or "?")[:26], tag, w.title))
        if not windows:
            _safe_print("（未找到窗口，或当前不在 Windows 环境）")
        return 0

    if args.diag:
        return run_diagnose(config)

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
        return guard._run_simulated()
    return guard.run()


if __name__ == "__main__":
    sys.exit(main())
