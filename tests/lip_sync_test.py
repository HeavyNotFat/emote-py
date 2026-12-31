from __future__ import annotations

import asyncio
import threading
import unittest
import wave
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from emote import Model
from emote.operation.lip_sync import AnalyzeWav, LipSync, MouthControl

_METADATA = {"variableList": [{
    "label": "face_mouth_open", "frameList": [{"frame": 30}, {"frame": -10}],
}]}
_PULSES = ((100, 0.0), (100, 0.125), (100, 0.5), (100, 0.0))


def _write_pcm(path: Path, segments: tuple = _PULSES, *, width: int = 2) -> None:
    data = bytearray()
    bias = 128 if width == 1 else 0
    for count, level in segments:
        magnitude = int(level * (1 << (8 * width - 1)))
        for frame in range(count):
            sample = magnitude if frame % 2 else -magnitude
            for value in (sample, -sample):
                data.extend((value + bias).to_bytes(width, "little", signed=width != 1))
    with wave.open(str(path), "wb") as wav:
        wav.setparams((2, width, 1000, 0, "NONE", "not compressed"))
        wav.writeframes(data)


class LipSyncTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "pcm.wav"
        self.sync = LipSync()

    def _mouth(self, parameter: str = "face_mouth_open") -> float:
        values = {parameter: 17.0}
        self.sync.Apply(values)
        return values[parameter]

    async def test_pcm_widths_follow_energy_and_release_the_override(self) -> None:
        for width in (1, 2, 3, 4):
            with self.subTest(width=width):
                _write_pcm(self.path, width=width)
                self.assertEqual(await self.sync.Start(self.path, _METADATA), 0.4)
                self.assertEqual(self._mouth(), -10.0)
                self.assertTrue(self.sync.Update(0.1))
                self.assertGreater(self._mouth(), -10.0)
                self.assertTrue(self.sync.Update(0.05))
                self.assertEqual(self._mouth(), 30.0)
                self.assertTrue(self.sync.Update(0.25))
                self.assertFalse(self.sync.active)
                self.assertEqual(self._mouth(), 17.0)

    async def test_short_final_window_still_produces_a_level(self) -> None:
        _write_pcm(self.path, ((20, 0.0), (5, 0.5)))
        envelope = AnalyzeWav(self.path)
        self.assertEqual(envelope.levels.size, 1)
        self.assertGreater(float(envelope.levels[0]), 0.0)
        self.assertEqual(await self.sync.Start(self.path, _METADATA), 0.025)
        self.assertTrue(self.sync.Update(0.03))
        self.assertFalse(self.sync.active)
        self.assertEqual(self._mouth(), 17.0)

    def test_default_mouth_parameter_prefers_talk_then_mouth_shape(self) -> None:
        metadata = {"variableList": [
            {"label": "face_mouth", "frameList": [{"frame": 0}, {"frame": 50}]},
            {"label": "face_mouth_sp", "frameList": [{"frame": 0}, {"frame": 30}]},
            {"label": "face_talk", "frameList": [{"frame": 0}, {"frame": 5}]},
        ]}
        self.assertEqual(MouthControl(metadata, None, None, None), ("face_talk", 0.0, 5.0))
        self.assertEqual(MouthControl(metadata, "face_mouth", None, None), ("face_mouth", 0.0, 50.0))
        self.assertEqual(MouthControl(metadata, "face_mouth_sp", None, None), ("face_mouth_sp", 0.0, 30.0))
        metadata["variableList"] = metadata["variableList"][:2]
        self.assertEqual(MouthControl(metadata, None, None, None), ("face_mouth", 0.0, 50.0))

    def test_example_wav_produces_a_bounded_varied_envelope(self) -> None:
        wav = Path(__file__).resolve().parent.parent / "examples" / "chocola_test.wav"
        if not wav.is_file():
            self.skipTest(f"missing example wav: {wav}")
        envelope = AnalyzeWav(wav)
        self.assertGreater(envelope.duration, 5.0)
        self.assertGreaterEqual(float(envelope.levels.min()), 0.0)
        self.assertLessEqual(float(envelope.levels.max()), 1.0)
        self.assertGreater(len(set(envelope.levels.tolist())), 2)

    async def test_explicit_parameter_endpoints_and_player_clock(self) -> None:
        _write_pcm(self.path)
        position = 0.0
        duration = await self.sync.Start(
            self.path, {}, parameter="custom_mouth", closed=6, opened=-3, clock=lambda: position,
        )
        self.assertEqual(self._mouth("custom_mouth"), 6.0)
        position = 0.25
        self.assertTrue(self.sync.Update(0.0))
        self.assertEqual(self._mouth("custom_mouth"), -3.0)
        self.assertFalse(self.sync.Update(99.0))
        position = duration
        self.assertTrue(self.sync.Update(0.0))
        self.assertEqual(self._mouth("custom_mouth"), 17.0)

    async def test_bad_metadata_and_wav_do_not_replace_existing_playback(self) -> None:
        _write_pcm(self.path)
        await self.sync.Start(self.path, _METADATA)
        self.sync.Update(0.25)
        with self.assertRaisesRegex(ValueError, "no usable lip sync parameter"):
            await self.sync.Start(self.path, _METADATA, parameter="unknown")

        invalid = self.path.with_name("invalid.wav")
        invalid.write_bytes(self.path.read_bytes()[:-1])
        with self.assertRaisesRegex(ValueError, "truncated"):
            await self.sync.Start(invalid, _METADATA)
        _write_pcm(invalid, ())
        with self.assertRaisesRegex(ValueError, "no samples"):
            await self.sync.Start(invalid, _METADATA)
        self.assertTrue(self.sync.active)
        self.assertEqual(self._mouth(), 30.0)

    async def test_old_worker_cannot_replace_newer_request(self) -> None:
        _write_pcm(self.path)
        newest = self.path.with_name("new.wav")
        _write_pcm(newest, ((150, 0.5),))
        loop = asyncio.get_running_loop()
        started = asyncio.Event()
        release = threading.Event()
        caller_thread = threading.get_ident()

        def read(path: Path):
            if path == self.path:
                self.assertNotEqual(threading.get_ident(), caller_thread)
                loop.call_soon_threadsafe(started.set)
                if not release.wait(5.0):
                    raise AssertionError("PCM worker was not released")
            return AnalyzeWav(path)

        with patch("emote.operation.lip_sync.AnalyzeWav", side_effect=read):
            old = asyncio.create_task(self.sync.Start(self.path, _METADATA))
            try:
                await asyncio.wait_for(started.wait(), 5.0)
                self.assertEqual(await self.sync.Start(newest, _METADATA), 0.15)
            finally:
                release.set()
                await asyncio.gather(old, return_exceptions=True)
        self.assertEqual(old.result(), 0.0)
        self.assertEqual(self._mouth(), 30.0)

    async def test_stop_during_preparation_discards_result(self) -> None:
        _write_pcm(self.path)
        started, finish = asyncio.Event(), asyncio.Event()

        async def read_later(function, path):
            started.set()
            await finish.wait()
            return function(path)

        with patch("emote.operation.lip_sync.asyncio.to_thread", new=read_later):
            pending = asyncio.create_task(self.sync.Start(self.path, _METADATA))
            try:
                await asyncio.wait_for(started.wait(), 5.0)
                self.sync.Reset()
            finally:
                finish.set()
                await asyncio.gather(pending, return_exceptions=True)
        self.assertEqual(pending.result(), 0.0)
        self.assertFalse(self.sync.active)

    async def test_renderer_drives_lips_at_speed_zero_and_manual_values_win(self) -> None:
        _write_pcm(self.path)
        model = Mock(
            metadata=_METADATA, atlases=[], chara_bounds=(0.0, 0.0, 10.0, 10.0),
        )
        model.Evaluate.return_value = []
        model.ComputeParameters.side_effect = lambda *_: {"face_mouth_open": 17.0}
        with patch("emote.model.core.EmoteModel", return_value=model):
            view = Model("model.psb")
        view.SetSpeed(0)
        self.assertEqual(await view.LipSyncAsync(self.path), 0.4)
        self.assertTrue(view.UpdateMotion(0.25))
        view.RebuildGeometry()
        self.assertEqual(model.Evaluate.call_args.kwargs["parameters"]["face_mouth_open"], 30.0)

        view.SetParameterValue("face_mouth_open", 99.0)
        view.RebuildGeometry()
        self.assertEqual(model.Evaluate.call_args.kwargs["parameters"]["face_mouth_open"], 99.0)
        view.ResetAllParameters()
        view.StopLipSync()
        view.RebuildGeometry()
        self.assertEqual(model.Evaluate.call_args.kwargs["parameters"]["face_mouth_open"], 17.0)
