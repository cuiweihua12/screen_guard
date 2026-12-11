"""screen_guard —— 检测到有人看屏幕就切到 IntelliJ IDEA 工作模式。

模块划分：
    config    配置读取与默认值
    detector  摄像头帧的两种人脸检测后端
    decision  判定状态机（纯逻辑，可单测）
    winwin    Windows 窗口查找 / 激活 / 最小化
    app       主循环与事件处理
"""

__version__ = "1.0.0"

__all__ = ["__version__"]
