from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np

from emote import Atlas, DrawItem, Model, PsbResourceRef
from emote.asset.extent import _select_poses
from emote.asset.sampling import SampleAlpha
from emote.model.view import VisibleBounds


def _atlas(alpha: list[list[int]]) -> Atlas:
    height, width = len(alpha), len(alpha[0])
    pixels = np.full((height, width, 4), 255, dtype=np.uint8)
    pixels[..., 3] = alpha
    return Atlas("synthetic", width, height, pixels, {})


def _quad(left: int, top: int, right: int, bottom: int) -> np.ndarray:
    a, b = (left, top, 0, 1), (right, top, 1, 1)
    c, d = (left, bottom, 0, 0), (right, bottom, 1, 0)
    return np.array((a, c, b, b, d, c), dtype=np.float32)


def _fixed_document(*, with_motion: bool, with_parts: bool = True) -> SimpleNamespace:
    def frames(x0, y0, x1, y1, **contents):
        return [
            {"time": 0, "type": 3, "content": {"coord": [x0, y0], **contents}},
            {"time": 1, "content": {"coord": [x1, y1], **contents}},
        ]

    metadata = {"base": {"chara": "actor", "motion": "base"}}
    if with_motion:
        metadata.update(
            charaProfile={"pixelMarker": {"boundsLeft": -1.2, "boundsTop": -2.5,
                                          "boundsRight": 8.25, "boundsBottom": 3.25}},
            timelineControl=[{"label": "grow", "lastTime": 10, "variableList": [
                {"label": label, "frameList": [{"time": 0, "content": {"value": 1}}, {"time": 10}]}
                for label in ("parent", "child")
            ]}],
        )
    motion = {
        "parameter": [{"id": name, "rangeBegin": 0, "rangeEnd": 1, "division": 1}
                      for name in ("parent", "child")],
        "layer": [{"type": 1, "parameterize": 0, "frameList": frames(0.25, 0, 20.25, 0), "children": [
            {"parameterize": 1, "frameList": frames(-0.5, -3.25, 30.75, 4.75, src="sheet", icon="dot")},
        ]}] if with_parts else [],
    }
    return SimpleNamespace(
        root={"metadata": metadata, "screenSize": {"width": 800, "height": 1080},
              "object": {"actor": {"motion": {"base": motion}}},
              "source": {"sheet": {"texture": {"type": "RGBA8", "width": 1, "height": 1, "pixel": PsbResourceRef(0)},
                                   "icon": {"dot": {"width": 1, "height": 1}}}}},
        chunks=(b"\xff" * 4,), extra_chunks=(), spec=None,
    )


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

    def test_queries_reuse_a_frame_but_follow_geometry_alpha_and_mask(self) -> None:
        model = self._load([_atlas([[255]])], [DrawItem(0, _quad(-8, 10, 26, 36), 1.0)])
        with patch("emote.model.view.VisibleBounds", wraps=VisibleBounds) as measure:
            self.assertEqual(model.GetModelBounds(clip_to_viewport=True), (0, 10, 26, 36))
            self.assertEqual(model.GetModelSize(clip_to_viewport=True), (26, 26))
            self.assertEqual(model.GetModelSize(), (34, 26))
            self.assertEqual(model.GetModelBounds(), (-8, 10, 26, 36))
            self.assertEqual(measure.call_count, 2)
            model.SetColor((12, 34, 56))
            self.assertEqual(model.GetModelSize(), (34, 26))
            self.assertEqual(measure.call_count, 2)
            model.PanBy(10, 0)
            self.assertEqual(model.GetModelBounds(), (2, 10, 36, 36))
            self.assertEqual(measure.call_count, 3)
            model.SetColor((12, 34, 56, 128))
            self.assertEqual(model.GetModelBounds(), (2, 10, 36, 36))
            self.assertEqual(measure.call_count, 4)
            model.SetMask(np.ones((1, 1), dtype=bool), rect=(8, 12, 3, 7))
            self.assertEqual(model.GetModelBounds(), (8, 12, 11, 19))
            model.SetMask(np.zeros((1, 1), dtype=bool))
            self.assertIsNone(model.GetModelBounds())
            self.assertEqual(model.GetModelSize(), (0, 0))
            self.assertEqual(measure.call_count, 5)
            model.SetMask()
            self.assertEqual(model.GetModelSize(), (34, 26))
            self.assertEqual(measure.call_count, 6)

    def test_texture_culling_keeps_the_linear_alpha_fringe(self) -> None:
        model = self._load([_atlas([[0, 255, 0, 0]])], [DrawItem(0, _quad(0, 0, 256, 128), 1.0)])
        self.assertEqual(model.GetModelBounds(), (32, 0, 160, 128))
        model = self._load([_atlas([[0, 0, 0, 255]])], [
            DrawItem(0, _quad(0, 0, 256, 128) + (0, 0, 1.5, 0), 1.0),
        ])
        self.assertEqual(model.GetModelBounds(), (0, 0, 256, 128))

    def test_offscreen_transparent_texture_does_not_scan_the_view(self) -> None:
        texture = _atlas([[255, 0], [0, 0]])
        offscreen = _quad(-1600, -1600, 0, 0).copy()
        offscreen[:, 2] = 0.8 + 0.2 * offscreen[:, 2]
        model = self._load([texture, _atlas([[255]])], [
            DrawItem(0, offscreen, 1.0), DrawItem(1, _quad(4, 3, 52, 61), 1.0),
        ])
        with patch("emote.operation.sensor.bounds.SampleAlpha", wraps=SampleAlpha) as sample:
            self.assertEqual(model.GetModelBounds(), (4, 3, 52, 61))
        self.assertTrue(all(call.args[0].shape == (1, 1) for call in sample.call_args_list))

    def test_mask_pruning_keeps_fractional_edges_and_cutoff_order(self) -> None:
        model = self._load([_atlas([[2]])], [DrawItem(0, _quad(0, 0, 1536, 1024), 0.9958783783783784)])
        model.SetColor((255, 255, 255, 37))
        model.SetMask(np.array([[225]], dtype=np.uint8), rect=(0.2, 0, 0.30000000000000004, 1))
        self.assertEqual(model.GetModelBounds(), (0, 0, 1, 1))

    def test_mask_is_independent_of_optional_viewport_clipping(self) -> None:
        model = self._load([_atlas([[255]])], [DrawItem(0, _quad(-15, 10, 180, 90), 1.0)])
        model.SetMask(np.array([[True, False]]))
        self.assertEqual(model.GetModelBounds(), (0, 10, 75, 90))
        model.Resize(100, 100, 2)
        self.assertEqual(model.GetModelBounds(), (0, 10, 75, 90))
        model.SetMask(np.ones((1, 1), dtype=bool), rect=(-6.5, 20.5, 12, 8))
        self.assertEqual(model.GetModelBounds(), (-7, 20, 5, 28))
        self.assertEqual(model.GetModelBounds(clip_to_viewport=True), (0, 20, 5, 28))

    def test_fixed_bounds_cover_authored_motion_and_do_not_read_live_pose(self) -> None:
        document = _fixed_document(with_motion=True)
        with patch("emote.asset.mesh.ReadPsb", return_value=document):
            model = Model("model.psb")
        with patch.object(model.model, "Evaluate", wraps=model.model.Evaluate) as evaluate:
            self.assertEqual(model.GetModelFixedBounds(), (-2, -4, 52, 6))
            self.assertGreater(evaluate.call_count, 1)
            model.StartMotion("grow")
            model.SeekTimeline(7)
            model.SetParameterValue("child", 3)
            model.Resize(900, 700, 2)
            model.Rotate(45)
            model.PanBy(10, 20)
            model.SetScale(4)
            model.SetColor((255, 255, 255, 0))
            model.SetMask(np.zeros((1, 1), dtype=bool))
            calls = evaluate.call_count
            self.assertEqual(model.GetModelFixedSize(), (54, 10))
            self.assertEqual(model.GetModelFixedBounds(), (-2, -4, 52, 6))
            self.assertEqual(evaluate.call_count, calls)
            self.assertEqual(model.timeline_position, 7)
        model.ClearModel()
        self.assertIsNone(model.GetModelFixedBounds())
        self.assertEqual(model.GetModelFixedSize(), (0, 0))

    def test_fixed_bounds_without_marker_use_geometry_not_screen_size(self) -> None:
        with patch("emote.asset.mesh.ReadPsb", return_value=_fixed_document(with_motion=False)):
            model = Model("model.psb")
        self.assertEqual(model.GetModelFixedBounds(), (-1, -4, 32, 6))
        with patch("emote.asset.mesh.ReadPsb", return_value=_fixed_document(with_motion=False, with_parts=False)):
            model.LoadModel("empty.psb")
        self.assertIsNone(model.GetModelFixedBounds())
        self.assertEqual(model.GetModelFixedSize(), (0, 0))

    def test_fixed_analysis_budget_keeps_default_and_parameter_extrema(self) -> None:
        poses = [(), *((('p', float(i)),) for i in range(-210, 211) if i)]
        selected = _select_poses(poses)
        self.assertLess(len(selected), len(poses))
        self.assertIn((), selected)
        self.assertIn(poses[1], selected)
        self.assertIn(poses[-1], selected)
        self.assertEqual(selected, _select_poses(poses))


if __name__ == "__main__":
    unittest.main()
