from __future__ import annotations

import asyncio
import math
from pathlib import Path

from PyQt5.QtCore import QSignalBlocker, Qt, QTimer, QUrl, pyqtSignal
from PyQt5.QtMultimedia import QMediaContent, QMediaPlayer
from PyQt5.QtWidgets import (
    QComboBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget,
)

import emote
from emote.operation.lip_sync import MouthControl


def _motion_ranges(asset: emote.EmoteModel) -> dict[str, tuple[float, float] | None]:
    ranges: dict[str, tuple[float, float] | None] = {}
    for actor in asset.objects.values():
        motions = actor.get("motion") if isinstance(actor, dict) else None
        if not isinstance(motions, dict):
            continue
        for motion in motions.values():
            parameters = motion.get("parameter") if isinstance(motion, dict) else None
            if not isinstance(parameters, (list, tuple)):
                continue
            for parameter in parameters:
                if not isinstance(parameter, dict) or not parameter.get("enabled", 1):
                    continue
                label = parameter.get("id")
                if not isinstance(label, str) or not label.strip() or ranges.get(label) is not None:
                    continue
                ranges[label] = None
                try:
                    closed, opened = float(parameter.get("rangeBegin")), float(parameter.get("rangeEnd"))
                except (TypeError, ValueError, OverflowError):
                    continue
                if math.isfinite(closed) and math.isfinite(opened) and closed != opened:
                    ranges[label] = (closed, opened)
    return ranges


def _mouth_first(label: str) -> tuple[bool, str]:
    folded = label.casefold()
    return not any(word in folded for word in ("mouth", "talk", "lip", "jaw", "嘴", "口", "唇")), folded


class AudioPanel(QWidget):
    message = pyqtSignal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        """初始化本地 WAV 播放和模型口型同步面板。

        :param parent: 可选的 Qt 父控件。
        """
        super().__init__(parent)
        self._model: emote.Model | None = None
        self._wav: Path | None = None
        self._motion_endpoints: dict[str, tuple[float, float] | None] = {}
        self._loop: asyncio.AbstractEventLoop | None = None
        self._analysis: asyncio.Task[float] | None = None
        self._player: QMediaPlayer | None = None
        self._duration = 0.0
        self._shut_down = False

        self._file = QLineEdit(readOnly=True)
        self._file.setPlaceholderText("尚未选择音频")
        self._file.setAccessibleName("WAV 文件名")
        self._choose = QPushButton("选择 WAV…")
        self._choose.clicked.connect(self._choose_wav)
        file_row = QHBoxLayout()
        file_row.addWidget(self._file, 1)
        file_row.addWidget(self._choose)

        self._parameter = QComboBox()
        self._parameter.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self._parameter.setMaxVisibleItems(12)
        self._parameter.currentIndexChanged.connect(self._parameter_changed)
        self._closed = QLineEdit()
        self._opened = QLineEdit()
        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        form.setRowWrapPolicy(QFormLayout.WrapLongRows)
        form.addRow("口型参数", self._parameter)
        form.addRow("闭嘴值", self._closed)
        form.addRow("张嘴值", self._opened)

        self._play = QPushButton("播放并同步")
        self._stop = QPushButton("停止")
        self._play.clicked.connect(self._start)
        self._stop.clicked.connect(self._stop_playback)
        transport = QHBoxLayout()
        transport.addWidget(self._play)
        transport.addWidget(self._stop)
        transport.addStretch(1)

        self._status = QLabel()
        self._status.setObjectName("hint")
        self._status.setTextFormat(Qt.PlainText)
        self._status.setWordWrap(True)
        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        layout.addLayout(file_row)
        layout.addLayout(form)
        layout.addLayout(transport)
        layout.addWidget(self._status)
        layout.addStretch(1)

        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._poll_analysis)
        self.set_model(None)

    def set_model(self, model: emote.Model | None) -> None:
        """停止旧口型请求，并从当前加载的模型更新参数。

        面板关闭后不再接受模型切换。

        :param model: 视口使用的模型运行时；为 ``None`` 时清空模型。
        """
        if self._shut_down:
            return
        interrupted = self._player is not None
        self._cancel_playback()
        self._model = model
        asset = model.model if model is not None else None
        self._motion_endpoints = _motion_ranges(asset) if asset is not None else {}
        labels = set(self._motion_endpoints)
        if model is not None:
            labels.update(label for label in model.GetParamIds() if label.strip())
        with QSignalBlocker(self._parameter):
            self._parameter.clear()
            self._parameter.addItem("自动识别", None)
            for label in sorted(labels, key=_mouth_first):
                self._parameter.addItem(label, label)
        self._parameter_changed()
        self._update_controls()
        self._show_ready()
        if interrupted:
            self.message.emit("模型已更换，旧音频已停止。")

    def shutdown(self) -> None:
        """停止播放、取消分析并关闭面板的事件循环；可重复调用。"""
        if self._shut_down:
            return
        self._shut_down = True
        self._cancel_playback()
        self._model = None
        if self._loop is not None:
            self._loop.close()
            self._loop = None
        self._update_controls()

    def _defaults(self, parameter: str | None) -> tuple[tuple[float, float] | None, bool]:
        asset = self._model.model if self._model is not None else None
        if asset is not None:
            try:
                _, closed, opened = MouthControl(asset.metadata, parameter, None, None)
                return (closed, opened), False
            except ValueError:
                pass
        # 只在运动树声明的变量没有全局范围，需显式传端点给库。
        return self._motion_endpoints.get(parameter) if parameter is not None else None, True

    def _parameter_changed(self) -> None:
        parameter = self._parameter.currentData()
        bounds, _ = self._defaults(parameter)
        for index, field in enumerate((self._closed, self._opened)):
            field.clear()
            field.setPlaceholderText(f"留空：{bounds[index]:g}" if bounds is not None else "填写有限数值")
            field.setAccessibleDescription(field.placeholderText())

    def _update_controls(self) -> None:
        active = self._player is not None
        has_model = self._model is not None and self._model.model is not None
        idle = not self._shut_down and not active
        self._choose.setEnabled(idle)
        self._play.setEnabled(idle and has_model and self._wav is not None)
        self._stop.setEnabled(active)
        for field in (self._parameter, self._closed, self._opened):
            field.setEnabled(idle and has_model)

    def _show_ready(self) -> None:
        if self._model is None or self._model.model is None:
            status = "请先打开模型。"
        elif self._wav is None:
            status = "请选择本地 PCM WAV。"
        else:
            status = "可以播放并同步口型。"
        self._status.setText(status)

    def _report(self, text: str) -> None:
        self._status.setText(text)
        self.message.emit(text)

    def _choose_wav(self) -> None:
        directory = str(self._wav.parent) if self._wav is not None else ""
        filename, _ = QFileDialog.getOpenFileName(self, "选择 PCM WAV", directory, "WAV 音频 (*.wav)")
        if filename and not self._shut_down and self._player is None:
            self._wav = Path(filename).absolute()
            self._file.setText(self._wav.name)
            self._file.setCursorPosition(0)
            self._file.setToolTip(str(self._wav))
            self._update_controls()
            self._show_ready()

    def _start(self) -> None:
        model, wav = self._model, self._wav
        if self._shut_down or self._player is not None or model is None or model.model is None or wav is None:
            return
        endpoints: list[float | None] = []
        for field, name in ((self._closed, "闭嘴值"), (self._opened, "张嘴值")):
            try:
                text = field.text().strip()
                value = float(text) if text else None
                if value is not None and not math.isfinite(value):
                    raise ValueError
            except ValueError:
                field.setFocus()
                field.selectAll()
                self._report(f"{name}须为有限数值，也可留空使用模型范围。")
                return
            endpoints.append(value)

        parameter = self._parameter.currentData()
        bounds, needs_explicit = self._defaults(parameter)
        closed, opened = endpoints
        if bounds is None and parameter is None:
            self._parameter.setFocus()
            self._report("未能自动识别口型。请选择模型变量，或换用支持口型的模型。")
            return
        if bounds is not None:
            start = bounds[0] if closed is None else closed
            end = bounds[1] if opened is None else opened
        elif closed is None or opened is None:
            (self._closed if closed is None else self._opened).setFocus()
            self._report("所选变量没有开合范围。请填写闭嘴值和张嘴值。")
            return
        else:
            start, end = closed, opened
        if start == end:
            self._opened.setFocus()
            self._report("闭嘴值和张嘴值不能相同。")
            return
        if needs_explicit:
            closed, opened = start, end

        player = QMediaPlayer(self)
        if not player.isAvailable():
            player.deleteLater()
            self._report("音频播放服务不可用，请检查系统音频设备和 QtMultimedia。")
            return
        player.setNotifyInterval(40)
        player.stateChanged.connect(self._state_changed)
        player.positionChanged.connect(self._position_changed)
        player.mediaStatusChanged.connect(self._media_status_changed)
        player.error.connect(self._media_error)
        self._player = player
        if self._loop is None:
            self._loop = asyncio.new_event_loop()
        self._analysis = self._loop.create_task(model.LipSyncAsync(
            wav, parameter=parameter, closed=closed, opened=opened,
            clock=lambda: player.position() / 1000.0 if self._player is player else 0.0,
        ))
        self._timer.start()
        self._update_controls()
        self._report("正在分析 WAV…")

    def _poll_analysis(self) -> None:
        task, loop = self._analysis, self._loop
        if task is None or loop is None:
            return
        # 模型和播放器都留在 Qt 线程，分析工作由库移到后台线程。
        loop.call_soon(loop.stop)
        loop.run_forever()
        if not task.done():
            return
        self._analysis = None
        self._timer.stop()
        try:
            duration = task.result()
        except asyncio.CancelledError:
            self._finish("已取消口型准备。")
            return
        except OSError:
            self._finish("无法读取 WAV，请检查文件是否仍可访问。")
            return
        except (ValueError, OverflowError):
            self._finish("无法分析音频，请选择完整、未压缩的整数 PCM WAV。")
            return
        if duration <= 0:
            self._finish("已取消口型准备。")
            return

        player, wav = self._player, self._wav
        if player is None or wav is None:
            return
        self._duration = duration
        self._report("正在打开播放器…")
        if self._player is player:
            player.setMedia(QMediaContent(QUrl.fromLocalFile(str(wav))))
            # Qt 后端可能在 setMedia 内报告错误并清除当前请求。
            if self._player is player:
                player.play()

    def _state_changed(self, state: QMediaPlayer.State) -> None:
        if self._player is not None and self.sender() is self._player and state == QMediaPlayer.PlayingState:
            self._report("正在播放并同步口型。")

    def _position_changed(self, position: int) -> None:
        player = self._player
        if player is not None and self.sender() is player and player.state() == QMediaPlayer.PlayingState:
            elapsed = min(position / 1000.0, self._duration)
            self._status.setText(f"正在同步 · {elapsed:.1f} / {self._duration:.1f} 秒")

    def _media_status_changed(self, status: QMediaPlayer.MediaStatus) -> None:
        if self._player is None or self.sender() is not self._player:
            return
        if status == QMediaPlayer.EndOfMedia:
            self._finish("播放结束，已恢复模型口型。")
        elif status == QMediaPlayer.InvalidMedia:
            self._media_error()

    def _media_error(self, error: QMediaPlayer.Error | None = None) -> None:
        player = self._player
        if player is not None and self.sender() is player and error != QMediaPlayer.NoError:
            reason = player.errorString() or "请检查 WAV 格式和音频输出设备。"
            self._finish(f"无法播放音频：{reason}")

    def _stop_playback(self) -> None:
        self._finish("已停止播放和口型同步。")

    def _finish(self, status: str) -> None:
        self._cancel_playback()
        self._update_controls()
        self._report(status)

    def _cancel_playback(self) -> None:
        player, self._player = self._player, None
        task, self._analysis = self._analysis, None
        self._timer.stop()
        self._duration = 0.0
        if player is not None and self._model is not None:
            self._model.StopLipSync()
        if task is not None and self._loop is not None:
            task.cancel()
            self._loop.run_until_complete(asyncio.gather(task, return_exceptions=True))
        if player is not None:
            player.stop()
            player.setMedia(QMediaContent())
            player.deleteLater()
