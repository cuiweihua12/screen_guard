"""摄像头帧的人脸检测后端。

提供两种后端：
- HaarFaceDetector：OpenCV 自带的 Haar 级联，零额外模型，装完 opencv 就能用
- MediaPipeFaceDetector：MediaPipe BlazeFace，更快更准，但要求 64 位
  Python 3.9~3.12
create_detector("auto") 会优先用 mediapipe，装不上自动退回 haar。
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple

CASCADE_FILENAME = "haarcascade_frontalface_default.xml"


def find_cascade_path() -> Optional[str]:
    """定位人脸分类器文件。

    打包成 exe 后，只有"随程序一起打进去的自带副本"是可靠的：
    opencv wheel 里的 cv2/data/*.xml 经常收不进 PyInstaller 产物，
    程序就会在加载分类器这一步失败、刚启动即退出。
    这里按 自带副本 -> opencv 包目录 -> exe 解压目录 的顺序逐个探测。
    """
    candidates = [
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", CASCADE_FILENAME),
    ]
    try:
        import cv2

        if getattr(cv2, "data", None) is not None:
            candidates.append(os.path.join(cv2.data.haarcascades, CASCADE_FILENAME))
    except Exception:
        pass
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(os.path.join(meipass, "screen_guard", "data", CASCADE_FILENAME))
        candidates.append(os.path.join(meipass, "cv2", "data", CASCADE_FILENAME))
    for path in candidates:
        if path and os.path.exists(path):
            return path
    return None


@dataclass
class FaceBox:
    x: int
    y: int
    w: int
    h: int
    score: Optional[float] = None

    @property
    def right(self) -> int:
        return self.x + self.w

    @property
    def bottom(self) -> int:
        return self.y + self.h

    def center(self) -> Tuple[float, float]:
        return (self.x + self.w / 2.0, self.y + self.h / 2.0)


class FaceDetector:
    name = "base"

    def detect(self, frame) -> List[FaceBox]:
        raise NotImplementedError

    def close(self) -> None:
        pass


class HaarFaceDetector(FaceDetector):
    name = "haar"

    def __init__(self, scale_factor: float = 1.1, min_neighbors: int = 5, min_size: int = 40):
        import cv2

        cascade_path = find_cascade_path()
        if not cascade_path:
            raise RuntimeError(
                "找不到人脸分类器文件 %s；请确认 screen_guard/data 下的该文件已随程序打包"
                % CASCADE_FILENAME
            )
        self._cv2 = cv2
        self.scale_factor = scale_factor
        self.min_neighbors = min_neighbors
        self.min_size = min_size
        self.cascade_path = cascade_path
        self._cascade = cv2.CascadeClassifier(cascade_path)
        if self._cascade.empty():
            raise RuntimeError("分类器文件已找到但加载失败：%s" % cascade_path)

    def detect(self, frame) -> List[FaceBox]:
        gray = self._cv2.cvtColor(frame, self._cv2.COLOR_BGR2GRAY)
        gray = self._cv2.equalizeHist(gray)
        faces = self._cascade.detectMultiScale(
            gray,
            scaleFactor=self.scale_factor,
            minNeighbors=self.min_neighbors,
            minSize=(self.min_size, self.min_size),
        )
        return [FaceBox(int(x), int(y), int(w), int(h)) for (x, y, w, h) in faces]


class MediaPipeFaceDetector(FaceDetector):
    name = "mediapipe"

    def __init__(self, model_selection: int = 0, min_detection_confidence: float = 0.5):
        import cv2
        import mediapipe as mp

        self._cv2 = cv2
        self._detector = mp.solutions.face_detection.FaceDetection(
            model_selection=model_selection,
            min_detection_confidence=min_detection_confidence,
        )

    def detect(self, frame) -> List[FaceBox]:
        height, width = frame.shape[:2]
        rgb = self._cv2.cvtColor(frame, self._cv2.COLOR_BGR2RGB)
        result = self._detector.process(rgb)
        boxes: List[FaceBox] = []
        if result.detections:
            for detection in result.detections:
                rel = detection.location_data.relative_bounding_box
                x = int(max(0.0, rel.xmin) * width)
                y = int(max(0.0, rel.ymin) * height)
                w = int(rel.width * width)
                h = int(rel.height * height)
                score = float(detection.score[0]) if detection.score else None
                boxes.append(FaceBox(x, y, w, h, score))
        return boxes

    def close(self) -> None:
        self._detector.close()


def filter_boxes(
    boxes: Sequence[FaceBox],
    frame_width: int,
    frame_height: int,
    region: Sequence[float] = (0.0, 0.0, 1.0, 1.0),
    min_face_width_ratio: float = 0.0,
) -> List[FaceBox]:
    """按区域和最小宽度过滤人脸框，减少"远处路过的人 / 背景照片"的误触发。"""
    x1, y1, x2, y2 = region
    left = x1 * frame_width
    top = y1 * frame_height
    right = x2 * frame_width
    bottom = y2 * frame_height
    min_width = min_face_width_ratio * frame_width

    kept: List[FaceBox] = []
    for box in boxes:
        cx, cy = box.center()
        if not (left <= cx <= right and top <= cy <= bottom):
            continue
        if box.w < min_width:
            continue
        kept.append(box)
    return kept


def create_detector(backend: str = "auto", haar_cfg=None, mediapipe_cfg=None) -> FaceDetector:
    """按 backend 创建检测器。auto 优先 mediapipe，失败退回 haar。"""
    haar_cfg = dict(haar_cfg or {})
    mediapipe_cfg = dict(mediapipe_cfg or {})

    if backend in ("mediapipe", "auto"):
        try:
            return MediaPipeFaceDetector(**mediapipe_cfg)
        except Exception as exc:  # 没装 mediapipe 或版本不匹配
            if backend == "mediapipe":
                raise
            import logging

            logging.getLogger("screen_guard").warning(
                "MediaPipe 不可用（%s），改用 OpenCV Haar 后端", exc
            )

    return HaarFaceDetector(**haar_cfg)
