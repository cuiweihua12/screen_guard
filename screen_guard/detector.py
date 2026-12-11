"""摄像头帧的人脸检测后端。

按"精度 / 依赖轻重"排序，共三种实现：

- MediaPipeTasksFaceDetector：MediaPipe Tasks 接口，用的是 BlazeFace 深度学习模型
  （blaze_face_short_range.tflite）。对遮挡、侧脸的鲁棒性明显好于 Haar，
  喝水、抬手、遮一只眼时不容易把整张脸丢掉，也不容易把水杯误判成人脸。
  要求 mediapipe>=0.10 或 1.x，并需要模型文件随程序一起分发。
- MediaPipeSolutionsFaceDetector：MediaPipe 旧 solutions 接口。mediapipe 0.10.x
  才有（mp.solutions.face_detection）；1.x 已删除该接口。仅作老版本兼容兜底。
- HaarFaceDetector：OpenCV 自带的 Haar 级联，零额外模型，装完 opencv 就能用，
  但只认明暗纹理、不认五官，遮挡和误导物体容易出问题。

create_detector("auto") 按 tasks -> solutions -> haar 的顺序逐个尝试，全部失败才报错。
"""

from __future__ import annotations

import logging
import os
import sys
import time
from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple

CASCADE_FILENAME = "haarcascade_frontalface_default.xml"
MODEL_FILENAME = "blaze_face_short_range.tflite"

LOG = logging.getLogger("screen_guard")


def _data_dirs() -> List[str]:
    """可能存放 data/ 资源（分类器、模型）的目录，按可靠性排序。

    打包成 exe 后，只有"随程序一起打进去的自带副本"是可靠的：
    opencv wheel 里的 cv2/data/*.xml 经常收不进 PyInstaller 产物，
    程序就会在加载分类器这一步失败、刚启动即退出。
    """
    dirs = [os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")]
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        dirs.append(os.path.join(meipass, "screen_guard", "data"))
    return dirs


def find_cascade_path() -> Optional[str]:
    """定位 Haar 人脸分类器文件。"""
    candidates = [os.path.join(d, CASCADE_FILENAME) for d in _data_dirs()]
    try:
        import cv2

        if getattr(cv2, "data", None) is not None:
            candidates.append(os.path.join(cv2.data.haarcascades, CASCADE_FILENAME))
    except Exception:
        pass
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(os.path.join(meipass, "cv2", "data", CASCADE_FILENAME))
    for path in candidates:
        if path and os.path.exists(path):
            return path
    return None


def find_model_path(explicit: Optional[str] = None) -> Optional[str]:
    """定位 MediaPipe 人脸模型（blaze_face_short_range.tflite）。"""
    candidates: List[str] = []
    if explicit:
        candidates.append(str(explicit))
    candidates.extend(os.path.join(d, MODEL_FILENAME) for d in _data_dirs())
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


def _mp_image_class(mp):
    """拿到 MediaPipe 的 Image 类。

    1.x 与 0.10.x 都把 Image 导出在顶层（mp.Image），但不同小版本有过差异，
    这里带一层兜底导入。
    """
    image_cls = getattr(mp, "Image", None)
    if image_cls is not None:
        return image_cls
    from mediapipe.python._framework_bindings import image as _image  # type: ignore

    return _image.Image


class MediaPipeTasksFaceDetector(FaceDetector):
    """MediaPipe Tasks 人脸检测（BlazeFace 深度学习模型）。

    这是 mediapipe>=0.10 与 1.x 都支持的现行接口；相比 Haar 级联，
    对遮挡、侧脸、光照变化的鲁棒性好得多。
    """

    name = "mediapipe"

    def __init__(
        self,
        model_path: Optional[str] = None,
        min_detection_confidence: float = 0.5,
        running_mode: str = "VIDEO",
    ):
        import cv2
        import mediapipe as mp
        from mediapipe.tasks import python as mp_python
        from mediapipe.tasks.python import vision

        path = find_model_path(model_path)
        if not path:
            raise RuntimeError(
                "找不到 MediaPipe 人脸模型 %s（应从 screen_guard/data 随程序分发）"
                % MODEL_FILENAME
            )

        self._cv2 = cv2
        self._mp = mp
        self._image_cls = _mp_image_class(mp)
        self.model_path = path
        self._mode = str(running_mode or "VIDEO").strip().upper()
        if self._mode == "IMAGE":
            run_mode = vision.RunningMode.IMAGE
        else:
            self._mode = "VIDEO"
            run_mode = vision.RunningMode.VIDEO

        options = vision.FaceDetectorOptions(
            base_options=mp_python.BaseOptions(model_asset_path=path),
            running_mode=run_mode,
            min_detection_confidence=float(min_detection_confidence),
        )
        self._detector = vision.FaceDetector.create_from_options(options)
        self._last_timestamp_ms = 0

    def detect(self, frame) -> List[FaceBox]:
        height, width = frame.shape[:2]
        rgb = self._cv2.cvtColor(frame, self._cv2.COLOR_BGR2RGB)
        mp_image = self._image_cls(image_format=self._mp.ImageFormat.SRGB, data=rgb)

        if self._mode == "IMAGE":
            result = self._detector.detect(mp_image)
        else:
            # VIDEO 模式要求时间戳严格单调递增，取不到更大值时手动 +1 兜底
            timestamp_ms = int(time.monotonic() * 1000)
            if timestamp_ms <= self._last_timestamp_ms:
                timestamp_ms = self._last_timestamp_ms + 1
            self._last_timestamp_ms = timestamp_ms
            result = self._detector.detect_for_video(mp_image, timestamp_ms)

        boxes: List[FaceBox] = []
        for detection in (result.detections or []):
            box = detection.bounding_box
            x = int(max(0, box.origin_x))
            y = int(max(0, box.origin_y))
            w = int(box.width)
            h = int(box.height)
            score: Optional[float] = None
            try:
                if detection.categories:
                    score = float(detection.categories[0].score)
            except Exception:
                score = None
            boxes.append(FaceBox(x, y, w, h, score))
        return boxes

    def close(self) -> None:
        try:
            self._detector.close()
        except Exception:
            pass


class MediaPipeSolutionsFaceDetector(FaceDetector):
    """MediaPipe 旧 solutions 接口（仅 mediapipe 0.10.x 提供，1.x 已删除）。"""

    name = "mediapipe"

    def __init__(self, model_selection: int = 0, min_detection_confidence: float = 0.5):
        import cv2
        import mediapipe as mp

        self._cv2 = cv2
        if not hasattr(mp, "solutions"):
            raise RuntimeError("当前 mediapipe 版本没有 solutions 接口（1.x 已移除）")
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


# 兼容旧名字（历史上只提供 solutions 一个实现）
MediaPipeFaceDetector = MediaPipeSolutionsFaceDetector


def _tasks_kwargs(mediapipe_cfg: dict) -> dict:
    return {
        "model_path": mediapipe_cfg.get("model_path") or None,
        "min_detection_confidence": float(mediapipe_cfg.get("min_detection_confidence", 0.5)),
        "running_mode": str(mediapipe_cfg.get("running_mode", "VIDEO")),
    }


def _solutions_kwargs(mediapipe_cfg: dict) -> dict:
    return {
        "model_selection": int(mediapipe_cfg.get("model_selection", 0)),
        "min_detection_confidence": float(mediapipe_cfg.get("min_detection_confidence", 0.5)),
    }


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
    """按 backend 创建检测器。

    auto：依次尝试 MediaPipe Tasks -> MediaPipe solutions -> Haar，
          任何一步成功就返回；全都失败才用 Haar 并输出警告。
    mediapipe：只用 MediaPipe，两种接口都失败则抛错。
    haar：直接用 Haar。
    """
    haar_cfg = dict(haar_cfg or {})
    mediapipe_cfg = dict(mediapipe_cfg or {})

    if backend in ("mediapipe", "auto"):
        attempts = (
            ("MediaPipe Tasks", MediaPipeTasksFaceDetector, _tasks_kwargs(mediapipe_cfg)),
            ("MediaPipe solutions", MediaPipeSolutionsFaceDetector, _solutions_kwargs(mediapipe_cfg)),
        )
        errors: List[str] = []
        for label, cls, kwargs in attempts:
            try:
                return cls(**kwargs)
            except Exception as exc:  # 没装 mediapipe、版本不匹配、缺模型都走这里
                errors.append("%s (%s)" % (label, exc))
        if backend == "mediapipe":
            raise RuntimeError("MediaPipe 不可用：" + "；".join(errors))
        LOG.warning("MediaPipe 不可用（%s），改用 OpenCV Haar 后端", " | ".join(errors))

    return HaarFaceDetector(**haar_cfg)
