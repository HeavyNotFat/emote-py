"""EMOTE"""
import emote
from PyQt5.Qt import Qt, QPoint, QCursor
from PyQt5.QtWidgets import (QOpenGLWidget, QApplication, QWidget,
                             QHBoxLayout, QVBoxLayout, QSlider, QLabel)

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


class MainWindow(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Emote Controller")
        self.setGeometry(300, 300, 500, 500)

        self.gl_widget = LeastImplement()

        self.panel = QWidget()
        self.panel_layout = QVBoxLayout(self.panel)
        self.panel.setFixedWidth(300) # 固定面板宽度

        def add_slider(title, min_val, max_val, default, callback):
            label = QLabel(f"{title}: {default/100:.2f}")
            slider = QSlider(Qt.Horizontal)
            slider.setRange(min_val, max_val)
            slider.setValue(default)
            slider.valueChanged.connect(lambda v: (
                label.setText(f"{title}: {v/100:.2f}"),
                callback(v / 100.0)
            ))
            self.panel_layout.addWidget(label)
            self.panel_layout.addWidget(slider)

        add_slider("Offset X", -5000, 5000, 0, self.gl_widget.model.SetOffsetX)
        add_slider("Offset Y", -5000, 5000, 0, self.gl_widget.model.SetOffsetY)

        add_slider("Scale", 10, 300, 100, self.gl_widget.model.SetScale)
        add_slider("Scale X", 10, 300, 100, self.gl_widget.model.SetScaleX)
        add_slider("Scale Y", 10, 300, 100, self.gl_widget.model.SetScaleY)

        rot_label = QLabel("Rotation: 0°")
        rot_slider = QSlider(Qt.Horizontal)
        rot_slider.setRange(0, 3600)
        rot_slider.valueChanged.connect(lambda v: (
            rot_label.setText(f"Rotation: {v/10:.0f}°"),
            self.gl_widget.model.Rotate(v / 10.0)
        ))
        self.panel_layout.addWidget(rot_label)
        self.panel_layout.addWidget(rot_slider)

        self.panel_layout.addStretch()

        main_layout = QHBoxLayout(self)
        main_layout.addWidget(self.gl_widget)
        main_layout.addWidget(self.panel)
        self.setLayout(main_layout)

if __name__ == "__main__":
    app = QApplication([])
    window = MainWindow()
    window.show()
    app.exec_()
