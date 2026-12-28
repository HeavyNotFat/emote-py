from __future__ import annotations

from emote import FRAGMENT_SHADER, VERTEX_SHADER, EmoteGL, GLBase

__all__ = [
    "FRAGMENT_SHADER",
    "VERTEX_SHADER",
    "EmoteGL",
    "GLBase",
]


if __name__ == "__main__":
    print("EmoteGL 是与 UI 框架无关的 OpenGL 后端。")
    print("Qt5 演示与测试：python tests/pyqt5_test.py")
    print("Tkinter 示例：python tests/tkinter_test.py")
