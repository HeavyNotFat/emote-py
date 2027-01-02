import sys
from pathlib import Path

import ctypes

from PyQt5.QtCore import QPoint, QRect, QTimer, Qt
from PyQt5.QtGui import QCursor
from PyQt5.QtWidgets import QApplication, QOpenGLWidget

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from emote import Model

GWL_EX_STYLE: int = -20
WS_EX_TRANSPARENT: int = 0x00000020


class EmoteView(QOpenGLWidget):
    def __init__(self, parent=None) -> None:
        super().__init__(parent, Qt.Window | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setWindowTitle("Emote-Py · 透明背景")
        self.setAutoFillBackground(False)

        self.emote_model = Model()

        self._windowed_geometry: QRect | None = None

        self.startTimer(10)

    def timerEvent(self, a0, /):
        origin = QCursor.pos()
        if self.emote_model.IsInModelArea(origin.x(), origin.y()):
            self.set_mouse_transparent(False)
        else:
            self.set_mouse_transparent(True)
        self.update()

    def set_mouse_transparent(self, is_transparent: bool):
        """鼠标穿透"""
        window_handle = int(self.winId())
        current_ex_style = ctypes.windll.user32.GetWindowLongW(window_handle, GWL_EX_STYLE)
        if is_transparent:
            new_ex_style = current_ex_style | WS_EX_TRANSPARENT
        else:
            new_ex_style = current_ex_style & ~WS_EX_TRANSPARENT
        ctypes.windll.user32.SetWindowLongW(window_handle, GWL_EX_STYLE, new_ex_style)

    def showFullScreen(self, enabled: bool = True) -> None:
        """全屏"""
        if enabled and self._windowed_geometry is None:
            screen = (self.windowHandle().screen() if self.windowHandle() is not None else None) \
            or QApplication.screenAt(self.frameGeometry().center()) or QApplication.primaryScreen()
            if screen is not None:
                self._windowed_geometry = self.geometry()
                bounds = screen.geometry()
                if sys.platform == "win32" and bounds.height() > 1:
                    # 保留桌面合成，避免恰好铺满屏幕时丢失透明背景。
                    bounds = bounds.adjusted(0, 0, 0, -1)
                self.setGeometry(bounds)
        elif not enabled and self._windowed_geometry is not None:
            self.setGeometry(self._windowed_geometry)
            self._windowed_geometry = None

    def initializeGL(self) -> None:
        self.emote_model.SetBackground(None)
        self.emote_model.LoadModel("chara.psb")

    def resizeGL(self, width: int, height: int) -> None:
        self.emote_model.Resize(width, height, self.devicePixelRatioF())

    def paintGL(self) -> None:
        self.emote_model.Update()
        self.emote_model.Draw()


if __name__ == "__main__":
    app = QApplication([])
    window = EmoteView()
    window.show()
    # window.showFullScreen()
    raise SystemExit(app.exec_())
