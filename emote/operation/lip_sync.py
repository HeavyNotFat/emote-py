from __future__ import annotations

import asyncio
import math
import wave
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

_TALK_LABELS = ("face_talk", "mouth_talk", "face_mouth_open", "mouth_open")
_SHAPE_LABELS = ("face_mouth", "face_mouth_sp")
_WINDOW_SECONDS = 1.0 / 30.0
_MEAN_DECAY_SECONDS = 0.8
_PEAK_DECAY_SECONDS = 0.15
_ACTIVATION_RATIO = 0.3
_RATIO_CURVE = 0.35
_OVERSATURATION = 1.1
_MIN_DYNAMIC_RANGE = 0.001
_PCM_DTYPES = {1: "u1", 2: "<i2", 4: "<i4"}


@dataclass(frozen=True)
class Envelope:
    """用音频短窗表示口型开合幅度。

    :param duration: 音频总时长（秒），包含最后可能不足一窗的部分。
    :param window: 完整短窗的长度（秒），应为正数。
    :param levels: 非空的一维幅度数组，按时间排列，数值范围为 0 到 1。
    """

    duration: float
    window: float
    levels: np.ndarray

    def Sample(self, seconds: float) -> float:
        """在短窗的实际中心之间插值，包括末尾不足一窗的情况。

        :param seconds: 相对于音频起点的有限秒数。
        :returns: 归一化的张嘴幅度；超出首尾窗中心时保持最近一窗的幅度。
        """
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


def PcmSamples(raw: bytes, width: int) -> np.ndarray:
    """解码整数 PCM，保留输入中交错的声道顺序。

    :param raw: 完整的 PCM 样本字节；8 位样本无符号，其余为有符号小端整数。
    :param width: 每个样本的字节数，支持 1、2、3 或 4。
    :returns: 以全幅为基准归一化的一维 ``float32`` 样本数组，范围为 -1 到 1。
    :raises KeyError: 样本宽度不受支持。
    :raises ValueError: 输入字节数不是样本宽度的整数倍。
    """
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


def AnalyzeWav(path: str | Path) -> Envelope:
    """用约 1/30 秒的短窗分析 WAV，并用双 EMA 自适应包络驱动张嘴幅度。

    :param path: 本地未压缩的 8、16、24 或 32 位整数 PCM WAV 路径。
    :returns: 含 WAV 时长、窗长（均为秒）和各窗 0 到 1 张嘴幅度的包络。
    :raises OSError: 文件无法打开或读取。
    :raises ValueError: WAV 不受支持、没有样本或采样数据被截断。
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
                samples = PcmSamples(raw, width)
                # 先求各声道能量，避免反相声道在混合时互相抵消。
                np.square(samples, out=samples)
                starts = np.arange(0, samples.size, window_samples)
                sums = np.add.reduceat(samples, starts, dtype=np.float64)
                chunks.append(np.sqrt(sums / np.minimum(window_samples, samples.size - starts)))
    except (wave.Error, EOFError) as exc:
        raise ValueError("lip sync requires an uncompressed PCM WAV") from exc

    rms_values = np.concatenate(chunks)
    mean_decay = math.exp(-_WINDOW_SECONDS / _MEAN_DECAY_SECONDS)
    peak_decay = math.exp(-_WINDOW_SECONDS / _PEAK_DECAY_SECONDS)
    levels = np.zeros_like(rms_values, dtype=np.float64)
    noise = 0.0
    peak = 0.0
    for index, rms in enumerate(rms_values):
        rms = float(rms)
        noise = noise * mean_decay + rms * (1.0 - mean_decay)
        peak = max(rms, peak * peak_decay)
        dynamic_range = peak - noise
        threshold = noise + _ACTIVATION_RATIO * dynamic_range
        ratio = 0.0
        if rms > threshold and dynamic_range > _MIN_DYNAMIC_RANGE:
            ratio = (rms - threshold) / (peak - threshold + 1e-6)
            ratio = min(1.0, max(0.0, ratio))
        levels[index] = min(1.0, (ratio ** _RATIO_CURVE) * _OVERSATURATION)
    return Envelope(frame_count / rate, window_frames / rate, levels)


def MouthControl(
    metadata: dict[str, Any], parameter: str | None, closed: float | None, opened: float | None
) -> tuple[str, float, float]:
    """解析用于口型同步的模型参数及开闭端点。

    :param metadata: 用于查找嘴部控制和参数范围的模型元数据；显式提供标签及两个不同端点时不查找。
    :param parameter: 指定的参数标签；``None`` 时优先匹配模型的嘴部控制配置。
    :param closed: 闭嘴时的参数值；``None`` 时取元数据中的下界。
    :param opened: 张嘴时的参数值；``None`` 时取元数据中的上界。
    :returns: 依次为参数标签、闭嘴值和张嘴值的元组。
    :raises TypeError: 显式端点的类型不支持转换为浮点数。
    :raises ValueError: 标签无效、显式端点不是有限数值，或无法确定可用参数和不同的端点。
    """
    if parameter is not None and (not isinstance(parameter, str) or not parameter.strip()):
        raise ValueError("lip sync parameter must be a nonempty label")
    closed = None if closed is None else float(closed)
    opened = None if opened is None else float(opened)
    if any(value is not None and not math.isfinite(value) for value in (closed, opened)):
        raise ValueError("lip sync closed and opened values must be finite")
    if parameter is not None and closed is not None and opened is not None and closed != opened:
        return parameter, closed, opened

    ranges = _variable_ranges(metadata)
    labels = [parameter] if parameter is not None else _mouth_labels(metadata, ranges)
    for label in labels:
        if label not in ranges:
            continue
        low, high = ranges[label]
        start = low if closed is None else closed
        end = high if opened is None else opened
        if start is not None and end is not None and start != end:
            return label, start, end

    names = ", ".join(labels) if labels else "face_talk, face_mouth, face_mouth_sp"
    raise ValueError(f"no usable lip sync parameter ({names}); check its frameList and endpoints")


def _variable_ranges(metadata: dict[str, Any]) -> dict[str, tuple[float, float]]:
    ranges: dict[str, list[float]] = {}
    for key in ("variableList", "parameterList"):
        variables = metadata.get(key)
        if not isinstance(variables, (list, tuple)):
            continue
        for variable in variables:
            if not isinstance(variable, dict) or not isinstance(variable.get("label"), str):
                continue
            label = variable["label"]
            values = ranges.setdefault(label, [])
            frames = variable.get("frameList")
            if isinstance(frames, (list, tuple)):
                for frame in frames:
                    if not isinstance(frame, dict):
                        continue
                    try:
                        value = float(frame.get("frame"))
                    except (TypeError, ValueError, OverflowError):
                        continue
                    if math.isfinite(value):
                        values.append(value)
            for field in ("minValue", "maxValue"):
                try:
                    value = float(variable.get(field))
                except (TypeError, ValueError, OverflowError):
                    continue
                if math.isfinite(value):
                    values.append(value)
    return {
        label: (min(values), max(values))
        for label, values in ranges.items()
        if values and min(values) != max(values)
    }


def _mouth_labels(metadata: dict[str, Any], ranges: dict[str, tuple[float, float]]) -> list[str]:
    ordered: list[str] = []

    def add(label: object) -> None:
        if isinstance(label, str) and label not in ordered and label in ranges:
            ordered.append(label)

    controls = metadata.get("mouthControl")
    if isinstance(controls, (list, tuple)):
        for entry in controls:
            if not isinstance(entry, dict):
                continue
            if entry.get("enabled", 1):
                add(entry.get("talkLabel"))
                add(entry.get("label"))
    for label in (*_TALK_LABELS, *_SHAPE_LABELS):
        add(label)
    for label in sorted(ranges):
        folded = label.casefold()
        if any(word in folded for word in ("mouth", "talk", "lip", "jaw", "嘴", "口", "唇")):
            add(label)
    return ordered


@dataclass
class Playback:
    """绑定 WAV 包络与模型参数的一次口型同步状态。

    :param envelope: 当前音频的张嘴幅度包络。
    :param parameter: 接收口型覆盖的模型参数标签。
    :param closed: 完全闭嘴对应的模型参数值。
    :param opened: 完全张嘴对应的模型参数值。
    :param clock: 返回距音频开头秒数的播放器回调；``None`` 时累加帧时差。
    :param amount: 最近采样的张嘴幅度，范围为 0 到 1。
    :param position: 最近的播放位置（秒），从音频开头算起。
    """

    envelope: Envelope
    parameter: str
    closed: float
    opened: float
    clock: Callable[[], float] | None
    amount: float
    position: float = 0.0


class LipSync:
    """跟踪宿主的 WAV 播放进度并提供模型口型覆盖，不负责播放音频。"""

    def __init__(self) -> None:
        """创建没有活动口型覆盖的同步器。"""
        self._generation = 0
        self._playback: Playback | None = None

    @property
    def active(self) -> bool:
        """读取当前是否已有生效的口型同步，不计仍在分析的请求。

        :returns: 有活动口型覆盖时为 ``True``。
        """
        return self._playback is not None

    def Reset(self) -> None:
        """取消当前口型覆盖，并令仍在准备的请求失效。"""
        self._generation += 1
        self._playback = None

    async def Start(
        self,
        path: str | Path,
        metadata: dict[str, Any],
        *,
        parameter: str | None = None,
        closed: float | None = None,
        opened: float | None = None,
        clock: Callable[[], float] | None = None,
    ) -> float:
        """在工作线程准备 WAV 包络，只用仍然有效的结果替换当前口型覆盖。

        :param path: 宿主播放的本地整数 PCM WAV 路径。
        :param metadata: 当前模型的元数据，用于补全参数标签和端点。
        :param parameter: 要覆盖的嘴部参数标签；省略时从元数据选择。
        :param closed: 闭嘴值；省略时使用元数据中的参数下界。
        :param opened: 张嘴值；省略时使用元数据中的参数上界。
        :param clock: 返回距 WAV 开头秒数的播放器回调；省略时累加更新时差。
        :returns: 成功启动时返回 WAV 时长（秒）；请求在准备期间失效时为 0。
        :raises TypeError: 指定的时钟不可调用，或端点的类型不支持转换为浮点数。
        :raises ValueError: 缺少可用的口型参数或端点，或当前请求的 WAV 无效。
        :raises OSError: 当前请求的 WAV 文件无法打开或读取。
        """
        if clock is not None and not callable(clock):
            raise TypeError("lip sync clock must be callable")
        label, start, end = MouthControl(metadata, parameter, closed, opened)
        self._generation += 1
        token = self._generation
        try:
            envelope = await asyncio.to_thread(AnalyzeWav, path)
        except (OSError, ValueError):
            if token != self._generation:
                return 0.0
            raise
        if token != self._generation:
            return 0.0
        self._playback = Playback(envelope, label, start, end, clock, envelope.Sample(0.0))
        return envelope.duration

    def Update(self, seconds: float) -> bool:
        """按帧时差或播放器位置推进，不跟随模型动画播放速度。

        :param seconds: 真实经过的秒数；非正时不推进，配置了播放器回调时忽略。
        :returns: 张嘴幅度改变或播放位置到达音频结尾时为 ``True``。
        :raises ValueError: 活动口型同步所用的时差或播放器位置不是有限数值。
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
        amount = playback.envelope.Sample(position)
        changed = amount != playback.amount
        playback.position = position
        playback.amount = amount
        return changed

    def Apply(self, parameters: dict[str, float]) -> None:
        """按当前张嘴幅度在开闭端点之间插值；没有活动口型时不覆盖。

        :param parameters: 当前模型姿态参数；就地覆盖绑定的嘴部参数。
        """
        playback = self._playback
        if playback is not None:
            parameters[playback.parameter] = (
                (1.0 - playback.amount) * playback.closed + playback.amount * playback.opened
            )
