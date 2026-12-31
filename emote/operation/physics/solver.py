from __future__ import annotations

import math
from collections.abc import Iterator

_EPSILON_TICKS = 1.1920929e-7
_MAX_SUBSTEP_TICKS = 1.0
_MAX_SPEED = 512.0
_ANGLE = math.pi / 80.0


def Response(displacement: float) -> float:
    """把物理位移压缩到 E-mote 的参数范围。"""
    return math.atan(1.15 * displacement * _ANGLE) / _ANGLE


def ClampSpeed(velocity: list[float]) -> None:
    """限制速度上限，避免大步长或突变锚点造成数值发散。"""
    speed = math.sqrt(velocity[0] ** 2 + velocity[1] ** 2 + velocity[2] ** 2)
    if speed > _MAX_SPEED:
        factor = _MAX_SPEED / speed
        velocity[0] *= factor
        velocity[1] *= factor
        velocity[2] *= factor


def Integrate(
    position: list[float],
    velocity: list[float],
    force: list[float],
    friction_x: float,
    friction_y: float,
    ticks: float,
) -> None:
    """执行半隐式欧拉积分，阻尼按时间指数衰减。"""
    velocity[0] += force[0] * ticks
    velocity[1] += force[1] * ticks
    velocity[2] += force[2] * ticks
    velocity[0] *= math.exp(-max(0.0, friction_x) * ticks)
    velocity[1] *= math.exp(-max(0.0, friction_y) * ticks)
    velocity[2] *= math.exp(-max(0.0, friction_x) * ticks)
    ClampSpeed(velocity)
    position[0] += velocity[0] * ticks
    position[1] += velocity[1] * ticks
    position[2] += velocity[2] * ticks


def Substeps(
    ticks: float,
    previous: tuple[float, float, float],
    anchor: tuple[float, float, float],
) -> Iterator[tuple[float, tuple[float, float, float]]]:
    """把一帧切成固定上限的子步，并在子步间插值锚点。"""
    elapsed = 0.0
    while ticks - _EPSILON_TICKS > elapsed:
        step = min(ticks - elapsed, _MAX_SUBSTEP_TICKS)
        elapsed += step
        ratio = min(1.0, max(0.0, elapsed / ticks))
        yield step, (
            previous[0] + (anchor[0] - previous[0]) * ratio,
            previous[1] + (anchor[1] - previous[1]) * ratio,
            previous[2] + (anchor[2] - previous[2]) * ratio,
        )
