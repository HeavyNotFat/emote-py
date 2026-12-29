from __future__ import annotations

import argparse
import sys

from OpenGL.GL import GL_RGBA8
from PyQt5.QtCore import QPoint, QRect, QTimer, Qt
from PyQt5.QtGui import QKeyEvent, QMouseEvent, QScreen, QSurfaceFormat
from PyQt5.QtWidgets import QApplication, QOpenGLWidget

from emote import EmoteGL


def _surface_format() -> QSurfaceFormat:
    fmt = QSurfaceFormat()
    fmt.setVersion(3, 3)
    fmt.setProfile(QSurfaceFormat.CoreProfile)
    fmt.setAlphaBufferSize(8)
    fmt.setSamples(4)
    return fmt


class _TransparentEmoteWindow(QOpenGLWidget):
    def __init__(self, emote: EmoteGL, parent=None) -> None:
        flags = Qt.Window | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
        super().__init__(parent, flags)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setFormat(_surface_format())
        self.setTextureFormat(GL_RGBA8)
        self.setAutoFillBackground(False)
        self.setFocusPolicy(Qt.StrongFocus)
        self.emote_model = emote
        self._windowed_geometry: QRect | None = None
        self._drag_offset: QPoint | None = None
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.PreciseTimer)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self.update)

    def _set_fullscreen(self, enabled: bool = True) -> None:
        """以无边框窗口覆盖当前屏幕，退出时恢复原大小和位置。

        :param enabled: 是否铺满当前显示器
        """
        if enabled and self._windowed_geometry is None:
            screen = self._current_screen()
            if screen is not None:
                self._windowed_geometry = self.geometry()
                self._drag_offset = None
                bounds = screen.geometry()
                if sys.platform == "win32" and bounds.height() > 1:
                    # Windows 可能在 OpenGL 窗口恰好铺满屏幕时绕过桌面合成。
                    bounds = bounds.adjusted(0, 0, 0, -1)
                self.setGeometry(bounds)
        elif not enabled and self._windowed_geometry is not None:
            self.setGeometry(self._windowed_geometry)
            self._windowed_geometry = None

    SetFullscreen = _set_fullscreen

    def showFullScreen(self) -> None:
        self._set_fullscreen()
        self.show()

    def showNormal(self) -> None:
        self._set_fullscreen(False)
        super().showNormal()

    def _current_screen(self) -> QScreen | None:
        window = self.windowHandle()
        screen = window.screen() if window is not None else None
        return screen or QApplication.screenAt(self.frameGeometry().center()) or QApplication.primaryScreen()

    def initializeGL(self) -> None:
        context = self.context()
        if context is not None:
            context.aboutToBeDestroyed.connect(self._release_gl)

    def resizeGL(self, width: int, height: int) -> None:
        self.emote_model.Resize(width, height, self.devicePixelRatioF())

    def paintGL(self) -> None:
        self.emote_model.Render()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._timer.start()

    def hideEvent(self, event) -> None:
        self._timer.stop()
        super().hideEvent(event)

    def _release_gl(self) -> None:
        if not self.emote_model.is_initialized:
            return
        self.makeCurrent()
        try:
            self.emote_model.Release()
        finally:
            self.doneCurrent()

    def closeEvent(self, event) -> None:
        self._timer.stop()
        self._release_gl()
        super().closeEvent(event)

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
        if event.key() == Qt.Key_F11:
            if not event.isAutoRepeat():
                self._set_fullscreen(self._windowed_geometry is None)
            event.accept()
            return
        if event.key() == Qt.Key_Escape:
            self.close()
            return
        super().keyPressEvent(event)


def _run(
    window_type: type[_TransparentEmoteWindow], description: str, size: tuple[int, int] | None = None
) -> int:
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("--fullscreen", action="store_true", help="铺满当前屏幕（F11 切换，Esc 关闭）")
    args, qt_args = parser.parse_known_args()
    QSurfaceFormat.setDefaultFormat(_surface_format())
    app = QApplication([sys.argv[0], *qt_args])
    window = window_type()
    if size is not None:
        window.resize(*size)
    if args.fullscreen:
        window.showFullScreen()
    else:
        window.show()
    return app.exec_()
