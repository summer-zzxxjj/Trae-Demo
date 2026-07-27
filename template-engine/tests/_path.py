"""测试路径引导：把 src 目录加入 sys.path，便于 unittest discover 直接运行。"""
import os
import sys

_SRC = os.path.normpath(
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src")
)
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)
