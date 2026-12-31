from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication

from tests.compression_test import fixture
from viewer.jobs import write_psb
from viewer.window import SAMPLE_MODEL, ViewerWindow


class ViewerFileTests(unittest.TestCase):
    def test_psb_tools_round_trip_and_never_replace_existing_file(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "input.psb"
            packed = source.with_suffix(".packed.psb")
            restored = source.with_suffix(".restored.psb")
            original = fixture((b"\x10\x20\x30\xff" * 2048,))
            source.write_bytes(original)

            self.assertIn(packed.name, write_psb(source, packed, compress=True))
            self.assertLess(packed.stat().st_size, len(original))
            self.assertIn(restored.name, write_psb(packed, restored, compress=False))
            self.assertEqual(restored.read_bytes(), original)
            with self.assertRaises(FileExistsError):
                write_psb(source, restored, compress=True)
            self.assertEqual(restored.read_bytes(), original)


@unittest.skipUnless(SAMPLE_MODEL.is_file(), "missing viewer example PSB")
class ViewerWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication(["viewer_test", "-platform", "offscreen"])

    def setUp(self) -> None:
        self.window = ViewerWindow()
        self.addCleanup(self.window.close)

    def _wait_for_file_job(self) -> None:
        for _ in range(400):
            if not self.window.busy:
                return
            QTest.qWait(20)
        self.fail("viewer file job did not finish")

    def _open_sample(self) -> None:
        self.assertTrue(self.window.open_model(SAMPLE_MODEL))
        self._wait_for_file_job()
        self.assertIsNotNone(self.window.model)

    def test_playback_and_effects_are_connected_to_the_loaded_model(self) -> None:
        self._open_sample()
        window = self.window
        model = window.model
        self.assertTrue(window.tabs.isEnabled())
        self.assertEqual(window.tabs.count(), 6)
        self.assertGreater(window.motions.items.count(), 0)
        window.transport.toggle()
        self.assertTrue(model.is_playing)
        window.transport.toggle()
        self.assertFalse(model.is_playing)
        window.transport.seek.setValue(3000)
        self.assertGreater(model.timeline_position, 0)
        window.transport.reset_pose()
        self.assertIsNone(model.timeline)

        window.effects.breath.setChecked(True)
        self.assertTrue(model.auto_breath_enabled)
        window.effects.physics.setChecked(True)
        window.effects.precision.setValue(30)
        window.effects.depth.setValue(1)
        self.assertEqual((model.physics_enabled, model.physics_precision, model.physics_depth), (True, 30, 1))
        model.SetScale(2)
        window.viewport.fit()
        self.assertEqual(model.scale, 1.0)
        window.clear_model()
        self.assertIsNone(window.model)
        self.assertFalse(window.tabs.isEnabled())

    def test_failed_load_leaves_the_previous_model_and_pose(self) -> None:
        self._open_sample()
        model = self.window.model
        model.SetScale(1.5)
        with tempfile.TemporaryDirectory() as directory:
            self.assertTrue(self.window.open_model(Path(directory) / "missing.psb"))
            self._wait_for_file_job()
        self.assertIs(self.window.model, model)
        self.assertEqual(model.scale, 1.5)
        self.assertIn("文件操作失败", self.window.statusBar().currentMessage())
