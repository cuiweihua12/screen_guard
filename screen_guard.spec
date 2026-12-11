# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 打包配置。

用法：
    python -m PyInstaller --clean --noconfirm screen_guard.spec

产物：
    ONE_FILE = True  -> dist\\screen_guard.exe（单个文件）
    ONE_FILE = False -> dist\\screen_guard\\screen_guard.exe（整个文件夹一起拷走）
"""

import os

# 打包形态开关：默认单个 exe；设置环境变量 SG_ONE_FILE=0 可打文件夹版（启动更快、最不易闪退）
ONE_FILE = os.environ.get("SG_ONE_FILE", "1").strip() != "0"

# UPX 压缩在 Windows 上会破坏 OpenCV 等自带的 DLL，是"双击闪退"的常见根因，务必关掉
USE_UPX = False

binaries = []
datas = []

# 1) 随包自带的人脸分类器。打包成 exe 后，这是唯一可靠的位置：
#    opencv wheel 里的 cv2/data/haarcascade_*.xml 经常会漏收，导致运行时
#    加载分类器失败、程序刚启动就退出。
_own_cascade = os.path.join(
    SPECPATH, "screen_guard", "data", "haarcascade_frontalface_default.xml"
)
if os.path.exists(_own_cascade):
    datas.append((_own_cascade, "screen_guard/data"))

# 2) opencv 自带的分类器目录，能收集就一并带上作为兜底
try:
    import cv2

    _cv2_data_dir = cv2.data.haarcascades
    if os.path.isdir(_cv2_data_dir):
        for _name in os.listdir(_cv2_data_dir):
            datas.append((os.path.join(_cv2_data_dir, _name), "cv2/data"))
except Exception:
    pass

# 3) cv2 依赖、但 PyInstaller 有时不自动收集的 C++ 运行库
_sys_root = os.environ.get("SystemRoot", r"C:\Windows")
for _dll in ("msvcp140.dll", "msvcp140_1.dll", "msvcp140_2.dll", "concrt140.dll"):
    _dll_path = os.path.join(_sys_root, "System32", _dll)
    if os.path.exists(_dll_path):
        binaries.append((_dll_path, "."))

# pywin32 是动态导入的，PyInstaller 静态分析扫不到，必须显式声明
hiddenimports = [
    "win32api",
    "win32con",
    "win32gui",
    "win32process",
    "win32timezone",
    "pywintypes",
]

# 用不到的重量级库，剔除以缩小体积。
# 不要排除 numpy —— cv2 依赖它。
excludes = [
    "matplotlib",
    "tkinter",
    "PyQt5",
    "PyQt6",
    "PySide2",
    "PySide6",
    "IPython",
    "pandas",
    "scipy",
    "pytest",
    "mediapipe",  # 可选后端，默认不打进去；要启用见 README
]

a = Analysis(
    ["run_screen_guard.py"],
    pathex=[SPECPATH],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

if ONE_FILE:
    exe = EXE(
        pyz,
        a.scripts,
        a.binaries,
        a.datas,
        [],
        name="screen_guard",
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=USE_UPX,
        upx_exclude=[],
        runtime_tmpdir=None,
        console=True,
        disable_windowed_traceback=False,
        argv_emulation=False,
        target_arch=None,
        codesign_identity=None,
        entitlements_file=None,
    )
else:
    exe = EXE(
        pyz,
        a.scripts,
        [],
        exclude_binaries=True,
        name="screen_guard",
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=USE_UPX,
        console=True,
        disable_windowed_traceback=False,
        argv_emulation=False,
        target_arch=None,
        codesign_identity=None,
        entitlements_file=None,
    )
    coll = COLLECT(
        exe,
        a.binaries,
        a.datas,
        strip=False,
        upx=USE_UPX,
        upx_exclude=[],
        name="screen_guard",
    )
