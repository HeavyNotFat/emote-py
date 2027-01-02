from __future__ import annotations

import math
from collections.abc import Callable, Mapping
from typing import Any

from .bust import StepBust
from .chain import StepPend
from .rules import BuildControls
from .types import BustControl, ChainControl

MAX_PHYSICS_PRECISION = 60
"""物理系统的默认及最高锚点采样频率（Hz）。"""
_TICKS_PER_SECOND = 60.0
_MAX_FRAME_TICKS = 15.0
_Anchors = Mapping[str, tuple[float, float, float]]


class PhysicsSystem:
    """E-mote 的胸部、头发和配件摆动模拟。

    从当前姿态采样模型空间锚点，将其在两次采样间线性插值，再推进弹簧与链条。
    积分仍使用 PSB 所用的 60 Hz 时间单位；采样精度只控制获取新锚点和发布输出的频率。
    """

    def __init__(self, *, precision: int = MAX_PHYSICS_PRECISION, depth: int | None = None) -> None:
        """创建未启用且未加载物理规则的系统。

        :param precision: 锚点采样和输出频率，为 15 到 60 Hz 之间的整数（含两端）。
        :param depth: 每条链模拟的最大段数，使用正整数；``None`` 时保留完整链条。
        :raises ValueError: 采样频率不符合范围或链条深度无效。
        """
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
        """读取物理系统开关，不检查是否已加载规则。

        :returns: 已启用物理系统时为 ``True``。
        """
        return self._enabled

    @property
    def active(self) -> bool:
        """判断系统是否具备推进模拟的条件。

        :returns: 已启用且至少加载一条弹簧或链条规则时为 ``True``。
        """
        return self._enabled and bool(self._bust or self._chains)

    @property
    def precision(self) -> int:
        """读取采样与发布频率，不改变积分使用的时间单位。

        :returns: 当前的目标频率（Hz）。
        """
        return self._precision

    @property
    def depth(self) -> int | None:
        """读取针对所有摆锤链的模拟深度上限。

        :returns: 从固定根节点起算的最大段数；使用完整链条时为 ``None``。
        """
        return self._depth

    @property
    def outputs(self) -> dict[str, float]:
        """读取当前模型的物理参数覆盖值。

        :returns: 参数名到最近一次模拟值的内部映射；随模拟更新，应按只读处理。
        """
        return self._outputs

    @property
    def anchor_labels(self) -> set[str]:
        """读取当前物理规则所依赖的锚点图层。

        :returns: 非空图层标签的集合副本，不包含使用原点的无标签规则。
        """
        return set(self._anchor_labels)

    @property
    def groups(self) -> dict[str, tuple[str, ...]]:
        """按物理类别列出规则可写入的参数。

        :returns: 类别到参数名元组的映射；每类按参数首次出现的顺序去重。
        """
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
        """重新读取模型物理配置，重置模拟和覆盖值，保留开关及精度设置。

        :param metadata: PSB 模型元数据；``None`` 表示清空规则。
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

        :param seconds: 经过的秒数；负值按 0 处理，单次最多计入 0.25 秒，并保留不足一个采样周期的余量。
        :param anchors: 图层标签到模型空间坐标的映射，或接收图层标签集合并返回该映射的取样函数。
            仅在需要取样且有图层标签时调用该函数；对应图层缺失时，其规则输出零。
        :raises ValueError: 模拟启用且有规则时，经过时间不是有限数值。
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
