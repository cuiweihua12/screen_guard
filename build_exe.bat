@echo off
chcp 65001 >nul
cd /d "%~dp0"

echo ============================================
echo   Screen Guard 一键打包成 exe
echo ============================================
echo.

echo [1/4] 检查 Python…
python --version
if errorlevel 1 (
    echo 找不到 python，请先安装 64 位 Python 3.9+ 并勾选 Add to PATH
    pause
    exit /b 1
)
echo.

echo [2/4] 安装运行依赖…
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
if errorlevel 1 (
    echo 依赖安装失败，请检查网络后重试
    pause
    exit /b 1
)
echo.

echo [3/4] 安装打包工具 PyInstaller…
python -m pip install --upgrade pyinstaller
if errorlevel 1 (
    echo PyInstaller 安装失败
    pause
    exit /b 1
)
echo.

echo [4/4] 开始打包…
python -m PyInstaller --clean --noconfirm screen_guard.spec
if errorlevel 1 (
    echo 打包失败，请把上面的报错信息发我
    pause
    exit /b 1
)

echo.
echo ============================================
echo   打包完成！
echo ============================================
echo.
echo exe 位置：dist\screen_guard.exe（单文件版）
echo   或     dist\screen_guard\screen_guard.exe（文件夹版）
echo.
echo 重要：把 config.json 复制到 exe 同一个目录下，
echo       改好里面的 idea_exe 和 idea_title_keywords 再双击运行。
echo.
copy /y config.json dist\config.json >nul 2>&1
echo 已尝试把 config.json 复制到 dist\ 目录。
echo.
pause
