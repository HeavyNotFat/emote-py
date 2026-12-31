from __future__ import annotations

import sys
from pathlib import Path

from PyQt5.QtCore import QEvent, QPoint, pyqtSignal
from PyQt5.QtGui import QMouseEvent, QSurfaceFormat
from PyQt5.QtWidgets import QApplication, QMainWindow, QMessageBox, QOpenGLWidget

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from emote import Model

MODEL_PATH = Path(__file__).resolve().with_name("chara.psb")
_HINT = "在模型与空白背景之间移动鼠标，观察命中状态。"


class _HitPreview(QOpenGLWidget):
    status_changed = pyqtSignal(str)

    def __init__(self, model: Path) -> None:
        super().__init__()
        self.emote = Model(model, background=(24, 28, 38, 255))
        self.setMouseTracking(True)

    def initializeGL(self) -> None:
        context = self.context()
        if context is not None:
            context.aboutToBeDestroyed.connect(self._release_gl)

    def resizeGL(self, width: int, height: int) -> None:
        self.emote.Resize(width, height, self.devicePixelRatioF())

    def paintGL(self) -> None:
        self.emote.Update()
        self.emote.Draw()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        origin = self.mapToGlobal(QPoint(0, 0))
        screen = event.globalPos()
        self.emote.SetViewportOrigin(origin.x(), origin.y())
        hit = self.emote.IsInModelArea(screen.x(), screen.y())
        label = "命中模型" if hit else "未命中模型"
        self.status_changed.emit(f"{label}  ·  屏幕坐标 ({screen.x()}, {screen.y()})")
        super().mouseMoveEvent(event)

    def leaveEvent(self, event: QEvent) -> None:
        self.status_changed.emit(_HINT)
        super().leaveEvent(event)

    def _release_gl(self) -> None:
        if self.emote.is_initialized:
            self.makeCurrent()
            try:
                self.emote.Release()
            finally:
                self.doneCurrent()


class _HitWindow(QMainWindow):
    def __init__(self, model: Path = MODEL_PATH) -> None:
        super().__init__()
        self._preview = _HitPreview(model)
        self.setCentralWidget(self._preview)
        self.setWindowTitle("GeMote · 全局坐标命中")
        self.resize(520, 680)
        self._preview.status_changed.connect(self.statusBar().showMessage)
        self.statusBar().showMessage(_HINT)

    def closeEvent(self, event) -> None:
        self._preview._release_gl()
        super().closeEvent(event)


def _main() -> int:
    fmt = QSurfaceFormat()
    fmt.setVersion(3, 3)
    fmt.setProfile(QSurfaceFormat.CoreProfile)
    QSurfaceFormat.setDefaultFormat(fmt)
    app = QApplication([])
    try:
        window = _HitWindow()
    except (OSError, ValueError) as exc:
        QMessageBox.critical(None, "无法加载模型", str(exc))
        return 1
    window.show()
    return app.exec_()


if __name__ == "__main__":
    raise SystemExit(_main())
