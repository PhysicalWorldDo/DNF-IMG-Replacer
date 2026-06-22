"""
main.py - DNF IMG 帧替换工具 入口

用法:
    python main.py

依赖:
    - Python 3.8+
    - tkinter (stdlib)
    - Pillow: pip install Pillow
    - dnflib.dll (位于 ../DNFlibrary/dnflib/build/)
"""

import sys
import os

# 确保项目目录在 Python 路径中
_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from app import ImgReplacerApp


def main():
    app = ImgReplacerApp()
    app.mainloop()


if __name__ == "__main__":
    main()
