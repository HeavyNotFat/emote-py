"""EMOTE"""
from PyQt5.QtGui import QCursor

import emote

from PyQt5.Qt import Qt, QPoint
from PyQt5.QtWidgets import QOpenGLWidget, QApplication


class LeastImplement(QOpenGLWidget):
    def __init__(self):
        super().__init__()
        self.setMouseTracking(True)
        self.model = emote.LAppModel()
        self.model.SetMouseFollow(True)

        self.startTimer(10)

    def initializeGL(self) -> None:
        self.model.LoadModel("chara.psb")

    def timerEvent(self, a0, /):
        self.update()
        local = self.mapFromGlobal(QCursor.pos())
        self.model.Drag(local.x(), local.y())

    def resizeGL(self, width: int, height: int) -> None:
        self.model.Resize(width, height, self.devicePixelRatioF())
        origin = self.mapToGlobal(QPoint())
        self.model.SetViewportOrigin(origin.x(), origin.y())

    def paintGL(self) -> None:
        self.model.Update()
        self.model.Draw()


if __name__ == "__main__":
    app = QApplication([])
    window = LeastImplement()
    window.show()
    app.exec_()

