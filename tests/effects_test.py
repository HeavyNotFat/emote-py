from __future__ import annotations

import os
import random
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

MODELS_DIR = Path(os.environ.get("EMOTE_MODELS_DIR", ROOT / "examples"))
MODEL_PATH = Path(os.environ.get("EMOTE_TEST_MODEL", MODELS_DIR / "chara.psb"))

from emote import EmoteGL, EmoteModel
from emote.operation.automation import BlinkSystem
from emote.operation.physics import (
    _BustParams, _BustState, _PendParams, _PendState, _step_bust, _step_pend,
)
from emote.operation.sensor import MouseFollowSystem


@unittest.skipUnless(MODEL_PATH.is_file(), f"missing model: {MODEL_PATH}")
class BlinkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.model = EmoteModel(MODEL_PATH)

    def test_blink_closes_and_reopens_then_disable_stops_it(self) -> None:
        system = BlinkSystem(random.Random(42))
        system.Reset(self.model.metadata)
        self.assertFalse(system.Enabled)
        self.assertTrue(system.SetEnable(True))

        values: list[float] = []
        for _ in range(500):
            changed = system.Update(1.0 / 60.0)
            self.assertIsInstance(changed, bool)
            parameters = {"face_eye_open": 5.714286}
            system.Apply(parameters)
            values.append(parameters["face_eye_open"])

        self.assertGreater(max(values), 9.0)
        self.assertGreater(len({round(value, 3) for value in values}), 3)
        self.assertTrue(system.SetEnable(False))
        self.assertFalse(system.Update(1.0 / 60.0))
        parameters = {"face_eye_open": 5.714286}
        system.Apply(parameters)
        self.assertAlmostEqual(parameters["face_eye_open"], 5.714286)

        system.SetEnable(True)
        parameters = {"face_eye_open": 32.0}
        for _ in range(300):
            system.Update(1.0 / 60.0)
            system.Apply(parameters)
        self.assertEqual(parameters["face_eye_open"], 32.0)


@unittest.skipUnless(MODEL_PATH.is_file(), f"missing model: {MODEL_PATH}")
class MouseFollowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.model = EmoteModel(MODEL_PATH)

    def test_pointer_mapping_uses_reduced_normalized_amplitudes(self) -> None:
        system = MouseFollowSystem()
        system.Reset(self.model.metadata)
        self.assertFalse(system.Enabled)
        system.SetViewport(180.0, 180.0, 0.0, 0.0)
        system.SetPointer(90.0, 0.0)
        system.SetEnable(True)

        self.assertAlmostEqual(system.Targets["face_eye_LR"], 12.0)
        self.assertAlmostEqual(system.Targets["head_LR"], 16.0)
        self.assertAlmostEqual(system.Targets["head_slant"], 5.0)
        self.assertAlmostEqual(system.Targets["body_LR"], 6.0)

        system.SetPointer(90.0, 90.0)
        self.assertAlmostEqual(system.Targets["face_eye_UD"], 12.0)
        self.assertAlmostEqual(system.Targets["head_UD"], 16.0)
        self.assertAlmostEqual(system.Targets["body_UD"], 6.0)
        system.SetPointer(-500.0, 0.0)
        self.assertAlmostEqual(system.Targets["face_eye_LR"], -12.0)
        self.assertAlmostEqual(system.Targets["head_LR"], -16.0)
        self.assertAlmostEqual(system.Targets["head_slant"], -5.0)

    def test_current_value_eases_toward_target(self) -> None:
        system = MouseFollowSystem()
        system.Reset(self.model.metadata)
        system.SetViewport(180.0, 180.0, 0.0, 0.0)
        system.SetEnable(True)
        system.SetPointer(90.0, 0.0)

        self.assertTrue(system.Update(1.0 / 60.0))
        parameters: dict[str, float] = {}
        system.Apply(parameters)
        self.assertGreater(parameters["face_eye_LR"], 0.0)
        self.assertLess(parameters["face_eye_LR"], 12.0)

        for _ in range(120):
            system.Update(1.0 / 60.0)
        parameters = {}
        system.Apply(parameters)
        self.assertAlmostEqual(parameters["face_eye_LR"], 12.0, places=2)

    def test_emote_gl_follow_switch_and_manual_override(self) -> None:
        gl = EmoteGL()
        gl.Resize(640, 720)
        gl.LoadModel(MODEL_PATH)
        self.assertFalse(gl.MouseFollowEnabled)
        gl.SetMouseFollowEnable(True)
        gl.SetMousePosition(410.0, 360.0)
        for _ in range(120):
            gl.Advance(1.0 / 60.0)
        gl._rebuild_geometry()

        parameters = gl._last_pose_parameters
        self.assertIsNotNone(parameters)
        self.assertAlmostEqual(parameters["face_eye_LR"], 3.375, places=3)
        self.assertGreater(parameters["head_LR"], 1.0)
        self.assertLess(parameters["head_LR"], 3.0)

        gl.SetParameter("head_LR", -30.0)
        gl._rebuild_geometry()
        self.assertEqual(gl._last_pose_parameters["head_LR"], -30.0)

        gl.ClearParameter()
        gl.SetMouseFollowEnable(False)
        gl._rebuild_geometry()
        self.assertNotIn("face_eye_LR", gl._last_pose_parameters)


class PhysicsTests(unittest.TestCase):
    def test_bust_spring_follows_a_moving_anchor_and_settles(self) -> None:
        params = _BustParams(0.0, 0.2, 0.2, 1.0, 1.0)
        state = _BustState([0.0, 0.0, 0.0], [0.0, 0.0, 0.0], [0.0, 0.0, 0.0], 0.0)
        _step_bust(state, params, 1.0, (0.0, 0.0, 0.0))
        output = _step_bust(state, params, 1.0, (10.0, 0.0, 0.0))
        self.assertIsNotNone(output)
        self.assertLess(output[0], 0.0)
        for _ in range(400):
            output = _step_bust(state, params, 1.0, (10.0, 0.0, 0.0))
        self.assertLess(abs(output[0]), 1e-3)
        self.assertIsNone(_step_bust(state, params, 0.0, (20.0, 0.0, 0.0)))
        self.assertEqual(state.last_anchor, (20.0, 0.0, 0.0))

    def test_pendulum_lags_a_moving_anchor(self) -> None:
        params = _PendParams(
            0.5, 0.1, 0.1, 0.5, 0.5, 0.0, 0.0,
            (10.0, 10.0), (1.0, 1.0), (1.0, 1.0), 0,
        )
        state = _PendState(
            [[0.0, 10.0, 0.0], [0.0, 20.0, 0.0]],
            [[0.0, 0.0, 0.0], [0.0, 0.0, 0.0]],
            0.0,
            first_tick=False,
        )
        _step_pend(state, params, 1.0, (0.0, 0.0, 0.0))
        output = _step_pend(state, params, 2.4, (20.0, 0.0, 0.0))
        self.assertIsNotNone(output)
        self.assertLess(output[0], 0.0)
        self.assertLess(output[1], 0.0)
        self.assertIsNone(_step_pend(state, params, 0.0, (30.0, 0.0, 0.0)))
        self.assertEqual(state.last_anchor, (20.0, 0.0, 0.0))

    @unittest.skipUnless(MODEL_PATH.is_file(), f"missing model: {MODEL_PATH}")
    def test_emote_gl_physics_switch_produces_sway_during_playback(self) -> None:
        gl = EmoteGL()
        gl.Resize(640, 720)
        gl.LoadModel(MODEL_PATH)
        self.assertFalse(gl.PhysicsSystemEnabled)
        gl.SetPhysicsSystemEnable(True)
        self.assertTrue(gl.PhysicsSystemEnabled)
        gl.SetTimeline("sample_00")
        gl.SeekTimeline(20.0)

        for _ in range(25):
            self.assertTrue(gl.Advance(1.0 / 60.0))
            gl._rebuild_geometry()

        self.assertTrue(any(abs(value) > 0.01 for value in gl._physics.Outputs.values()))
        self.assertNotEqual(gl._last_pose_parameters.get("bust_UD", 0.0), 0.0)
        gl.SetParameter("bust_UD", 1.25)
        gl._rebuild_geometry()
        self.assertEqual(gl._last_pose_parameters["bust_UD"], 1.25)
        gl.ClearParameter()
        gl.SetPhysicsSystemEnable(False)
        gl._rebuild_geometry()
        self.assertFalse(gl.PhysicsSystemEnabled)
        self.assertNotIn("bust_UD", gl._last_pose_parameters)


@unittest.skipUnless(MODEL_PATH.is_file(), f"missing model: {MODEL_PATH}")
class SwitchTests(unittest.TestCase):
    def test_new_systems_default_to_disabled(self) -> None:
        gl = EmoteGL()
        gl.LoadModel(MODEL_PATH)
        self.assertFalse(gl.PhysicsSystemEnabled)
        self.assertFalse(gl.MouseFollowEnabled)
        self.assertFalse(gl.BlinkEyeEnabled)
        gl.SetPhysicsSystemEnable(True)
        gl.SetMouseFollowEnable(True)
        gl.SetBlinkEyeEnable(True)
        self.assertTrue(gl.PhysicsSystemEnabled)
        self.assertTrue(gl.MouseFollowEnabled)
        self.assertTrue(gl.BlinkEyeEnabled)

    def test_clear_and_reload_reset_pose_but_keep_effects_enabled(self) -> None:
        gl = EmoteGL()
        gl.LoadModel(MODEL_PATH)
        gl.SetTimeline(0)
        gl.SetParameter("test_override", 15.0)
        gl.SetMousePosition(400.0, 300.0)
        gl.SetPhysicsSystemEnable(True)
        gl.SetMouseFollowEnable(True)
        gl.SetBlinkEyeEnable(True)

        gl.ClearModel()
        self.assertIsNone(gl.Stats())
        self.assertEqual((gl.VertexCount, gl.DrawCalls), (0, 0))

        gl.LoadModel(MODEL_PATH)
        self.assertGreater(gl.VertexCount, 0)
        self.assertIsNone(gl.TimelineIndex)
        self.assertNotIn("test_override", gl._last_pose_parameters)
        self.assertFalse(gl._mouse_follow.Targets)
        self.assertTrue(gl.PhysicsSystemEnabled)
        self.assertTrue(gl.MouseFollowEnabled)
        self.assertTrue(gl.BlinkEyeEnabled)


if __name__ == "__main__":
    unittest.main()
