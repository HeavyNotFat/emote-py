from __future__ import annotations

import math
from collections.abc import Iterator

_EPSILON_TICKS = 1.1920929e-7
_MAX_SPEED = 512.0
_ANGLE = math.pi / 80.0


def Response(displacement: float) -> float:
    """用软饱和映射位移，避免大位移突然截断。

    :param displacement: 应用规则缩放后的模型空间位移。
    :returns: E-mote 参数单位的响应，在两端渐近 -40 和 40。
    """
    return math.atan(1.15 * displacement * _ANGLE) / _ANGLE


def ClampSpeed(velocity: list[float]) -> None:
    """限制速度模长，防止锚点突变导致摆动失控。

    :param velocity: 可就地缩放的三分量速度；速度上限为每个 60 Hz 步长 512 个模型空间单位。
    :raises ValueError: 速度分量数不是 3。
    """
    x, y, z = velocity
    speed_squared = x * x + y * y + z * z
    if speed_squared > _MAX_SPEED * _MAX_SPEED:
        factor = _MAX_SPEED / math.sqrt(speed_squared)
        velocity[0] *= factor
        velocity[1] *= factor
        velocity[2] *= factor


def Substeps(
    ticks: float,
    previous: tuple[float, float, float],
    anchor: tuple[float, float, float],
) -> Iterator[tuple[float, tuple[float, float, float]]]:
    """以一个 PSB tick 为积分上限，在前后两个模型姿态间移动锚点。

    :param ticks: 待推进的有限时长；一个 tick 为 1/60 秒，不超过积分容差时不产生子步。
    :param previous: 上次有效锚点的模型空间坐标。
    :param anchor: 本次采样锚点的模型空间坐标。
    :returns: 依次给出子步时长和该子步结束时插值锚点的迭代器。
    """
    if ticks <= 1.0:
        if ticks > _EPSILON_TICKS:
            yield ticks, anchor
        return

    dx, dy, dz = anchor[0] - previous[0], anchor[1] - previous[1], anchor[2] - previous[2]
    elapsed = 0.0
    while ticks - _EPSILON_TICKS > elapsed:
        step = min(ticks - elapsed, 1.0)
        elapsed += step
        if elapsed >= ticks:
            yield step, anchor
            return
        ratio = elapsed / ticks
        yield step, (
            previous[0] + dx * ratio,
            previous[1] + dy * ratio,
            previous[2] + dz * ratio,
        )
