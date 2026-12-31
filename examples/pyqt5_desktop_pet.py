from __future__ import annotations

import sys
from pathlib import Path

from OpenGL.GL import GL_RGBA8
from PyQt5.QtCore import QPoint, QRect, QTimer, Qt
from PyQt5.QtGui import QCursor, QKeyEvent, QMouseEvent, QScreen, QSurfaceFormat, QWheelEvent
from PyQt5.QtWidgets import QApplication, QOpenGLWidget

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from emote import Model

MODEL_PATH = Path(__file__).resolve().with_name("chara.psb")


def _surface_format() -> QSurfaceFormat:
    fmt = QSurfaceFormat()
    fmt.setVersion(3, 3)
    fmt.setProfile(QSurfaceFormat.CoreProfile)
    fmt.setAlphaBufferSize(8)
    fmt.setSamples(4)
    return fmt


class DesktopPetEmote(QOpenGLWidget):
    def __init__(self, parent=None) -> None:
        super().__init__(parent, Qt.Window | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.emote_model = Model(
            MODEL_PATH, timeline="待機ループ00", mouse_follow=True, blink=True, physics=True, background=None,
        )
        self.setWindowTitle("emote-py · 桌面宠物")
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setFormat(_surface_format())
        self.setTextureFormat(GL_RGBA8)
        self.setAutoFillBackground(False)
        self.setFocusPolicy(Qt.StrongFocus)
        self._windowed_geometry: QRect | None = None
        self._drag_offset: QPoint | None = None
        self.is_ctrl_pressed = False
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.PreciseTimer)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self.update)

    def _current_screen(self) -> QScreen | None:
        window = self.windowHandle()
        screen = window.screen() if window is not None else None
        return screen or QApplication.screenAt(self.frameGeometry().center()) or QApplication.primaryScreen()

    # 有用！
    def _set_fullscreen(self, enabled: bool = True) -> None:
        if enabled and self._windowed_geometry is None:
            screen = self._current_screen()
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

    SetFullscreen = _set_fullscreen

    def showFullScreen(self) -> None:
        self._set_fullscreen()
        self.show()

    def showNormal(self) -> None:
        self._set_fullscreen(False)
        super().showNormal()

    def initializeGL(self) -> None:
        context = self.context()
        if context is not None:
            context.aboutToBeDestroyed.connect(self._release_gl)

    def resizeGL(self, width: int, height: int) -> None:
        self.emote_model.Resize(width, height, self.devicePixelRatioF())
        self._sync_viewport_origin()

    def paintGL(self) -> None:
        if self.emote_model.mouse_follow_enabled:
            local = self.mapFromGlobal(QCursor.pos())
            self.emote_model.Drag(local.x(), local.y())
        self.emote_model.Update()
        self.emote_model.Draw()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._sync_viewport_origin()
        self._timer.start()

    def moveEvent(self, event) -> None:
        super().moveEvent(event)
        self._sync_viewport_origin()

    def _sync_viewport_origin(self) -> None:
        origin = self.mapToGlobal(QPoint())
        self.emote_model.SetViewportOrigin(origin.x(), origin.y())

    def hideEvent(self, event) -> None:
        self._timer.stop()
        super().hideEvent(event)

    def _release_gl(self) -> None:
        if self.emote_model.is_initialized:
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
        if event.key() == Qt.Key_Left:
            self.is_ctrl_pressed = True
        super().keyPressEvent(event)

    def keyReleaseEvent(self, event: QKeyEvent) -> None:
        if self.is_ctrl_pressed and event.key() == Qt.Key_Left:
            self.is_ctrl_pressed = False
        super().keyReleaseEvent(event)

    def wheelEvent(self, event: QWheelEvent) -> None:
        delta = event.angleDelta().y()
        if delta:
            step = 0.01 if delta > 0 else -0.01
            self.emote_model.SetScale(max(0.01, self.emote_model.scale + step))
        super().wheelEvent(event)


if __name__ == "__main__":
    QSurfaceFormat.setDefaultFormat(_surface_format())
    app = QApplication([])
    window = DesktopPetEmote()
    window.showFullScreen()
    raise SystemExit(app.exec_())
