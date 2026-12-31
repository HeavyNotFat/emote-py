from __future__ import annotations

import math
from collections.abc import Callable, Mapping
from typing import Any

from .bust import StepBust
from .chain import StepPend
from .rules import BuildControls
from .types import BustControl, ChainControl

MAX_PHYSICS_PRECISION = 60
_TICKS_PER_SECOND = 60.0
_MAX_FRAME_TICKS = 15.0
_Anchors = Mapping[str, tuple[float, float, float]]


class PhysicsSystem:
    """E-mote 的胸部、头发和配件摆动模拟。

    从当前姿态采样模型空间锚点，将其在两次采样间线性插值，再推进弹簧与链条。
    积分仍使用 PSB 所用的 60 Hz 时间单位；采样精度只控制获取新锚点和发布输出的频率。
    """

    def __init__(self, *, precision: int = MAX_PHYSICS_PRECISION, depth: int | None = None) -> None:
        self._enabled = False
        self._precision = self._validate_precision(precision)
        self._depth = self._validate_depth(depth)
        self._metadata: dict[str, Any] = {}
        self._bust: list[BustControl] = []
        self._chains: list[ChainControl] = []
        self._anchor_labels: frozenset[str] = frozenset()
        self._outputs: dict[str, float] = {}
        self._primed = False
        self._accumulator = 0.0

    @property
    def enabled(self) -> bool:
        return self._enabled

    @property
    def active(self) -> bool:
        return self._enabled and bool(self._bust or self._chains)

    @property
    def precision(self) -> int:
        return self._precision

    @property
    def depth(self) -> int | None:
        return self._depth

    @property
    def outputs(self) -> dict[str, float]:
        return self._outputs

    @property
    def anchor_labels(self) -> set[str]:
        return set(self._anchor_labels)

    @property
    def groups(self) -> dict[str, tuple[str, ...]]:
        """按物理类别返回该类别写出的参数名。"""
        groups: dict[str, list[str]] = {}
        for control in self._bust:
            names = groups.setdefault(control.rule.category, [])
            names.extend(name for name in (control.rule.var_lr, control.rule.var_ud) if name)
        for control in self._chains:
            names = groups.setdefault(control.rule.category, [])
            names.extend(
                name for name in (control.rule.var_lr, control.rule.var_lrm, control.rule.var_ud) if name
            )
        return {category: tuple(dict.fromkeys(names)) for category, names in groups.items()}

    def Reset(self, metadata: dict[str, Any] | None = None) -> None:
        """重新读取模型物理配置并重置所有状态。

        :param metadata: PSB 的 metadata 字典；None 表示清空规则
        """
        self._metadata = metadata if isinstance(metadata, dict) else {}
        self._reload()

    def SetEnable(self, enabled: bool) -> bool:
        """设置物理系统开关；重新启用时会从模型的初始状态开始模拟。

        :param enabled: 是否启用物理系统
        :returns: 开关值是否发生变化
        """
        enabled = bool(enabled)
        if enabled == self._enabled:
            return False
        self._enabled = enabled
        self._reload()
        return True

    @staticmethod
    def _validate_precision(precision: int) -> int:
        if isinstance(precision, bool) or not isinstance(precision, int) or not 15 <= precision <= MAX_PHYSICS_PRECISION:
            raise ValueError(f"physics precision must be an integer in 15..{MAX_PHYSICS_PRECISION} Hz")
        return precision

    @staticmethod
    def _validate_depth(depth: int | None) -> int | None:
        if depth is not None and (isinstance(depth, bool) or not isinstance(depth, int) or depth < 1):
            raise ValueError("physics depth must be a positive integer or None")
        return depth

    def SetPrecision(self, precision: int = MAX_PHYSICS_PRECISION) -> None:
        """设置锚点采样与输出频率，不重置当前摆动。

        :param precision: 目标频率，15 到 60 Hz，默认 60
        :raises ValueError: 频率不是范围内的整数
        """
        self._precision = self._validate_precision(precision)

    def SetDepth(self, depth: int | None = None) -> bool:
        """设置每条链模拟的最大段数；改变深度时重置物理状态。

        :param depth: 从固定根节点起算的段数，None 使用模型的完整链条
        :returns: 深度是否发生变化
        :raises ValueError: 深度不是正整数或 None
        """
        depth = self._validate_depth(depth)
        if depth == self._depth:
            return False
        self._depth = depth
        self._reload()
        return True

    def Update(self, seconds: float, anchors: _Anchors | Callable[[frozenset[str]], _Anchors]) -> None:
        """按经过时间推进物理模拟并更新输出参数。

        :param seconds: 经过的秒数；保留不足一个采样周期的余量
        :param anchors: 当前模型空间锚点，或只在需要采样时调用的取样函数
        :raises ValueError: 经过时间不是有限数值
        """
        if not self.active:
            return
        seconds = float(seconds)
        if not math.isfinite(seconds):
            raise ValueError("physics elapsed time must be finite")

        # 暂停窗口或调试断点后不追赶整段时间，避免单帧计算量失控。
        self._accumulator += min(max(0.0, seconds) * _TICKS_PER_SECOND, _MAX_FRAME_TICKS)
        interval = _TICKS_PER_SECOND / self._precision
        ticks = math.floor((self._accumulator + 1e-9) / interval) * interval
        if self._primed and not ticks:
            return
        if callable(anchors):
            anchors = anchors(self._anchor_labels) if self._anchor_labels else {}

        if not self._primed:
            self._step_all(0.0, anchors)
            self._primed = True
        if ticks:
            self._accumulator -= ticks
            self._step_all(ticks, anchors)

    def _reload(self) -> None:
        self._bust, self._chains = BuildControls(self._metadata, self._depth)
        self._anchor_labels = frozenset(
            control.rule.base_layer for control in (*self._bust, *self._chains) if control.rule.base_layer
        )
        self._outputs = {}
        self._primed = False
        self._accumulator = 0.0

    def _step_all(
        self,
        ticks: float,
        anchors: _Anchors,
    ) -> None:
        for control in self._bust:
            rule = control.rule
            anchor = _anchor_for(anchors, rule.base_layer)
            if anchor is None:
                control.state.last_anchor = None
                result = (0.0, 0.0)
            else:
                result = StepBust(control.state, rule.params, ticks, anchor)
            if result is not None:
                self._write((rule.var_lr, rule.var_ud), result)

        for control in self._chains:
            rule = control.rule
            anchor = _anchor_for(anchors, rule.base_layer)
            if anchor is None:
                control.state.last_anchor = None
                result = (0.0, 0.0, 0.0)
            else:
                result = StepPend(control.state, rule.params, ticks, anchor)
            if result is not None:
                self._write((rule.var_lr, rule.var_lrm, rule.var_ud), result)

    def _write(self, names: tuple[str | None, ...], values: tuple[float, ...]) -> None:
        for name, value in zip(names, values):
            if name:
                self._outputs[name] = value


def _anchor_for(anchors: _Anchors, label: str) -> tuple[float, float, float] | None:
    """读取当前帧可用的锚点；缺失的图层返回 None。"""
    if not label:
        return (0.0, 0.0, 0.0)
    return anchors.get(label)
