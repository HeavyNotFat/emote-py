from __future__ import annotations

import json
import unittest
from pathlib import Path
from shutil import which
from subprocess import check_output, run
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication

from examples.pyqt5_canvas_recording import Mp4Recorder


class RecorderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication(["canvas_recording_test", "-platform", "offscreen"])

    def setUp(self) -> None:
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "带空格 录制.mp4"
        self.recorder = Mp4Recorder()
        self.addCleanup(self._stop_process)
        self.saved: list[str] = []
        self.errors: list[str] = []
        self.recorder.saved.connect(self.saved.append)
        self.recorder.failed.connect(self.errors.append)

    def _stop_process(self) -> None:
        if self.recorder.active:
            self.recorder.abort("test cleanup")
            self._wait_until(lambda: not self.recorder.active)

    def _wait_until(self, ready) -> None:
        for _ in range(600):
            if ready():
                return
            QTest.qWait(10)
        self.fail(f"FFmpeg 未在预期时间完成：{self.errors}")

    def test_missing_ffmpeg_keeps_previous_file(self) -> None:
        self.path.write_bytes(b"existing file")
        with patch("examples.pyqt5_canvas_recording.which", return_value=None), self.assertRaises(FileNotFoundError):
            self.recorder.start(self.path, (320, 240), 30)
        self.assertFalse(self.recorder.active)
        self.assertEqual(self.path.read_bytes(), b"existing file")

    @unittest.skipUnless(which("ffmpeg"), "requires FFmpeg")
    def test_stop_without_frames_does_not_replace_previous_file(self) -> None:
        self.path.write_bytes(b"existing file")
        self.recorder.start(self.path, (320, 240), 60)
        self.recorder.stop()
        self._wait_until(lambda: not self.recorder.active)
        self.assertTrue(self.errors)
        self.assertEqual(self.saved, [])
        self.assertEqual(self.path.read_bytes(), b"existing file")
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    @unittest.skipUnless(which("ffmpeg") and which("ffprobe"), "requires FFmpeg and ffprobe")
    def test_mp4_preserves_frame_timing_and_flips_canvas_rows(self) -> None:
        encoders = run(["ffmpeg", "-hide_banner", "-encoders"], check=True, capture_output=True).stdout
        if b"libx264 " not in encoders:
            self.skipTest("requires libx264")
        bottom = bytes((0, 0, 255, 255)) * 63 * 23
        top = bytes((255, 0, 0, 255)) * 63 * 24

        self.recorder.start(self.path, (63, 47), 30)
        self._wait_until(lambda: self.recorder.wants_frame(0.0) or bool(self.errors))
        self.assertFalse(self.errors)
        self.recorder.append_frame(bottom + top, 0.0)
        self.assertFalse(self.recorder.wants_frame(0.02))
        self.assertTrue(self.recorder.wants_frame(0.07))
        self.recorder.append_frame(top + bottom, 0.07)
        self.recorder.stop(0.1)
        self._wait_until(lambda: not self.recorder.active)
        self.assertFalse(self.errors)
        self.assertEqual(self.saved, [str(self.path)])

        info = json.loads(check_output([
            "ffprobe", "-v", "error", "-show_streams", "-of", "json", str(self.path),
        ]))["streams"]
        video, = info
        self.assertEqual((video["codec_name"], video["width"], video["height"]), ("h264", 64, 48))
        self.assertEqual((video["avg_frame_rate"], video["nb_frames"]), ("30/1", "3"))
        decoded = check_output([
            "ffmpeg", "-v", "error", "-i", str(self.path), "-frames:v", "3",
            "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1",
        ])

        def pixel(frame: int, y: int) -> tuple[int, ...]:
            offset = (frame * 64 * 48 + y * 64 + 10) * 3
            return tuple(decoded[offset:offset + 3])

        for frame in (0, 1):
            self.assertGreater(pixel(frame, 8)[0], 200)
            self.assertGreater(pixel(frame, 37)[2], 200)
        self.assertGreater(pixel(2, 8)[2], 200)
        self.assertGreater(pixel(2, 37)[0], 200)
