from __future__ import annotations

from PyQt5.QtCore import QSignalBlocker, Qt, pyqtSignal
from PyQt5.QtGui import QFontDatabase
from PyQt5.QtWidgets import (
    QCheckBox, QDoubleSpinBox, QFrame, QHBoxLayout, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QPushButton, QSizePolicy, QSlider, QVBoxLayout, QWidget,
)

from emote import Model, Timeline

_TIMELINE_SCALE = 10_000


class MotionPanel(QWidget):
    changed = pyqtSignal()

    def __init__(self) -> None:
        """初始化动作和表情选择面板及其播放设置。"""
        super().__init__()
        self._model: Model | None = None

        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索动作或表情…")
        self.search.setAccessibleName("搜索时间轴")
        self.search.textChanged.connect(self._filter)
        self.items = QListWidget()
        self.items.setObjectName("motionList")
        self.items.setAccessibleName("动作和表情时间轴")
        self.items.setAlternatingRowColors(True)
        self.items.currentItemChanged.connect(self._summarize)
        self.items.itemActivated.connect(self.play_selected)

        self._summary = QLabel()
        self._summary.setObjectName("hint")
        self._summary.setWordWrap(True)
        self._play = QPushButton("播放选中动作")
        self._play.clicked.connect(self.play_selected)
        self._expression = QPushButton("应用为表情")
        self._expression.clicked.connect(self._apply_expression)
        self._random = QPushButton("随机动作")
        self._random.clicked.connect(self._random_motion)
        self._random_face = QPushButton("随机表情")
        self._random_face.clicked.connect(self._random_expression)
        self._repeat = QCheckBox("重复非循环动作")
        self._repeat.setToolTip("模型自带循环区间的动作遵循原有循环设置。")
        self._speed = QDoubleSpinBox()
        self._speed.setRange(0.0, 16.0)
        self._speed.setDecimals(2)
        self._speed.setSingleStep(0.1)
        self._speed.setValue(1.0)
        self._speed.setSuffix(" ×")
        self._speed.setAccessibleName("播放速度")
        self._speed.valueChanged.connect(self._set_speed)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)
        layout.addWidget(self.search)
        layout.addWidget(self.items, 1)
        layout.addWidget(self._summary)
        for left, right in ((self._play, self._expression), (self._random, self._random_face)):
            row = QHBoxLayout()
            row.addWidget(left)
            row.addWidget(right)
            layout.addLayout(row)
        speed_row = QHBoxLayout()
        speed_row.addWidget(self._repeat)
        speed_row.addStretch(1)
        speed_row.addWidget(QLabel("速度"))
        speed_row.addWidget(self._speed)
        layout.addLayout(speed_row)
        self.set_model(None)

    @property
    def repeat_finished(self) -> bool:
        """读取非循环动作播放结束时的重播设置。

        :returns: 已启用「重复非循环动作」时为 ``True``。
        """
        return self._repeat.isChecked()

    def set_model(self, model: Model | None) -> None:
        """绑定模型并重建动作目录，清除上一个模型的筛选条件。

        :param model: 视口使用的模型运行时；为 ``None`` 时清空动作目录。
        """
        self._model = model
        with QSignalBlocker(self.items), QSignalBlocker(self.search), QSignalBlocker(self._speed):
            self.search.clear()
            self.items.clear()
            if model is not None:
                self._speed.setValue(model.speed)
                for timeline in model.timelines:
                    item = QListWidgetItem(timeline.label)
                    item.setData(Qt.UserRole, timeline)
                    self.items.addItem(item)
                if self.items.count():
                    self.items.setCurrentRow(0)
        self.search.setEnabled(bool(self.items.count()))
        self._random.setEnabled(bool(self.items.count()))
        self._random_face.setEnabled(bool(self.items.count()))
        self._speed.setEnabled(model is not None)
        self._repeat.setEnabled(bool(self.items.count()))
        self._summarize(self.items.currentItem())

    def _filter(self, text: str) -> None:
        text = text.strip().casefold()
        first = None
        for index in range(self.items.count()):
            item = self.items.item(index)
            item.setHidden(text not in item.text().casefold())
            if first is None and not item.isHidden():
                first = item
        if self.items.currentItem() is None or self.items.currentItem().isHidden():
            self.items.setCurrentItem(first)
        self._summarize(self.items.currentItem())

    def _summarize(self, item: QListWidgetItem | None) -> None:
        timeline = item.data(Qt.UserRole) if item is not None and not item.isHidden() else None
        self._play.setEnabled(timeline is not None)
        self._expression.setEnabled(timeline is not None)
        if timeline is None:
            self._summary.setText("无匹配时间轴" if self.items.count() else "当前没有可用时间轴")
        else:
            self._summary.setText(f"{timeline.duration:g} 帧 · {len(timeline.tracks)} 条轨道"
                                  f"{' · 自带循环' if timeline.loops else ''}")

    def _label(self) -> str | None:
        item = self.items.currentItem()
        return item.text() if item is not None and not item.isHidden() else None

    def play_selected(self) -> None:
        """播放当前选中且未被筛选隐藏的动作，无可用选项时不执行操作。"""
        if self._model is not None and (label := self._label()) is not None:
            self._model.StartMotion(label, 0)
            self.changed.emit()

    def _apply_expression(self) -> None:
        if self._model is not None and (label := self._label()) is not None:
            self._model.SetExpression(label)
            self.changed.emit()

    def _random_motion(self) -> None:
        if self._model is not None:
            self._model.StartRandomMotion()
            self.changed.emit()

    def _random_expression(self) -> None:
        if self._model is not None:
            self._model.SetRandomExpression()
            self.changed.emit()

    def _set_speed(self, speed: float) -> None:
        if self._model is not None:
            self._model.SetSpeed(speed)


class TimelineBar(QFrame):
    play_requested = pyqtSignal()
    changed = pyqtSignal()

    def __init__(self) -> None:
        """初始化显示播放时间、支持逐帧查看和进度拖动的时间轴控件。"""
        super().__init__()
        self.setObjectName("transport")
        self._model: Model | None = None
        self._resume = False
        self._duration = 0.0

        self._motion = QLabel("未选择动作")
        self._motion.setObjectName("sectionTitle")
        self._motion.setTextFormat(Qt.PlainText)
        self._motion.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self._time = QLabel()
        self._time.setObjectName("timecode")
        self._time.setFont(QFontDatabase.systemFont(QFontDatabase.FixedFont))
        self._play = QPushButton("播放")
        self._play.setObjectName("togglePlayback")
        self._play.clicked.connect(self.toggle)
        self._back = QPushButton("−1 帧")
        self._forward = QPushButton("+1 帧")
        self._back.clicked.connect(lambda: self._step(-1))
        self._forward.clicked.connect(lambda: self._step(1))
        self._reset = QPushButton("默认姿态")
        self._reset.clicked.connect(self.reset_pose)
        self.seek = QSlider(Qt.Horizontal)
        self.seek.setRange(0, _TIMELINE_SCALE)
        self.seek.setObjectName("timelineSeek")
        self.seek.setAccessibleName("时间轴进度")
        self.seek.sliderPressed.connect(self._begin_seek)
        self.seek.sliderReleased.connect(self._finish_seek)
        self.seek.valueChanged.connect(self._seek)

        head = QHBoxLayout()
        head.addWidget(self._motion, 1)
        head.addWidget(self._time)
        row = QHBoxLayout()
        row.addWidget(self._play)
        row.addWidget(self._back)
        row.addWidget(self._forward)
        row.addWidget(self.seek, 1)
        row.addWidget(self._reset)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 7, 12, 8)
        layout.setSpacing(6)
        layout.addLayout(head)
        layout.addLayout(row)
        self.refresh()

    def set_model(self, model: Model | None) -> None:
        """切换时间轴所绑定的模型，并取消拖动结束后的待恢复播放状态。

        :param model: 视口使用的模型运行时；为 ``None`` 时禁用播放控制。
        """
        self._model = model
        self._resume = False
        self.refresh()

    def refresh(self) -> None:
        """同步动作名称、时间和播放状态，不覆盖手动拖动中的进度滑杆。"""
        model = self._model
        timeline = model.timeline if model is not None else None
        label = timeline.label if timeline is not None else "未选择动作"
        self._motion.setText(label)
        self._motion.setToolTip(label)
        self._duration = self._end(timeline) if timeline is not None else 0.0
        position = model.timeline_position if timeline is not None and model is not None else 0.0
        self._time.setText(f"{position / 60.0:6.2f} / {self._duration / 60.0:6.2f} 秒")
        self._play.setText("暂停" if timeline is not None and model.is_playing else "播放")
        self._play.setEnabled(model is not None and bool(model.timelines))
        self._reset.setEnabled(model is not None)
        for widget in (self.seek, self._back, self._forward):
            widget.setEnabled(self._duration > 0)
        if not self.seek.isSliderDown():
            with QSignalBlocker(self.seek):
                self.seek.setValue(round(position / self._duration * _TIMELINE_SCALE) if self._duration else 0)

    @staticmethod
    def _end(timeline: Timeline) -> float:
        # 库会将循环区间的右端点采样到左端点，拖到最右时应仍可查看最后一帧。
        return max(0.0, timeline.loop_end - 1e-6) if timeline.loops else timeline.duration

    def toggle(self) -> None:
        """切换当前动作的播放状态；已绑定模型但没有当前动作时发出播放请求。"""
        if self._model is None:
            return
        if self._model.timeline is None:
            self.play_requested.emit()
        else:
            self._model.SetPlaying(not self._model.is_playing)
        self.refresh()
        self.changed.emit()

    def reset_pose(self) -> None:
        """停止所有动作并清除表情，将模型恢复到默认姿态。"""
        if self._model is not None:
            self._model.StopAllMotions()
            self._model.ResetExpressions()
            self._model.ResetPose()
            self.refresh()
            self.changed.emit()

    def _begin_seek(self) -> None:
        if self._model is not None:
            self._resume = self._model.is_playing
            self._model.SetPlaying(False)

    def _finish_seek(self) -> None:
        if self._resume and self._model is not None and self._model.timeline_position < self._duration:
            self._model.SetPlaying(True)
        self._resume = False
        self.refresh()

    def _seek(self, value: int) -> None:
        if self._model is not None and self._model.timeline is not None:
            self._model.SeekTimeline(value * self._duration / _TIMELINE_SCALE)
            self.refresh()
            self.changed.emit()

    def _step(self, frames: int) -> None:
        if self._model is not None and self._model.timeline is not None:
            self._model.SetPlaying(False)
            self._model.SeekTimeline(max(0.0, min(self._duration, self._model.timeline_position + frames)))
            self.refresh()
            self.changed.emit()
