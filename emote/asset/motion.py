from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, TypeVar

import numpy as np

_Number = TypeVar("_Number", float, np.ndarray)


class EmoteModelError(ValueError):
    """PSB 模型无效或使用了不受支持的特性时抛出。"""


@dataclass
class Timeline:
    """时间轴数据及其通道采样。"""
    label: str
    last_time: float
    loop_begin: float
    loop_end: float
    diff: bool
    tracks: dict[str, list[tuple[float, float, int, float]]]
    end_frame: float = 0.0
    track_ends: dict[str, float] = field(default_factory=dict)

    @property
    def loops(self) -> bool:
        """时间轴是否存在有效的循环区间。"""
        return self.loop_end > self.loop_begin >= 0

    @property
    def duration(self) -> float:
        """返回时间轴总帧数。"""
        return max(self.last_time if self.last_time >= 0 else self.end_frame, 0.0)

    def SampleTime(self, frame: float) -> float:
        """将时间轴帧限制在有效范围内，循环时间轴会回绕。

        :param frame: 输入的时间轴帧
        :returns: 有效范围内的帧
        """
        frame = max(0.0, frame)
        # 循环区间会回绕；单次时间轴在总时长处停止。
        if self.loops:
            span = self.loop_end - self.loop_begin
            if frame >= self.loop_end:
                frame = self.loop_begin + (frame - self.loop_begin) % span
        else:
            frame = min(frame, self.duration)

        return frame

    def ParametersAt(self, frame: float) -> dict[str, float]:
        """从零基准采样时间轴的全部参数通道。

        :param frame: 时间轴帧
        :returns: 该帧的参数值字典
        """
        frame = self.SampleTime(frame)
        result: dict[str, float] = {}

        for label, values in self.tracks.items():
            end = self.track_ends.get(label, self.end_frame)
            result[label] = _sample_scalar_track(values, end, frame, 0.0)

        return result

    def ApplyTo(self, target: dict[str, float], frame: float) -> None:
        """把时间轴采样结果就地应用到参数字典。

        :param target: 要更新的基础参数
        :param frame: 时间轴帧
        """
        frame = self.SampleTime(frame)

        for label, values in self.tracks.items():
            end = self.track_ends.get(label, self.end_frame)
            # 差分时间轴从零开始采样并加到当前参数上。
            initial = 0.0 if self.diff else target.get(label, 0.0)
            value = _sample_scalar_track(values, end, frame, initial)
            target[label] = target.get(label, 0.0) + value if self.diff else value


def _number(value: Any, default: float = 0.0) -> float:
    """把 PSB 数值字段读取为浮点数。"""
    return default if value is None else float(value)


def _whole(value: Any, default: int = 0) -> int:
    """把 PSB 数值字段读取为整数。"""
    return default if value is None else int(value)


def _flag(value: Any) -> bool:
    """把 PSB 标志字段读取为布尔值。"""
    return bool(value)


def _lerp(first: _Number, last: _Number, fraction: float) -> _Number:
    """对两个数值做线性插值。"""
    return first + (last - first) * fraction


def _sample_scalar_track(
    values: list[tuple[float, float, int, float]], end_time: float, frame: float, initial: float
) -> float:
    """采样时间轴上的单个参数通道。

    E-mote 的关键帧会启动一段从当前值到关键帧值的过渡；过渡持续到下一个关键帧前一帧，并使用保存的缓动指数。

    :param values: (时间, 值, 类型, 缓动) 关键帧列表
    :param end_time: 终止关键帧的时间
    :param frame: 时间轴帧
    :param initial: 第一个关键帧之前的初始值
    :returns: 该帧的参数值
    """
    # E-mote 时间轴关键帧从当前值过渡到关键帧值，过渡持续到
    # 下一关键帧前一帧，而不是常见的关键帧之间插值。
    current = float(initial)
    count = len(values)

    for index, (key_time, key_value, _, easing) in enumerate(values):
        if frame < key_time:
            break

        next_time = values[index + 1][0] if index + 1 < count else end_time
        duration = next_time - key_time - 1.0

        if duration <= 0:
            current = key_value
            continue

        elapsed = frame - key_time + (0.0 if index == 0 else 1.0)
        if elapsed <= 0:
            continue

        if elapsed >= duration:
            current = key_value
            continue

        fraction = elapsed / duration

        # 正缓动指数用于缓入；负缓动指数用于缓出。
        if easing > 0:
            fraction **= 1.0 + easing
        elif easing < 0:
            fraction **= 1.0 / (1.0 - easing)

        current += (key_value - current) * fraction

    return current


def _parameter_frame(owner: dict[str, Any], motion: dict[str, Any], variables: dict[str, float], frame: float) -> float:
    """把控制参数换算为局部参数帧。

    :param owner: 拥有 parameterize 索引的图层或运动体
    :param motion: 包含参数表的运动
    :param parameters: 当前生效的 E-mote 参数
    :param frame: 传入的图层或运动帧
    :returns: 换算后的局部帧
    :raises EmoteModelError: parameterize 索引无效时抛出
    """
    index = owner.get("parameterize")
    if index is None:
        return frame

    parameters = motion.get("parameter") or []
    param_index = _whole(index, -1)
    if param_index < 0 or param_index >= len(parameters):
        raise EmoteModelError(f"invalid motion parameter index: {index!r}")

    parameter = parameters[param_index]
    if not _flag(parameter.get("enabled", 1)):
        return frame

    name = parameter.get("id")
    start = _number(parameter.get("rangeBegin"), 0.0)
    end = _number(parameter.get("rangeEnd"), 0.0)
    divisions = _number(parameter.get("division"), 0.0)
    value = variables.get(name, 0.0) if isinstance(name, str) else 0.0

    # 离散参数在范围映射前先取整。
    if _flag(parameter.get("discretization", 0)):
        value = float(int(value))

    # 限制在参数范围内；rangeBegin 可能大于 rangeEnd。
    value = min(max(value, min(start, end)), max(start, end))
    if end == start or divisions <= 0:
        return 0.0

    return divisions * (value - start) / (end - start)


def _select_frame(
    layer: dict[str, Any], motion: dict[str, Any], variables: dict[str, float], frame: float
) -> tuple[dict[str, Any], dict[str, Any], float] | None:
    """选择当前帧对应的关键帧，并准备 type 3 插值对。

    :param layer: 图层记录
    :param motion: 包含参数表的运动
    :param parameters: 当前生效的 E-mote 参数
    :param frame: 传入的图层帧
    :returns: (first, second, fraction)；没有有效关键帧时返回 None
    """
    frame = _parameter_frame(layer, motion, variables, frame)
    frames = layer.get("frameList") or []
    if not frames:
        return None

    # 找到时间不晚于当前帧的最后一个关键帧。
    lo, hi = 0, len(frames)
    while lo < hi:
        mid = (lo + hi) // 2
        if _number(frames[mid].get("time"), 0.0) <= frame:
            lo = mid + 1
        else:
            hi = mid

    index = lo - 1
    if index < 0:
        return None

    current = frames[index]
    first = current.get("content")
    if not isinstance(first, dict):
        return None

    # 只有 type 3 关键帧向下一帧插值，其他类型保持当前值。
    if index + 1 >= len(frames) or _whole(current.get("type"), 0) != 3:
        return first, first, 0.0

    following = frames[index + 1]
    second = following.get("content")
    if not isinstance(second, dict):
        return first, first, 0.0
    start = _number(current.get("time"), 0.0)
    end = _number(following.get("time"), 0.0)
    if end <= start:
        return first, first, 0.0

    fraction = min(1.0, max(0.0, (frame - start) / (end - start)))
    return first, second, fraction


def _field(pair: tuple[dict[str, Any], dict[str, Any], float], key: str, default: float) -> float:
    """读取帧字段并在两个关键帧之间插值。"""
    first, second, fraction = pair
    a = _number(first.get(key), default)
    if second is first:
        return a
    b = _number(second.get(key), default)
    return _lerp(a, b, fraction)


def _frame_icon(pair: tuple[dict[str, Any], dict[str, Any], float]) -> tuple[str, str]:
    """返回选中帧对中的图集源名和图标名。"""
    first = pair[0]
    src, icon = first.get("src"), first.get("icon")
    return (src if isinstance(src, str) else "", icon if isinstance(icon, str) else "")
