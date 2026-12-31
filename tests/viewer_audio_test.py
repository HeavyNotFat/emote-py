from __future__ import annotations

import asyncio
import unittest
import wave
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, Mock, patch

from PyQt5.QtCore import QObject, pyqtSignal
from PyQt5.QtMultimedia import QMediaPlayer
from PyQt5.QtTest import QSignalSpy
from PyQt5.QtWidgets import QApplication, QFileDialog

from emote import Model
from viewer import audio


def _variables(label: str) -> dict:
    return {"variableList": [{"label": label, "frameList": [{"frame": -10}, {"frame": 30}]}]}


class FakePlayer(QObject):
    PlayingState = QMediaPlayer.PlayingState
    EndOfMedia = QMediaPlayer.EndOfMedia
    InvalidMedia = QMediaPlayer.InvalidMedia
    NoError = QMediaPlayer.NoError
    stateChanged = pyqtSignal(int)
    positionChanged = pyqtSignal("qint64")
    mediaStatusChanged = pyqtSignal(int)
    error = pyqtSignal(int)

    def __init__(self, parent: QObject) -> None:
        super().__init__(parent)
        self.media = None
        self.play_count = 0
        self.stop_count = 0
        self.position_ms = 0
        self.invalid = False

    def isAvailable(self) -> bool:
        return True

    def setNotifyInterval(self, _interval: int) -> None:
        pass

    def setMedia(self, media) -> None:
        self.media = media
        if self.invalid and not media.isNull():
            self.mediaStatusChanged.emit(self.InvalidMedia)

    def play(self) -> None:
        self.play_count += 1
        self.stateChanged.emit(self.PlayingState)

    def stop(self) -> None:
        self.stop_count += 1

    def state(self) -> QMediaPlayer.State:
        return self.PlayingState if self.play_count > self.stop_count else QMediaPlayer.StoppedState

    def position(self) -> int:
        return self.position_ms

    def errorString(self) -> str:
        return ""


class ViewerAudioTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication(["viewer_audio_test", "-platform", "offscreen"])

    def setUp(self) -> None:
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.wav = Path(directory.name) / "语音测试.wav"
        with wave.open(str(self.wav), "wb") as wav:
            wav.setparams((1, 2, 1000, 0, "NONE", "not compressed"))
            wav.writeframes(b"\0\0" * 150 + (12000).to_bytes(2, "little", signed=True) * 250)

        patcher = patch.object(audio, "QMediaPlayer", FakePlayer)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.panel = audio.AudioPanel()
        self.addCleanup(self.panel.deleteLater)
        self.addCleanup(self.panel.shutdown)
        self.model = Model()
        self.asset = self._load_into_model(_variables("face_mouth_open"))
        self.panel.set_model(self.model)

    def _load_into_model(self, metadata: dict, *, objects: dict | None = None) -> Mock:
        asset = Mock(metadata=metadata, objects=objects or {}, atlases=[], chara_bounds=(0.0, 0.0, 10.0, 10.0))
        asset.Evaluate.return_value = []
        asset.ComputeParameters.side_effect = lambda *_: {"face_mouth_open": 17.0}
        with patch("emote.model.core.EmoteModel", return_value=asset):
            self.model.LoadModel("model.psb")
        return asset

    def _choose(self, path: Path | None = None) -> None:
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(path or self.wav), "")):
            self.panel._choose.click()

    def _start(self) -> FakePlayer:
        self.panel._play.click()
        player = self.panel._player
        self.assertIsInstance(player, FakePlayer)
        return player

    def _mouth_value(self) -> float:
        self.model.UpdateMotion(0.0)
        self.model.RebuildGeometry()
        return self.asset.Evaluate.call_args.kwargs["parameters"]["face_mouth_open"]

    def test_real_model_sync_uses_player_position_and_restores_on_end(self) -> None:
        self.assertFalse(self.panel._play.isEnabled())
        self._choose()
        self.assertEqual(self.panel._file.text(), self.wav.name)
        player = self._start()
        playing = QSignalSpy(player.stateChanged)
        self.assertTrue(playing.wait(3000))
        self.assertEqual(player.play_count, 1)
        self.assertEqual(Path(player.media.request().url().toLocalFile()), self.wav)
        self.assertTrue(self.panel._stop.isEnabled())

        self.model.SetSpeed(0)
        self.assertEqual(self._mouth_value(), -10.0)
        player.position_ms = 250
        player.positionChanged.emit(250)
        self.assertIn("0.2 / 0.4 秒", self.panel._status.text())
        self.assertEqual(self._mouth_value(), 30.0)

        player.mediaStatusChanged.emit(player.EndOfMedia)
        self.assertEqual(player.stop_count, 1)
        self.assertTrue(player.media.isNull())
        self.assertIsNone(self.panel._player)
        self.assertEqual(self._mouth_value(), 17.0)
        self.assertTrue(self.panel._play.isEnabled())

    def test_motion_only_variable_can_override_inferred_endpoints(self) -> None:
        self._load_into_model({}, objects={"actor": {"motion": {"base": {"parameter": [
            {"id": "jaw_custom", "rangeBegin": -4, "rangeEnd": 20},
        ]}}}})
        self.panel.set_model(self.model)
        self._choose()
        self.panel._play.click()
        self.assertIn("未能自动识别", self.panel._status.text())
        self.assertIsNone(self.panel._player)
        combo = self.panel._parameter
        combo.setCurrentIndex(combo.findData("jaw_custom"))
        self.panel._opened.setText("NaN")
        self.panel._play.click()
        self.assertIn("有限数值", self.panel._status.text())
        self.panel._opened.setText("-4")
        self.panel._play.click()
        self.assertIn("不能相同", self.panel._status.text())
        self.panel._opened.setText("-8")
        with patch.object(self.model, "LipSyncAsync", new_callable=AsyncMock, return_value=0.4) as sync:
            player = self._start()
            self.panel._poll_analysis()
        args = sync.await_args
        self.assertEqual(args.args, (self.wav,))
        self.assertEqual((args.kwargs["parameter"], args.kwargs["closed"], args.kwargs["opened"]), ("jaw_custom", -4, -8))
        self.panel._stop.click()
        self.assertEqual(player.stop_count, 1)

    def test_same_wrapper_replacement_cancels_task_and_ignores_old_events(self) -> None:
        self._choose()

        async def pending(*_args, **_kwargs) -> float:
            await asyncio.Future()
            return 0.4

        with (
            patch.object(self.model, "LipSyncAsync", side_effect=pending),
            patch.object(self.model, "StopLipSync", wraps=self.model.StopLipSync) as stop,
        ):
            old_player = self._start()
            self.panel._poll_analysis()
            old_task = self.panel._analysis
            self._load_into_model(_variables("other_mouth"))
            self.panel.set_model(self.model)
            stop.assert_called_once_with()
            self.assertTrue(old_task.cancelled())
            self.assertEqual(old_player.play_count, 0)
            self.assertEqual(old_player.stop_count, 1)
            self.assertEqual(self.panel._parameter.findData("face_mouth_open"), -1)
            self.assertGreater(self.panel._parameter.findData("other_mouth"), 0)

            new_player = self._start()
            old_player.mediaStatusChanged.emit(old_player.InvalidMedia)
            self.assertIs(self.panel._player, new_player)
            self.panel.shutdown()

    def test_invalid_wav_is_not_sent_to_the_player(self) -> None:
        invalid = self.wav.with_name("invalid.wav")
        invalid.write_bytes(b"bad wave data")
        self._choose(invalid)
        player = self._start()
        status = QSignalSpy(self.panel.message)
        self.assertTrue(status.wait(3000))
        self.assertIn("整数 PCM WAV", status[-1][0])
        self.assertTrue(player.media.isNull())
        self.assertEqual(player.play_count, 0)
        self.assertTrue(self.panel._play.isEnabled())

    def test_synchronous_player_error_prevents_play_and_releases_request(self) -> None:
        self._choose()
        with patch.object(self.model, "LipSyncAsync", new_callable=AsyncMock, return_value=0.4):
            player = self._start()
            player.invalid = True
            self.panel._poll_analysis()
        self.assertIn("无法播放音频", self.panel._status.text())
        self.assertIsNone(self.panel._player)
        self.assertEqual(player.play_count, 0)
        self.assertEqual(player.stop_count, 1)

    def test_shutdown_is_idempotent_with_analysis_pending(self) -> None:
        self._choose()
        player = self._start()
        loop, task = self.panel._loop, self.panel._analysis
        self.panel.shutdown()
        self.panel.shutdown()
        self.panel.set_model(self.model)
        self.assertTrue(loop.is_closed())
        self.assertTrue(task.cancelled())
        self.assertFalse(self.panel._timer.isActive())
        self.assertFalse(self.panel._play.isEnabled())
        self.assertIsNone(self.panel._model)
        self.assertIsNone(self.panel._player)
        self.assertEqual(player.play_count, 0)
        self.assertEqual(player.stop_count, 1)
