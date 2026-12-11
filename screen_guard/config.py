"""配置读取与默认值合并。

配置文件为 JSON。用户配置只需写自己想改的字段，
缺失字段自动用默认值补齐。
"""

from __future__ import annotations

import copy
import json
import os
import sys
from typing import Any, Dict, Optional

DEFAULT_CONFIG: Dict[str, Any] = {
    "camera": {
        "index": 0,
        "width": 640,
        "height": 480,
        "fps": 8.0,
        "warmup_frames": 5,
    },
    "detector": {
        # auto = 优先 mediapipe，装不上就退回 haar
        "backend": "auto",
        # 只统计宽度不小于该比例（相对画面宽）的人脸，滤掉远处的小脸
        "min_face_width_ratio": 0.08,
        # 关注区域（归一化坐标 x1, y1, x2, y2），默认全画面
        "region": [0.0, 0.0, 1.0, 1.0],
        "haar": {
            "scale_factor": 1.1,
            "min_neighbors": 5,
            "min_size": 40,
        },
        "mediapipe": {
            # 留空 = 自动定位 screen_guard/data/blaze_face_short_range.tflite
            "model_path": "",
            # VIDEO：连续帧模式（带帧间跟踪，推荐）；IMAGE：每帧独立检测
            "running_mode": "VIDEO",
            # 置信度阈值，越高越保守（漏检多、误检少）
            "min_detection_confidence": 0.5,
            # 仅 mediapipe 0.10.x 的旧 solutions 接口使用：0=近距模型，1=全距模型
            "model_selection": 0,
        },
    },
    "decision": {
        "min_faces": 2,
        # 按秒判定优先：命中持续 trigger_sec 秒才触发；人脸消失持续 clear_sec 秒才解除。
        # clear_sec 放宽到 2~3 秒，可挡住喝水、遮眼、转头这类"瞬时丢脸"造成的误解除。
        # 这两项 > 0 时，下面的 trigger_frames / clear_frames 被忽略（保留以兼容旧配置）。
        "trigger_sec": 0.6,
        "clear_sec": 2.5,
        "trigger_frames": 2,
        "clear_frames": 3,
        "cooldown_sec": 6.0,
    },
    "action": {
        "idea_title_keywords": ["IntelliJ IDEA"],
        # 标题或窗口类名里出现这些词就排除，避免把企业管控软件的"屏幕水印"透明覆盖
        # 窗口当成 IDEA 主窗口（它常常寄宿在 idea64.exe 进程里，按进程名找就会命中）。
        "exclude_title_keywords": ["watermark", "uem_", "sangfor", "screen_mark"],
        # 留空 = 自动搜索 idea64.exe；自动搜不到时再填完整路径。
        # 注意：IDEA 已经开着时，程序按"进程名 + 窗口标题"直接激活，根本不会用到这个路径。
        "idea_exe": "",
        "minimize_original": True,
        "restore_on_clear": False,
        "launch_timeout_sec": 25,
    },
    "runtime": {
        "show_preview": False,
        "log_level": "INFO",
    },
}


# 从 Windows 地址栏 / 文件属性 / 网页复制路径时，经常混进来的隐形字符：
# U+202A..U+202E 双向排版控制（LRE/RLE/PDF/LRO/RLO）、U+2066..U+2069 双向隔离、
# U+200B..U+200F 零宽字符与方向标记、U+FEFF BOM、U+00AD 软连字符等。
# 这些字符肉眼不可见，却会让 "C:\\soft\\..." 变成系统里不存在的路径。
_INVISIBLE_RANGES = (
    (0x202A, 0x202E),
    (0x2066, 0x2069),
    (0x200B, 0x200F),
    (0x2060, 0x2064),
)
_INVISIBLE_EXACT = {0xFEFF, 0x00AD, 0x180E}


def _clean_text(value: str) -> str:
    """去掉字符串里的隐形排版/控制字符，并把不间断空格还原成普通空格。"""
    chars = []
    for ch in value:
        code = ord(ch)
        if code in _INVISIBLE_EXACT:
            continue
        if any(lo <= code <= hi for lo, hi in _INVISIBLE_RANGES):
            continue
        if code == 0x00A0:
            chars.append(" ")
            continue
        # 其它 ASCII 控制字符（保留制表符与换行）
        if code < 0x20 and code not in (9, 10, 13):
            continue
        chars.append(ch)
    return "".join(chars).strip()


def _clean_strings(obj: Any) -> Any:
    """递归清理配置里所有字符串（路径、关键字等）。"""
    if isinstance(obj, dict):
        return {key: _clean_strings(val) for key, val in obj.items()}
    if isinstance(obj, list):
        return [_clean_strings(val) for val in obj]
    if isinstance(obj, str):
        return _clean_text(obj)
    return obj


def _deep_update(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            _deep_update(base[key], value)
        else:
            base[key] = value
    return base


def app_dir() -> str:
    """程序所在目录。

    源码运行时是包目录的上一级；用 PyInstaller 打包成 exe 后
    （sys.frozen 为真），改为 exe 自身所在目录。日志、崩溃记录都写到这里，
    保证用户看到的就是和 exe 放在一起的那份文件。
    """
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def default_config_path() -> str:
    """默认 config.json 的位置：程序所在目录下的 config.json。"""
    return os.path.join(app_dir(), "config.json")


def load_config(path: Optional[str] = None) -> Dict[str, Any]:
    """读取配置；path 为空时读取 exe/脚本旁的 config.json。"""
    config = copy.deepcopy(DEFAULT_CONFIG)
    if path is None:
        path = default_config_path()
    if path and os.path.exists(path):
        with open(path, "r", encoding="utf-8-sig") as handle:
            user_config = json.load(handle)
        _deep_update(config, user_config)
    elif path and getattr(sys, "frozen", False):
        # exe 旁边没有 config.json 时，生成一份默认的，方便用户照着改
        try:
            save_default_config(path)
        except Exception:
            pass
    # 清掉复制路径时混入的隐形字符（U+202A 等），避免配置"看着对、实际找不到文件"
    return _clean_strings(config)


def save_default_config(path: str) -> None:
    """把默认配置写出一份，方便用户照着改。"""
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(DEFAULT_CONFIG, handle, ensure_ascii=False, indent=2)
