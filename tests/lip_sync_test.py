from __future__ import annotations

import asyncio
import threading
import unittest
import wave
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from emote import EmoteGL
from emote.operation.lip_sync import _LipSync, _analyze_wav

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
        self.sync = _LipSync()

    def _mouth(self, parameter: str = "face_mouth_open") -> float:
        values = {parameter: 17.0}
        self.sync._apply(values)
        return values[parameter]

    async def test_pcm_widths_follow_energy_and_release_the_override(self) -> None:
        for width in (1, 2, 3, 4):
            with self.subTest(width=width):
                _write_pcm(self.path, width=width)
                self.assertEqual(await self.sync._start(self.path, _METADATA), 0.4)
                self.assertEqual(self._mouth(), -10.0)
                self.assertTrue(self.sync._update(0.15))
                self.assertGreater(self._mouth(), -10.0)
                self.assertLess(self._mouth(), 30.0)
                self.assertTrue(self.sync._update(0.1))
                self.assertEqual(self._mouth(), 30.0)
                self.assertTrue(self.sync._update(0.151))
                self.assertFalse(self.sync.active)
                self.assertEqual(self._mouth(), 17.0)

    async def test_partial_final_window_uses_the_actual_center(self) -> None:
        _write_pcm(self.path, ((20, 0.0), (5, 0.5)))
        self.assertEqual(await self.sync._start(self.path, _METADATA), 0.025)
        self.assertTrue(self.sync._update(0.01625))
        self.assertAlmostEqual(self._mouth(), 10.0)
        self.assertTrue(self.sync._update(0.00625))
        self.assertAlmostEqual(self._mouth(), 30.0)

    async def test_explicit_parameter_endpoints_and_player_clock(self) -> None:
        _write_pcm(self.path)
        position = 0.0
        duration = await self.sync._start(
            self.path, {}, parameter="custom_mouth", closed=6, opened=-3, clock=lambda: position,
        )
        self.assertEqual(self._mouth("custom_mouth"), 6.0)
        position = 0.25
        self.assertTrue(self.sync._update(0.0))
        self.assertEqual(self._mouth("custom_mouth"), -3.0)
        self.assertFalse(self.sync._update(99.0))
        position = duration
        self.assertTrue(self.sync._update(0.0))
        self.assertEqual(self._mouth("custom_mouth"), 17.0)

    async def test_bad_metadata_and_wav_do_not_replace_existing_playback(self) -> None:
        _write_pcm(self.path)
        await self.sync._start(self.path, _METADATA)
        self.sync._update(0.25)
        with self.assertRaisesRegex(ValueError, "no usable lip sync parameter"):
            await self.sync._start(self.path, _METADATA, parameter="unknown")

        invalid = self.path.with_name("invalid.wav")
        invalid.write_bytes(self.path.read_bytes()[:-1])
        with self.assertRaisesRegex(ValueError, "truncated"):
            await self.sync._start(invalid, _METADATA)
        _write_pcm(invalid, ())
        with self.assertRaisesRegex(ValueError, "no samples"):
            await self.sync._start(invalid, _METADATA)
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
            return _analyze_wav(path)

        with patch("emote.operation.lip_sync._analyze_wav", side_effect=read):
            old = asyncio.create_task(self.sync._start(self.path, _METADATA))
            try:
                await asyncio.wait_for(started.wait(), 5.0)
                self.assertEqual(await self.sync._start(newest, _METADATA), 0.15)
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
            pending = asyncio.create_task(self.sync._start(self.path, _METADATA))
            try:
                await asyncio.wait_for(started.wait(), 5.0)
                self.sync._reset()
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
        model._evaluate.return_value = []
        model._compute_parameters.side_effect = lambda *_: {"face_mouth_open": 17.0}
        with patch("emote.shader.emote_gl.EmoteModel", return_value=model):
            view = EmoteGL("model.psb")
        view.SetSpeed(0)
        self.assertEqual(await view.LipSyncAsync(self.path), 0.4)
        self.assertTrue(view.Advance(0.25))
        view._rebuild_geometry()
        self.assertEqual(model._evaluate.call_args.kwargs["parameters"]["face_mouth_open"], 30.0)

        view.SetParameter("face_mouth_open", 99.0)
        view._rebuild_geometry()
        self.assertEqual(model._evaluate.call_args.kwargs["parameters"]["face_mouth_open"], 99.0)
        view.ClearParameter()
        view.StopLipSync()
        view._rebuild_geometry()
        self.assertEqual(model._evaluate.call_args.kwargs["parameters"]["face_mouth_open"], 17.0)
