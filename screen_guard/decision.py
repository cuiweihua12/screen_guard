"""判定状态机：把"每帧检测到几张脸"翻译成"进入/退出告警"事件。

这一段是纯逻辑，不依赖摄像头、也不依赖 Windows，可以直接单元测试。

阈值有两种写法，**按秒配置优先于按帧配置**：
  * trigger_sec / clear_sec > 0 时按秒判定——改了 camera.fps 不用同步改参数；
  * 否则退回 trigger_frames / clear_frames 的按帧判定（兼容旧配置）。
"""

from __future__ import annotations

import dataclasses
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
    # 连续多少帧命中才触发切换（防抖）；trigger_sec > 0 时此项被忽略
    trigger_frames: int = 3
    # 连续多少帧没脸才解除告警；clear_sec > 0 时此项被忽略
    clear_frames: int = 8
    # 命中持续多少秒才触发；> 0 时优先于 trigger_frames
    trigger_sec: float = 0.0
    # 人脸消失持续多少秒才解除；> 0 时优先于 clear_frames。
    # 调大这个值可以挡住喝水、遮眼、转头这类"瞬时丢脸"造成的误解除。
    clear_sec: float = 0.0
    # 解除后多久内不再触发（秒），避免来回抖动
    cooldown_sec: float = 6.0


def params_from_dict(data: dict) -> DecisionParams:
    """从配置字典构造参数。

    只挑出数据类认识的键，配置里多写/拼错的键直接忽略，
    而不是抛出 TypeError 让程序起不来（旧配置里加注释改错名很容易踩到）。
    """
    fields = {field.name for field in dataclasses.fields(DecisionParams)}
    return DecisionParams(**{k: v for k, v in (data or {}).items() if k in fields})


class GuardStateMachine:
    """输入 (face_count, now)，输出 Event。"""

    def __init__(self, params: DecisionParams):
        self.params = params
        self.alert = False
        self._hit = 0
        self._miss = 0
        self._hit_since = 0.0
        self._miss_since = 0.0
        self._last_exit_ts = float("-inf")

    # ---------- 阈值换算：按秒优先，其次按帧 ----------
    def _trigger_ready(self, now: float) -> bool:
        sec = float(self.params.trigger_sec or 0.0)
        if sec > 0:
            return self._hit > 0 and (now - self._hit_since) >= sec
        return self._hit >= max(1, int(self.params.trigger_frames or 0))

    def _clear_ready(self, now: float) -> bool:
        sec = float(self.params.clear_sec or 0.0)
        if sec > 0:
            return self._miss > 0 and (now - self._miss_since) >= sec
        return self._miss >= max(1, int(self.params.clear_frames or 0))

    def update(self, face_count: int, now: float) -> Event:
        if not self.alert:
            if face_count >= self.params.min_faces:
                if self._hit == 0:
                    self._hit_since = now
                self._hit += 1
                self._miss = 0
            else:
                self._hit = 0

            cooling = (now - self._last_exit_ts) < self.params.cooldown_sec
            if self._trigger_ready(now) and not cooling:
                self.alert = True
                self._hit = 0
                self._miss = 0
                return Event.ENTER_ALERT
            return Event.NONE

        if face_count < self.params.min_faces:
            if self._miss == 0:
                self._miss_since = now
            self._miss += 1
            self._hit = 0
        else:
            self._miss = 0

        if self._clear_ready(now):
            self.alert = False
            self._last_exit_ts = now
            self._hit = 0
            self._miss = 0
            return Event.EXIT_ALERT
        return Event.NONE

    @property
    def state(self) -> str:
        return "ALERT" if self.alert else "IDLE"
