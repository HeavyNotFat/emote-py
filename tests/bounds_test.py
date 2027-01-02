from __future__ import annotations

import unittest
from unittest.mock import Mock, patch

import numpy as np

from emote import Atlas, DrawItem, Model


def _atlas(alpha: list[list[int]]) -> Atlas:
    height, width = len(alpha), len(alpha[0])
    pixels = np.full((height, width, 4), 255, dtype=np.uint8)
    pixels[..., 3] = alpha
    return Atlas("synthetic", width, height, pixels, {})


def _quad(left: int, top: int, right: int, bottom: int) -> np.ndarray:
    a, b = (left, top, 0, 1), (right, top, 1, 1)
    c, d = (left, bottom, 0, 0), (right, bottom, 1, 0)
    return np.array((a, c, b, b, d, c), dtype=np.float32)


class BoundsTests(unittest.TestCase):
    def _load(self, atlases: list[Atlas], draws: list[DrawItem]) -> Model:
        asset = Mock()
        asset.metadata = {}
        asset.chara_bounds = (3.0, 3.0, 97.0, 97.0)
        asset.atlases = atlases
        asset.ComputeParameters.return_value = {}
        asset.Evaluate.return_value = draws

        model = Model()
        model.Resize(100, 100)
        with patch("emote.model.core.EmoteModel", return_value=asset):
            model.LoadModelJson("model.psb")
        return model

    def test_bounds_ignore_background_atlas_padding_and_invisible_parts(self) -> None:
        padded = _atlas([[0, 0, 0, 0], [0, 0, 0, 0], [0, 255, 0, 0], [0, 0, 0, 0]])
        model = self._load([padded, _atlas([[0]]), _atlas([[255]])], [
            DrawItem(0, _quad(10, 20, 26, 36), 1.0, "body"),
            DrawItem(1, _quad(2, 2, 94, 94), 1.0, "empty"),
            DrawItem(2, _quad(30, 31, 42, 45)[::-1], 1.0, "extra"),
            DrawItem(2, _quad(70, 70, 90, 70), 1.0, "degenerate"),
        ])

        self.assertEqual(model.GetModelBounds(), (12, 26, 42, 45))
        model.SetPartOpacity(model.GetPartIds().index("extra"), 0.0)
        self.assertEqual(model.GetModelBounds(), (12, 26, 20, 34))
        self.assertEqual(model.GetModelSize(), (8, 8))
        self.assertEqual(model.GetCanvasSize(), (100.0, 100.0))
        self.assertFalse(model.is_initialized)

    def test_bounds_include_mask_and_effective_alpha(self) -> None:
        model = self._load([_atlas([[1]])], [DrawItem(0, _quad(10, 20, 26, 36), 0.5)])
        self.assertEqual(model.GetModelBounds(), (10, 20, 26, 36))
        model.SetColor((255, 255, 255, 127))
        self.assertIsNone(model.GetModelBounds())
        model.SetColor()
        model.SetMask(np.array([[True, False]]), rect=(12.5, 26.5, 8.0, 6.0))
        self.assertEqual(model.GetModelBounds(), (12, 26, 16, 32))
        model.SetMask(np.zeros((1, 1), dtype=np.uint8))
        self.assertEqual(model.GetModelSize(), (0, 0))
        model.SetMask()
        self.assertEqual(model.GetModelSize(), (16, 16))

    def test_transformed_bounds_are_logical_pixels_and_clipping_is_optional(self) -> None:
        model = self._load([_atlas([[255]])], [DrawItem(0, _quad(10, 20, 26, 36), 1.0)])
        model.SetScaleX(2)
        model.Rotate(90)
        model.PanBy(0, -16)
        model.Resize(100, 100, 2.0)

        self.assertEqual(model.GetModelBounds(), (78, -6, 110, 10))
        self.assertEqual(model.GetModelSize(), (32, 16))
        self.assertEqual(model.GetModelBounds(clip_to_viewport=True), (78, 0, 100, 10))
        self.assertEqual(model.GetModelSize(clip_to_viewport=True), (22, 10))
        model.PanBy(100, 50)
        self.assertEqual(model.GetModelSize(), (32, 16))
        self.assertIsNone(model.GetModelBounds(clip_to_viewport=True))

    def test_query_rebuilds_dirty_pose_and_handles_unloaded_model(self) -> None:
        self.assertIsNone(Model().GetModelBounds())
        model = self._load([_atlas([[255]])], [DrawItem(0, _quad(10, 20, 26, 36), 1.0)])
        model.model.Evaluate.side_effect = lambda _, *, parameters: [
            DrawItem(0, _quad(10, 20, 26 + int(parameters.get("stretch", 0)), 36), 1.0)
        ]
        model.SetParameterValue("stretch", 4)
        self.assertEqual(model.GetModelSize(), (20, 16))
        model.ClearModel()
        self.assertIsNone(model.GetModelBounds())
        self.assertEqual(model.GetModelSize(), (0, 0))


if __name__ == "__main__":
    unittest.main()
