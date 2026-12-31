from __future__ import annotations

import math
import os
import random
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

MODELS_DIR = Path(os.environ.get("EMOTE_MODELS_DIR", ROOT / "examples"))
MODEL_PATH = Path(os.environ.get("EMOTE_TEST_MODEL", MODELS_DIR / "chara.psb"))

from emote import EmoteModel, Model
from emote.operation.automation import BlinkSystem
from emote.operation.physics import (
    BustParams, BustState, PendParams, PendState, PhysicsSystem, StepBust, StepPend,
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
    def test_lower_precision_samples_only_when_due(self) -> None:
        system = PhysicsSystem(precision=30)
        system.Reset({"bustControl": [{
            "baseLayer": "body", "var_lr": "bust_LR", "spring": 0.02, "param": {},
        }]})
        system.SetEnable(True)
        sample = Mock(return_value={"body": (0.0, 0.0, 0.0)})
        system.Update(0.0, sample)
        sample.assert_called_once_with(frozenset({"body"}))

        sample.return_value = {"body": (10.0, 0.0, 0.0)}
        system.Update(1 / 60, sample)
        self.assertEqual(sample.call_count, 1)
        self.assertEqual(system.outputs["bust_LR"], 0.0)
        system.Update(1 / 60, sample)
        self.assertEqual(sample.call_count, 2)
        self.assertLess(system.outputs["bust_LR"], 0.0)

        system.SetPrecision()
        self.assertLess(system.outputs["bust_LR"], 0.0)
        system.Update(1 / 60, sample)
        self.assertEqual(sample.call_count, 3)

    def test_depth_limits_chain_without_dropping_its_output_channels(self) -> None:
        system = PhysicsSystem()
        system.Reset({"hairControl": [{
            "baseLayer": "head", "var_lr": "tip", "var_lrm": "middle", "var_ud": "vertical",
            "length": [10.0, 12.0, 14.0], "scale_x": [0.75, 0.5, 0.25],
            "gravity": 0.2, "ud_eft": 2, "param": {},
        }]})
        system.SetEnable(True)

        def sway(depth: int | None) -> dict[str, float]:
            system.SetDepth(depth)
            system.Update(0.0, {"head": (0.0, 0.0, 0.0)})
            system.Update(1 / 60, {"head": (8.0, 0.0, 0.0)})
            return dict(system.outputs)

        full = sway(None)
        short = sway(1)
        self.assertEqual(set(short), {"tip", "middle", "vertical"})
        self.assertNotAlmostEqual(full["tip"], short["tip"])
        self.assertEqual(sway(None), full)

    def test_model_physics_quality_defaults_and_validation(self) -> None:
        model = Model()
        self.assertEqual((model.physics_precision, model.physics_depth), (60, None))
        model = Model(physics=True, physics_precision=30, physics_depth=1)
        self.assertEqual((model.physics_precision, model.physics_depth), (30, 1))
        for precision in (0, 14, 61, 30.5, True):
            with self.subTest(precision=precision), self.assertRaises(ValueError):
                model.SetPhysicsPrecision(precision)
        for depth in (0, -1, 1.5, True):
            with self.subTest(depth=depth), self.assertRaises(ValueError):
                model.SetPhysicsDepth(depth)
        model.SetPhysicsPrecision()
        model.SetPhysicsDepth()
        self.assertEqual((model.physics_precision, model.physics_depth), (60, None))

    def test_chain_constraints_keep_both_segments_at_rest_length(self) -> None:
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
        StepPend(state, params, 2.4, (20.0, 0.0, 0.0))
        self.assertAlmostEqual(math.dist(state.bob[0], (20.0, 0.0, 0.0)), 10.0, delta=0.05)
        self.assertAlmostEqual(math.dist(state.bob[1], state.bob[0]), 10.0, delta=0.05)

    def test_physics_system_covers_bust_hair_and_parts(self) -> None:
        def chain(base: str, prefix: str) -> dict:
            return {
                "baseLayer": base,
                "var_lr": f"{prefix}_lr",
                "var_lrm": f"{prefix}_lr_m",
                "var_ud": f"{prefix}_ud",
                "length": [10.0, 10.0],
                "scale_x": [1.0, 1.0],
                "scale_y": [1.0, 1.0],
                "gravity": 0.2,
                "friction_x": 0.1,
                "friction_y": 0.1,
                "b_rate": 0.01,
                "v_bound": 1.0,
                "bend_spd": 0.0,
                "bend_vol": 0.0,
                "param": {
                    "op": {"x": 0.0, "y": 0.0, "z": 0.0},
                    "p": [{"x": 0.0, "y": 10.0, "z": 0.0}, {"x": 0.0, "y": 20.0, "z": 0.0}],
                    "pv": [{"x": 0.0, "y": 0.0, "z": 0.0}, {"x": 0.0, "y": 0.0, "z": 0.0}],
                    "ofs": 0.0,
                },
            }

        metadata = {
            "bustControl": [{
                "baseLayer": "bust_base",
                "var_lr": "bust_lr",
                "var_ud": "bust_ud",
                "spring": 0.02,
                "friction": 0.1,
                "gravity": 0.3,
                "scale_x": 1.0,
                "scale_y": 1.0,
                "param": {"op": {}, "p": {"y": 0.0}, "pv": {}, "ofs": 0.0},
            }],
            "hairControl": [chain("hair_base", "hair")],
            "partsControl": [chain("parts_base", "parts")],
        }
        system = PhysicsSystem()
        system.Reset(metadata)
        self.assertEqual(system.groups["bust"], ("bust_lr", "bust_ud"))
        self.assertEqual(system.groups["hair"], ("hair_lr", "hair_lr_m", "hair_ud"))
        self.assertEqual(system.groups["parts"], ("parts_lr", "parts_lr_m", "parts_ud"))
        self.assertTrue(system.SetEnable(True))

        for index in range(90):
            offset = index * 0.65
            system.Update(1 / 60.0, {
                "bust_base": (offset, -90.0, 0.0),
                "hair_base": (offset * 2.0, -400.0, 0.0),
                "parts_base": (offset, -90.0, 0.0),
            })
        for name in (
            "bust_lr", "bust_ud",
            "hair_lr", "hair_lr_m", "hair_ud",
            "parts_lr", "parts_lr_m", "parts_ud",
        ):
            self.assertIn(name, system.outputs)
            self.assertGreater(abs(system.outputs[name]), 0.01, name)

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
    def test_surface_anchors_follow_mesh_deformation_and_drive_hair(self) -> None:
        asset = EmoteModel(MODEL_PATH)
        rest: dict[str, tuple[float, float, float]] = {}
        moved: dict[str, tuple[float, float, float]] = {}
        asset.Evaluate(0.0, surface_anchors=rest)
        asset.Evaluate(0.0, parameters={"head_LR": 20.0}, surface_anchors=moved)
        self.assertIn("center_fronthair", rest)
        self.assertGreater(abs(moved["center_fronthair"][0] - rest["center_fronthair"][0]), 1.0)

        gl = Model(MODEL_PATH, physics=True)
        gl.RebuildGeometry()
        gl.SetParameterValue("head_LR", 20.0)
        hair = []
        bust = []
        for _ in range(30):
            gl.UpdateMotion(1 / 60.0)
            gl.RebuildGeometry()
            hair.append(abs(gl.physics_outputs.get("hair_LR_front", 0.0)))
            bust.append(abs(gl.physics_outputs.get("bust_LR", 0.0)))
        self.assertGreater(max(hair), 1.0)
        self.assertGreater(max(bust), 0.5)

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
