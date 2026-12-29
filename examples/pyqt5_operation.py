from __future__ import annotations

from pathlib import Path
import sys

from PyQt5.Qt import Qt
from PyQt5.QtCore import QElapsedTimer, QEvent, QTimer
from PyQt5.QtGui import QKeyEvent, QMouseEvent, QSurfaceFormat
from PyQt5.QtWidgets import QApplication, QOpenGLWidget

from emote import EmoteGL

ROOT = Path(__file__).resolve().parent.parent
# MODEL_PATH = ROOT / "examples" / "chara.psb"
MODEL_PATH = ROOT / "Resources" / "models" / "chocola-lolita.pure.psb"
print(MODEL_PATH)


def _surface_format() -> QSurfaceFormat:
    """返回 OpenGL 3.3 Core 表面格式。"""
    fmt = QSurfaceFormat()
    fmt.setVersion(3, 3)
    fmt.setProfile(QSurfaceFormat.CoreProfile)
    fmt.setSwapBehavior(QSurfaceFormat.DoubleBuffer)
    fmt.setSamples(4)
    return fmt


class EmoteView(QOpenGLWidget):
    """演示物理、指针跟随和自动眨眼的 QOpenGLWidget 视图。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("emote-py operation")
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)

        self.emote_model = EmoteGL()
        self.emote_model.SetPhysicsSystemEnable(True)
        self.emote_model.SetMouseFollowEnable(True)
        self.emote_model.SetBlinkEyeEnable(True)
        self._refresh_title()

        self._clock = QElapsedTimer()
        self._clock.start()
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.PreciseTimer)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._advance)
        self._timer.start()

    def _refresh_title(self) -> None:
        """在窗口标题中显示三个开关状态和快捷键提示。"""
        physics = "开" if self.emote_model.PhysicsSystemEnabled else "关"
        mouse = "开" if self.emote_model.MouseFollowEnabled else "关"
        blink = "开" if self.emote_model.BlinkEyeEnabled else "关"
        self.setWindowTitle(f"emote-py operation | P 物理:{physics} M 指针:{mouse} B 眨眼:{blink}")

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
        if self.emote_model.Advance(min(seconds, 0.1)):
            self.update()

    def mouseMoveEvent(self, event: QMouseEvent):
        self.emote_model.SetMousePosition(event.x(), event.y())
        super().mouseMoveEvent(event)

    def leaveEvent(self, event: QEvent):
        self.emote_model.SetMousePosition(self.width() / 2.0, self.height() / 2.0)
        super().leaveEvent(event)

    def keyPressEvent(self, event: QKeyEvent):
        if event.key() == Qt.Key_Escape:
            self.close()
            return
        if event.key() == Qt.Key_P:
            self.emote_model.SetPhysicsSystemEnable(not self.emote_model.PhysicsSystemEnabled)
            self._refresh_title()
            return
        if event.key() == Qt.Key_M:
            self.emote_model.SetMouseFollowEnable(not self.emote_model.MouseFollowEnabled)
            self._refresh_title()
            return
        if event.key() == Qt.Key_B:
            self.emote_model.SetBlinkEyeEnable(not self.emote_model.BlinkEyeEnabled)
            self._refresh_title()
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
    QSurfaceFormat.setDefaultFormat(_surface_format())
    app = QApplication(sys.argv)
    window = EmoteView()
    window.resize(420, 700)
    window.show()
    sys.exit(app.exec_())
