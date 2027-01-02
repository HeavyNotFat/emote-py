from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from weakref import WeakKeyDictionary

import numpy as np
from PyQt5.QtCore import QSignalBlocker, Qt, pyqtSignal
from PyQt5.QtGui import QColor, QIcon, QImage, QImageReader, QPainter, QPalette, QPixmap
from PyQt5.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from emote import EmoteModel, Model
from emote.shader.gl_api import DEFAULT_BACKGROUND


_WHITE = (255, 255, 255)


def _form() -> QFormLayout:
    form = QFormLayout()
    form.setContentsMargins(0, 0, 0, 0)
    form.setHorizontalSpacing(8)
    form.setVerticalSpacing(4)
    form.setLabelAlignment(Qt.AlignLeft | Qt.AlignVCenter)
    form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
    return form


def _section(layout: QVBoxLayout, title: str) -> QVBoxLayout:
    section = QVBoxLayout()
    section.setSpacing(4)
    heading = QLabel(title)
    heading.setObjectName("sectionTitle")
    font = heading.font()
    font.setBold(True)
    heading.setFont(font)
    section.addWidget(heading)
    layout.addLayout(section)
    return section


def _row(*widgets: QWidget) -> QHBoxLayout:
    layout = QHBoxLayout()
    layout.setSpacing(8)
    for widget in widgets:
        layout.addWidget(widget)
    return layout


def _axes(first: str, left: QWidget, second: str, right: QWidget) -> QHBoxLayout:
    first_label, second_label = QLabel(first), QLabel(second)
    first_label.setBuddy(left)
    second_label.setBuddy(right)
    return _row(first_label, left, second_label, right)


def _decimal(
    name: str, minimum: float, maximum: float, step: float, suffix: str = "", *, decimals: int = 1,
) -> QDoubleSpinBox:
    box = QDoubleSpinBox()
    box.setAccessibleName(name)
    box.setDecimals(decimals)
    box.setRange(minimum, maximum)
    box.setSingleStep(step)
    box.setSuffix(suffix)
    box.setKeyboardTracking(False)
    return box


def _integer(name: str, minimum: int, maximum: int, suffix: str = "") -> QSpinBox:
    box = QSpinBox()
    box.setAccessibleName(name)
    box.setRange(minimum, maximum)
    box.setSuffix(suffix)
    box.setKeyboardTracking(False)
    return box


def _color_button(button: QPushButton, color: QColor) -> None:
    swatch = QPixmap(14, 14)
    swatch.fill(color)
    painter = QPainter(swatch)
    painter.setPen(button.palette().color(QPalette.Mid))
    painter.drawRect(0, 0, 13, 13)
    painter.end()
    button.setText(color.name().upper())
    button.setIcon(QIcon(swatch))


def _mask_pixels(image: QImage) -> np.ndarray:
    fmt = QImage.Format_Alpha8 if image.hasAlphaChannel() else QImage.Format_Grayscale8
    converted = image.convertToFormat(fmt)
    if converted.isNull():
        raise ValueError("无法提取遮罩像素。")
    bits = converted.constBits()
    bits.setsize(converted.sizeInBytes())
    rows = np.frombuffer(bits, dtype=np.uint8).reshape(converted.height(), converted.bytesPerLine())
    return rows[:, :converted.width()].copy()


class _ElidedLabel(QLabel):
    def __init__(self) -> None:
        """创建允许中间省略的纯文本标签，避免长文本撑宽容器。"""
        super().__init__()
        self._full_text = ""
        self.setTextFormat(Qt.PlainText)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)

    def set_full_text(self, text: str, tooltip: str = "") -> None:
        """更新原始文本，并按标签当前宽度重新截断显示内容。

        :param text: 不省略的完整文本，也用作无障碍名称。
        :param tooltip: 提示文本；为空时使用完整文本。
        """
        self._full_text = text
        self.setToolTip(tooltip or text)
        self.setAccessibleName(text)
        self._elide()

    def resizeEvent(self, event) -> None:
        """标签尺寸改变后，根据可用宽度重新计算省略文本。

        :param event: Qt 提供的尺寸变化事件。
        """
        super().resizeEvent(event)
        self._elide()

    def _elide(self) -> None:
        self.setText(self.fontMetrics().elidedText(self._full_text, Qt.ElideMiddle, self.contentsRect().width()))


@dataclass
class _AppearanceState:
    background: tuple[int, ...] = DEFAULT_BACKGROUND
    rgb: tuple[int, int, int] = _WHITE
    alpha: int = 100
    mask: np.ndarray | None = None
    mask_path: str = ""
    mask_channel: str = ""
    custom_rect: bool = False
    rect: tuple[int, int, int, int] | None = None


class AppearancePanel(QWidget):
    changed = pyqtSignal()
    message = pyqtSignal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        """初始化调节视图、背景、乘色和 Alpha 遮罩的面板。

        :param parent: 可选的 Qt 父控件。
        """
        super().__init__(parent)
        self._model: Model | None = None
        self._states: WeakKeyDictionary[Model, _AppearanceState] = WeakKeyDictionary()
        self._state = _AppearanceState()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(12)
        self._build_view(_section(layout, "视图"))
        self._build_color(_section(layout, "背景与乘色"))
        self._build_mask(_section(layout, "Alpha 遮罩"))
        layout.addStretch()
        self.set_model(None)

    def set_model(self, model: Model | None) -> None:
        """切换外观编辑所绑定的模型，并按模型恢复面板状态。

        :param model: 视口使用的模型运行时；为 ``None`` 时禁用面板。
        """
        self._model = model
        self._state = self._states.setdefault(model, _AppearanceState()) if model is not None else _AppearanceState()
        background = model.background if model is not None else DEFAULT_BACKGROUND
        transparent = background[3] == 0
        if not transparent:
            self._state.background = background
        with QSignalBlocker(self._transparent):
            self._transparent.setChecked(transparent)
        self._background_button.setEnabled(not transparent)
        _color_button(self._background_button, QColor(*self._state.background[:3]))
        self._show_tint()
        self._mask_error.hide()
        self._show_mask()
        self.setEnabled(model is not None)
        self.refresh_view()

    def refresh_view(self) -> None:
        """读取当前视图变换，不触发控件回写；无模型时显示默认值。"""
        model = self._model
        values = (1.0, 1.0, 1.0, 0.0, 0.0, 0.0)
        if model is not None:
            values = (model.scale, model.scale_x, model.scale_y, *model.offset, model.rotation)
        for box, value in zip(self._view_fields, values):
            with QSignalBlocker(box):
                box.setValue(value)

    def _build_view(self, section: QVBoxLayout) -> None:
        self._scale = _decimal("整体缩放", 0.1, 8.0, 0.1, " ×", decimals=3)
        self._scale_x = _decimal("X 轴缩放", 0.01, 20.0, 0.1, decimals=3)
        self._scale_y = _decimal("Y 轴缩放", 0.01, 20.0, 0.1, decimals=3)
        self._offset_x = _decimal("X 轴偏移（逻辑像素）", -100000, 100000, 1)
        self._offset_y = _decimal("Y 轴偏移（逻辑像素）", -100000, 100000, 1)
        self._rotation = _decimal("顺时针旋转", 0.0, 359.9, 5, "°")
        self._rotation.setWrapping(True)
        self._view_fields = self._scale, self._scale_x, self._scale_y, self._offset_x, self._offset_y, self._rotation

        form = _form()
        form.addRow("缩放", self._scale)
        form.addRow("轴缩放", _axes("X", self._scale_x, "Y", self._scale_y))
        form.addRow("偏移 (px)", _axes("X", self._offset_x, "Y", self._offset_y))
        form.addRow("旋转", self._rotation)
        self._fit = QPushButton("适配视图")
        self._fit.setToolTip("重置缩放、偏移和旋转，使模型适配视口。")
        form.addRow(self._fit)
        section.addLayout(form)

        setters = "SetScale", "SetScaleX", "SetScaleY", "SetOffsetX", "SetOffsetY", "Rotate"
        for box, setter in zip(self._view_fields, setters):
            box.valueChanged.connect(lambda value, name=setter: self._change_view(name, value))
        self._fit.clicked.connect(self._fit_view)

    def _change_view(self, setter: str, value: float) -> None:
        if self._model is not None:
            getattr(self._model, setter)(value)
            self.changed.emit()

    def _fit_view(self) -> None:
        if self._model is not None:
            self._model.FitView()
            self.refresh_view()
            self.changed.emit()

    def _build_color(self, section: QVBoxLayout) -> None:
        self._background_button = QPushButton()
        self._background_button.setAccessibleName("选择背景颜色")
        self._transparent = QCheckBox("透明背景")
        self._transparent.setToolTip("背景以 Alpha 0 清屏，不改变模型的不透明度。")
        self._tint_button = QPushButton()
        self._tint_button.setAccessibleName("选择模型 RGB 乘色")
        self._reset_tint_button = QPushButton("恢复")
        self._reset_tint_button.setAccessibleName("恢复模型乘色与 Alpha")
        self._alpha = _integer("模型 Alpha 乘数", 0, 100, " %")
        self._alpha.setToolTip("整体不透明度乘数：0% 隐藏模型，100% 保留原有 Alpha。")

        form = _form()
        form.addRow("背景", _row(self._background_button, self._transparent))
        form.addRow("模型 RGB", _row(self._tint_button, self._reset_tint_button))
        form.addRow("模型 Alpha", self._alpha)
        section.addLayout(form)

        self._background_button.clicked.connect(self._choose_background)
        self._transparent.toggled.connect(self._change_background)
        self._tint_button.clicked.connect(self._choose_tint)
        self._alpha.valueChanged.connect(self._change_alpha)
        self._reset_tint_button.clicked.connect(self._reset_tint)

    def _show_tint(self) -> None:
        _color_button(self._tint_button, QColor(*self._state.rgb))
        with QSignalBlocker(self._alpha):
            self._alpha.setValue(self._state.alpha)
        self._reset_tint_button.setEnabled(self._state.rgb != _WHITE or self._state.alpha != 100)

    def _choose_background(self) -> None:
        if self._model is None:
            return
        color = QColorDialog.getColor(QColor(*self._state.background[:3]), self, "选择背景颜色")
        if color.isValid():
            self._state.background = color.getRgb()
            _color_button(self._background_button, color)
            self._change_background(False)

    def _change_background(self, transparent: bool) -> None:
        if self._model is not None:
            self._background_button.setEnabled(not transparent)
            self._model.SetBackground(None if transparent else self._state.background)
            self.changed.emit()

    def _choose_tint(self) -> None:
        if self._model is None:
            return
        color = QColorDialog.getColor(QColor(*self._state.rgb), self, "选择模型 RGB 乘色")
        if color.isValid():
            self._state.rgb = color.red(), color.green(), color.blue()
            self._change_tint()

    def _change_alpha(self, value: int) -> None:
        self._state.alpha = value
        self._change_tint()

    def _reset_tint(self) -> None:
        self._state.rgb = _WHITE
        self._state.alpha = 100
        self._change_tint()

    def _change_tint(self) -> None:
        if self._model is not None:
            self._model.SetColor((*self._state.rgb, self._state.alpha * 255 / 100))
            self._show_tint()
            self.changed.emit()

    def _build_mask(self, section: QVBoxLayout) -> None:
        self._mask_info = _ElidedLabel()
        self._mask_info.setObjectName("hint")
        self._mask_error = QLabel("无法读取遮罩图片，请选择其他文件。")
        self._mask_error.setWordWrap(True)
        self._open_mask_button = QPushButton("打开图片…")
        self._open_mask_button.setToolTip("优先使用图片的 Alpha 通道；无 Alpha 通道时使用灰度。")
        self._clear_mask_button = QPushButton("清除")
        self._clear_mask_button.setAccessibleName("清除 Alpha 遮罩")
        self._custom_rect = QCheckBox("自定义矩形（逻辑像素）")
        self._custom_rect.setToolTip("从视口左上角定位。未选中时，遮罩随视口铺满画面。")

        self._rect_widget = QWidget()
        rect_layout = _form()
        self._rect_widget.setLayout(rect_layout)
        self._rect_x = _integer("遮罩左边（逻辑像素）", -999999, 999999)
        self._rect_y = _integer("遮罩上边（逻辑像素）", -999999, 999999)
        self._rect_width = _integer("遮罩宽度（逻辑像素）", 1, 999999)
        self._rect_height = _integer("遮罩高度（逻辑像素）", 1, 999999)
        self._rect_fields = self._rect_x, self._rect_y, self._rect_width, self._rect_height
        rect_layout.addRow("位置", _axes("X", self._rect_x, "Y", self._rect_y))
        rect_layout.addRow("尺寸", _axes("宽", self._rect_width, "高", self._rect_height))

        section.addLayout(_row(self._open_mask_button, self._clear_mask_button))
        section.addWidget(self._mask_info)
        section.addWidget(self._mask_error)
        section.addWidget(self._custom_rect)
        section.addWidget(self._rect_widget)
        self._open_mask_button.clicked.connect(self._choose_mask)
        self._clear_mask_button.clicked.connect(self._clear_mask)
        self._custom_rect.toggled.connect(self._toggle_rect)
        for box in self._rect_fields:
            box.valueChanged.connect(self._change_rect)

    def _choose_mask(self) -> None:
        if self._model is None:
            return
        path, _ = QFileDialog.getOpenFileName(
            self, "打开 Alpha 遮罩", self._state.mask_path,
            "图片 (*.png *.jpg *.jpeg *.webp *.bmp *.gif *.tif *.tiff);;所有文件 (*)",
        )
        if not path:
            return

        reader = QImageReader(path)
        reader.setAutoTransform(True)
        image = reader.read()
        try:
            if image.isNull():
                raise ValueError(reader.errorString())
            pixels = _mask_pixels(image)
        except ValueError as exc:
            self._mask_error.show()
            self.message.emit(f"无法读取遮罩：{exc}")
            return

        self._state.mask = pixels
        self._state.mask_path = path
        self._state.mask_channel = "Alpha" if image.hasAlphaChannel() else "灰度"
        self._mask_error.hide()
        self._show_mask()
        self._apply_mask()

    def _clear_mask(self) -> None:
        self._state.mask = None
        self._state.mask_path = self._state.mask_channel = ""
        self._state.custom_rect = False
        self._state.rect = None
        self._mask_error.hide()
        self._show_mask()
        self._apply_mask()

    def _show_mask(self) -> None:
        state = self._state
        if state.mask is None:
            self._mask_info.set_full_text("未加载遮罩")
        else:
            name = Path(state.mask_path).name
            self._mask_info.set_full_text(f"{name} · {state.mask_channel}", state.mask_path)
        self._clear_mask_button.setEnabled(state.mask is not None)
        self._custom_rect.setEnabled(state.mask is not None)
        with QSignalBlocker(self._custom_rect):
            self._custom_rect.setChecked(state.custom_rect)
        self._rect_widget.setVisible(state.custom_rect)
        if state.rect is not None:
            for box, value in zip(self._rect_fields, state.rect):
                with QSignalBlocker(box):
                    box.setValue(value)

    def _toggle_rect(self, custom: bool) -> None:
        if self._model is None or self._state.mask is None:
            return
        self._state.custom_rect = custom
        if custom and self._state.rect is None:
            width, height = self._model.GetCanvasSize()
            self._state.rect = (0, 0, int(width), int(height))
        self._show_mask()
        self._apply_mask()

    def _change_rect(self) -> None:
        if self._state.custom_rect:
            self._state.rect = (
                self._rect_x.value(), self._rect_y.value(), self._rect_width.value(), self._rect_height.value(),
            )
            self._apply_mask()

    def _apply_mask(self) -> None:
        if self._model is not None:
            rect = self._state.rect if self._state.custom_rect else None
            self._model.SetMask(self._state.mask, rect=rect)
            self.changed.emit()


@dataclass
class _PartState:
    asset: EmoteModel | None
    opacity: dict[str, int] = field(default_factory=dict)


class PartsPanel(QWidget):
    changed = pyqtSignal()
    message = pyqtSignal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        """初始化可筛选部件并调节部件不透明度的面板。

        :param parent: 可选的 Qt 父控件。
        """
        super().__init__(parent)
        self._model: Model | None = None
        self._states: WeakKeyDictionary[Model, _PartState] = WeakKeyDictionary()
        self._state: _PartState | None = None
        self._labels: list[str] = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        self._search = QLineEdit()
        self._search.setPlaceholderText("筛选部件或绘制标签")
        self._search.setAccessibleName("筛选部件或绘制标签")
        self._search.setClearButtonEnabled(True)
        self._list = QListWidget()
        self._list.setAccessibleName("活跃部件和绘制标签")
        self._list.setAlternatingRowColors(True)
        self._list.setUniformItemSizes(True)
        self._list.setTextElideMode(Qt.ElideRight)
        self._empty = QLabel(alignment=Qt.AlignCenter)
        self._empty.setObjectName("hint")
        self._empty.setWordWrap(True)

        self._opacity = _integer("所选部件不透明度", 0, 100, " %")
        self._opacity.setToolTip("0% 隐藏该部件，100% 保留各图层原有的不透明度。")
        self._restore = QPushButton("恢复")
        self._restore.setAccessibleName("恢复所选部件的不透明度")
        opacity_label = QLabel("不透明度")
        opacity_label.setBuddy(self._opacity)

        layout.addWidget(self._search)
        layout.addWidget(self._list, 1)
        layout.addWidget(self._empty, 1)
        layout.addLayout(_row(opacity_label, self._opacity, self._restore))

        self._search.textChanged.connect(self._show_parts)
        self._search.returnPressed.connect(self._list.setFocus)
        self._list.currentItemChanged.connect(self._show_opacity)
        self._opacity.valueChanged.connect(self._set_opacity)
        self._restore.clicked.connect(lambda: self._opacity.setValue(100))
        self._show_parts()

    def set_model(self, model: Model | None) -> None:
        """绑定模型并显示其当前姿态中的活跃部件。

        :param model: 视口使用的模型运行时；为 ``None`` 时清空部件列表。
        """
        self._model = model
        self.refresh()

    def refresh(self) -> None:
        """同步活跃部件列表，切换模型或资源时清除筛选条件。"""
        model = self._model
        state = None
        if model is not None:
            state = self._states.get(model)
            if state is None or state.asset is not model.model:
                state = _PartState(model.model)
                self._states[model] = state
        labels = model.GetPartIds() if model is not None else []
        changed_asset = self._state is not state
        if changed_asset:
            with QSignalBlocker(self._search):
                self._search.clear()
            with QSignalBlocker(self._list):
                self._list.clear()
        self._state = state
        if changed_asset or labels != self._labels:
            self._labels = labels
            self._show_parts()

    def _show_parts(self) -> None:
        query = self._search.text().strip().casefold()
        current = self._list.currentItem()
        selected = current.text() if current is not None else None
        matches = [label for label in self._labels if query in label.casefold()]
        with QSignalBlocker(self._list):
            self._list.clear()
            for label in matches:
                item = QListWidgetItem(label)
                item.setToolTip(label)
                self._list.addItem(item)
            if matches:
                self._list.setCurrentRow(matches.index(selected) if selected in matches else 0)

        self._search.setEnabled(self._state is not None)
        self._list.setVisible(bool(matches))
        self._empty.setVisible(not matches)
        if self._state is None or self._state.asset is None:
            self._empty.setText("打开模型后可浏览部件。")
        elif not self._labels:
            self._empty.setText("当前姿势没有活跃部件。")
        else:
            self._empty.setText("没有匹配的标签。可清除筛选后再试。")
        self._show_opacity()

    def _show_opacity(self) -> None:
        current = self._list.currentItem()
        enabled = current is not None and self._state is not None
        value = self._state.opacity.get(current.text(), 100) if enabled else 100
        with QSignalBlocker(self._opacity):
            self._opacity.setValue(value)
        self._opacity.setEnabled(enabled)
        self._restore.setEnabled(enabled and value != 100)

    def _set_opacity(self, value: int) -> None:
        current = self._list.currentItem()
        if self._model is None or self._state is None or current is None:
            return
        label = current.text()
        try:
            index = self._model.GetPartIds().index(label)
        except ValueError:
            self.refresh()
            self.message.emit("所选部件已不在当前姿势中。")
            return
        self._model.SetPartOpacity(index, value / 100)
        # 按标签记录面板的编辑值，避免姿势改变导致绘制索引重新排列。
        if value == 100:
            self._state.opacity.pop(label, None)
        else:
            self._state.opacity[label] = value
        self._restore.setEnabled(value != 100)
        self.changed.emit()
