from __future__ import annotations

import unittest
from pathlib import Path

import numpy as np

from emote import Model
from emote.operation import BreathSystem

_SAMPLE = Path(__file__).resolve().parents[1] / "examples" / "chara.psb"


def _parameter(label: str, *frames: float) -> dict:
    return {"label": label, "frameList": [{"frame": frame} for frame in frames]}


class BreathSystemTests(unittest.TestCase):
    def test_prefers_a_declared_breath_parameter_over_the_body(self) -> None:
        system = BreathSystem()
        system.Reset({
            "variableList": [_parameter("body_UD", -30.0, 0.0, 30.0), _parameter("breath", 0.0)],
            "parameterList": [_parameter("Body_Breath", 0.0, 1.0)],
        })
        parameters = {"Body_Breath": 0.4, "body_UD": 5.0}
        self.assertFalse(system.enabled)
        self.assertFalse(system.Update(2.0))
        self.assertTrue(system.SetEnable(True))
        system.Apply(parameters)
        self.assertEqual(parameters, {"Body_Breath": 0.4, "body_UD": 5.0})

        self.assertTrue(system.Update(2.0))
        system.Apply(parameters)
        self.assertAlmostEqual(parameters["Body_Breath"], 0.75)
        self.assertEqual(parameters["body_UD"], 5.0)

    def test_breath_adds_smooth_motion_within_the_available_parameter_span(self) -> None:
        system = BreathSystem()
        system.Reset({"variableList": [_parameter("body_UD", -30.0, 0.0, 30.0)]})
        system.SetEnable(True)

        system.Update(1.0)
        pose = {"body_UD": -29.0}
        system.Apply(pose)
        self.assertAlmostEqual(pose["body_UD"], -29.5)
        self.assertFalse(system.SetEnable(True))
        system.Update(1.0)
        pose = {"body_UD": -29.0}
        system.Apply(pose)
        self.assertEqual(pose["body_UD"], -30.0)

        system.Update(2.0)
        pose = {}
        system.Apply(pose)
        self.assertEqual(pose, {})

    def test_missing_or_unusable_parameters_do_not_advance_or_create_a_pose(self) -> None:
        system = BreathSystem()
        system.SetEnable(True)
        system.Reset({"variableList": [
            _parameter("breath", float("nan"), 0.0),
            _parameter("body_UD", -1.0, -1.0),
            _parameter("head_UD", -30.0, 0.0, 30.0),
        ]})
        self.assertTrue(system.enabled)
        self.assertFalse(system.Update(2.0))
        parameters = {"head_UD": 5.0}
        system.Apply(parameters)
        self.assertEqual(parameters, {"head_UD": 5.0})


@unittest.skipUnless(_SAMPLE.is_file(), f"missing model: {_SAMPLE}")
class BreathModelTests(unittest.TestCase):
    def test_sample_mesh_breathes_through_normal_updates_when_enabled(self) -> None:
        model = Model(_SAMPLE)
        model.Resize(640, 720)
        model.RebuildGeometry()
        baseline = model.vertex_data.copy()
        self.assertFalse(model.auto_breath_enabled)
        self.assertFalse(model.UpdateMotion(2.0))
        self.assertNotIn("body_UD", model.pose_parameters)

        model.SetAutoBreathEnable(True)
        self.assertTrue(model.auto_breath_enabled)
        with self.assertRaises(AttributeError):
            model.auto_breath_enabled = False
        model.RebuildGeometry()
        np.testing.assert_array_equal(model.vertex_data, baseline)
        for _ in range(120):
            model.Update(1 / 60)
        # 命中测试也走自动重建，验证不依赖显式 RebuildGeometry 或 OpenGL 上下文。
        model.HitTest(0, 0)
        self.assertAlmostEqual(model.pose_parameters["body_UD"], -3.6)
        self.assertGreater(float(baseline[:, 1].min() - model.vertex_data[:, 1].min()), 0.1)

        model.UpdateBreath(2.0)
        model.HitTest(0, 0)
        np.testing.assert_array_equal(model.vertex_data, baseline)
        model.UpdateBreath(2.0)
        model.HitTest(0, 0)
        self.assertIn("body_UD", model.pose_parameters)
        model.SetAutoBreath(False)
        self.assertFalse(model.auto_breath_enabled)
        model.HitTest(0, 0)
        np.testing.assert_array_equal(model.vertex_data, baseline)
        self.assertFalse(model.UpdateMotion(2.0))

    def test_manual_values_win_and_reloading_restarts_the_breath_cycle(self) -> None:
        model = Model(_SAMPLE, timeline="sample_05")
        model.SetPlaying(False)
        model.SeekTimeline(20.0)
        model.RebuildGeometry()
        base = model.pose_parameters["body_UD"]
        model.SetAutoBreath(True)
        model.Update(2.0)
        model.RebuildGeometry()
        self.assertAlmostEqual(model.pose_parameters["body_UD"], base - 3.6)
        self.assertEqual(model.timeline_position, 20.0)

        model.SetParameterValue("body_UD", 10.0)
        model.AddParameterValue("body_UD", 2.0)
        model.Update(0.5)
        model.RebuildGeometry()
        self.assertEqual(model.pose_parameters["body_UD"], 12.0)
        model.ClearModel()
        self.assertTrue(model.auto_breath_enabled)
        model.LoadModel(_SAMPLE)
        self.assertNotIn("body_UD", model.pose_parameters)
        self.assertTrue(model.UpdateMotion(2.0))
        model.RebuildGeometry()
        self.assertAlmostEqual(model.pose_parameters["body_UD"], -3.6)


if __name__ == "__main__":
    unittest.main()
