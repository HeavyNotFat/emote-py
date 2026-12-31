from __future__ import annotations

import sys
from pathlib import Path

import ctypes

from OpenGL.GL import GL_RGBA8
from PyQt5.QtCore import QPoint, QRect, QTimer, Qt
from PyQt5.QtGui import QKeyEvent, QMouseEvent, QSurfaceFormat, QCursor
from PyQt5.QtWidgets import QApplication, QOpenGLWidget

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from emote import Model

MODEL_PATH = Path(__file__).resolve().with_name("chara.psb")
GWL_EX_STYLE: int = -20
WS_EX_TRANSPARENT: int = 0x00000020


def _surface_format() -> QSurfaceFormat:
    fmt = QSurfaceFormat()
    fmt.setVersion(3, 3)
    fmt.setProfile(QSurfaceFormat.CoreProfile)
    fmt.setAlphaBufferSize(8)
    fmt.setSamples(4)
    return fmt


class EmoteView(QOpenGLWidget):
    def __init__(self, parent=None) -> None:
        super().__init__(parent, Qt.Window | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.emote_model = Model(MODEL_PATH, background=None, timeline="待機ループ00")
        self.setWindowTitle("Emote-Py · 透明背景")
        self.setAttribute(Qt.WA_TranslucentBackground)

        self.setFormat(_surface_format())
        self.setTextureFormat(GL_RGBA8)

        self.setAutoFillBackground(False)
        self.setFocusPolicy(Qt.StrongFocus)

        self._windowed_geometry: QRect | None = None
        self._drag_offset: QPoint | None = None

        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.PreciseTimer)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self.update)

        self.startTimer(10)

    def timerEvent(self, a0, /):
        origin = QCursor.pos()
        if self.emote_model.IsInModelArea(origin.x(), origin.y()):
            self.set_mouse_transparent(False)
        else:
            self.set_mouse_transparent(True)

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
                self._drag_offset = None
                bounds = screen.geometry()
                if sys.platform == "win32" and bounds.height() > 1:
                    # 保留桌面合成，避免恰好铺满屏幕时丢失透明背景。
                    bounds = bounds.adjusted(0, 0, 0, -1)
                self.setGeometry(bounds)
        elif not enabled and self._windowed_geometry is not None:
            self.setGeometry(self._windowed_geometry)
            self._windowed_geometry = None

    def _sync_viewport_origin(self) -> None:
        origin = self.mapToGlobal(QPoint())
        self.emote_model.SetViewportOrigin(origin.x(), origin.y())

    def _release_gl(self) -> None:
        if self.emote_model.is_initialized:
            self.makeCurrent()
            try:
                self.emote_model.Release()
            finally:
                self.doneCurrent()

    def initializeGL(self) -> None:
        context = self.context()
        if context is not None:
            context.aboutToBeDestroyed.connect(self._release_gl)

    def resizeGL(self, width: int, height: int) -> None:
        self.emote_model.Resize(width, height, self.devicePixelRatioF())
        self._sync_viewport_origin()

    def paintGL(self) -> None:
        self.emote_model.Update()
        self.emote_model.Draw()

    def moveEvent(self, event) -> None:
        super().moveEvent(event)
        self._sync_viewport_origin()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if self._windowed_geometry is None and event.button() == Qt.LeftButton:
            self._drag_offset = event.globalPos() - self.frameGeometry().topLeft()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._drag_offset is not None and event.buttons() & Qt.LeftButton:
            self.move(event.globalPos() - self._drag_offset)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.LeftButton:
            self._drag_offset = None
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key_Escape:
            self.close()
            return
        super().keyPressEvent(event)

    def closeEvent(self, event) -> None:
        self._timer.stop()
        self._release_gl()
        super().closeEvent(event)


if __name__ == "__main__":
    QSurfaceFormat.setDefaultFormat(_surface_format())
    app = QApplication([])
    window = EmoteView()
    window.show()
    window.showFullScreen()
    raise SystemExit(app.exec_())
