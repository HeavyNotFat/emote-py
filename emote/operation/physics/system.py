from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

from .bust import StepBust
from .chain import StepPend
from .rules import BuildControls
from .types import BustControl, ChainControl

_TICKS_PER_SECOND = 60.0
_MAX_FRAME_TICKS = 15.0


class PhysicsSystem:
    """E-mote 的胸部、头发和配件摆动模拟。

    调用方用当前姿态获取锚点，再通过 :meth:`Update` 更新 :attr:`outputs`。
    物理按固定 60 Hz 步长推进，内部用多次迭代的位置约束保持链条长度。
    """

    def __init__(self) -> None:
        self._enabled = False
        self._metadata: dict[str, Any] = {}
        self._bust: list[BustControl] = []
        self._chains: list[ChainControl] = []
        self._outputs: dict[str, float] = {}
        self._primed = False
        self._accumulator = 0.0

    @property
    def enabled(self) -> bool:
        return self._enabled

    @property
    def outputs(self) -> dict[str, float]:
        return self._outputs

    @property
    def anchor_labels(self) -> set[str]:
        labels = {control.rule.base_layer for control in self._bust if control.rule.base_layer}
        labels.update(control.rule.base_layer for control in self._chains if control.rule.base_layer)
        return labels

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

    def Update(self, seconds: float, anchors: Mapping[str, tuple[float, float, float]]) -> None:
        """按经过时间推进物理模拟并更新输出参数。

        :param seconds: 经过的秒数，按 60 Hz 固定步长并保留不足一步的余量
        :param anchors: 物理 baseLayer 名称到当前表面锚点的映射
        :raises ValueError: 经过时间不是有限数值
        """
        if not self._enabled:
            return
        seconds = float(seconds)
        if not math.isfinite(seconds):
            raise ValueError("physics elapsed time must be finite")
        if not self._primed:
            self._step_all(0.0, anchors)
            self._primed = True

        ticks = min(max(0.0, seconds) * _TICKS_PER_SECOND, _MAX_FRAME_TICKS)
        self._accumulator += ticks
        steps = int(math.floor(self._accumulator + 1e-9))
        self._accumulator -= steps
        if steps > 0:
            self._step_all(float(steps), anchors)

    def _reload(self) -> None:
        self._bust, self._chains = BuildControls(self._metadata)
        self._outputs = {}
        self._primed = False
        self._accumulator = 0.0

    def _step_all(
        self,
        ticks: float,
        anchors: Mapping[str, tuple[float, float, float]],
    ) -> None:
        for control in self._bust:
            anchor = AnchorFor(anchors, control.rule.base_layer)
            if anchor is None:
                self._clear(control)
                control.state.last_anchor = None
                continue
            result = StepBust(control.state, control.rule.params, ticks, anchor)
            if result is None:
                continue
            lr, ud = result
            if control.rule.var_lr:
                self._outputs[control.rule.var_lr] = lr
            if control.rule.var_ud:
                self._outputs[control.rule.var_ud] = ud

        for control in self._chains:
            anchor = AnchorFor(anchors, control.rule.base_layer)
            if anchor is None:
                self._clear(control)
                control.state.last_anchor = None
                continue
            result = StepPend(control.state, control.rule.params, ticks, anchor)
            if result is None:
                continue
            tip, middle, ud = result
            names = (control.rule.var_lr, control.rule.var_lrm, control.rule.var_ud)
            for name, value in zip(names, (tip, middle, ud)):
                if name:
                    self._outputs[name] = value

    def _clear(self, control: BustControl | ChainControl) -> None:
        names = (
            (control.rule.var_lr, control.rule.var_ud)
            if isinstance(control, BustControl)
            else (control.rule.var_lr, control.rule.var_lrm, control.rule.var_ud)
        )
        for name in names:
            if name:
                self._outputs[name] = 0.0


def AnchorFor(
    anchors: Mapping[str, tuple[float, float, float]],
    label: str,
) -> tuple[float, float, float] | None:
    """读取当前帧可用的锚点；缺失的图层返回 None。"""
    if not label:
        return (0.0, 0.0, 0.0)
    value = anchors.get(label)
    if value is None:
        return None
    return float(value[0]), float(value[1]), float(value[2])
