from __future__ import annotations

from time import monotonic

from PyQt5.QtCore import QPoint, Qt, pyqtSignal
from PyQt5.QtGui import QImage, QMouseEvent, QSurfaceFormat, QWheelEvent
from PyQt5.QtWidgets import QOpenGLWidget

from emote import Model

PREVIEW_BACKGROUND = (26, 35, 47, 255)


def surface_format() -> QSurfaceFormat:
    fmt = QSurfaceFormat()
    fmt.setVersion(3, 3)
    fmt.setProfile(QSurfaceFormat.CoreProfile)
    fmt.setAlphaBufferSize(8)
    return fmt


class ModelViewport(QOpenGLWidget):
    pointer_text = pyqtSignal(str)
    view_changed = pyqtSignal()
    render_failed = pyqtSignal(str)

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("modelViewport")
        self.setAccessibleName("模型预览")
        self.setMouseTracking(True)
        self.setCursor(Qt.OpenHandCursor)
        self.setMinimumSize(240, 280)
        self.emote: Model | None = None
        self.hover_hit_test = False
        self.touch_motion = False
        self._press: QPoint | None = None
        self._pan_from: QPoint | None = None
        self._last_probe = 0.0
        self._draw_error: str | None = None

    def set_model(self, model: Model | None) -> None:
        self.release_gl()
        self.emote = model
        self._draw_error = None
        self._press = self._pan_from = None
        self.setCursor(Qt.OpenHandCursor)
        if model is not None:
            model.Resize(self.width(), self.height(), self.devicePixelRatioF())
        self.update()

    def initializeGL(self) -> None:
        if (context := self.context()) is not None:
            context.aboutToBeDestroyed.connect(self.release_gl)

    def resizeGL(self, width: int, height: int) -> None:
        if self.emote is not None:
            self.emote.Resize(width, height, self.devicePixelRatioF())

    def paintGL(self) -> None:
        if self.emote is None or self._draw_error is not None:
            return
        try:
            self.emote.Draw()
        except Exception as exc:
            # Qt 的绘制回调不能将异常抛回事件循环；同一故障只提示一次。
            self._draw_error = str(exc)
            self.render_failed.emit(f"渲染失败：{exc}")

    def release_gl(self) -> None:
        if self.emote is not None and self.emote.is_initialized and self.isValid():
            self.makeCurrent()
            try:
                self.emote.Release()
            finally:
                self.doneCurrent()

    def capture(self) -> QImage:
        if self.emote is None or self._draw_error is not None or not self.isValid():
            return QImage()
        return self.grabFramebuffer()

    def fit(self) -> None:
        if self.emote is not None:
            self.emote.FitView()
            self.view_changed.emit()
            self.update()

    def wheelEvent(self, event: QWheelEvent) -> None:
        if self.emote is not None and event.angleDelta().y():
            self.emote.ZoomBy(1.12 ** (event.angleDelta().y() / 120.0))
            self.view_changed.emit()
            self.update()
            event.accept()
            return
        super().wheelEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if self.emote is not None and event.button() == Qt.LeftButton:
            self._press = event.pos()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        model = self.emote
        if model is None:
            return
        pos = event.pos()
        if self._press is not None:
            if self._pan_from is None and (pos - self._press).manhattanLength() >= 4:
                self._pan_from = self._press
                self.setCursor(Qt.ClosedHandCursor)
            if self._pan_from is not None:
                delta = pos - self._pan_from
                self._pan_from = pos
                model.PanBy(delta.x(), delta.y())
                self.view_changed.emit()
                self.update()
        elif model.mouse_follow_enabled:
            model.Drag(event.localPos().x(), event.localPos().y())

        if self.hover_hit_test and self._pan_from is None and monotonic() - self._last_probe >= 0.07:
            self._probe(pos)
        event.accept()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self.emote is not None and event.button() == Qt.LeftButton:
            if self._press is not None and self._pan_from is None and self._probe(event.pos()) and self.touch_motion:
                self.emote.Touch(event.localPos().x(), event.localPos().y())
            self._press = self._pan_from = None
            self.setCursor(Qt.OpenHandCursor)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.LeftButton:
            self._press = self._pan_from = None
            self.fit()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def leaveEvent(self, event) -> None:
        if self.emote is not None and self.emote.mouse_follow_enabled:
            self.emote.Drag(self.width() / 2.0, self.height() / 2.0)
        super().leaveEvent(event)

    def _probe(self, pos: QPoint) -> bool:
        model = self.emote
        if model is None:
            return False
        self._last_probe = monotonic()
        origin = self.mapToGlobal(QPoint())
        screen = self.mapToGlobal(pos)
        model.SetViewportOrigin(origin.x(), origin.y())
        try:
            hit = model.IsInModelArea(screen.x(), screen.y())
        except ValueError as exc:
            self.pointer_text.emit(f"命中检测失败：{exc}")
            return False
        self.pointer_text.emit(f"{pos.x()}, {pos.y()} px   ·   {'命中模型' if hit else '背景'}")
        return hit
