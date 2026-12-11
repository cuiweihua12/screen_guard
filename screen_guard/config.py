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
            "model_selection": 0,
            "min_detection_confidence": 0.5,
        },
    },
    "decision": {
        "min_faces": 1,
        "trigger_frames": 3,
        "clear_frames": 8,
        "cooldown_sec": 6.0,
    },
    "action": {
        "idea_title_keywords": ["IntelliJ IDEA"],
        "idea_exe": "C:\\Program Files\\JetBrains\\IntelliJ IDEA\\bin\\idea64.exe",
        "minimize_original": True,
        "restore_on_clear": True,
        "launch_timeout_sec": 25,
    },
    "runtime": {
        "show_preview": False,
        "log_level": "INFO",
    },
}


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
        with open(path, "r", encoding="utf-8") as handle:
            user_config = json.load(handle)
        _deep_update(config, user_config)
    elif path and getattr(sys, "frozen", False):
        # exe 旁边没有 config.json 时，生成一份默认的，方便用户照着改
        try:
            save_default_config(path)
        except Exception:
            pass
    return config


def save_default_config(path: str) -> None:
    """把默认配置写出一份，方便用户照着改。"""
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(DEFAULT_CONFIG, handle, ensure_ascii=False, indent=2)
