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
