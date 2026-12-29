from __future__ import annotations

from pathlib import Path
import sys

from PyQt5.Qt import Qt
from PyQt5.QtCore import QElapsedTimer, QPoint, QTimer
from PyQt5.QtGui import QKeyEvent, QMouseEvent, QSurfaceFormat
from PyQt5.QtWidgets import QApplication, QOpenGLWidget

from emote import EmoteGL

ROOT = Path(__file__).resolve().parent.parent
MODEL_PATH = ROOT / "examples" / "chara.psb"
# MODEL_PATH = ROOT / "Resources" / "models" / "chocola-swimsuit-a.pure.psb"


def _surface_format() -> QSurfaceFormat:
    """返回带 8 位 alpha 的 OpenGL 表面格式。"""
    fmt = QSurfaceFormat()
    fmt.setVersion(3, 3)
    fmt.setProfile(QSurfaceFormat.CoreProfile)
    fmt.setAlphaBufferSize(8)
    fmt.setSwapBehavior(QSurfaceFormat.DoubleBuffer)
    fmt.setSamples(4)
    return fmt


class EmoteView(QOpenGLWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFormat(_surface_format())
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.setAutoFillBackground(False)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setWindowTitle("emote-py translucent background")

        self.emote_model = EmoteGL()
        # EmoteGL 默认清屏色不透明；透明窗口必须把 clear alpha 设为 0。
        self.emote_model.SetBackground((0, 0, 0, 0))

        self._drag_offset: QPoint | None = None

        self._clock = QElapsedTimer()
        self._clock.start()
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.PreciseTimer)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._advance)
        self._timer.start()

    def initializeGL(self):
        self.emote_model.Initialize()
        self.emote_model.LoadModel(str(MODEL_PATH))
        self.emote_model.PlayTimeline("待機ループ00")

    def resizeGL(self, width, height):
        self.emote_model.Resize(width, height, self.devicePixelRatioF())

    def paintGL(self):
        self.emote_model.Draw()

    def _advance(self):
        seconds = self._clock.nsecsElapsed() / 1_000_000_000.0
        self._clock.restart()
        self.advanceFrame(min(seconds, 0.1))

    def advanceFrame(self, seconds):
        if self.emote_model.Advance(seconds):
            self.update()

    def mousePressEvent(self, event: QMouseEvent):
        if event.button() == Qt.LeftButton:
            self._drag_offset = event.globalPos() - self.frameGeometry().topLeft()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent):
        if self._drag_offset is not None and event.buttons() & Qt.LeftButton:
            self.move(event.globalPos() - self._drag_offset)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent):
        if event.button() == Qt.LeftButton:
            self._drag_offset = None
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event: QKeyEvent):
        if event.key() == Qt.Key_Escape:
            self.close()
            return
        super().keyPressEvent(event)

    def closeEvent(self, event):
        self._timer.stop()
        self.makeCurrent()
        try:
            self.emote_model.Release()
        finally:
            self.doneCurrent()
        super().closeEvent(event)


if __name__ == "__main__":
    # 必须在 QApplication 创建前设置默认格式，QOpenGLWidget 才能拿到 alpha 缓冲。
    QSurfaceFormat.setDefaultFormat(_surface_format())
    app = QApplication(sys.argv)
    window = EmoteView()
    window.resize(360, 620)
    window.show()
    sys.exit(app.exec_())
