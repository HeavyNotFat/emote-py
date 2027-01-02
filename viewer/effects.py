from __future__ import annotations

from PyQt5.QtCore import QSignalBlocker, Qt, pyqtSignal
from PyQt5.QtWidgets import (
    QAbstractItemView, QCheckBox, QFormLayout, QGridLayout, QGroupBox, QHeaderView,
    QLabel, QSpinBox, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from emote import Model
from emote.operation.physics import MAX_PHYSICS_PRECISION

_CATEGORIES = {"bust": "胸部", "hair": "头发", "parts": "配件"}


class EffectsPanel(QWidget):
    changed = pyqtSignal()
    hover_probe_changed = pyqtSignal(bool)
    touch_changed = pyqtSignal(bool)

    def __init__(self) -> None:
        """初始化姿态自动化、物理设置和预览交互面板。"""
        super().__init__()
        self._model: Model | None = None
        self._output_rows: list[tuple[str, QTableWidgetItem]] = []

        self.breath = QCheckBox("自动呼吸")
        self.blink = QCheckBox("自动眨眼")
        self.follow = QCheckBox("鼠标跟随")
        self.physics = QCheckBox("物理模拟")
        self.breath.setObjectName("breathEnabled")
        self.blink.setObjectName("blinkEnabled")
        self.follow.setObjectName("followEnabled")
        self.physics.setObjectName("physicsEnabled")
        for control, method in (
            (self.breath, "SetAutoBreathEnable"), (self.blink, "SetAutoBlinkEnable"),
            (self.follow, "SetMouseFollow"), (self.physics, "SetPhysics"),
        ):
            control.toggled.connect(lambda value, method=method: self._apply(method, value))

        self.precision = QSpinBox()
        self.precision.setObjectName("physicsPrecision")
        self.precision.setAccessibleName("物理精度")
        self.precision.setRange(15, MAX_PHYSICS_PRECISION)
        self.precision.setSuffix(" Hz")
        self.precision.setToolTip("设置采样频率，不限制窗口渲染帧率。")
        self.precision.valueChanged.connect(lambda value: self._apply("SetPhysicsPrecision", value))
        self.depth = QSpinBox()
        self.depth.setObjectName("physicsDepth")
        self.depth.setRange(0, 2_147_483_647)
        self.depth.setAccessibleName("物理链条深度")
        self.depth.setSpecialValueText("完整链条")
        self.depth.setToolTip("限制每条发束或配件链的模拟段数；0 表示完整链条。")
        self.depth.valueChanged.connect(lambda value: self._apply("SetPhysicsDepth", value or None))

        hover_probe = QCheckBox("悬停时检测命中")
        hover_probe.toggled.connect(self.hover_probe_changed)
        touch = QCheckBox("点中模型时播放随机动作")
        touch.toggled.connect(self.touch_changed)
        self.outputs = QTableWidget(0, 3)
        self.outputs.setObjectName("physicsOutputs")
        self.outputs.setHorizontalHeaderLabels(["类别", "输出参数", "值"])
        self.outputs.verticalHeader().hide()
        self.outputs.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.outputs.setAlternatingRowColors(True)
        header = self.outputs.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeToContents)

        effects = QGroupBox("姿态自动化")
        grid = QGridLayout(effects)
        for i, control in enumerate((self.breath, self.blink, self.follow, self.physics)):
            grid.addWidget(control, i // 2, i % 2)
        quality = QGroupBox("物理质量")
        form = QFormLayout(quality)
        form.addRow("精度", self.precision)
        form.addRow("链条深度", self.depth)
        probes = QGroupBox("预览交互")
        probe_layout = QVBoxLayout(probes)
        probe_layout.addWidget(hover_probe)
        probe_layout.addWidget(touch)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(7)
        layout.addWidget(effects)
        layout.addWidget(quality)
        layout.addWidget(probes)
        title = QLabel("实时物理输出")
        title.setObjectName("sectionTitle")
        layout.addWidget(title)
        layout.addWidget(self.outputs, 1)
        self.set_model(None)

    def set_model(self, model: Model | None) -> None:
        """绑定模型并同步效果开关、物理设置和输出通道。

        :param model: 视口使用的模型运行时；为 ``None`` 时禁用面板并清空输出。
        """
        self._model = model
        self.setEnabled(model is not None)
        rows = []
        if model is not None:
            for control, enabled in (
                (self.breath, model.auto_breath_enabled), (self.blink, model.blink_enabled),
                (self.follow, model.mouse_follow_enabled), (self.physics, model.physics_enabled),
            ):
                with QSignalBlocker(control):
                    control.setChecked(enabled)
            with QSignalBlocker(self.precision), QSignalBlocker(self.depth):
                self.precision.setValue(model.physics_precision)
                self.depth.setValue(model.physics_depth or 0)
            rows = [(category, name) for category, names in model.physics_groups.items() for name in names]
        self.outputs.setRowCount(len(rows))
        self._output_rows.clear()
        for row, (category, name) in enumerate(rows):
            self.outputs.setItem(row, 0, QTableWidgetItem(_CATEGORIES.get(category, category)))
            self.outputs.setItem(row, 1, QTableWidgetItem(name))
            item = QTableWidgetItem()
            item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            self.outputs.setItem(row, 2, item)
            self._output_rows.append((name, item))
        self.refresh()

    def _apply(self, setter: str, value: bool | int | None) -> None:
        if self._model is not None:
            getattr(self._model, setter)(value)
            self.refresh()
            self.changed.emit()

    def refresh(self) -> None:
        """显示模型最近一次物理计算的输出；尚无数值的通道显示占位符。"""
        if self._model is not None:
            outputs = self._model.physics_outputs
            for name, item in self._output_rows:
                item.setText(f"{outputs[name]:+.3f}" if name in outputs else "—")
