from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from html import escape

from PyQt5.QtCore import QAbstractTableModel, QModelIndex, QSignalBlocker, Qt, pyqtSignal
from PyQt5.QtGui import QFontDatabase
from PyQt5.QtWidgets import (
    QAbstractItemView, QDoubleSpinBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
    QPushButton, QSlider, QTableView, QVBoxLayout, QWidget,
)

from emote import EmoteModel, Model


_METADATA_LISTS = (
    ("parameterList", "参数表"), ("variableList", "变量表"), ("instantVariableList", "瞬时变量"),
)
_SLIDER_STEPS = 1000


def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    try:
        number = float(value)
    except (ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def _format_edit(value: float) -> str:
    return repr(value).removesuffix(".0") if value else "0"


@dataclass
class _ParameterSpec:
    id: str
    sources: list[str] = field(default_factory=list)
    bounds: tuple[float, float] | None = None

    def include(self, value: object) -> None:
        """用有效的数值扩展参数的已知范围。

        :param value: 候选端点，只接受有限的数值或数值字符串，不接受布尔值。
        """
        if (number := _number(value)) is None:
            return
        low, high = self.bounds if self.bounds is not None else (number, number)
        self.bounds = min(low, number), max(high, number)

    @property
    def has_slider(self) -> bool:
        """判断已知参数范围是否能映射到滑杆。

        :returns: 存在两个不同的范围端点时为 ``True``。
        """
        return self.bounds is not None and self.bounds[0] < self.bounds[1]


def _collect_specs(asset: EmoteModel, groups: dict[str, tuple[str, ...]]) -> list[_ParameterSpec]:
    specs: dict[str, _ParameterSpec] = {}

    def add(label: object, source: str) -> _ParameterSpec | None:
        if not isinstance(label, str) or not label:
            return None
        spec = specs.setdefault(label, _ParameterSpec(label))
        if source not in spec.sources:
            spec.sources.append(source)
        return spec

    for key, source in _METADATA_LISTS:
        entries = asset.metadata.get(key)
        if not isinstance(entries, (list, tuple)):
            continue
        for entry in entries:
            if isinstance(entry, str):
                add(entry, source)
                continue
            if not isinstance(entry, dict):
                continue
            label = entry.get("label")
            spec = add(label if isinstance(label, str) else entry.get("id"), source)
            if spec is None:
                continue
            spec.include(entry.get("minValue"))
            spec.include(entry.get("maxValue"))
            for low_key, high_key in (("min", "max"), ("rangeBegin", "rangeEnd")):
                low, high = _number(entry.get(low_key)), _number(entry.get(high_key))
                if low is not None and high is not None:
                    spec.include(low)
                    spec.include(high)
            frames = entry.get("frameList")
            if isinstance(frames, (list, tuple)):
                for frame in frames:
                    if isinstance(frame, dict):
                        spec.include(frame.get("frame"))

    for actor in asset.objects.values():
        motions = actor.get("motion") if isinstance(actor, dict) else None
        if not isinstance(motions, dict):
            continue
        for motion in motions.values():
            entries = motion.get("parameter") if isinstance(motion, dict) else None
            if not isinstance(entries, (list, tuple)):
                continue
            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                source = "动作" if entry.get("enabled", 1) else "动作（停用）"
                spec = add(entry.get("id"), source)
                low, high = _number(entry.get("rangeBegin")), _number(entry.get("rangeEnd"))
                if spec is not None and low is not None and high is not None:
                    spec.include(low)
                    spec.include(high)

    # 时间轴和物理输出声明了通道，但它们的采样值不代表参数范围。
    for timeline in asset.timelines:
        for label in timeline.tracks:
            add(label, "时间轴")
    for labels in groups.values():
        for label in labels:
            add(label, "物理")
    return sorted(specs.values(), key=lambda spec: (spec.id.casefold(), spec.id))


@dataclass(frozen=True)
class _Edit:
    target: float | None = None
    weight: float = 1.0
    offset: float = 0.0


_AUTO = _Edit()


class _ParameterTable(QAbstractTableModel):
    HEADERS = ("参数 ID", "当前值", "范围 / 来源")

    def __init__(self, parent: QWidget) -> None:
        """初始化提供参数目录和姿态读数的只读 Qt 表格模型。

        :param parent: 管理表格模型生命周期的 Qt 控件。
        """
        super().__init__(parent)
        self.rows: list[_ParameterSpec] = []
        self._pose: dict[str, float] = {}
        self._value_font = QFontDatabase.systemFont(QFontDatabase.FixedFont)

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        """报告当前参数表中的行数。

        :param parent: Qt 查询的父索引，无效索引代表根层级。
        :returns: 根层级的参数行数；有效父索引下没有子行，返回 0。
        """
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        """报告参数表的固定列数。

        :param parent: Qt 查询的父索引，无效索引代表根层级。
        :returns: 根层级为 3；有效父索引下没有子列，返回 0。
        """
        return 0 if parent.isValid() else len(self.HEADERS)

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = Qt.DisplayRole) -> str | None:
        """提供 Qt 参数表的横向列标题。

        :param section: 从 0 开始的列索引。
        :param orientation: Qt 请求的表头方向。
        :param role: Qt 请求的数据角色，只有显示角色提供标题。
        :returns: 横向显示角色的列标题；其他方向或角色返回 ``None``。
        :raises IndexError: 查询横向列标题时，列索引无法索引表头。
        """
        if orientation == Qt.Horizontal and role == Qt.DisplayRole:
            return self.HEADERS[section]
        return None

    def data(self, index: QModelIndex, role: int = Qt.DisplayRole):
        """为参数表单元格提供显示文本、辅助信息或参数标识。

        :param index: 指定行和列的 Qt 模型索引。
        :param role: Qt 请求的数据角色，如显示文本、提示或用户数据。
        :returns: 与角色相应的文本、字体或对齐值；无对应数据时为 ``None``。
        :raises IndexError: 索引有效但其行号无法索引当前参数行时。
        """
        if not index.isValid():
            return None
        spec = self.rows[index.row()]
        column = index.column()
        if role == Qt.TextAlignmentRole and column == 1:
            return int(Qt.AlignRight | Qt.AlignVCenter)
        if role == Qt.FontRole and column == 1:
            return self._value_font
        if role == Qt.UserRole:
            return spec.id
        if role == Qt.DisplayRole:
            if column == 0:
                return spec.id
            if column == 1:
                current = self.current(spec.id)
                return "—" if current is None else f"{current:.7g}"
            if spec.bounds is not None:
                low, high = spec.bounds
                return f"{low:.6g}" if low == high else f"{low:.6g} … {high:.6g}"
            return " · ".join(spec.sources)
        if role == Qt.ToolTipRole:
            if column == 0:
                return f"<qt>{escape(spec.id)}</qt>"
            if column == 1:
                current = self.current(spec.id)
                return "当前姿态未写入此参数" if current is None else _format_edit(current)
            sources = "来源：" + "、".join(spec.sources)
            if spec.bounds is not None:
                low, high = spec.bounds
                return f"{sources}\n范围：{_format_edit(low)} 到 {_format_edit(high)}"
            return sources + "\n没有声明范围，可直接输入数值"
        return None

    def set_rows(self, rows: list[_ParameterSpec]) -> None:
        """替换可见参数行，并通知 Qt 视图重置模型索引。

        :param rows: 按显示顺序排列的参数定义列表。
        """
        self.beginResetModel()
        self.rows = rows
        self.endResetModel()

    def set_pose(self, pose: dict[str, float] | None) -> None:
        """记录最新姿态，并在读数变化时通知视图更新当前值列。

        :param pose: 参数 ID 到已求值数值的映射；为 ``None`` 时清空读数。
        """
        pose = pose or {}
        if pose == self._pose:
            return
        self._pose = dict(pose)
        if self.rows:
            self.dataChanged.emit(self.index(0, 1), self.index(len(self.rows) - 1, 1),
                                  [Qt.DisplayRole, Qt.ToolTipRole])

    def current(self, label: str) -> float | None:
        """查询最近一次同步的姿态参数读数。

        :param label: 要查询的参数 ID。
        :returns: 有限的参数数值；缺少有效读数时为 ``None``。
        """
        return _number(self._pose.get(label))


class ParameterPanel(QWidget):
    message = pyqtSignal(str)
    parameter_changed = pyqtSignal()

    def __init__(self, parent: QWidget | None = None) -> None:
        """初始化参数目录、实时读数和手工调节面板。

        :param parent: 可选的 Qt 父控件。
        """
        super().__init__(parent)
        self.setObjectName("parameterPanel")
        self._model: Model | None = None
        self._asset: EmoteModel | None = None
        self._specs: list[_ParameterSpec] = []
        self._selected: _ParameterSpec | None = None
        self._edits: dict[str, _Edit] = {}
        self._saved: dict[str, _Edit] | None = None

        self._search = QLineEdit()
        self._search.setObjectName("parameterSearch")
        self._search.setAccessibleName("搜索参数")
        self._search.setPlaceholderText("搜索参数 ID 或来源")
        self._search.setClearButtonEnabled(True)
        self._count = QLabel()
        self._empty = QLabel(alignment=Qt.AlignCenter)
        self._empty.setObjectName("parameterEmpty")
        self._empty.setWordWrap(True)

        self._table = QTableView()
        self._table.setObjectName("parameterTable")
        self._table.setAccessibleName("模型参数")
        self._data = _ParameterTable(self._table)
        self._table.setModel(self._data)
        self._table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SingleSelection)
        self._table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self._table.setAlternatingRowColors(True)
        self._table.setShowGrid(False)
        self._table.verticalHeader().hide()
        self._table.verticalHeader().setDefaultSectionSize(self.fontMetrics().height() + 8)
        header = self._table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        header.resizeSection(1, 84)
        header.resizeSection(2, 100)

        self._status = QLabel()
        self._status.setObjectName("parameterStatus")
        self._target = self._numeric_field("parameterValue", "设定值", "输入数值后按 Enter 或离开输入框应用。")
        self._weight = QDoubleSpinBox()
        self._weight.setObjectName("parameterWeight")
        self._weight.setAccessibleName("权重")
        self._weight.setToolTip("有设定值时参与混合：0 保持自动，1 完全使用设定值。")
        self._weight.setRange(0.0, 1.0)
        self._weight.setDecimals(4)
        self._weight.setSingleStep(0.05)
        self._weight.setKeyboardTracking(False)
        self._weight.setAlignment(Qt.AlignRight)
        self._offset = self._numeric_field("parameterOffset", "偏移", "叠加在混合后的数值上。")
        self._slider = QSlider(Qt.Horizontal)
        self._slider.setObjectName("parameterSlider")
        self._slider.setAccessibleName("设定值滑杆")
        self._slider.setRange(0, _SLIDER_STEPS)
        self._slider.setPageStep(_SLIDER_STEPS // 10)

        self._reset = self._button("parameterReset", "恢复自动", self._reset_selected)
        self._save = self._button("parameterSave", "保存快照", self._save_snapshot)
        self._load = self._button("parameterLoad", "载入快照", self._load_snapshot)
        self._reset_all_button = self._button("parameterResetAll", "重置全部", self._reset_all)
        self._save.setToolTip("保存当前模型的手工调节；切换模型后清除。")
        self._load.setToolTip("恢复本次加载模型后保存的快照。")
        self._reset_all_button.setToolTip("撤销全部手工调节，不删除已保存的快照。")

        self._editor = QWidget()
        editor = QVBoxLayout(self._editor)
        editor.setContentsMargins(0, 0, 0, 0)
        editor.setSpacing(4)
        editor.addLayout(self._row(self._label("设定值", self._target), self._target, self._slider))
        editor.addLayout(self._row(self._label("权重", self._weight), self._weight,
                                   self._label("偏移", self._offset), self._offset))

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)
        layout.addLayout(self._row(self._search, self._count))
        layout.addWidget(self._table, 1)
        layout.addWidget(self._empty, 1)
        layout.addLayout(self._row(self._status, self._reset))
        layout.addWidget(self._editor)
        layout.addLayout(self._row(self._save, self._load, self._reset_all_button))

        self._search.textChanged.connect(self._filter_rows)
        self._table.selectionModel().currentRowChanged.connect(self._select_row)
        self._target.editingFinished.connect(self._commit_target)
        self._weight.valueChanged.connect(self._change_weight)
        self._offset.editingFinished.connect(self._commit_offset)
        self._slider.valueChanged.connect(self._change_slider)
        self.set_model(None)

    @staticmethod
    def _row(*widgets: QWidget) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(8)
        for widget in widgets:
            row.addWidget(widget)
        return row

    @staticmethod
    def _label(text: str, buddy: QWidget) -> QLabel:
        label = QLabel(text)
        label.setBuddy(buddy)
        return label

    @staticmethod
    def _numeric_field(name: str, label: str, tip: str) -> QLineEdit:
        widget = QLineEdit()
        widget.setObjectName(name)
        widget.setAccessibleName(label)
        widget.setToolTip(tip + " 支持科学计数法。")
        widget.setAlignment(Qt.AlignRight)
        return widget

    @staticmethod
    def _button(name: str, text: str, action: Callable[[], None]) -> QPushButton:
        button = QPushButton(text)
        button.setObjectName(name)
        button.clicked.connect(action)
        return button

    def set_model(self, model: Model | None) -> None:
        """绑定运行时并重建参数目录；同一运行时重新加载也清理面板状态。

        清除面板的筛选条件、手工编辑记录和已保存的快照。

        :param model: 视口使用的模型运行时；为 ``None`` 时清空目录。
        """
        self._model = model
        self._asset = model.model if model is not None else None
        self._selected = None
        self._edits.clear()
        self._saved = None
        self._specs = _collect_specs(self._asset, model.physics_groups) if self._asset is not None else []
        self._search.setEnabled(bool(self._specs))
        self._save.setEnabled(self._asset is not None)
        self._load.setEnabled(False)
        self._reset_all_button.setEnabled(self._asset is not None)
        with QSignalBlocker(self._search):
            self._search.clear()
        self._filter_rows()
        self._fill_editor()
        self.refresh()

    def refresh(self) -> None:
        """显示最近一次求值的姿态，不重建几何；仅在运行时更换资源后重建参数目录。"""
        model = self._model
        if model is not None and model.model is not self._asset:
            self.set_model(model)
            return
        self._data.set_pose(model.pose_parameters if self._asset is not None else None)
        self._refresh_selection()

    def _active_model(self) -> Model | None:
        # 焦点切换可能先提交旧输入，再收到新模型通知；不能写进已换内容的同一运行时。
        if self._model is not None and self._asset is not None and self._model.model is self._asset:
            return self._model
        return None

    def _filter_rows(self) -> None:
        query = self._search.text().strip().casefold()
        rows = [spec for spec in self._specs
                if query in spec.id.casefold() or any(query in source for source in spec.sources)]
        selected = self._selected
        self._data.set_rows(rows)
        if selected in rows:
            self._table.setCurrentIndex(self._data.index(rows.index(selected), 0))
        else:
            self._select_row(QModelIndex())
        self._count.setText(f"{len(rows)} / {len(self._specs)}" if query else f"{len(rows)} 个")
        self._table.setVisible(bool(rows))
        self._empty.setVisible(not rows)
        if not rows:
            self._empty.setText("请先打开模型" if self._asset is None else
                                "没有匹配的参数" if query else "模型未声明可调参数")

    def _select_row(self, index: QModelIndex) -> None:
        selected = self._data.rows[index.row()] if index.isValid() else None
        if selected is not self._selected:
            self._selected = selected
            self._fill_editor()

    def _edit(self) -> _Edit:
        return self._edits.get(self._selected.id, _AUTO) if self._selected is not None else _AUTO

    @staticmethod
    def _write_number(widget: QLineEdit, value: float | None) -> None:
        text = "" if value is None else _format_edit(value)
        if widget.text() != text:
            widget.setText(text)
        widget.setModified(False)

    def _fill_editor(self) -> None:
        spec = self._selected
        state = self._edit()
        self._editor.setEnabled(spec is not None)
        self._reset.setEnabled(spec is not None)
        self._slider.setVisible(spec is not None and spec.has_slider)
        self._write_number(self._offset, state.offset if spec is not None else None)
        with QSignalBlocker(self._weight):
            self._weight.setValue(state.weight)
        if spec is None:
            self._write_number(self._target, None)
        self._refresh_selection(force=True)

    def _refresh_selection(self, *, force: bool = False) -> None:
        spec = self._selected
        if spec is None:
            self._status.setText("选择一项参数进行调节")
            return
        state = self._edit()
        current = self._data.current(spec.id)
        reading = "—" if current is None else f"{current:.7g}"
        mode = "已手工调节" if state.target is not None or state.offset else "自动驱动"
        text = f"{mode}  ·  当前 {reading}"
        if text != self._status.text():
            self._status.setText(text)

        # 自动模式跟随读数；手工目标和未提交的输入不受播放刷新影响。
        idle = not (self._target.hasFocus() or self._target.isModified() or self._slider.isSliderDown())
        if force or (state.target is None and idle):
            value = state.target if state.target is not None else (current or 0.0)
            self._write_number(self._target, value)
            if spec.has_slider:
                low, high = spec.bounds
                bounded = max(low, min(high, value))
                if math.isfinite(high - low):
                    fraction = (bounded - low) / (high - low)
                else:
                    fraction = (bounded / 2 - low / 2) / (high / 2 - low / 2)
                with QSignalBlocker(self._slider):
                    self._slider.setValue(round(fraction * _SLIDER_STEPS))

    def _commit_target(self) -> None:
        if not self._target.isModified() or self._selected is None:
            return
        value = _number(self._target.text())
        if value is None:
            self._refresh_selection(force=True)
            self.message.emit("请输入有限数值。")
        else:
            self._change_target(value)

    def _change_target(self, value: float) -> None:
        model, spec = self._active_model(), self._selected
        if model is None or spec is None:
            return
        state = self._edit()
        self._edits[spec.id] = replace(state, target=value)
        model.SetParameterValue(spec.id, value, state.weight)
        self._refresh_selection(force=True)
        self.parameter_changed.emit()

    def _change_slider(self, step: int) -> None:
        spec = self._selected
        if spec is not None and spec.has_slider:
            low, high = spec.bounds
            fraction = step / _SLIDER_STEPS
            self._change_target(low * (1.0 - fraction) + high * fraction)

    def _change_weight(self, weight: float) -> None:
        model, spec = self._active_model(), self._selected
        if model is None or spec is None:
            return
        state = self._edit()
        self._edits[spec.id] = replace(state, weight=weight)
        if state.target is not None:
            model.SetParameterValue(spec.id, state.target, weight)
            self.parameter_changed.emit()

    def _commit_offset(self) -> None:
        model, spec = self._active_model(), self._selected
        if model is None or spec is None or not self._offset.isModified():
            return
        state = self._edit()
        offset = _number(self._offset.text())
        if offset is None:
            self._write_number(self._offset, state.offset)
            self.message.emit("请输入有限偏移。")
            return
        self._write_number(self._offset, offset)
        if offset == state.offset:
            return
        delta = offset - state.offset
        # 库接口累加而非替换；偏移归零或差值丢失精度时清除后重设。
        if not offset or not math.isclose(state.offset + delta, offset, rel_tol=1e-12):
            model.ResetParameter(spec.id)
            if state.target is not None:
                model.SetParameterValue(spec.id, state.target, state.weight)
            if offset:
                model.AddParameterValue(spec.id, offset)
        else:
            model.AddParameterValue(spec.id, delta)
        self._edits[spec.id] = replace(state, offset=offset)
        self._refresh_selection()
        self.parameter_changed.emit()

    def _reset_selected(self) -> None:
        model, spec = self._active_model(), self._selected
        if model is not None and spec is not None:
            model.ResetParameter(spec.id)
            self._edits.pop(spec.id, None)
            self._fill_editor()
            self.parameter_changed.emit()
            self.message.emit("已恢复当前参数的自动驱动。")

    def _save_snapshot(self) -> None:
        if (model := self._active_model()) is not None:
            model.SaveParameters()
            self._saved = dict(self._edits)
            self._load.setEnabled(True)
            self.message.emit("已保存当前参数快照。")

    def _load_snapshot(self) -> None:
        if (model := self._active_model()) is not None and self._saved is not None:
            model.LoadParameters()
            self._edits = dict(self._saved)
            self._fill_editor()
            self.parameter_changed.emit()
            self.message.emit("已载入参数快照。")

    def _reset_all(self) -> None:
        if (model := self._active_model()) is not None:
            model.ResetAllParameters()
            self._edits.clear()
            self._fill_editor()
            self.parameter_changed.emit()
            self.message.emit("已恢复全部参数的自动驱动。")
