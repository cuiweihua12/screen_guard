"""判定状态机：把"每帧检测到几张脸"翻译成"进入/退出告警"事件。

这一段是纯逻辑，不依赖摄像头、也不依赖 Windows，可以直接单元测试。
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class Event(str, Enum):
    NONE = "none"
    ENTER_ALERT = "enter_alert"
    EXIT_ALERT = "exit_alert"


@dataclass
class DecisionParams:
    # 一帧里出现多少张脸才算"有人"
    min_faces: int = 1
    # 连续多少帧命中才触发切换（防抖，避免误判）
    trigger_frames: int = 3
    # 连续多少帧没脸才解除告警
    clear_frames: int = 8
    # 解除后多久内不再触发（秒），避免来回抖动
    cooldown_sec: float = 6.0


class GuardStateMachine:
    """输入 (face_count, now)，输出 Event。"""

    def __init__(self, params: DecisionParams):
        self.params = params
        self.alert = False
        self._hit = 0
        self._miss = 0
        self._last_exit_ts = float("-inf")

    def update(self, face_count: int, now: float) -> Event:
        if not self.alert:
            if face_count >= self.params.min_faces:
                self._hit += 1
                self._miss = 0
            else:
                self._hit = 0

            cooling = (now - self._last_exit_ts) < self.params.cooldown_sec
            if self._hit >= self.params.trigger_frames and not cooling:
                self.alert = True
                self._hit = 0
                self._miss = 0
                return Event.ENTER_ALERT
            return Event.NONE

        if face_count < self.params.min_faces:
            self._miss += 1
            self._hit = 0
        else:
            self._miss = 0

        if self._miss >= self.params.clear_frames:
            self.alert = False
            self._last_exit_ts = now
            self._hit = 0
            self._miss = 0
            return Event.EXIT_ALERT
        return Event.NONE

    @property
    def state(self) -> str:
        return "ALERT" if self.alert else "IDLE"
