from __future__ import annotations

import sys
from pathlib import Path

from PyQt5.QtCore import QEvent, QTimer, Qt
from PyQt5.QtGui import QKeyEvent, QMouseEvent, QSurfaceFormat
from PyQt5.QtWidgets import QApplication, QOpenGLWidget

ROOT = Path(__file__).resolve().parent.parent
if not __package__:
    sys.path.insert(0, str(ROOT))

from emote import Model

PREFERRED_MODEL = ROOT / "Resources" / "models" / "chocola-lolita.pure.psb"
MODEL_PATH = PREFERRED_MODEL if PREFERRED_MODEL.is_file() else ROOT / "examples" / "chara.psb"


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
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)

        self.emote_model = Model(MODEL_PATH, mouse_follow=True, blink=True, physics=True)
        if self.emote_model.timelines:
            idle = "待機ループ00"
            timeline = idle if any(item.label == idle for item in self.emote_model.timelines) else 0
            label = timeline if isinstance(timeline, str) else self.emote_model.timelines[timeline].label
            self.emote_model.StartMotion(label, 0)
        self._refresh_title()

        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.PreciseTimer)
        self._timer.timeout.connect(self.update)
        self._timer.start(16)

    def _refresh_title(self) -> None:
        """在窗口标题中显示三个开关状态和快捷键提示。"""
        physics = "开" if self.emote_model.physics_enabled else "关"
        mouse = "开" if self.emote_model.mouse_follow_enabled else "关"
        blink = "开" if self.emote_model.blink_enabled else "关"
        self.setWindowTitle(f"emote-py operation | P 物理:{physics} M 指针:{mouse} B 眨眼:{blink}")

    def resizeGL(self, width: int, height: int) -> None:
        self.emote_model.Resize(width, height, self.devicePixelRatioF())

    def paintGL(self) -> None:
        self.emote_model.Update()
        self.emote_model.Draw()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        local = event.localPos()
        self.emote_model.Drag(local.x(), local.y())
        super().mouseMoveEvent(event)

    def leaveEvent(self, event: QEvent) -> None:
        self.emote_model.Drag(self.width() / 2.0, self.height() / 2.0)
        super().leaveEvent(event)

    def keyPressEvent(self, event: QKeyEvent):
        if event.key() == Qt.Key_Escape:
            self.close()
            return
        if event.key() == Qt.Key_P:
            self.emote_model.SetPhysics(not self.emote_model.physics_enabled)
            self._refresh_title()
            return
        if event.key() == Qt.Key_M:
            self.emote_model.SetMouseFollow(not self.emote_model.mouse_follow_enabled)
            self._refresh_title()
            return
        if event.key() == Qt.Key_B:
            self.emote_model.SetAutoBlinkEnable(not self.emote_model.blink_enabled)
            self._refresh_title()
            return
        super().keyPressEvent(event)

    def closeEvent(self, event):
        self._timer.stop()
        if self.isValid():
            self.makeCurrent()
            try:
                self.emote_model.Release()
            finally:
                self.doneCurrent()
        super().closeEvent(event)


if __name__ == "__main__":
    QSurfaceFormat.setDefaultFormat(_surface_format())
    app = QApplication([])
    window = EmoteView()
    window.resize(420, 700)
    window.show()
    sys.exit(app.exec_())
