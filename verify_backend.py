"""在真实环境里验证人脸检测后端能否真正工作。

这是给云端打包流程用的硬验证：光"pip 装上了"不代表能跑，
必须真的创建检测器、真的从图片里检出人脸，才算通过。

用法：
    python verify_backend.py <图片路径> [期望最少检出数]

退出码：
    0 = 后端为 mediapipe 且检出人脸数达标
    1 = 后端不是 mediapipe / 创建失败（MediaPipe 没装成或没打进包）
    2 = 检不到人脸（模型或推理链路有问题）
    3 = 用法错误或图片读不到
"""

from __future__ import annotations

import sys

import cv2

from screen_guard.detector import create_detector


def main() -> int:
    if len(sys.argv) < 2:
        print("用法: python verify_backend.py <图片路径> [期望最少检出数]")
        return 3

    path = sys.argv[1]
    expect = int(sys.argv[2]) if len(sys.argv) > 2 else 1

    image = cv2.imread(path)
    if image is None:
        print("读不到图片：%s" % path)
        return 3
    print("测试图：%s  尺寸=%s" % (path, image.shape))

    try:
        detector = create_detector("mediapipe")
    except Exception as exc:  # noqa: BLE001
        print("创建 MediaPipe 检测器失败：%s" % exc)
        return 1

    print("检测后端 = %s" % detector.name)
    if detector.name != "mediapipe":
        print("失败：期望 mediapipe 后端，实际是 %s" % detector.name)
        return 1

    boxes = detector.detect(image)
    print("检出人脸数 = %d" % len(boxes))
    for box in boxes:
        print("   box: x=%d y=%d w=%d h=%d score=%s" % (box.x, box.y, box.w, box.h, box.score))

    try:
        detector.close()
    except Exception:  # noqa: BLE001
        pass

    if len(boxes) < expect:
        print("失败：期望至少 %d 张脸，实际 %d 张" % (expect, len(boxes)))
        return 2

    print("通过：MediaPipe 后端可用且能正确检出人脸")
    return 0


if __name__ == "__main__":
    sys.exit(main())
