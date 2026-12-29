from __future__ import annotations

import unittest
from unittest.mock import Mock, patch

import numpy as np

from emote import DrawItem, EmoteGL, Timeline


class ViewTests(unittest.TestCase):
    def test_mouse_position_requires_both_coordinates(self) -> None:
        view = EmoteGL(mouse_follow=True)
        with self.assertRaises(TypeError):
            view.SetMousePosition()
        with self.assertRaises(TypeError):
            view.SetMousePosition(10.0)
        with self.assertRaises(ValueError):
            view.SetMousePosition(float("nan"), 10.0)

    def _make_view(self, **options) -> EmoteGL:
        model = Mock()
        model.metadata = {"variableList": [{
            "label": "face_eye_LR", "frameList": [{"frame": -20}, {"frame": 20}],
        }]}
        model.atlases = []
        model.chara_bounds = (0.0, 0.0, 100.0, 100.0)
        model.timelines = [Timeline("idle", 120.0, 0.0, 120.0, False, {})]
        model._timeline_index.return_value = 0
        model._compute_parameters.side_effect = lambda _, __, values: dict(values)
        model._evaluate.return_value = [DrawItem(0, np.array([
            [50.0, 50.0, 0.0, 0.0],
            [100.0, 50.0, 0.5, 0.5],
            [50.0, 0.0, 1.0, 1.0],
        ]), 1.0)]

        with patch("emote.shader.emote_gl.EmoteModel", return_value=model):
            view = EmoteGL("model.psb", **options)
        view.Resize(100, 100)
        view._rebuild_geometry()
        return view

    def test_scale_and_clockwise_rotation_keep_the_panned_center_and_uv(self) -> None:
        view = self._make_view()
        view.PanBy(5, -10)
        view.SetScale(2)
        view.SetScale(2)
        view.SetRotation(90)
        view.SetRotation(90)
        view._rebuild_geometry()

        np.testing.assert_allclose(view._vertex_data, [
            [55, 40, 0, 0], [55, 134, 0.5, 0.5], [149, 40, 1, 1],
        ])
        view.FitView()
        self.assertEqual((view.scale, view.rotation), (1.0, 0.0))
        for scale in (0, -1, float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                view.SetScale(scale)
        with self.assertRaises(ValueError):
            view.SetRotation(float("inf"))

    def test_render_selects_timeline_and_uses_one_clock_step(self) -> None:
        view = self._make_view(timeline="idle")
        with patch("emote.shader.emote_gl.time.perf_counter", side_effect=(10.0, 10.5)):
            with patch.object(view, "_draw") as draw:
                view.Render()
                view.Render()
                view.Render(0.05)
        self.assertEqual(draw.call_count, 3)
        self.assertEqual(view.timeline_position, 9.0)
        view.PlayTimeline("idle", restart=False)
        self.assertEqual(view.timeline_position, 9.0)

    def test_none_background_sets_transparent_alpha(self) -> None:
        view = self._make_view(background=None)
        self.assertEqual(view._background, (0, 0, 0, 0))
        view.SetBackground((24, 28, 38))
        self.assertEqual(view._background, (24, 28, 38, 255))
        view.SetBackground()
        self.assertEqual(view._background, (0, 0, 0, 0))

    def test_clear_color_matches_premultiplied_render_target(self) -> None:
        view = self._make_view(background=(255, 128, 0, 128))
        view._gl_ready = True
        with (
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
        self.assertFalse(view.Advance(0.1))

        view.SetMousePosition(150, 50)
        self.assertTrue(view.Advance(1.0))
        self.assertFalse(view.Advance(1.0))

        view.SetMousePosition(-50, 50)
        self.assertTrue(view.Advance(1.0))

        view.SetMouseFollow(False)
        view.SetMousePosition(150, 50)
        self.assertFalse(view.Advance(1.0))

    def test_first_centered_sample_marks_a_pose_change(self) -> None:
        view = self._make_view(mouse_follow=True)
        view.SetMousePosition(50, 50)
        self.assertTrue(view.Advance(0.1))
        self.assertFalse(view.Advance(0.1))


if __name__ == "__main__":
    unittest.main()
