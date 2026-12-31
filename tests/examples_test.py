from __future__ import annotations

import ast
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import numpy as np
from PyQt5.QtCore import QEvent, QPoint, QPointF, Qt
from PyQt5.QtGui import QMouseEvent
from PyQt5.QtWidgets import QApplication, QToolBar

from examples import (
    pyqt5_physics_example, psb_compression, pyqt5_color_mask, pyqt5_lip_sync, pyqt5_model_area,
)
from tests.compression_test import fixture


class StandaloneExamplesTests(unittest.TestCase):
    def test_examples_do_not_import_each_other_or_parse_arguments(self) -> None:
        directory = Path(pyqt5_model_area.__file__).parent
        paths = sorted(directory.glob("*.py"))
        names = {path.stem for path in paths}
        for path in paths:
            with self.subTest(script=path.name):
                self.assertFalse(path.name.startswith("_"))
                for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"), filename=str(path))):
                    if isinstance(node, ast.Import):
                        imports = [alias.name for alias in node.names]
                    elif isinstance(node, ast.ImportFrom):
                        self.assertEqual(node.level, 0)
                        imports = [node.module or ""]
                    else:
                        continue
                    for imported in imports:
                        self.assertNotIn(imported.split(".", 1)[0], names | {"examples", "argparse"})


class CompressionExampleTests(unittest.TestCase):
    def test_round_trip_is_smaller_and_preserves_existing_output(self) -> None:
        with TemporaryDirectory() as directory:
            source = Path(directory) / "source.psb"
            packed = source.with_name("packed.psb")
            restored = source.with_name("restored.psb")
            original = fixture((b"\x10\x20\x30\xff" * 2048,))
            source.write_bytes(original)

            self.assertEqual(psb_compression.process(source, packed, compress=True), str(packed))
            self.assertEqual(psb_compression.process(packed, restored, compress=False), str(restored))
            self.assertLess(packed.stat().st_size, source.stat().st_size)
            self.assertEqual(restored.read_bytes(), original)
            with self.assertRaises(FileExistsError):
                psb_compression.process(source, restored, compress=True)
            self.assertEqual(restored.read_bytes(), original)


class QtExampleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication(["examples_test", "-platform", "offscreen"])

    def setUp(self) -> None:
        self.path = Path("model.psb")
        self.emote = Mock(is_initialized=False)

    def _check_opaque(self, window, renderer) -> None:
        self.assertFalse(window.testAttribute(Qt.WA_TranslucentBackground))
        self.assertFalse(window.centralWidget().testAttribute(Qt.WA_TranslucentBackground))
        self.assertEqual(renderer.call_args.kwargs["background"][3], 255)

    def test_model_area_passes_global_coordinates_and_displays_status(self) -> None:
        with patch.object(pyqt5_model_area, "Model", return_value=self.emote) as renderer:
            window = pyqt5_model_area.HitWindow(self.path)
        self.addCleanup(window.close)
        self._check_opaque(window, renderer)
        preview = window.centralWidget()
        self.emote.IsInModelArea.return_value = True
        event = QMouseEvent(
            QEvent.MouseMove, QPointF(40, 50), QPointF(-260, 250),
            Qt.NoButton, Qt.NoButton, Qt.NoModifier,
        )
        with patch.object(preview, "mapToGlobal", return_value=QPoint(-300, 200)):
            preview.mouseMoveEvent(event)
        self.emote.SetViewportOrigin.assert_called_once_with(-300, 200)
        self.emote.IsInModelArea.assert_called_once_with(-260, 250)
        self.assertTrue(window.statusBar().currentMessage().startswith("命中模型"))

    def test_color_and_mask_controls_can_be_reset_independently(self) -> None:
        with patch.object(pyqt5_color_mask, "Model", return_value=self.emote) as renderer:
            window = pyqt5_color_mask.ColorWindow(self.path)
        self.addCleanup(window.close)
        self._check_opaque(window, renderer)
        tint, mask = window.findChild(QToolBar).actions()
        tint.setChecked(True)
        mask.setChecked(True)
        self.assertEqual(len(self.emote.SetColor.call_args.args[0]), 4)
        alpha = self.emote.SetMask.call_args.args[0]
        np.testing.assert_array_equal(alpha[0, [0, -1]], [255, 0])
        tint.setChecked(False)
        self.emote.SetColor.assert_called_with(None)
        self.assertTrue(mask.isChecked())
        mask.setChecked(False)
        self.emote.SetMask.assert_called_with(None)

    def test_lip_sync_uses_model_parameter_even_without_default_metadata(self) -> None:
        self.emote.LoadModelJson.return_value = SimpleNamespace(
            metadata={},
            objects={"actor": {"motion": {"base": {"parameter": [
                {"id": "jaw_open_custom", "rangeBegin": -4, "rangeEnd": 20},
            ]}}}},
        )
        self.emote.LipSyncAsync = AsyncMock(return_value=1.0)
        player = Mock()
        player.isAvailable.return_value = True
        player.position.return_value = 250

        with (
            patch.object(pyqt5_lip_sync, "QMediaPlayer", return_value=player),
            patch.object(pyqt5_lip_sync, "Model", return_value=self.emote) as renderer,
        ):
            window = pyqt5_lip_sync.LipSyncWindow(self.path)
            self.addCleanup(window.close)
            self._check_opaque(window, renderer)
            self.assertEqual(window.parameter_combo.currentText(), "")
            window.wav_path = Path("speech.wav")
            window.start_sync()
            self.emote.LipSyncAsync.assert_not_called()
            self.assertIn("口型参数名", window.statusBar().currentMessage())
            window.parameter_combo.setCurrentIndex(window.parameter_combo.findText("jaw_open_custom"))
            self.assertEqual((window.closed_edit.text(), window.opened_edit.text()), ("-4", "20"))
            window.opened_edit.setText("-4")
            window.start_sync()
            self.emote.LipSyncAsync.assert_not_called()
            self.assertIn("不同", window.statusBar().currentMessage())
            window.opened_edit.setText("18")

            window.start_sync()
            player.play.assert_not_called()
            window.tick()
            self.emote.LipSyncAsync.assert_awaited_once()
            self.assertEqual(self.emote.LipSyncAsync.call_args.kwargs["parameter"], "jaw_open_custom")
            self.assertEqual(self.emote.LipSyncAsync.call_args.kwargs["closed"], -4)
            self.assertEqual(self.emote.LipSyncAsync.call_args.kwargs["opened"], 18)
            self.assertEqual(self.emote.LipSyncAsync.call_args.kwargs["clock"](), 0.25)
            player.play.assert_called_once_with()
            window.stop_playback()
            player.stop.assert_called_once_with()
            self.emote.StopLipSync.assert_called_once_with()

    def test_physics_example_groups_outputs_and_toggles_physics(self) -> None:
        self.emote.timelines = [
            SimpleNamespace(label="首横振り"),
            SimpleNamespace(label="挨拶"),
        ]
        self.emote.physics_groups = {
            "bust": ("bust_LR", "bust_UD"),
            "hair": ("hair_LR_front",),
        }
        self.emote.is_playing = True
        self.emote.physics_enabled = True
        with patch.object(pyqt5_physics_example, "Model", return_value=self.emote) as renderer:
            window = pyqt5_physics_example.PhysicsWindow(self.path)
        self.addCleanup(window.close)
        self._check_opaque(window, renderer)
        self.assertEqual(window.timeline_combo.currentText(), "首横振り")
        self.assertEqual(window.output_table.rowCount(), 3)
        self.emote.StartMotion.assert_called_with("首横振り", 0)

        window.physics_action.setChecked(False)
        self.emote.SetPhysics.assert_called_with(False)
        self.assertFalse(window.physics_action.isChecked())
        window.start_motion("挨拶")
        self.emote.StartMotion.assert_called_with("挨拶", 0)
