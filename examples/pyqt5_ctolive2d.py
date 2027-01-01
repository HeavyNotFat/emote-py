"""Easily use live2d or emote in your project"""
from typing import Literal

ENGINE: Literal['emote', 'live2d'] = "emote"
if ENGINE == "emote":
    import emote as engine
    model_path = "chara.psb"
else:
    import live2d as engine  # pip install live2d-py
    model_path = r"D:\Downloads\hiyori_zh-Hans\hiyori_pro_t11.model3.json"

from PyQt5.Qt import QCursor, QPoint, QApplication
from PyQt5.QtWidgets import QOpenGLWidget


class LeastImplement(QOpenGLWidget):
    def __init__(self):
        super().__init__()
        self.setMouseTracking(True)
        self.model = engine.Model()
        if ENGINE == "emote":
            self.model.SetMouseFollow(True)
            self.model.SetPhysics(True)

        self.startTimer(10)

    def timerEvent(self, a0, /):
        self.update()
        local = self.mapFromGlobal(QCursor.pos())
        self.model.Drag(local.x(), local.y())

    def initializeGL(self) -> None:
        if ENGINE == "live2d": engine.glInit()
        self.model.LoadModelJson(model_path)

    def resizeGL(self, width: int, height: int) -> None:
        self.model.Resize(width, height)
        if ENGINE == "emote":
            origin = self.mapToGlobal(QPoint())
            self.model.SetViewportOrigin(origin.x(), origin.y())

    def paintGL(self) -> None:
        self.model.Update()
        self.model.Draw()


if ENGINE == "live2d":
    engine.init()
if __name__ == "__main__":
    app = QApplication([])
    window = LeastImplement()
    window.show()
    app.exec_()

