from __future__ import annotations

import math
import sys
from pathlib import Path
from shutil import which
from tempfile import TemporaryDirectory
from time import perf_counter

from OpenGL import GL
from PyQt5.QtCore import QEvent, QObject, QProcess, QSignalBlocker, Qt, QTimer, pyqtSignal
from PyQt5.QtGui import QSurfaceFormat, QCursor
from PyQt5.QtWidgets import QApplication, QComboBox, QFileDialog, QLabel, QMainWindow, QOpenGLWidget

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from emote import Model

MODEL_PATH = Path(__file__).resolve().with_name("chara.psb")
BACKGROUND = (24, 28, 38, 255)


class Mp4Recorder(QObject):
    """把从左下角起始的 RGBA 帧异步写入 FFmpeg。"""

    stopping = pyqtSignal(str)
    saved = pyqtSignal(str)
    failed = pyqtSignal(str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._process = QProcess(self)
        self._process.started.connect(self._drain)
        self._process.bytesWritten.connect(self._drain)
        self._process.finished.connect(self._finished)
        self._process.errorOccurred.connect(self._process_error)
        self._temporary: TemporaryDirectory | None = None
        self._destination = Path()
        self._size = (0, 0)
        self._fps = 30
        self._frame_bytes = 0
        self._frames = 0
        self._origin: float | None = None
        self._last_frame: bytes | None = None
        self._end: int | None = None
        self._pipe_closed = False
        self._error = ""

    @property
    def active(self) -> bool:
        return self._temporary is not None

    @property
    def recording(self) -> bool:
        return self.active and self._end is None and not self._error

    @property
    def size(self) -> tuple[int, int]:
        return self._size

    @property
    def duration(self) -> float:
        return self._frames / self._fps

    def start(self, destination: Path, size: tuple[int, int], fps: int) -> None:
        """开始一次录制；只有封装成功才替换保存对话框确认的目标。"""
        if self.active:
            raise RuntimeError("上一次录制尚未结束。")
        ffmpeg = which("ffmpeg")
        if ffmpeg is None:
            raise FileNotFoundError("找不到 FFmpeg。请把含 libx264 的 FFmpeg 加入 PATH。")
        if min(size) < 2 or fps not in (30, 60):
            raise ValueError("画布至少需要 2 × 2 像素，帧率须为 30 或 60 fps。")
        destination = Path(destination).expanduser().absolute()
        if destination.suffix.lower() != ".mp4" or destination.is_dir():
            raise ValueError("请选择一个以 .mp4 结尾的输出文件。")

        self._temporary = TemporaryDirectory(dir=destination.parent, prefix=".emote-record-", ignore_cleanup_errors=True)
        self._destination = destination
        self._size, self._fps = size, fps
        self._frame_bytes = size[0] * size[1] * 4
        self._frames = 0
        self._origin = self._last_frame = self._end = None
        self._pipe_closed = False
        self._error = ""
        self._process.start(ffmpeg, [
            "-hide_banner", "-loglevel", "error", "-nostdin", "-f", "rawvideo", "-pixel_format", "rgba",
            "-video_size", f"{size[0]}x{size[1]}", "-framerate", str(fps), "-i", "pipe:0", "-an",
            # OpenGL 首行在底部；H.264/yuv420p 要求偶数宽高，只补边，不缩放画布。
            "-vf", "vflip,pad=ceil(iw/2)*2:ceil(ih/2)*2:0:0,format=yuv420p",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-movflags", "+faststart",
            str(Path(self._temporary.name) / "canvas.mp4"),
        ])

    def wants_frame(self, now: float) -> bool:
        """只在到达下个视频时间槽、且编码队列有空间时读取 GPU。"""
        if not self.recording or self._process.state() != QProcess.Running:
            return False
        if self._origin is None:
            return True
        slot = math.floor((now - self._origin) * self._fps + 1e-8)
        if slot - self._frames > 2 * self._fps:
            self.stop(now, reason="编码跟不上，已提前停止；可尝试 30 fps 或缩小画布。", fill=False)
            return False
        self._repeat_until(slot)
        return self.recording and self._frames == slot and self._has_room()

    def append_frame(self, pixels: bytes, now: float) -> None:
        if not self.recording:
            return
        if len(pixels) != self._frame_bytes:
            self.abort("读取的帧与录制尺寸不符。")
            return
        if self._origin is None:
            self._origin = now
        if self._write(pixels):
            self._last_frame = pixels

    def stop(self, now: float | None = None, *, reason: str = "", fill: bool = True) -> None:
        if not self.recording:
            return
        self._end = self._frames
        if fill and self._origin is not None:
            elapsed = (perf_counter() if now is None else now) - self._origin
            self._end = max(self._frames, min(math.ceil(elapsed * self._fps - 1e-8), self._frames + 2 * self._fps))
        self.stopping.emit(reason)
        self._drain()

    def abort(self, message: str) -> None:
        if self.active and not self._error:
            self._error = message
            if self._process.state() == QProcess.NotRunning:
                self._complete(False)
            else:
                self._process.kill()

    def _has_room(self) -> bool:
        return self._process.bytesToWrite() <= 2 * self._frame_bytes

    def _write(self, pixels: bytes) -> bool:
        if self._process.write(pixels) != len(pixels):
            self.abort("无法向 FFmpeg 写入画布帧。")
            return False
        self._frames += 1
        return True

    def _repeat_until(self, slot: int) -> None:
        if self._last_frame is None:
            return
        # 漏掉的时间槽沿用上一帧，短暂卡顿不会让导出影片突然快进。
        while self._frames < slot and self._has_room():
            if not self._write(self._last_frame):
                return

    def _drain(self) -> None:
        if self._end is None or self._pipe_closed or self._error or self._process.state() != QProcess.Running:
            return
        self._repeat_until(self._end)
        if self._frames == self._end and not self._error:
            self._pipe_closed = True
            # Qt 先发送待写帧，再关闭 stdin；FFmpeg 收到 EOF 才能完成 MP4 封装。
            self._process.closeWriteChannel()

    def _process_error(self, error: QProcess.ProcessError) -> None:
        if error == QProcess.FailedToStart:
            self._error = self._process.errorString()
            self._complete(False)
        elif error == QProcess.WriteError:
            self.abort(self._process.errorString())

    def _finished(self, code: int, status: QProcess.ExitStatus) -> None:
        self._complete(code == 0 and status == QProcess.NormalExit)

    def _complete(self, success: bool) -> None:
        temporary, self._temporary = self._temporary, None
        if temporary is None:
            return
        detail = bytes(self._process.readAllStandardError()).decode("utf-8", errors="replace").strip()
        error = self._error
        if not error and not self._frames:
            error = "没有录到画布帧。请保持模型窗口可见后重试。" if self._end is not None else detail
        if not success and not error:
            error = detail or "FFmpeg 未能完成导出。"
        if not error:
            try:
                (Path(temporary.name) / "canvas.mp4").replace(self._destination)
            except OSError as exc:
                error = str(exc)
        temporary.cleanup()
        self._last_frame = None
        if error:
            self.failed.emit(" · ".join(error.splitlines())[:800])
        else:
            self.saved.emit(str(self._destination))


class RecordingPreview(QOpenGLWidget):
    render_failed = pyqtSignal(str)

    def __init__(self, recorder: Mp4Recorder) -> None:
        super().__init__()
        fmt = QSurfaceFormat()
        fmt.setVersion(3, 3)
        fmt.setProfile(QSurfaceFormat.CoreProfile)
        fmt.setSamples(0)  # 直接读当前画布帧缓冲，不需要额外的 MSAA resolve。
        self.setMouseTracking(True)
        self.setFormat(fmt)
        self.setAccessibleName("模型录制画布")
        self.setMinimumSize(320, 320)
        self.emote = Model(background=BACKGROUND)
        self.emote.SetPhysics(True)
        self.emote.SetMouseFollow(True)
        self._recorder = recorder
        self._draw_error = False

        self.startTimer(10)

    def set_model(self, model: Model) -> None:
        self.release_gl()
        self.emote = model
        self._draw_error = False
        model.Resize(self.width(), self.height(), self.devicePixelRatioF())
        self.update()

    def pixel_size(self) -> tuple[int, int]:
        dpr = self.devicePixelRatioF()
        return max(1, int(self.width() * dpr)), max(1, int(self.height() * dpr))

    def initializeGL(self) -> None:
        if (context := self.context()) is not None:
            context.aboutToBeDestroyed.connect(self.release_gl)

    def resizeGL(self, width: int, height: int) -> None:
        self.emote.Resize(width, height, self.devicePixelRatioF())

    def paintGL(self) -> None:
        if self._draw_error:
            return
        try:
            self.emote.Update()
            self.emote.Draw()
            if self._recorder.recording:
                size = self.pixel_size()
                now = perf_counter()
                if size != self._recorder.size:
                    self._recorder.stop(now, reason="画布尺寸改变，已结束本次录制。", fill=False)
                elif self._recorder.wants_frame(now):
                    # 在 Qt 为本次 paintGL 绑定的 FBO 内读取；不截屏，也不触发第二次绘制。
                    pixels = GL.glReadPixels(0, 0, *size, GL.GL_RGBA, GL.GL_UNSIGNED_BYTE)
                    self._recorder.append_frame(bytes(pixels), now)
        except Exception as exc:
            self._draw_error = True
            self._recorder.abort(f"画布录制失败：{exc}")
            self.render_failed.emit(str(exc))

    def timerEvent(self, a0, /):
        local = self.mapFromGlobal(QCursor.pos())
        self.emote.Drag(local.x(), local.y())

    def wheelEvent(self, event) -> None:
        if (delta := event.angleDelta().y()):
            self.emote.ZoomBy(1.12 ** (delta / 120))
            self.update()
            event.accept()
        else:
            super().wheelEvent(event)

    def release_gl(self) -> None:
        if self.emote.is_initialized and self.isValid():
            self.makeCurrent()
            try:
                self.emote.Release()
            finally:
                self.doneCurrent()


class RecordingWindow(QMainWindow):
    def __init__(self, path: Path | None = MODEL_PATH) -> None:
        super().__init__()
        self.setWindowTitle("emote-py · 画布录制")
        self.resize(720, 840)
        self.recorder = Mp4Recorder(self)
        self.preview = RecordingPreview(self.recorder)
        self.setCentralWidget(self.preview)
        self._model_path: Path | None = None
        self._close_after_export = False
        self._stop_reason = ""

        toolbar = self.addToolBar("录制画布")
        toolbar.setMovable(False)
        self._open = toolbar.addAction("打开模型…", self._choose_model)
        toolbar.addWidget(QLabel(" 动作 "))
        self._motion = QComboBox()
        self._motion.setAccessibleName("当前模型动作")
        self._motion.setMinimumContentsLength(12)
        self._motion.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        toolbar.addWidget(self._motion)
        toolbar.addSeparator()
        toolbar.addWidget(QLabel(" 帧率 "))
        self._fps = QComboBox()
        self._fps.setAccessibleName("录制帧率")
        for fps in (30, 60):
            self._fps.addItem(f"{fps} fps", fps)
        self._fps.setCurrentIndex(1)
        toolbar.addWidget(self._fps)
        self._start = toolbar.addAction("录制…", self._choose_output)
        self._stop = toolbar.addAction("停止并导出", self.stop_recording)
        self._elapsed = QLabel("0.0 秒")
        self._elapsed.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self._elapsed.setMinimumWidth(self._elapsed.fontMetrics().horizontalAdvance("000000.0 秒") + 8)
        # 固定状态栏高度，避免 Qt 首次布局或更新计时时改变已经选定的画布尺寸。
        bar = self.statusBar()
        bar.addPermanentWidget(self._elapsed)
        bar.setFixedHeight(max(bar.fontMetrics().height(), self._elapsed.sizeHint().height()) + 10)
        self._elapsed.clear()

        self.recorder.stopping.connect(self._on_stopping)
        self.recorder.saved.connect(self._on_saved)
        self.recorder.failed.connect(self._on_failed)
        self.preview.render_failed.connect(self._on_failed)
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.PreciseTimer)
        self._timer.timeout.connect(self._tick)
        self._timer.start(16)
        self.statusBar().showMessage("打开一个 PSB 模型即可录制。")
        if path is not None:
            self.open_model(path)
        self._sync_controls()
        self._motion.activated.connect(self._play_motion)
        self._motion.setCurrentIndex(0)

    def open_model(self, path: Path) -> None:
        if self.recorder.active:
            return
        try:
            model = Model(path, background=BACKGROUND, physics=True, blink=True)
            model.SetAutoBreathEnable(True)
        except (ValueError, OSError) as exc:
            self.statusBar().showMessage(f"无法打开模型：{exc}")
            return
        self.preview.set_model(model)
        self._model_path = Path(path)
        with QSignalBlocker(self._motion):
            self._motion.clear()
            self._motion.addItem("默认姿态", None)
            for timeline in model.timelines:
                self._motion.addItem(timeline.label, timeline.label)
            initial = next((i for i, t in enumerate(model.timelines, 1) if t.loops), 1 if model.timelines else 0)
            self._motion.setCurrentIndex(initial)
        self._play_motion()
        self._sync_controls()
        self.statusBar().showMessage("只录画布，不录桌面、控件或声音。滚轮缩放；录制中请勿改变窗口尺寸。")

    def start_recording(self, path: Path, fps: int) -> None:
        """开始录制当前预览，不重置模型姿态或时间轴。"""
        if self._model_path is None or not self.preview.isValid():
            self.statusBar().showMessage("请先打开模型并等待 OpenGL 画布初始化。")
            return
        try:
            self.recorder.start(path, self.preview.pixel_size(), fps)
        except (RuntimeError, ValueError, OSError) as exc:
            self.statusBar().showMessage(f"无法开始录制：{exc}")
            return
        if not self.recorder.active:
            return
        self._stop_reason = ""
        self._sync_controls()
        self.statusBar().showMessage(f"正在录制 · {fps} fps · 停止后自动导出 MP4")

    def stop_recording(self) -> None:
        self.recorder.stop()

    def _play_motion(self) -> None:
        if (label := self._motion.currentData()) is None:
            self.preview.emote.StopAllMotions()
            self.preview.emote.ResetPose()
        else:
            self.preview.emote.StartMotion(label)
        self.preview.update()

    def _choose_model(self) -> None:
        directory = self._model_path.parent if self._model_path is not None else MODEL_PATH.parent
        filename, _ = QFileDialog.getOpenFileName(self, "打开 PSB 模型", str(directory), "PSB 模型 (*.psb)")
        if filename:
            self.open_model(Path(filename))

    def _choose_output(self) -> None:
        if self._model_path is None:
            return
        if which("ffmpeg") is None:
            self.statusBar().showMessage("找不到 FFmpeg。请把含 libx264 的 FFmpeg 加入 PATH。")
            return
        dialog = QFileDialog(self, "保存画布录制", str(Path.home()), "MP4 视频 (*.mp4)")
        dialog.setAcceptMode(QFileDialog.AcceptSave)
        dialog.setDefaultSuffix("mp4")
        dialog.selectFile(f"{self._model_path.stem}-canvas.mp4")
        if dialog.exec_():
            self.start_recording(Path(dialog.selectedFiles()[0]), self._fps.currentData())

    def _tick(self) -> None:
        self.preview.update()
        if self.recorder.recording:
            text = f"{self.recorder.duration:6.1f} 秒"
            if text != self._elapsed.text():
                self._elapsed.setText(text)

    def _sync_controls(self) -> None:
        self._open.setEnabled(not self.recorder.active)
        self._fps.setEnabled(not self.recorder.active)
        self._motion.setEnabled(self._model_path is not None)
        self._start.setEnabled(self._model_path is not None and not self.recorder.active)
        self._stop.setEnabled(self.recorder.recording)

    def _on_stopping(self, reason: str) -> None:
        self._stop_reason = reason
        self._sync_controls()
        self.statusBar().showMessage("正在封装 MP4，请等待导出完成…")

    def _on_saved(self, path: str) -> None:
        self._sync_controls()
        self._elapsed.clear()
        self.statusBar().showMessage(f"已导出：{path}" + (f" · {self._stop_reason}" if self._stop_reason else ""))
        if self._close_after_export:
            QTimer.singleShot(0, self.close)

    def _on_failed(self, error: str) -> None:
        self._close_after_export = False
        self._sync_controls()
        self._elapsed.clear()
        self.statusBar().showMessage(f"录制示例：{error}")

    def changeEvent(self, event) -> None:
        if event.type() == QEvent.WindowStateChange and self.isMinimized():
            self.recorder.stop(reason="窗口已最小化，已结束本次录制。")
        super().changeEvent(event)

    def closeEvent(self, event) -> None:
        if self.recorder.active:
            self._close_after_export = True
            self.stop_recording()
            event.ignore()
            return
        self._timer.stop()
        self.preview.release_gl()
        super().closeEvent(event)


if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = RecordingWindow()
    window.show()
    raise SystemExit(app.exec_())
