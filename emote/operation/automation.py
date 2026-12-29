from __future__ import annotations

import random
from dataclasses import dataclass
from enum import IntEnum
from typing import Any

_EPSILON = 1.1920929e-7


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
    """
    根据模型的 eyeControl 元数据生成自动眨眼。

    系统只产生控制参数 ``face_eye_open`` 一类覆盖值；它不修改模型资源，
    """

    def __init__(self, rng: random.Random | None = None) -> None:
        """
        创建未启用且未加载控制规则的自动眨眼系统。

        :param rng: 可选的随机数生成器；用于选择下一次眨眼的时间间隔
        """
        self._enabled = False
        self._controls: list[_BlinkControl] = []
        self._rng = rng if rng is not None else random.Random()

    @property
    def enabled(self) -> bool:
        """返回自动眨眼系统是否启用。"""
        return self._enabled

    def _reset(self, metadata: dict[str, Any] | None = None) -> None:
        """重新读取 eyeControl 配置并重置眨眼计时器。

        :param metadata: PSB 的 metadata 字典；None 表示清空规则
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

    def _set_enabled(self, enabled: bool) -> bool:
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

    def _update(self, seconds: float) -> bool:
        """按真实经过秒数推进眨眼状态。

        :param seconds: 经过的秒数，内部按 60 Hz 的 tick 推进
        :returns: 眨眼插值帧是否发生变化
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

    def _apply(self, parameters: dict[str, float]) -> None:
        """把眨眼结果叠加到参数字典中的受控标签上。

        :param parameters: 已经在时间轴和手工覆盖之后的生效参数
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

    Reset = _reset
    SetEnable = _set_enabled
    Update = _update
    Apply = _apply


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
