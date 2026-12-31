from __future__ import annotations

import sys
from pathlib import Path

from PyQt5.QtCore import QPoint, QTimer, Qt
from PyQt5.QtGui import QMouseEvent, QSurfaceFormat, QWheelEvent
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QAction,
    QApplication,
    QComboBox,
    QFileDialog,
    QHeaderView,
    QLabel,
    QMainWindow,
    QOpenGLWidget,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from emote import Model

ROOT = Path(__file__).resolve().parent.parent
_RESOURCE_MODEL = ROOT / "Resources" / "nekoparamodels" / "chocola-maid-a-with-bell.pure.psb"
MODEL_PATH = _RESOURCE_MODEL if _RESOURCE_MODEL.is_file() else ROOT / "examples" / "chara.psb"
_TIMELINE_PREFERENCE = ("首横振り", "挨拶", "sample_全自動_test")
_CATEGORY_NAMES = {"bust": "胸部", "hair": "头发", "parts": "配件"}


def _surface_format() -> QSurfaceFormat:
    fmt = QSurfaceFormat()
    fmt.setVersion(3, 3)
    fmt.setProfile(QSurfaceFormat.CoreProfile)
    fmt.setSwapBehavior(QSurfaceFormat.DoubleBuffer)
    fmt.setSamples(4)
    return fmt


class PhysicsPreview(QOpenGLWidget):
    def __init__(self, model: Path) -> None:
        super().__init__()
        self.emote = Model(model, background=(24, 28, 38, 255), physics=True)
        self._drag_origin: QPoint | None = None
        self.setMouseTracking(True)

    def initializeGL(self) -> None:
        context = self.context()
        if context is not None:
            context.aboutToBeDestroyed.connect(self.release_gl)

    def resizeGL(self, width: int, height: int) -> None:
        self.emote.Resize(width, height, self.devicePixelRatioF())

    def paintGL(self) -> None:
        self.emote.Draw()

    def wheelEvent(self, event: QWheelEvent) -> None:
        delta = event.angleDelta().y()
        if delta:
            self.emote.ZoomBy(1.12 ** (delta / 120.0))
            self.update()
        event.accept()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.LeftButton:
            self._drag_origin = event.pos()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._drag_origin is not None:
            delta = event.pos() - self._drag_origin
            self._drag_origin = event.pos()
            self.emote.PanBy(delta.x(), delta.y())
            self.update()
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.LeftButton:
            self._drag_origin = None
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.LeftButton:
            self.emote.FitView()
            self.update()
        super().mouseDoubleClickEvent(event)

    def release_gl(self) -> None:
        if self.emote.is_initialized:
            self.makeCurrent()
            try:
                self.emote.Release()
            finally:
                self.doneCurrent()


class PhysicsWindow(QMainWindow):
    def __init__(self, model: Path = MODEL_PATH) -> None:
        super().__init__()
        self.setWindowTitle("emote-py · 物理演示（头发 / 胸部 / 配件）")
        self.resize(1040, 760)
        self._model_path: Path | None = None
        self._timeline_label: str | None = None
        self._paused = False
        self._ticks = 0
        self._row_by_name: dict[str, int] = {}
        self._preview = PhysicsPreview(model)

        self._timeline = QComboBox()
        self._timeline.setMinimumWidth(180)
        self._timeline.setMaxVisibleItems(14)
        self._timeline.currentTextChanged.connect(self._select_timeline)

        self._outputs = QTableWidget(0, 3)
        self._outputs.setHorizontalHeaderLabels(["类别", "参数", "数值"])
        self._outputs.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self._outputs.setSelectionMode(QAbstractItemView.NoSelection)
        self._outputs.verticalHeader().setVisible(False)
        self._outputs.setAlternatingRowColors(True)
        self._outputs.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self._outputs.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self._outputs.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeToContents)

        panel = QWidget()
        panel_layout = QVBoxLayout(panel)
        panel_layout.setContentsMargins(8, 8, 8, 8)
        panel_layout.addWidget(QLabel("物理输出（实时）"))
        panel_layout.addWidget(self._outputs, 1)
        panel_layout.addWidget(QLabel(
            "锚点取自图层树中实际变形后的表面几何中心。\n"
            "模型没有的图层（例如部分侧发）会保持 0。"
        ))
        splitter = QSplitter(Qt.Horizontal)
        splitter.addWidget(self._preview)
        splitter.addWidget(panel)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([720, 320])
        self.setCentralWidget(splitter)

        toolbar = self.addToolBar("物理")
        toolbar.setMovable(False)
        self._open_action = toolbar.addAction("打开模型…", self._open_model)
        toolbar.addSeparator()
        toolbar.addWidget(QLabel(" 时间轴 "))
        toolbar.addWidget(self._timeline)
        self._pause_action = toolbar.addAction("暂停", self._toggle_pause)
        self._loop_action = toolbar.addAction("循环")
        self._loop_action.setCheckable(True)
        self._loop_action.setChecked(True)
        toolbar.addSeparator()
        self._physics_action = toolbar.addAction("物理")
        self._physics_action.setCheckable(True)
        self._physics_action.setChecked(True)
        self._physics_action.toggled.connect(self._toggle_physics)
        toolbar.addSeparator()
        toolbar.addAction("放大", lambda: self._zoom(1.12))
        toolbar.addAction("缩小", lambda: self._zoom(1.0 / 1.12))
        toolbar.addAction("适应窗口", self._fit_view)

        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.PreciseTimer)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._tick)
        self._timer.start()
        self._load_model(model)

    @property
    def model_path(self) -> Path | None:
        return self._model_path

    @property
    def timeline_combo(self) -> QComboBox:
        return self._timeline

    @property
    def output_table(self) -> QTableWidget:
        return self._outputs

    @property
    def physics_action(self) -> QAction:
        return self._physics_action

    def start_motion(self, label: str | None = None) -> None:
        label = label or self._timeline.currentText()
        if label:
            self._preview.emote.StartMotion(label, 0)
            self._timeline_label = label
            self._paused = False
            self._pause_action.setText("暂停")
            self._refresh_status()

    def _open_model(self) -> None:
        directory = str((self._model_path or MODEL_PATH).parent)
        filename, _ = QFileDialog.getOpenFileName(self, "打开模型", directory, "PSB 模型 (*.psb)")
        if filename:
            self._load_model(Path(filename))

    def _load_model(self, path: Path) -> None:
        try:
            self._preview.emote.LoadModelJson(path)
        except (OSError, ValueError) as exc:
            self.statusBar().showMessage(f"无法打开模型：{exc}")
            return
        self._model_path = path
        labels = [timeline.label for timeline in self._preview.emote.timelines]
        self._timeline.blockSignals(True)
        self._timeline.clear()
        self._timeline.addItems(labels)
        preferred = next((label for label in _TIMELINE_PREFERENCE if label in labels), "")
        if not preferred and labels:
            preferred = labels[0]
        self._timeline.setCurrentText(preferred)
        self._timeline.setEnabled(bool(labels))
        self._timeline.blockSignals(False)
        self._refresh_groups()
        if preferred:
            self.start_motion(preferred)
        else:
            self._timeline_label = None
            self._refresh_status()

    def _refresh_groups(self) -> None:
        groups = self._preview.emote.physics_groups
        rows = [
            (category, name)
            for category, names in groups.items()
            for name in names
        ]
        self._outputs.setRowCount(len(rows))
        self._row_by_name = {}
        for row, (category, name) in enumerate(rows):
            self._outputs.setItem(
                row, 0, QTableWidgetItem(_CATEGORY_NAMES.get(category, category)),
            )
            self._outputs.setItem(row, 1, QTableWidgetItem(name))
            self._outputs.setItem(row, 2, QTableWidgetItem("+0.000"))
            self._row_by_name[name] = row

    def _select_timeline(self, label: str) -> None:
        if label:
            self.start_motion(label)

    def _toggle_pause(self) -> None:
        self._paused = not self._paused
        if self._paused:
            self._preview.emote.SetPlaying(False)
            self._pause_action.setText("继续")
        else:
            self._pause_action.setText("暂停")
            if self._timeline_label:
                self._preview.emote.StartMotion(self._timeline_label, 0)
            else:
                self._preview.emote.SetPlaying(True)
        self._refresh_status()

    def _toggle_physics(self, enabled: bool) -> None:
        self._preview.emote.SetPhysics(enabled)
        self._refresh_status()

    def _tick(self) -> None:
        self._preview.emote.Update()
        self._preview.emote.RebuildGeometry()
        self._preview.update()
        self._ticks += 1
        if self._ticks % 6 == 0:
            self._update_outputs()
        if (
            not self._paused
            and self._loop_action.isChecked()
            and self._timeline_label
            and not self._preview.emote.is_playing
        ):
            self._preview.emote.SetPlaying(True)

    def _update_outputs(self) -> None:
        outputs = self._preview.emote.physics_outputs
        for name, row in self._row_by_name.items():
            item = self._outputs.item(row, 2)
            if item is not None:
                item.setText(f"{outputs.get(name, 0.0):+.3f}")

    def _zoom(self, factor: float) -> None:
        self._preview.emote.ZoomBy(factor)
        self._preview.update()

    def _fit_view(self) -> None:
        self._preview.emote.FitView()
        self._preview.update()

    def _refresh_status(self) -> None:
        physics = "开" if self._preview.emote.physics_enabled else "关"
        timeline = self._timeline_label or "无"
        state = "已暂停" if self._paused else "播放中"
        self.statusBar().showMessage(
            f"时间轴：{timeline} · {state} · 物理：{physics} · "
            "滚轮缩放 / 拖动平移 / 双击复位"
        )

    def closeEvent(self, event) -> None:
        self._timer.stop()
        self._preview.release_gl()
        super().closeEvent(event)


def _main() -> int:
    QSurfaceFormat.setDefaultFormat(_surface_format())
    app = QApplication([])
    window = PhysicsWindow()
    window.show()
    return app.exec_()


if __name__ == "__main__":
    raise SystemExit(_main())
