from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np
from PyQt5.QtGui import QColor, QImage
from PyQt5.QtTest import QSignalSpy
from PyQt5.QtWidgets import QApplication, QColorDialog, QFileDialog

from emote import Atlas, DrawItem, Model
from viewer.appearance import AppearancePanel, PartsPanel


class ViewerAppearanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication(["viewer_appearance_test", "-platform", "offscreen"])

    def setUp(self) -> None:
        self.asset = Mock()
        self.asset.metadata = {}
        self.asset.chara_bounds = (0.0, 0.0, 100.0, 100.0)
        self.asset.atlases = [Atlas("white", 1, 1, np.full((1, 1, 4), 255, dtype=np.uint8), {})]
        self.asset.ComputeParameters.return_value = {}
        self.layers = [
            DrawItem(0, np.array([[0, 0, 0, 1], [50, 0, 1, 1], [0, 50, 0, 0]]), 1.0, "头发"),
            DrawItem(0, np.array([[50, 0, 0, 1], [100, 0, 1, 1], [100, 50, 1, 0]]), 1.0, "Eye_R"),
        ]
        self.asset.Evaluate.return_value = self.layers
        self.model = Model()
        self.model.Resize(100, 100, 2.0)
        with patch("emote.model.core.EmoteModel", return_value=self.asset):
            self.model.LoadModelJson("sample.psb")

        self.appearance = AppearancePanel()
        self.parts = PartsPanel()
        self.addCleanup(self.appearance.close)
        self.addCleanup(self.parts.close)
        self.appearance.set_model(self.model)
        self.parts.set_model(self.model)

    def test_view_edits_change_geometry_and_external_refresh_is_read_only(self) -> None:
        changed = QSignalSpy(self.appearance.changed)
        original = self.model.vertex_data.copy()
        fields = self.appearance._view_fields
        values = (1.25, 1.5, 0.75, 12.0, -8.0, 90.0)
        for box, value in zip(fields, values):
            box.setValue(value)
        self.assertEqual((self.model.scale, self.model.scale_x, self.model.scale_y, *self.model.offset, self.model.rotation), values)
        self.model.RebuildGeometry()
        self.assertFalse(np.allclose(original[:, :2], self.model.vertex_data[:, :2]))
        self.assertEqual(len(changed), 6)

        self.model.PanBy(-10, 12)
        self.model.ZoomBy(1.2)
        self.appearance.refresh_view()
        self.assertEqual(tuple(box.value() for box in fields), (1.5, 1.5, 0.75, 2.0, 4.0, 90.0))
        self.assertEqual(len(changed), 6)

        self.appearance._fit.click()
        self.assertEqual(tuple(box.value() for box in fields), (1.0, 1.0, 1.0, 0.0, 0.0, 0.0))
        self.model.RebuildGeometry()
        np.testing.assert_allclose(self.model.vertex_data, original)
        self.assertEqual(len(changed), 7)
        self.appearance.set_model(None)
        self.assertFalse(self.appearance.isEnabled())

    def test_background_transparency_and_tint_are_independent(self) -> None:
        with patch.object(QColorDialog, "getColor", return_value=QColor(30, 60, 90)):
            self.appearance._background_button.click()
        self.assertEqual(self.model.background, (30, 60, 90, 255))
        self.appearance._transparent.click()
        self.assertEqual(self.model.background, (0, 0, 0, 0))
        self.assertTrue(self.model.IsInModelArea(15, 15))
        self.appearance._transparent.click()
        self.assertEqual(self.model.background, (30, 60, 90, 255))

        with patch.object(self.model, "SetColor", wraps=self.model.SetColor) as set_color:
            with patch.object(QColorDialog, "getColor", return_value=QColor(255, 80, 10)):
                self.appearance._tint_button.click()
            set_color.assert_called_with((255, 80, 10, 255))
            self.appearance._alpha.setValue(0)
            set_color.assert_called_with((255, 80, 10, 0))
        self.assertFalse(self.model.IsInModelArea(15, 15))
        self.assertEqual(self.model.background, (30, 60, 90, 255))
        self.appearance._reset_tint_button.click()
        self.assertTrue(self.model.IsInModelArea(15, 15))

    def test_masks_use_alpha_or_grayscale_and_follow_logical_viewport(self) -> None:
        self.model.Resize(134, 98, 2.0)
        alpha = [[0, 90, 255], [255, 200, 1]]
        gray = [[12, 128, 201], [30, 103, 247]]
        with tempfile.TemporaryDirectory() as directory:
            rgba_file, gray_file = (Path(directory) / name for name in ("alpha.png", "gray.png"))
            rgba = QImage(3, 2, QImage.Format_RGBA8888)
            opaque = QImage(3, 2, QImage.Format_RGB888)
            for y in range(2):
                for x in range(3):
                    rgba.setPixelColor(x, y, QColor(255, 20, 45, alpha[y][x]))
                    opaque.setPixelColor(x, y, QColor(*([gray[y][x]] * 3)))
            self.assertTrue(rgba.save(str(rgba_file)))
            self.assertTrue(opaque.save(str(gray_file)))

            with patch.object(self.model, "SetMask", wraps=self.model.SetMask) as set_mask:
                self._open_mask(rgba_file)
                np.testing.assert_array_equal(set_mask.call_args.args[0], alpha)
                self.assertIsNone(set_mask.call_args.kwargs["rect"])

                self.appearance._custom_rect.click()
                self.assertEqual(set_mask.call_args.kwargs["rect"], (0, 0, 134, 98))
                self.appearance._rect_x.setValue(-5)
                self.appearance._rect_height.setValue(25)
                self._open_mask(gray_file)
                np.testing.assert_array_equal(set_mask.call_args.args[0], gray)
                self.assertEqual(set_mask.call_args.kwargs["rect"], (-5, 0, 134, 25))
                self.assertFalse(self.model.IsInModelArea(32, 30))

                messages = QSignalSpy(self.appearance.message)
                calls = set_mask.call_count
                self._open_mask(Path(directory) / "missing.png")
                self.assertEqual(set_mask.call_count, calls)
                self.assertEqual(len(messages), 1)

                self.appearance._custom_rect.click()
                self.assertIsNone(set_mask.call_args.kwargs["rect"])
                self.appearance._clear_mask_button.click()
                set_mask.assert_called_with(None, rect=None)
                self.assertTrue(self.model.IsInModelArea(32, 30))

    def _open_mask(self, path: Path) -> None:
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(path), "")):
            self.appearance._open_mask_button.click()

    def test_part_filter_opacity_and_restore_follow_the_label(self) -> None:
        self.assertEqual(self.parts._list.count(), 2)
        self.parts._search.setText("eye")
        self.assertEqual(self.parts._list.count(), 1)
        self.assertEqual(self.parts._list.currentItem().text(), "Eye_R")
        self.assertTrue(self.model.IsInModelArea(90, 15))
        self.assertTrue(self.model.IsInModelArea(15, 15))

        changed = QSignalSpy(self.parts.changed)
        self.parts._opacity.setValue(0)
        self.assertFalse(self.model.IsInModelArea(90, 15))
        self.assertTrue(self.model.IsInModelArea(15, 15))
        self.parts._search.clear()
        self.asset.Evaluate.return_value = self.layers[::-1]
        self.model.RebuildGeometry()
        self.parts.refresh()
        self.assertEqual(self.parts._list.currentRow(), 0)
        self.assertEqual(self.parts._list.currentItem().text(), "Eye_R")
        self.assertEqual(self.parts._opacity.value(), 0)
        self.assertEqual(len(changed), 1)

        self.parts._restore.click()
        self.assertTrue(self.model.IsInModelArea(90, 15))
        self.assertEqual(len(changed), 2)
        self.parts.set_model(None)
        self.assertEqual(self.parts._list.count(), 0)
        self.assertFalse(self.parts._opacity.isEnabled())
