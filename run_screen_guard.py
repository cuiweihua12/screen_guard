"""打包成 exe 时用的入口脚本。

直接用 `python run_screen_guard.py` 也能运行，等同于 `python -m screen_guard`。
PyInstaller 需要一个顶层脚本作为入口，见 screen_guard.spec。
"""

import sys

from screen_guard.app import main

if __name__ == "__main__":
    sys.exit(main())
