from __future__ import annotations

import asyncio
import sys
from pathlib import Path

from PyQt5.QtCore import QTimer, QUrl
from PyQt5.QtGui import QSurfaceFormat
from PyQt5.QtMultimedia import QMediaContent, QMediaPlayer
from PyQt5.QtWidgets import QApplication, QMainWindow, QMessageBox, QOpenGLWidget

HERE = Path(__file__).resolve().parent
if not __package__:
    sys.path.insert(0, str(HERE.parent))

from emote import Model

MODEL_PATH = HERE / "chara.psb"
WAV_PATH = HERE / "chocola_test.wav"
MOUTH_PARAMETER = "face_talk"
MOUTH_CLOSED, MOUTH_OPENED = 0.0, 5.0


class LipPreview(QOpenGLWidget):
    def __init__(self, path: Path) -> None:
        super().__init__()
        self.emote = Model(path, background=(24, 28, 38, 255))

    def initializeGL(self) -> None:
        self.context().aboutToBeDestroyed.connect(self.release_gl)

    def resizeGL(self, width: int, height: int) -> None:
        self.emote.Resize(width, height, self.devicePixelRatioF())

    def paintGL(self) -> None:
        self.emote.Update()
        self.emote.Draw()

    def release_gl(self) -> None:
        if self.emote.is_initialized and self.isValid():
            self.makeCurrent()
            try:
                self.emote.Release()
            finally:
                self.doneCurrent()


class LipSyncWindow(QMainWindow):
    def __init__(self, model: Path = MODEL_PATH) -> None:
        super().__init__()
        self.setWindowTitle("emote-py · 口型同步")
        self.resize(560, 680)
        self._preview = LipPreview(model)
        self.setCentralWidget(self._preview)

        self._player = QMediaPlayer(self)
        self._player.mediaStatusChanged.connect(self._media_status_changed)
        self._player.error.connect(self._audio_error)
        self._loop = asyncio.new_event_loop()
        self._analysis: asyncio.Task[float] | None = None
        self._running = False
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.tick)

        toolbar = self.addToolBar("口型同步")
        toolbar.setMovable(False)
        self._play = toolbar.addAction("播放", self.start_sync)
        self._stop = toolbar.addAction("停止", self.stop_playback)
        self._stop.setEnabled(False)
        self.statusBar().showMessage(f"点击「播放」试听 {WAV_PATH.name}")

    def start_sync(self) -> None:
        if self._running:
            return
        if not self._player.isAvailable():
            self.statusBar().showMessage("音频播放服务不可用。")
            return
        self._running = True
        self._play.setEnabled(False)
        self._stop.setEnabled(True)
        self.statusBar().showMessage("正在分析 WAV…")
        self._analysis = self._loop.create_task(self._preview.emote.LipSyncAsync(
            WAV_PATH, parameter=MOUTH_PARAMETER, closed=MOUTH_CLOSED, opened=MOUTH_OPENED,
            # Qt 返回毫秒；使用真实播放位置，而不是按绘制帧数估计音频进度。
            clock=lambda: self._player.position() / 1000.0,
        ))
        self._timer.start(16)

    def tick(self) -> None:
        if (task := self._analysis) is not None:
            # 每次 Qt 定时器只处理已就绪的 asyncio 回调，WAV 分析仍在后台线程。
            self._loop.call_soon(self._loop.stop)
            self._loop.run_forever()
            if task.done():
                self._analysis = None
                try:
                    if task.result() <= 0:
                        self._finish("口型同步已取消。")
                        return
                except (OSError, ValueError) as exc:
                    self._finish(f"无法分析 WAV：{exc}")
                    return
                self._player.setMedia(QMediaContent(QUrl.fromLocalFile(str(WAV_PATH))))
                if self._running:
                    self.statusBar().showMessage("正在播放并同步口型。")
                    self._player.play()
        self._preview.update()

    def stop_playback(self) -> None:
        self._finish("已停止。")

    def _media_status_changed(self, status: QMediaPlayer.MediaStatus) -> None:
        if status == QMediaPlayer.EndOfMedia:
            self._finish("播放结束。")
        elif status == QMediaPlayer.InvalidMedia:
            self._audio_error()

    def _audio_error(self) -> None:
        self._finish(self._player.errorString() or "无法播放 WAV。")

    def _finish(self, message: str) -> None:
        if not self._running:
            return
        self._running = False
        self._timer.stop()
        self._preview.emote.StopLipSync()
        task, self._analysis = self._analysis, None
        if task is not None:
            task.cancel()
            self._loop.run_until_complete(asyncio.gather(task, return_exceptions=True))
        self._player.stop()
        self._play.setEnabled(True)
        self._stop.setEnabled(False)
        self._preview.update()
        self.statusBar().showMessage(message)

    def closeEvent(self, event) -> None:
        self.stop_playback()
        self._loop.close()
        self._preview.release_gl()
        super().closeEvent(event)


def _main() -> int:
    fmt = QSurfaceFormat()
    fmt.setVersion(3, 3)
    fmt.setProfile(QSurfaceFormat.CoreProfile)
    QSurfaceFormat.setDefaultFormat(fmt)
    app = QApplication([])
    try:
        window = LipSyncWindow()
    except (OSError, ValueError) as exc:
        QMessageBox.critical(None, "无法加载模型", str(exc))
        return 1
    window.show()
    return app.exec_()


if __name__ == "__main__":
    raise SystemExit(_main())
