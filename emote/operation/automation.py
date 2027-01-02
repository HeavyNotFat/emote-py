from __future__ import annotations

import math
import random
from dataclasses import dataclass
from enum import IntEnum
from typing import Any

_EPSILON = 1.1920929e-7
_BREATH_PERIOD = 4.0
_BREATH_LABELS = (
    "breath", "breathing", "body_breath", "chest_breath", "bust_breath",
    "param_breath", "parambreath", "body_ud",
)


@dataclass(frozen=True)
class _BreathControl:
    label: str
    low: float
    high: float
    amplitude: float


class BreathSystem:
    """在模型已有的呼吸或身体上下参数上叠加缓慢起伏。"""

    def __init__(self) -> None:
        """创建尚未启用、也未绑定模型参数的自动呼吸系统。"""
        self._enabled = False
        self._control: _BreathControl | None = None
        self._elapsed = 0.0

    @property
    def enabled(self) -> bool:
        """读取自动呼吸开关，不检查模型是否提供可用的参数。

        :returns: 已启用自动呼吸时为 ``True``。
        """
        return self._enabled

    def Reset(self, metadata: dict[str, Any] | None = None) -> None:
        """选择新模型的参数并重置呼吸相位，不更改开关。

        :param metadata: PSB 元数据；只选用关键帧范围非零的呼吸或身体上下参数，
            ``None`` 表示清空绑定。
        """
        self._control = None
        self._elapsed = 0.0
        ranges: dict[str, tuple[float, float]] = {}
        for key in ("parameterList", "variableList"):
            values = (metadata or {}).get(key)
            if not isinstance(values, list):
                continue
            for value in values:
                label = value.get("label") if isinstance(value, dict) else None
                if not isinstance(label, str) or label.casefold() not in _BREATH_LABELS:
                    continue
                frames = value.get("frameList")
                if not isinstance(frames, list):
                    continue
                low, high = ranges.get(label, (math.inf, -math.inf))
                for frame in frames:
                    if not isinstance(frame, dict):
                        continue
                    try:
                        number = float(frame.get("frame"))
                    except (TypeError, ValueError, OverflowError):
                        continue
                    if math.isfinite(number):
                        low, high = min(low, number), max(high, number)
                ranges[label] = low, high

        for name in _BREATH_LABELS:
            for label, (low, high) in ranges.items():
                span = high - low
                if label.casefold() != name or span <= 0.0 or not math.isfinite(span):
                    continue
                neutral = min(high, max(low, 0.0))
                if name == "body_ud":
                    # 样例模型的 body_UD 向负值抬升上身；只用少量行程，避免明显俯仰。
                    amplitude = span * (-0.06 if low < neutral else 0.06)
                else:
                    amplitude = span * (0.35 if neutral < high else -0.35)
                self._control = _BreathControl(label, low, high, amplitude)
                return

    def SetEnable(self, enabled: bool) -> bool:
        """设置呼吸开关；重新启用时从无偏移的姿态开始。

        :param enabled: 是否启用自动呼吸
        :returns: 开关是否变化
        """
        enabled = bool(enabled)
        if enabled == self._enabled:
            return False
        self._enabled = enabled
        self._elapsed = 0.0
        return True

    def Update(self, seconds: float) -> bool:
        """按模型更新步长推进呼吸相位。

        :param seconds: 距离上次更新的秒数；忽略非正或非有限的步长。
        :returns: 已启用且有可用参数时，四秒周期内的相位是否发生变化。
        """
        if not self._enabled or self._control is None or not math.isfinite(seconds) or seconds <= 0.0:
            return False
        elapsed = (self._elapsed + seconds) % _BREATH_PERIOD
        changed = elapsed != self._elapsed
        self._elapsed = elapsed
        return changed

    def Apply(self, parameters: dict[str, float]) -> None:
        """在支持的参数范围内叠加呼吸，保留其他参数和已有姿态。

        :param parameters: 应用手工覆盖前的姿态参数；就地修改
        """
        control = self._control
        if not self._enabled or control is None:
            return
        strength = (1.0 - math.cos(math.tau * self._elapsed / _BREATH_PERIOD)) / 2.0
        if not strength:
            return
        base = parameters.get(control.label, min(control.high, max(control.low, 0.0)))
        if control.low <= base <= control.high:
            peak = min(control.high, max(control.low, base + control.amplitude))
            if peak != base:
                parameters[control.label] = base + (peak - base) * strength


class _BlinkState(IntEnum):
    """眼睛自动眨眼的四个阶段。"""
    IDLE = 0
    CLOSING = 1
    CLOSED_HOLD = 2
    OPENING = 3


@dataclass
class _BlinkControl:
    """单个 eyeControl 的配置与当前眨眼状态。"""
    label: str
    begin_frame: float
    end_frame: float
    interval_min: float
    interval_max: float
    frame_count: float
    blink_enabled: bool
    state: _BlinkState = _BlinkState.IDLE
    blink_frame: float = 0.0
    timer: float = 0.0


class BlinkSystem:
    """根据模型的 ``eyeControl`` 元数据生成自动眨眼。

    只生成 ``face_eye_open`` 一类姿态参数的覆盖值，不修改模型资源。
    """

    def __init__(self, rng: random.Random | None = None) -> None:
        """创建未启用、未加载控制规则的自动眨眼系统。

        :param rng: 用于选择眨眼间隔的随机数生成器；``None`` 时创建独立的生成器。
        """
        self._enabled = False
        self._controls: list[_BlinkControl] = []
        self._rng = rng if rng is not None else random.Random()

    @property
    def enabled(self) -> bool:
        """读取自动眨眼开关，不检查模型是否提供可用的规则。

        :returns: 已启用自动眨眼时为 ``True``。
        """
        return self._enabled

    def Reset(self, metadata: dict[str, Any] | None = None) -> None:
        """重新读取眨眼规则并重置计时器，不更改开关。

        :param metadata: 含 ``eyeControl`` 配置的 PSB 元数据；``None`` 表示清空规则。
        :raises TypeError: 非空的 ``eyeControl`` 不可迭代，或数值字段的类型不支持转换。
        :raises ValueError: 规则中的数值字符串无法解析。
        """
        self._controls = []
        source = (metadata or {}).get("eyeControl") or []
        for value in source:
            if not isinstance(value, dict) or not bool(value.get("enabled", 1)):
                continue
            label = value.get("label")
            if not isinstance(label, str) or not label:
                continue
            self._controls.append(_BlinkControl(
                label=label,
                begin_frame=_number(value.get("beginFrame")),
                end_frame=_number(value.get("endFrame")),
                interval_min=_number(value.get("blinkIntervalMin")),
                interval_max=_number(value.get("blinkIntervalMax")),
                frame_count=_number(value.get("blinkFrameCount")),
                blink_enabled=bool(value.get("blinkEnabled", 1)),
            ))
        self._reset_states()

    def SetEnable(self, enabled: bool) -> bool:
        """打开或关闭自动眨眼；开关变化时重置眨眼阶段。

        :param enabled: 是否启用自动眨眼
        :returns: 开关值是否发生变化
        """
        enabled = bool(enabled)
        if enabled == self._enabled:
            return False
        self._enabled = enabled
        self._reset_states()
        return True

    def Update(self, seconds: float) -> bool:
        """按真实经过秒数推进眨眼状态。

        :param seconds: 经过的有限秒数，按 60 Hz 计时；负值按零处理。
        :returns: 至少一个启用眨眼的控制项的插值帧变化超过容差时为 ``True``。
        """
        if not self._enabled:
            return False
        ticks = max(0.0, float(seconds)) * 60.0
        changed = False
        for control in self._controls:
            if not control.blink_enabled:
                continue
            previous = control.blink_frame
            _step_blink(control, ticks, self._rng)
            if abs(control.blink_frame - previous) > _EPSILON:
                changed = True
        return changed

    def Apply(self, parameters: dict[str, float]) -> None:
        """把眨眼结果叠加到参数字典中的受控标签上。

        :param parameters: 时间轴和手工覆盖之后的生效参数；就地修改，保留超出规则区间的值。
        """
        if not self._enabled:
            return
        originals = {control.label: float(parameters.get(control.label, 0.0))
                     for control in self._controls}
        for control in self._controls:
            base = originals.get(control.label, 0.0)
            begin, end = control.begin_frame, control.end_frame
            span = end - begin
            if abs(span) <= _EPSILON or base < begin or base > end:
                continue
            parameters[control.label] = (
                base + (control.blink_frame - begin) * (end - base) / span
            )

    def _reset_states(self) -> None:
        """按配置随机初始化每个眼睛控制器的计时器。"""
        for control in self._controls:
            control.state = _BlinkState.IDLE
            control.blink_frame = control.begin_frame
            low = control.interval_min
            high = control.interval_max
            control.timer = self._rng.uniform(low, high) if low != high else low



def _number(value: Any, default: float = 0.0) -> float:
    """读取数值字段，缺失时返回默认值。"""
    return default if value is None else float(value)


def _step_blink(control: _BlinkControl, ticks: float, rng: random.Random) -> None:
    """按参考运行时的状态机推进单个眼睛控制器的眨眼阶段。"""
    begin, end = control.begin_frame, control.end_frame
    for _ in range(8):
        if control.state == _BlinkState.IDLE:
            if int(control.blink_frame) == int(begin):
                control.timer -= ticks
                if control.timer <= 0.0:
                    control.state = _BlinkState.CLOSING
                    continue
            break

        if control.state == _BlinkState.CLOSING:
            if abs(control.frame_count) > _EPSILON:
                control.blink_frame += (end - begin) * 2.5 * ticks / control.frame_count
            else:
                control.blink_frame = end
            if control.blink_frame >= end:
                control.blink_frame = end
                control.timer = control.frame_count / 5.0
                control.state = _BlinkState.CLOSED_HOLD
                continue
            break

        if control.state == _BlinkState.CLOSED_HOLD:
            control.timer -= ticks
            if control.timer <= 0.0:
                control.state = _BlinkState.OPENING
                low, high = control.interval_min, control.interval_max
                control.timer = rng.uniform(low, high) if low != high else low
                continue
            break

        if control.state == _BlinkState.OPENING:
            if abs(control.frame_count) > _EPSILON:
                control.blink_frame -= (end - begin) * 2.5 * ticks / control.frame_count
            else:
                control.blink_frame = begin
            if control.blink_frame <= begin:
                control.blink_frame = begin
                control.state = _BlinkState.IDLE
                continue
            break
