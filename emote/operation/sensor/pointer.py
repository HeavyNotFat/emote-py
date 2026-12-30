from __future__ import annotations

import math
from typing import Any

_EYE_LR = "face_eye_LR"
_EYE_UD = "face_eye_UD"
_HEAD_LR = "head_LR"
_HEAD_UD = "head_UD"
_HEAD_SLANT = "head_slant"
_BODY_LR = "body_LR"
_BODY_UD = "body_UD"
_BODY_SLANT = "body_slant"

_GAIN = {
    _EYE_LR: 12.0,
    _EYE_UD: 12.0,
    _HEAD_LR: 16.0,
    _HEAD_UD: 16.0,
    _HEAD_SLANT: 5.0,
    _BODY_LR: 6.0,
    _BODY_UD: 6.0,
    _BODY_SLANT: 2.5,
}
_TIME_CONSTANT = {
    _EYE_LR: 0.09, _EYE_UD: 0.09,
    _HEAD_LR: 0.18, _HEAD_UD: 0.18, _HEAD_SLANT: 0.18,
    _BODY_LR: 0.32, _BODY_UD: 0.32, _BODY_SLANT: 0.32,
}


def _smoothstep_weight(value: float, start: float, full: float) -> float:
    """在 start 到 full 之间平滑地把距离映射为 0..1 的权重。"""
    if value <= start:
        return 0.0
    if value >= full:
        return 1.0
    t = (value - start) / (full - start)
    return t * t * (3.0 - 2.0 * t)


class MouseFollowSystem:
    """把指针位置感知为视线、头部和身体朝向参数。

    指针使用视口的逻辑像素坐标，以视口中心加平移为原点。参数按视口半宽、
    半高归一化后乘以较小的幅度，并用指数平滑逐步接近目标，避免鼠标事件
    抖动带来突兀的跳变。
    """

    def __init__(self) -> None:
        """创建未启用、没有模型参数范围的指针跟随系统。"""
        self._enabled = False
        self._ranges: dict[str, tuple[float, float]] = {}
        self._pointer: tuple[float, float] | None = None
        self._origin = (0.0, 0.0)
        self._half_extents = (1.0, 1.0)
        self._targets: dict[str, float] = {}
        self._current: dict[str, float] = {}

    @property
    def enabled(self) -> bool:
        """返回指针跟随系统是否启用。"""
        return self._enabled

    @property
    def targets(self) -> dict[str, float]:
        """返回最近一次计算出的目标参数值。"""
        return self._targets

    def _reset(self, metadata: dict[str, Any] | None = None) -> None:
        """读取模型的视线、头部和身体参数范围并清空指针状态。

        :param metadata: PSB 的 metadata 字典；None 表示清空规则
        """
        ranges: dict[str, list[float]] = {}
        source = (metadata or {}).get("variableList") or []
        for value in source:
            if not isinstance(value, dict):
                continue
            label = value.get("label")
            if label not in _GAIN:
                continue
            frames = value.get("frameList") or []
            numbers = [
                float(frame["frame"])
                for frame in frames
                if isinstance(frame, dict) and frame.get("frame") is not None
            ]
            if not numbers:
                continue
            bounds = ranges.setdefault(label, [min(numbers), max(numbers)])
            bounds[0] = min(bounds[0], min(numbers))
            bounds[1] = max(bounds[1], max(numbers))

        self._ranges = {
            label: (min(values), max(values)) for label, values in ranges.items()
        }
        self._pointer = None
        self._targets = {}
        self._current = {}

    def _set_enabled(self, enabled: bool) -> bool:
        """打开或关闭指针跟随。

        启用时直接把当前值同步到已有目标；之后指针变化由 :meth:`Update` 平滑。

        :param enabled: 是否启用指针跟随
        :returns: 开关值是否发生变化
        """
        enabled = bool(enabled)
        if enabled == self._enabled:
            return False
        self._enabled = enabled
        if enabled:
            self._current = self._targets.copy()
        return True

    def _set_pointer(self, x: float, y: float) -> None:
        """设置视口内的指针位置；目标值会在 Update() 中平滑接近。

        :param x: 视口逻辑像素的 x 坐标
        :param y: 视口逻辑像素的 y 坐标
        """
        pointer = (float(x), float(y))
        if pointer != self._pointer:
            self._pointer = pointer
            self._update_targets()

    def _set_viewport(
        self, width: float, height: float, origin_x: float, origin_y: float
    ) -> None:
        """设置视口尺寸和视线原点。

        :param width: 视口逻辑宽度
        :param height: 视口逻辑高度
        :param origin_x: 视线中心的视口 x 坐标
        :param origin_y: 视线中心的视口 y 坐标
        """
        half_extents = (max(float(width) / 2.0, 1.0), max(float(height) / 2.0, 1.0))
        origin = (float(origin_x), float(origin_y))
        if (half_extents, origin) != (self._half_extents, self._origin):
            self._half_extents = half_extents
            self._origin = origin
            if self._pointer is not None:
                self._update_targets()

    def _update(self, seconds: float) -> bool:
        """按经过时间把当前参数平滑到目标值。

        :param seconds: 经过的秒数
        :returns: 当前参数是否仍在变化
        """
        if not self._enabled or self._pointer is None:
            return False
        dt = float(seconds)
        if dt <= 0.0:
            return False

        changed = False
        for label in self._ranges:
            target = self._targets.get(label, 0.0)
            current = self._current.get(label, 0.0)
            factor = 1.0 - math.exp(-dt / _TIME_CONSTANT[label])
            value = current + (target - current) * factor
            if abs(value - target) < 0.002:
                value = target
            if label not in self._current or abs(value - current) > 1e-9:
                changed = True
            self._current[label] = value
        return changed

    def _apply(self, parameters: dict[str, float]) -> None:
        """把平滑后的指针跟随值写入参数字典。

        :param parameters: 当前生效参数，会被原地修改
        """
        if self._enabled:
            parameters.update(self._current)

    Reset = _reset
    SetEnable = _set_enabled
    SetPointer = _set_pointer
    SetViewport = _set_viewport
    Update = _update
    Apply = _apply

    def _update_targets(self) -> None:
        """根据当前指针、视口范围和幅度设置重新计算目标值。"""
        self._targets = {}
        if self._pointer is None:
            return

        dx = self._pointer[0] - self._origin[0]
        dy = self._pointer[1] - self._origin[1]
        nx = min(1.0, max(-1.0, dx / self._half_extents[0]))
        ny = min(1.0, max(-1.0, dy / self._half_extents[1]))
        radius = math.hypot(nx, ny)
        head_weight = _smoothstep_weight(radius, 0.12, 0.45)
        body_weight = _smoothstep_weight(radius, 0.38, 0.85)

        self._write(_EYE_LR, _GAIN[_EYE_LR] * nx)
        self._write(_EYE_UD, _GAIN[_EYE_UD] * ny)
        self._write(_HEAD_LR, _GAIN[_HEAD_LR] * nx * head_weight)
        self._write(_HEAD_UD, _GAIN[_HEAD_UD] * ny * head_weight)
        self._write(_HEAD_SLANT, _GAIN[_HEAD_SLANT] * nx * head_weight)
        self._write(_BODY_LR, _GAIN[_BODY_LR] * nx * body_weight)
        self._write(_BODY_UD, _GAIN[_BODY_UD] * ny * body_weight)
        self._write(_BODY_SLANT, _GAIN[_BODY_SLANT] * nx * body_weight)

    def _write(self, label: str, value: float) -> None:
        """在参数存在且模型提供范围时写入一个裁剪后的目标值。"""
        bounds = self._ranges.get(label)
        if bounds is None:
            return
        self._targets[label] = min(max(value, bounds[0]), bounds[1])
