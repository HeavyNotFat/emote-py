from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
from PyQt5.QtGui import QSurfaceFormat
from PyQt5.QtWidgets import QApplication, QMainWindow, QMessageBox, QOpenGLWidget

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from emote import Model

MODEL_PATH = Path(__file__).resolve().with_name("chara.psb")


class _ColorPreview(QOpenGLWidget):
    def __init__(self, model: Path) -> None:
        super().__init__()
        self.emote = Model(model, background=(24, 28, 38, 255))
        self._alpha = np.zeros((1, 128), dtype=np.uint8)
        self._alpha[:, :64] = 255

    def initializeGL(self) -> None:
        context = self.context()
        if context is not None:
            context.aboutToBeDestroyed.connect(self._release_gl)

    def resizeGL(self, width: int, height: int) -> None:
        self.emote.Resize(width, height, self.devicePixelRatioF())

    def paintGL(self) -> None:
        self.emote.Update()
        self.emote.Draw()

    def _set_tint(self, enabled: bool) -> None:
        self.emote.SetColor((255, 170, 120, 210) if enabled else None)
        self.update()

    def _set_mask(self, enabled: bool) -> None:
        self.emote.SetMask(self._alpha if enabled else None)
        self.update()

    def _release_gl(self) -> None:
        if self.emote.is_initialized:
            self.makeCurrent()
            try:
                self.emote.Release()
            finally:
                self.doneCurrent()


class _ColorWindow(QMainWindow):
    def __init__(self, model: Path = MODEL_PATH) -> None:
        super().__init__()
        self._preview = _ColorPreview(model)
        self.setCentralWidget(self._preview)
        self.setWindowTitle("GeMote · 模型颜色与遮罩")
        self.resize(520, 680)
        toolbar = self.addToolBar("模型外观")
        toolbar.setMovable(False)
        tint = toolbar.addAction("暖色与半透明模型")
        tint.setCheckable(True)
        tint.toggled.connect(self._preview._set_tint)
        mask = toolbar.addAction("只显示左半边")
        mask.setCheckable(True)
        mask.toggled.connect(self._preview._set_mask)
        self.statusBar().showMessage("两个开关可单独使用或叠加。窗口背景始终不透明。")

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
        window = _ColorWindow()
    except (OSError, ValueError) as exc:
        QMessageBox.critical(None, "无法加载模型", str(exc))
        return 1
    window.show()
    return app.exec_()


if __name__ == "__main__":
    raise SystemExit(_main())
