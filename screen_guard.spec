# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 打包配置。

用法：
    python -m PyInstaller --clean --noconfirm screen_guard.spec

产物：
    ONE_FILE = True  -> dist\\screen_guard.exe（单个文件）
    ONE_FILE = False -> dist\\screen_guard\\screen_guard.exe（整个文件夹一起拷走）
"""

import os

# 打包形态开关：True 单个 exe，False 文件夹。文件夹版启动更快。
ONE_FILE = True

datas = []
# 把 OpenCV 自带的 Haar 人脸分类器一并打进去，避免运行时找不到 xml
try:
    import cv2

    _cascade = os.path.join(
        cv2.data.haarcascades, "haarcascade_frontalface_default.xml"
    )
    if os.path.exists(_cascade):
        datas.append((_cascade, "cv2/data"))
except Exception:
    pass

# pywin32 是动态导入的，PyInstaller 静态分析扫不到，必须显式声明
hiddenimports = [
    "win32api",
    "win32con",
    "win32gui",
    "win32process",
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
    binaries=[],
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
        upx=True,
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
        upx=True,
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
        upx=True,
        upx_exclude=[],
        name="screen_guard",
    )
