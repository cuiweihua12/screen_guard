"""判定逻辑自测：不需要摄像头，也不需要 Windows。

运行：python test_decision.py
"""

from screen_guard.decision import DecisionParams, Event, GuardStateMachine


def test_trigger_after_stable_frames():
    sm = GuardStateMachine(DecisionParams(min_faces=1, trigger_frames=3, clear_frames=2, cooldown_sec=1.0))
    events = [sm.update(faces, index * 0.2) for index, faces in enumerate([0, 1, 1, 1, 1])]
    assert events[1] == Event.NONE
    assert events[2] == Event.NONE
    assert events[3] == Event.ENTER_ALERT
    assert sm.alert is True


def test_clear_after_absent_frames():
    sm = GuardStateMachine(DecisionParams(min_faces=1, trigger_frames=1, clear_frames=3, cooldown_sec=1.0))
    assert sm.update(1, 0.0) == Event.ENTER_ALERT
    assert sm.update(0, 0.2) == Event.NONE
    assert sm.update(0, 0.4) == Event.NONE
    assert sm.update(0, 0.6) == Event.EXIT_ALERT
    assert sm.alert is False


def test_single_frame_noise_does_not_trigger():
    sm = GuardStateMachine(DecisionParams(min_faces=1, trigger_frames=3, clear_frames=3, cooldown_sec=0.0))
    for index, faces in enumerate([1, 0, 1, 0, 1, 0]):
        sm.update(faces, index * 0.2)
    assert sm.alert is False


def test_cooldown_blocks_immediate_retrigger():
    sm = GuardStateMachine(DecisionParams(min_faces=1, trigger_frames=1, clear_frames=1, cooldown_sec=5.0))
    assert sm.update(1, 0.0) == Event.ENTER_ALERT
    assert sm.update(0, 0.1) == Event.EXIT_ALERT
    assert sm.update(1, 0.2) == Event.NONE
    assert sm.alert is False
    assert sm.update(1, 5.2) == Event.ENTER_ALERT


# ---------------------------------------------------------------------------
# 秒级阈值（trigger_sec / clear_sec）
# ---------------------------------------------------------------------------

def test_trigger_after_stable_sec():
    """按秒触发：3 fps 下 0.6 秒 = 第 3 帧（t=0.667）才触发。"""
    sm = GuardStateMachine(DecisionParams(min_faces=2, trigger_sec=0.6, clear_sec=2.5, cooldown_sec=6.0))
    assert sm.update(2, 0.0) == Event.NONE
    assert sm.update(2, 0.333) == Event.NONE
    assert sm.update(2, 0.667) == Event.ENTER_ALERT


def test_clear_after_absent_sec():
    """按秒解除：人脸消失满 2.5 秒才解除，而不是丢几帧就解除。"""
    sm = GuardStateMachine(DecisionParams(
        min_faces=2, trigger_sec=0.0, trigger_frames=1, clear_sec=2.5, cooldown_sec=0.0))
    assert sm.update(2, 0.0) == Event.ENTER_ALERT
    assert sm.update(0, 0.333) == Event.NONE
    assert sm.update(0, 1.0) == Event.NONE
    assert sm.update(0, 2.0) == Event.NONE
    assert sm.update(0, 2.833) == Event.EXIT_ALERT
    assert sm.alert is False


def test_brief_face_loss_does_not_clear():
    """喝水、遮一只眼这类约 1 秒的瞬时丢脸，不应解除告警（本次改动的核心诉求）。"""
    sm = GuardStateMachine(DecisionParams(
        min_faces=2, trigger_sec=0.0, trigger_frames=1, clear_sec=2.5, cooldown_sec=0.0))
    assert sm.update(2, 0.0) == Event.ENTER_ALERT
    for moment in (0.333, 0.667, 1.0):
        assert sm.update(0, moment) == Event.NONE
    assert sm.update(2, 1.333) == Event.NONE   # 脸又回来了
    assert sm.alert is True


def test_sec_overrides_frames():
    """sec > 0 时必须忽略 frames，避免两套阈值互相打架。"""
    sm = GuardStateMachine(DecisionParams(
        min_faces=1, trigger_sec=1.0, trigger_frames=1, clear_sec=3.0, clear_frames=1, cooldown_sec=0.0))
    assert sm.update(1, 0.0) == Event.NONE      # frames=1 本应立即触发，但 sec 优先
    assert sm.update(1, 0.5) == Event.NONE
    assert sm.update(1, 1.0) == Event.ENTER_ALERT
    assert sm.update(0, 1.5) == Event.NONE      # clear_frames=1 本应解除，但 clear_sec=3.0 优先
    assert sm.update(0, 4.6) == Event.EXIT_ALERT


def test_params_from_dict_ignores_unknown_keys():
    from screen_guard.decision import params_from_dict

    params = params_from_dict({"min_faces": 2, "clear_sec": 2.5, "typo_key": 123})
    assert params.min_faces == 2
    assert params.clear_sec == 2.5


# ---------------------------------------------------------------------------
# 透明覆盖层（企业屏幕水印）识别与选窗
# ---------------------------------------------------------------------------

def test_overlay_window_detection():
    from screen_guard.winwin import WindowInfo, is_main_frame_class, is_overlay_window

    watermark = WindowInfo(hwnd=1, title="uem_WindowWaterMark_Wnd", pid=100, exe="idea64.exe")
    real = WindowInfo(hwnd=2, title="screen_guard - IntelliJ IDEA", pid=100,
                      exe="idea64.exe", cls="SunAwtFrame")
    assert is_overlay_window(watermark) is True
    assert is_overlay_window(real) is False
    assert is_main_frame_class(real.cls) is True
    # 分层（LAYERED）+ 鼠标穿透（TRANSPARENT）的覆盖层
    layered = WindowInfo(hwnd=3, title="overlay", pid=100, exe="idea64.exe",
                         ex_style=0x00080000 | 0x00000020)
    assert is_overlay_window(layered) is True


def test_match_idea_window_prefers_real_frame_over_watermark():
    """核心回归：水印层凭"进程命中+非最小化"会压过最小化的真实窗口（历史 bug）。"""
    from screen_guard.winwin import WindowInfo, _match_idea_window

    watermark = WindowInfo(hwnd=1, title="uem_WindowWaterMark_Wnd", pid=100, exe="idea64.exe")
    real_minimized = WindowInfo(hwnd=2, title="项目 - IntelliJ IDEA", pid=100,
                                exe="idea64.exe", cls="SunAwtFrame", iconic=True)
    chosen = _match_idea_window(
        [watermark, real_minimized], ["IntelliJ IDEA"], ["watermark", "uem_"])
    assert chosen is not None
    assert chosen.hwnd == 2


def test_filter_boxes():
    from screen_guard.detector import FaceBox, filter_boxes

    boxes = [FaceBox(0, 0, 200, 200), FaceBox(300, 300, 20, 20)]
    kept = filter_boxes(boxes, 640, 480, region=(0.0, 0.0, 1.0, 0.6), min_face_width_ratio=0.08)
    assert len(kept) == 1
    assert kept[0].w == 200


def main():
    tests = [
        value
        for name, value in sorted(globals().items())
        if name.startswith("test_") and callable(value)
    ]
    failed = 0
    for func in tests:
        try:
            func()
            print("[PASS] %s" % func.__name__)
        except AssertionError as exc:
            failed += 1
            print("[FAIL] %s: %s" % (func.__name__, exc))
    print("\n通过 %d / %d" % (len(tests) - failed, len(tests)))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
