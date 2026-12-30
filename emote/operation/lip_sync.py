from __future__ import annotations

import asyncio
import math
import wave
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

_MOUTH_LABELS = ("face_mouth_open", "mouth_open")
_WINDOW_SECONDS = 0.02
_SILENCE_RMS = 0.005
_MIN_REFERENCE_RMS = 0.03
_PCM_DTYPES = {1: "u1", 2: "<i2", 4: "<i4"}


@dataclass(frozen=True)
class _Envelope:
    duration: float
    window: float
    levels: np.ndarray

    def _sample(self, seconds: float) -> float:
        """在短窗的实际中心之间插值。"""
        cursor = max(0.0, seconds / self.window - 0.5)
        last = self.levels.size - 1
        index = min(int(cursor), last)
        level = float(self.levels[index])
        if index == last:
            return level
        weight = cursor - index
        if index + 1 == last:
            tail = self.duration / self.window - last
            weight = min(1.0, weight * 2.0 / (1.0 + tail))
        return level + weight * (float(self.levels[index + 1]) - level)


def _pcm_samples(raw: bytes, width: int) -> np.ndarray:
    if width == 3:
        triples = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 3).astype(np.int32)
        unsigned = triples[:, 0] | (triples[:, 1] << 8) | (triples[:, 2] << 16)
        integers = (unsigned ^ 0x800000) - 0x800000
    else:
        integers = np.frombuffer(raw, dtype=_PCM_DTYPES[width])
    samples = integers.astype(np.float32)
    if width == 1:
        samples -= 128.0
    samples *= 1.0 / (1 << (8 * width - 1))
    return samples


def _analyze_wav(path: str | Path) -> _Envelope:
    """分块分析短窗 RMS，只保留用于渲染的归一化包络。

    :param path: 本地整数 PCM WAV 路径
    :returns: WAV 时长、窗长和窗中心的 0..1 张嘴幅度
    :raises ValueError: WAV 不受支持、为空或采样数据被截断
    """
    try:
        with wave.open(str(Path(path).expanduser()), "rb") as source:
            rate, channels, width = source.getframerate(), source.getnchannels(), source.getsampwidth()
            frame_count = source.getnframes()
            if not (rate > 0 and channels > 0 and width in (1, 2, 3, 4)):
                raise ValueError("lip sync requires an 8-, 16-, 24- or 32-bit PCM WAV")
            if frame_count == 0:
                raise ValueError("lip sync WAV contains no samples")

            window_frames = max(1, round(rate * _WINDOW_SECONDS))
            window_samples = window_frames * channels
            block_windows = max(1, min(256, (1 << 20) // (window_samples * width)))
            block_frames = window_frames * block_windows
            chunks = []
            for offset in range(0, frame_count, block_frames):
                count = min(block_frames, frame_count - offset)
                raw = source.readframes(count)
                if len(raw) != count * channels * width:
                    raise ValueError("lip sync WAV sample data is truncated")
                samples = _pcm_samples(raw, width)
                # 先求各声道能量，避免反相声道在混合时互相抵消。
                np.square(samples, out=samples)
                starts = np.arange(0, samples.size, window_samples)
                sums = np.add.reduceat(samples, starts, dtype=np.float64)
                chunks.append(np.sqrt(sums / np.minimum(window_samples, samples.size - starts)))
    except (wave.Error, EOFError) as exc:
        raise ValueError("lip sync requires an uncompressed PCM WAV") from exc

    levels = np.concatenate(chunks)
    voiced = levels[levels > _SILENCE_RMS]
    if voiced.size:
        # 适应录音音量，但不把底噪放大到满幅。
        reference = max(_MIN_REFERENCE_RMS, float(np.quantile(voiced, 0.95)))
        levels -= _SILENCE_RMS
        levels /= reference - _SILENCE_RMS
        np.clip(levels, 0.0, 1.0, out=levels)
    else:
        levels.fill(0.0)
    return _Envelope(frame_count / rate, window_frames / rate, levels)


def _mouth_control(
    metadata: dict[str, Any], parameter: str | None, closed: float | None, opened: float | None
) -> tuple[str, float, float]:
    if parameter is not None and (not isinstance(parameter, str) or not parameter.strip()):
        raise ValueError("lip sync parameter must be a nonempty label")
    labels = _MOUTH_LABELS if parameter is None else (parameter,)
    closed = None if closed is None else float(closed)
    opened = None if opened is None else float(opened)
    if any(value is not None and not math.isfinite(value) for value in (closed, opened)):
        raise ValueError("lip sync closed and opened values must be finite")
    if parameter is not None and closed is not None and opened is not None and closed != opened:
        return parameter, closed, opened

    ranges: dict[str, tuple[float, float] | None] = {}
    variables = metadata.get("variableList")
    if isinstance(variables, (list, tuple)):
        for variable in variables:
            if not isinstance(variable, dict) or variable.get("label") not in labels:
                continue
            label = variable["label"]
            bounds = ranges.get(label)
            frames = variable.get("frameList")
            if not isinstance(frames, (list, tuple)):
                continue
            for frame in frames:
                if not isinstance(frame, dict):
                    continue
                try:
                    value = float(frame.get("frame"))
                except (TypeError, ValueError, OverflowError):
                    continue
                if math.isfinite(value):
                    bounds = (value, value) if bounds is None else (
                        min(bounds[0], value), max(bounds[1], value)
                    )
            ranges[label] = bounds

    for label in labels:
        low, high = ranges.get(label) or (None, None)
        start = low if closed is None else closed
        end = high if opened is None else opened
        if label in ranges and start is not None and end is not None and start != end:
            return label, start, end

    names = ", ".join(labels)
    raise ValueError(f"no usable lip sync parameter ({names}); check its frameList and endpoints")


@dataclass
class _Playback:
    envelope: _Envelope
    parameter: str
    closed: float
    opened: float
    clock: Callable[[], float] | None
    amount: float
    position: float = 0.0


class _LipSync:
    def __init__(self) -> None:
        self._generation = 0
        self._playback: _Playback | None = None

    @property
    def active(self) -> bool:
        return self._playback is not None

    def _reset(self) -> None:
        self._generation += 1
        self._playback = None

    async def _start(
        self,
        path: str | Path,
        metadata: dict[str, Any],
        *,
        parameter: str | None = None,
        closed: float | None = None,
        opened: float | None = None,
        clock: Callable[[], float] | None = None,
    ) -> float:
        """在工作线程准备 WAV 包络，只提交仍然有效的请求。

        :param path: 宿主播放的本地 PCM WAV 路径
        :param metadata: 当前模型的元数据
        :param parameter: 可选的模型嘴部参数名
        :param closed: 闭嘴值；省略时使用关键帧最小值
        :param opened: 张嘴值；省略时使用关键帧最大值
        :param clock: 播放器位置回调，返回距 WAV 开头的秒数
        :returns: 当前 WAV 时长；请求已被取代时为 0
        """
        if clock is not None and not callable(clock):
            raise TypeError("lip sync clock must be callable")
        label, start, end = _mouth_control(metadata, parameter, closed, opened)
        self._generation += 1
        token = self._generation
        try:
            envelope = await asyncio.to_thread(_analyze_wav, path)
        except (OSError, ValueError):
            if token != self._generation:
                return 0.0
            raise
        if token != self._generation:
            return 0.0
        self._playback = _Playback(envelope, label, start, end, clock, envelope._sample(0.0))
        return envelope.duration

    def _update(self, seconds: float) -> bool:
        """按帧时差或播放器位置推进，不跟随模型动画播放速度。

        :param seconds: 真实经过的秒数；配置播放器时忽略
        :returns: 覆盖改变或结束时为 True
        """
        playback = self._playback
        if playback is None:
            return False
        if playback.clock is None:
            if not math.isfinite(seconds):
                raise ValueError("lip sync frame time must be finite")
            if seconds <= 0.0:
                return False
            position = playback.position + seconds
        else:
            clock_position = playback.clock()
            if self._playback is not playback:
                return False
            position = float(clock_position)
            if not math.isfinite(position):
                raise ValueError("lip sync clock position must be finite")
            position = max(0.0, position)

        if position >= playback.envelope.duration:
            self._playback = None
            return True
        amount = playback.envelope._sample(position)
        changed = amount != playback.amount
        playback.position = position
        playback.amount = amount
        return changed

    def _apply(self, parameters: dict[str, float]) -> None:
        playback = self._playback
        if playback is not None:
            parameters[playback.parameter] = (
                (1.0 - playback.amount) * playback.closed + playback.amount * playback.opened
            )
