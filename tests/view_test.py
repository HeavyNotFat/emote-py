from __future__ import annotations

import unittest
from unittest.mock import Mock, patch

import numpy as np

from emote import DrawItem, Model, Timeline


class ViewTests(unittest.TestCase):
    def test_mouse_position_requires_both_coordinates(self) -> None:
        view = Model(mouse_follow=True)
        with self.assertRaises(TypeError):
            view.Drag()
        with self.assertRaises(TypeError):
            view.Drag(10.0)
        with self.assertRaises(ValueError):
            view.Drag(float("nan"), 10.0)

    def _make_view(self, **options) -> Model:
        options.setdefault("physics", False)
        options.setdefault("blink", False)
        model = Mock()
        model.metadata = {"variableList": [{
            "label": "face_eye_LR", "frameList": [{"frame": -20}, {"frame": 20}],
        }]}
        model.atlases = []
        model.chara_bounds = (0.0, 0.0, 100.0, 100.0)
        model.timelines = [Timeline("idle", 120.0, 0.0, 120.0, False, {})]
        model.TimelineIndex.return_value = 0
        model.ComputeParameters.side_effect = lambda *_: {}
        model.Evaluate.return_value = [DrawItem(0, np.array([
            [50.0, 50.0, 0.0, 0.0],
            [100.0, 50.0, 0.5, 0.5],
            [50.0, 0.0, 1.0, 1.0],
        ]), 1.0)]

        with patch("emote.model.core.EmoteModel", return_value=model):
            view = Model("model.psb", **options)
        view.Resize(100, 100)
        view.RebuildGeometry()
        return view

    def test_scale_and_clockwise_rotation_keep_the_panned_center_and_uv(self) -> None:
        view = self._make_view()
        view.PanBy(5, -10)
        view.SetScale(2)
        view.SetScale(2)
        view.Rotate(90)
        view.Rotate(90)
        view.RebuildGeometry()

        np.testing.assert_allclose(view.vertex_data, [
            [55, 40, 0, 0], [55, 134, 0.5, 0.5], [149, 40, 1, 1],
        ])
        view.FitView()
        self.assertEqual((view.scale, view.rotation), (1.0, 0.0))
        for scale in (0, -1, float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                view.SetScale(scale)
        with self.assertRaises(ValueError):
            view.Rotate(float("inf"))

    def test_update_and_draw_use_one_clock_step(self) -> None:
        view = self._make_view(timeline="idle")
        with patch("emote.model.playback.time.perf_counter", side_effect=(10.0, 10.5)):
            with patch.object(view, "Draw") as draw:
                view.Update()
                view.Draw()
                view.Update()
                view.Draw()
                view.Update(0.05)
                view.Draw()
        self.assertEqual(draw.call_count, 3)
        self.assertEqual(view.timeline_position, 9.0)
        view.SeekTimeline(9.0)
        self.assertEqual(view.timeline_position, 9.0)

    def test_none_background_sets_transparent_alpha(self) -> None:
        view = self._make_view(background=None)
        self.assertEqual(view.background, (0, 0, 0, 0))
        view.SetBackground((24, 28, 38))
        self.assertEqual(view.background, (24, 28, 38, 255))
        view.SetBackground()
        self.assertEqual(view.background, (0, 0, 0, 0))

    def test_clear_color_matches_premultiplied_render_target(self) -> None:
        view = self._make_view(background=(255, 128, 0, 128))
        with (
            patch.object(view, "Initialize"),
            patch.object(view, "_ensure_textures_current"),
            patch("emote.shader.gl_api.GL.glViewport"),
            patch("emote.shader.gl_api.GL.glClear"),
            patch("emote.shader.gl_api.GL.glClearColor") as clear_color,
        ):
            view.Draw()
        alpha = 128 / 255
        np.testing.assert_allclose(clear_color.call_args.args, (alpha, alpha**2, 0, alpha))

    def test_follow_only_updates_when_host_provides_a_position(self) -> None:
        view = self._make_view(mouse_follow=True)
        self.assertFalse(view.UpdateMotion(0.1))

        view.Drag(150, 50)
        self.assertTrue(view.UpdateMotion(1.0))
        self.assertFalse(view.UpdateMotion(1.0))

        view.Drag(-50, 50)
        self.assertTrue(view.UpdateMotion(1.0))

        view.SetMouseFollow(False)
        view.Drag(150, 50)
        self.assertFalse(view.UpdateMotion(1.0))

    def test_first_centered_sample_marks_a_pose_change(self) -> None:
        view = self._make_view(mouse_follow=True)
        view.Drag(50, 50)
        self.assertTrue(view.UpdateMotion(0.1))
        self.assertFalse(view.UpdateMotion(0.1))


if __name__ == "__main__":
    unittest.main()
