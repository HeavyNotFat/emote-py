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

from emote import EmoteModel, Model
from emote.operation.automation import BlinkSystem
from emote.operation.physics import (
    BustParams, BustState, PendParams, PendState, StepBust, StepPend,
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
        self.assertFalse(system.enabled)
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
        self.assertFalse(system.enabled)
        system.SetViewport(180.0, 180.0, 0.0, 0.0)
        system.SetPointer(90.0, 0.0)
        system.SetEnable(True)

        self.assertAlmostEqual(system.targets["face_eye_LR"], 12.0)
        self.assertAlmostEqual(system.targets["head_LR"], 16.0)
        self.assertAlmostEqual(system.targets["head_slant"], 5.0)
        self.assertAlmostEqual(system.targets["body_LR"], 6.0)

        system.SetPointer(90.0, 90.0)
        self.assertAlmostEqual(system.targets["face_eye_UD"], 12.0)
        self.assertAlmostEqual(system.targets["head_UD"], 16.0)
        self.assertAlmostEqual(system.targets["body_UD"], 6.0)
        system.SetPointer(-500.0, 0.0)
        self.assertAlmostEqual(system.targets["face_eye_LR"], -12.0)
        self.assertAlmostEqual(system.targets["head_LR"], -16.0)
        self.assertAlmostEqual(system.targets["head_slant"], -5.0)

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

    def test_model_follow_switch_and_manual_override(self) -> None:
        gl = Model(mouse_follow=False)
        gl.Resize(640, 720)
        gl.LoadModelJson(MODEL_PATH)
        self.assertFalse(gl.mouse_follow_enabled)
        gl.SetMouseFollow()
        gl.Drag(410.0, 360.0)
        for _ in range(120):
            gl.UpdateMotion(1.0 / 60.0)
        gl.RebuildGeometry()

        parameters = gl.pose_parameters
        self.assertIsNotNone(parameters)
        self.assertAlmostEqual(parameters["face_eye_LR"], 3.375, places=3)
        self.assertGreater(parameters["head_LR"], 1.0)
        self.assertLess(parameters["head_LR"], 3.0)

        gl.SetParameterValue("head_LR", -30.0)
        gl.RebuildGeometry()
        self.assertEqual(gl.pose_parameters["head_LR"], -30.0)

        gl.ResetAllParameters()
        gl.SetMouseFollow(False)
        gl.RebuildGeometry()
        self.assertNotIn("face_eye_LR", gl.pose_parameters)


class PhysicsTests(unittest.TestCase):
    def test_bust_spring_follows_a_moving_anchor_and_settles(self) -> None:
        params = BustParams(0.0, 0.2, 0.2, 1.0, 1.0)
        state = BustState([0.0, 0.0, 0.0], [0.0, 0.0, 0.0], [0.0, 0.0, 0.0], 0.0)
        StepBust(state, params, 1.0, (0.0, 0.0, 0.0))
        output = StepBust(state, params, 1.0, (10.0, 0.0, 0.0))
        self.assertIsNotNone(output)
        self.assertLess(output[0], 0.0)
        for _ in range(400):
            output = StepBust(state, params, 1.0, (10.0, 0.0, 0.0))
        self.assertLess(abs(output[0]), 1e-3)
        self.assertIsNone(StepBust(state, params, 0.0, (20.0, 0.0, 0.0)))
        self.assertEqual(state.last_anchor, (20.0, 0.0, 0.0))

    def test_pendulum_lags_a_moving_anchor(self) -> None:
        params = PendParams(
            0.5, 0.1, 0.1, 0.5, 0.5, 0.0, 0.0,
            (10.0, 10.0), (1.0, 1.0), (1.0, 1.0), 0,
        )
        state = PendState(
            [[0.0, 10.0, 0.0], [0.0, 20.0, 0.0]],
            [[0.0, 0.0, 0.0], [0.0, 0.0, 0.0]],
            0.0,
            first_tick=False,
        )
        StepPend(state, params, 1.0, (0.0, 0.0, 0.0))
        output = StepPend(state, params, 2.4, (20.0, 0.0, 0.0))
        self.assertIsNotNone(output)
        self.assertLess(output[0], 0.0)
        self.assertLess(output[1], 0.0)
        self.assertIsNone(StepPend(state, params, 0.0, (30.0, 0.0, 0.0)))
        self.assertEqual(state.last_anchor, (20.0, 0.0, 0.0))

    @unittest.skipUnless(MODEL_PATH.is_file(), f"missing model: {MODEL_PATH}")
    def test_model_physics_switch_produces_sway_during_playback(self) -> None:
        gl = Model(physics=False)
        gl.Resize(640, 720)
        gl.LoadModelJson(MODEL_PATH)
        self.assertFalse(gl.physics_enabled)
        gl.SetPhysics()
        self.assertTrue(gl.physics_enabled)
        gl.StartMotion("sample_00", 0)
        gl.SeekTimeline(20.0)

        for _ in range(25):
            self.assertTrue(gl.UpdateMotion(1.0 / 60.0))
            gl.RebuildGeometry()

        self.assertTrue(any(abs(value) > 0.01 for value in gl.physics_outputs.values()))
        self.assertNotEqual(gl.pose_parameters.get("bust_UD", 0.0), 0.0)
        gl.SetParameterValue("bust_UD", 1.25)
        gl.RebuildGeometry()
        self.assertEqual(gl.pose_parameters["bust_UD"], 1.25)
        gl.ResetAllParameters()
        gl.SetPhysics(False)
        gl.RebuildGeometry()
        self.assertFalse(gl.physics_enabled)
        self.assertNotIn("bust_UD", gl.pose_parameters)

@unittest.skipUnless(MODEL_PATH.is_file(), f"missing model: {MODEL_PATH}")
class SwitchTests(unittest.TestCase):
    def test_new_systems_default_to_disabled(self) -> None:
        gl = Model(mouse_follow=False, physics=False, blink=False)
        gl.LoadModelJson(MODEL_PATH)
        self.assertFalse(gl.physics_enabled)
        self.assertFalse(gl.mouse_follow_enabled)
        self.assertFalse(gl.blink_enabled)
        gl.SetPhysics()
        gl.SetMouseFollow()
        gl.SetAutoBlinkEnable(True)
        self.assertTrue(gl.physics_enabled)
        self.assertTrue(gl.mouse_follow_enabled)
        self.assertTrue(gl.blink_enabled)

    def test_clear_and_reload_reset_pose_but_keep_effects_enabled(self) -> None:
        gl = Model(mouse_follow=False, physics=False, blink=False)
        gl.LoadModelJson(MODEL_PATH)
        gl.StartMotion("sample_00", 0)
        gl.SetParameterValue("test_override", 15.0)
        gl.Drag(400.0, 300.0)
        gl.SetPhysics()
        gl.SetMouseFollow()
        gl.SetAutoBlinkEnable(True)
        gl.ClearModel()
        self.assertIsNone(gl.Stats())
        self.assertEqual((gl.vertex_count, gl.draw_calls), (0, 0))
        gl.LoadModelJson(MODEL_PATH)
        self.assertGreater(gl.vertex_count, 0)
        self.assertIsNone(gl.timeline_index)
        self.assertNotIn("test_override", gl.pose_parameters)
        self.assertFalse(gl.mouse_follow_targets)
        self.assertTrue(gl.physics_enabled)
        self.assertTrue(gl.mouse_follow_enabled)
        self.assertTrue(gl.blink_enabled)


if __name__ == "__main__":
    unittest.main()
