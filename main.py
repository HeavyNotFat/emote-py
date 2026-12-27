from __future__ import annotations

from pathlib import Path

from shader import FRAGMENT_SHADER, VERTEX_SHADER, EmoteGL, GLBase

MODELS_DIR = Path(__file__).resolve().parent / "Resources" / "models"

__all__ = [
    "FRAGMENT_SHADER",
    "MODELS_DIR",
    "VERTEX_SHADER",
    "EmoteGL",
    "GLBase",
]


if __name__ == "__main__":
    print("EmoteGL 是与 UI 框架无关的 OpenGL 后端。")
    print("Qt5 示例与测试：python tests/pyqt5.py")
    print("Tkinter 示例：python tests/tkinter_test.py")
    print(f"默认模型目录：{MODELS_DIR}")
