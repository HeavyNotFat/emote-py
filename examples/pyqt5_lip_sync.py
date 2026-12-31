from __future__ import annotations

import asyncio
import math
import sys
from collections.abc import Iterable
from pathlib import Path

from PyQt5.QtCore import QTimer, Qt, QUrl
from PyQt5.QtGui import QSurfaceFormat
from PyQt5.QtMultimedia import QMediaContent, QMediaPlayer
from PyQt5.QtWidgets import (
    QApplication, QComboBox, QFileDialog, QFormLayout, QLineEdit, QMainWindow,
    QOpenGLWidget, QVBoxLayout, QWidget,
)

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from emote import EmoteModel, Model

MODEL_PATH = Path(__file__).resolve().parent.parent / "Resources" / "nekoparamodels" / "chocola-maid-a-with-bell.pure.psb"
_PREFERRED = (
    "face_talk",
    "mouth_talk",
    "face_mouth_open",
    "mouth_open",
    "face_mouth",
    "face_mouth_sp",
)


def _parameter_ranges(model: EmoteModel) -> dict[str, tuple[float, float] | None]:
    ranges: dict[str, tuple[float, float] | None] = {}

    def record(label: object, values: Iterable[object]) -> None:
        if not isinstance(label, str) or not label.strip():
            return
        numbers = list(ranges.get(label) or ())
        for value in values:
            try:
                number = float(value)
            except (TypeError, ValueError, OverflowError):
                continue
            if math.isfinite(number):
                numbers.append(number)
        ranges[label] = (min(numbers), max(numbers)) if numbers else None

    for key in ("variableList", "parameterList"):
        entries = model.metadata.get(key)
        if not isinstance(entries, (list, tuple)):
            continue
        for entry in entries:
            if isinstance(entry, dict):
                frames = entry.get("frameList")
                if isinstance(frames, (list, tuple)):
                    record(entry.get("label"), (frame.get("frame") for frame in frames if isinstance(frame, dict)))
                else:
                    record(entry.get("label"), ())

    # 有些模型只在运动参数表声明嘴部 ID 和开合范围。
    for actor in model.objects.values():
        motions = actor.get("motion") if isinstance(actor, dict) else None
        if not isinstance(motions, dict):
            continue
        for motion in motions.values():
            entries = motion.get("parameter") if isinstance(motion, dict) else None
            if not isinstance(entries, (list, tuple)):
                continue
            for entry in entries:
                if isinstance(entry, dict) and entry.get("enabled", 1):
                    record(entry.get("id"), (entry.get("rangeBegin"), entry.get("rangeEnd")))
    return ranges


def _mouth_first(label: str) -> tuple[int, str]:
    folded = label.casefold()
    if folded in _PREFERRED:
        return _PREFERRED.index(folded), folded
    is_mouth = any(word in folded for word in ("mouth", "lip", "jaw", "嘴", "口", "唇"))
    return (2 if is_mouth else 3), folded


def _is_mouth_label(label: str) -> bool:
    folded = label.casefold()
    return any(word in folded for word in ("mouth", "talk", "lip", "jaw", "嘴", "口", "唇"))


class _LipPreview(QOpenGLWidget):
    def __init__(self) -> None:
        super().__init__()
        self.emote = Model(background=(24, 28, 38, 255))
        self._drag_origin = None

    def initializeGL(self) -> None:
        context = self.context()
        if context is not None:
            context.aboutToBeDestroyed.connect(self.release_gl)

    def resizeGL(self, width: int, height: int) -> None:
        self.emote.Resize(width, height, self.devicePixelRatioF())

    def paintGL(self) -> None:
        self.emote.Update()
        self.emote.Draw()

    def wheelEvent(self, event) -> None:
        delta = event.angleDelta().y()
        if delta:
            self.emote.ZoomBy(1.12 ** (delta / 120.0))
            self.update()
        event.accept()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self._drag_origin = event.pos()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._drag_origin is not None:
            delta = event.pos() - self._drag_origin
            self._drag_origin = event.pos()
            self.emote.PanBy(delta.x(), delta.y())
            self.update()
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self._drag_origin = None
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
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


class LipSyncWindow(QMainWindow):
    def __init__(self, model: Path = MODEL_PATH) -> None:
        super().__init__()
        self.setWindowTitle("emote-py · 异步口型同步（滚轮缩放 · 拖动平移 · 双击复位）")
        self.resize(560, 730)
        self._preview = _LipPreview()
        self._model_path: Path | None = None
        self._wav: Path | None = None
        self._ranges: dict[str, tuple[float, float] | None] = {}
        self._duration = 0.0
        self._running = False
        self._loop = asyncio.new_event_loop()
        self._analysis: asyncio.Task[float] | None = None

        self._parameter = QComboBox()
        self._parameter.setMaxVisibleItems(12)
        self._closed = QLineEdit()
        self._opened = QLineEdit()
        self._parameter.currentTextChanged.connect(self._fill_range)
        for field in (self._closed, self._opened):
            field.setPlaceholderText("填写数值")
        form = QFormLayout()
        form.addRow("口型参数", self._parameter)
        form.addRow("闭嘴值", self._closed)
        form.addRow("张嘴值", self._opened)
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.addLayout(form)
        layout.addWidget(self._preview, 1)
        self.setCentralWidget(content)

        self._player = QMediaPlayer(self)
        self._player.setNotifyInterval(50)
        self._player.positionChanged.connect(self._show_position)
        self._player.mediaStatusChanged.connect(self._media_status_changed)
        self._player.error.connect(self._audio_error)

        toolbar = self.addToolBar("音频")
        toolbar.setMovable(False)
        self._choose_model = toolbar.addAction("打开模型…", self._open_model)
        self._choose = toolbar.addAction("选择 WAV…", self._choose_wav)
        self._play = toolbar.addAction("播放并同步", self._start)
        self._stop = toolbar.addAction("停止", self._stop_playback)
        toolbar.addSeparator()
        toolbar.addAction("放大", self._zoom_in)
        toolbar.addAction("缩小", self._zoom_out)
        toolbar.addAction("适应窗口", self._fit_view)
        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._tick)
        self._load_model(model)
        self._update_controls()

    def _open_model(self) -> None:
        directory = str((self._model_path or MODEL_PATH).parent)
        filename, _ = QFileDialog.getOpenFileName(self, "打开模型", directory, "PSB 模型 (*.psb)")
        if filename:
            self._load_model(Path(filename))

    @property
    def parameter_combo(self) -> QComboBox:
        return self._parameter

    @property
    def closed_edit(self) -> QLineEdit:
        return self._closed

    @property
    def opened_edit(self) -> QLineEdit:
        return self._opened

    @property
    def wav_path(self) -> Path | None:
        return self._wav

    @wav_path.setter
    def wav_path(self, value: Path | None) -> None:
        self._wav = value

    def _load_model(self, path: Path) -> None:
        try:
            model = self._preview.emote.LoadModelJson(path)
        except (OSError, ValueError) as exc:
            self.statusBar().showMessage(f"无法打开模型：{exc}。可使用「打开模型」重试。")
            return
        self._model_path = path
        self._ranges = _parameter_ranges(model)
        labels = sorted(
            (label for label in self._ranges if _is_mouth_label(label)),
            key=_mouth_first,
        )
        if not labels:
            labels = sorted(self._ranges, key=_mouth_first)
        self._parameter.blockSignals(True)
        self._parameter.clear()
        self._parameter.addItems(labels)
        for index, label in enumerate(labels):
            bounds = self._ranges[label]
            if bounds is not None:
                self._parameter.setItemData(
                    index, f"范围：{bounds[0]:g} .. {bounds[1]:g}", Qt.ToolTipRole,
                )
        preferred = ""
        candidates: list[object] = []
        controls = model.metadata.get("mouthControl")
        if isinstance(controls, (list, tuple)):
            for entry in controls:
                if isinstance(entry, dict) and entry.get("enabled", 1):
                    candidates.extend((entry.get("talkLabel"), entry.get("label")))
        candidates.extend(_PREFERRED)
        for label in candidates:
            if not isinstance(label, str) or label not in labels:
                continue
            bounds = self._ranges[label]
            if bounds is not None and bounds[0] != bounds[1]:
                preferred = label
                break
        self._parameter.setCurrentIndex(self._parameter.findText(preferred) if preferred else -1)
        if not preferred:
            self._parameter.clearEditText()
        self._parameter.blockSignals(False)
        self._fill_range(preferred)
        self._preview.update()
        self._update_controls()
        self._show_selected()

    def _zoom_in(self) -> None:
        self._preview.emote.ZoomBy(1.12)
        self._preview.update()

    def _zoom_out(self) -> None:
        self._preview.emote.ZoomBy(1.0 / 1.12)
        self._preview.update()

    def _fit_view(self) -> None:
        self._preview.emote.FitView()
        self._preview.update()

    def _fill_range(self, label: str) -> None:
        bounds = self._ranges.get(label)
        if bounds is not None and bounds[0] != bounds[1]:
            self._closed.setText(f"{bounds[0]:g}")
            self._opened.setText(f"{bounds[1]:g}")
        else:
            self._closed.clear()
            self._opened.clear()

    def _show_selected(self) -> None:
        if self._model_path is None:
            message = "请先打开支持嘴部控制的 PSB 模型。"
        elif not self._parameter.currentText().strip():
            message = "模型未找到默认口型或有效范围。请选择实际参数；没有嘴部控制时请换模型。"
        elif self._wav is None:
            message = "请检查开合值，再选择本地 PCM WAV。开合相反时交换两个值。"
        else:
            message = f"已选择 {self._wav.name}，点击「播放并同步」。"
        self.statusBar().showMessage(message)

    def _update_controls(self) -> None:
        self._choose_model.setEnabled(not self._running)
        self._choose.setEnabled(not self._running)
        self._play.setEnabled(self._model_path is not None and self._wav is not None and not self._running)
        self._stop.setEnabled(self._running)
        for field in (self._parameter, self._closed, self._opened):
            field.setEnabled(not self._running)

    def _choose_wav(self) -> None:
        directory = str(self._wav.expanduser().parent) if self._wav else ""
        filename, _ = QFileDialog.getOpenFileName(self, "选择 PCM WAV", directory, "WAV 音频 (*.wav)")
        if filename:
            self._wav = Path(filename)
            self._update_controls()
            self._show_selected()

    def _start(self) -> None:
        if self._model_path is None or self._wav is None or self._running:
            return
        parameter = self._parameter.currentText().strip()
        if not parameter:
            self.statusBar().showMessage("请先选择或填写该模型的口型参数名。")
            self._parameter.setFocus()
            return
        try:
            closed, opened = float(self._closed.text()), float(self._opened.text())
        except ValueError:
            self.statusBar().showMessage("请填写数字形式的闭嘴值与张嘴值。")
            return
        if not (math.isfinite(closed) and math.isfinite(opened)) or closed == opened:
            self.statusBar().showMessage("闭嘴值和张嘴值必须是两个不同的有限数值。")
            return
        if not self._player.isAvailable():
            self.statusBar().showMessage("音频播放服务不可用，请检查 QtMultimedia 和系统音频设备。")
            return
        self._wav = self._wav.expanduser().resolve()
        self._running = True
        self._update_controls()
        self.statusBar().showMessage(f"正在后台分析 {self._wav.name}…")
        self._analysis = self._loop.create_task(self._preview.emote.LipSyncAsync(
            self._wav,
            parameter=parameter,
            closed=closed,
            opened=opened,
            clock=self._player_seconds,
        ))
        self._timer.start()

    def _player_seconds(self) -> float:
        return self._player.position() / 1000.0

    def _tick(self) -> None:
        task = self._analysis
        if task is not None:
            # Qt 继续处理窗口事件，asyncio 每次只运行当前就绪的回调。
            self._loop.call_soon(self._loop.stop)
            self._loop.run_forever()
            if task.done():
                self._analysis = None
                try:
                    self._duration = task.result()
                except (OSError, ValueError, OverflowError) as exc:
                    self._finish(f"无法开始口型同步：{exc}")
                    return
                if self._duration <= 0 or self._wav is None:
                    self._finish("口型准备已取消。")
                    return
                self.statusBar().showMessage("分析完成，正在打开播放器…")
                self._player.setMedia(QMediaContent(QUrl.fromLocalFile(str(self._wav))))
                if self._running:
                    self._player.setPosition(0)
                    self._player.play()
        self._preview.update()

    def _show_position(self, position: int) -> None:
        if self._running and self._player.state() == QMediaPlayer.PlayingState:
            self.statusBar().showMessage(f"正在同步播放 · {position / 1000:.1f} / {self._duration:.1f} 秒")

    def _media_status_changed(self, status: QMediaPlayer.MediaStatus) -> None:
        if not self._running:
            return
        if status == QMediaPlayer.EndOfMedia:
            self._finish("播放结束，已恢复原口型。")
        elif status == QMediaPlayer.InvalidMedia:
            self._audio_error()

    def _audio_error(self, _error=None) -> None:
        if self._running:
            reason = self._player.errorString() or "请检查 WAV 格式和音频输出设备。"
            self._finish(f"无法播放音频：{reason}")

    def _stop_playback(self) -> None:
        self._finish("已停止，已恢复原口型。")

    def _finish(self, message: str) -> None:
        self._running = False
        self._timer.stop()
        self._preview.emote.StopLipSync()
        task, self._analysis = self._analysis, None
        if task is not None:
            task.cancel()
            self._loop.run_until_complete(asyncio.gather(task, return_exceptions=True))
        self._player.stop()
        self._update_controls()
        self._preview.update()
        self.statusBar().showMessage(message)

    def closeEvent(self, event) -> None:
        if not self._loop.is_closed():
            if self._running:
                self._stop_playback()
            self._loop.close()
        self._preview.release_gl()
        super().closeEvent(event)

    def start_sync(self) -> None:
        self._start()

    def tick(self) -> None:
        self._tick()

    def stop_playback(self) -> None:
        self._stop_playback()


def _main() -> int:
    fmt = QSurfaceFormat()
    fmt.setVersion(3, 3)
    fmt.setProfile(QSurfaceFormat.CoreProfile)
    QSurfaceFormat.setDefaultFormat(fmt)
    app = QApplication([])
    window = LipSyncWindow()
    window.show()
    return app.exec_()


if __name__ == "__main__":
    raise SystemExit(_main())
