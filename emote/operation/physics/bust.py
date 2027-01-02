from __future__ import annotations

import math

from .solver import ClampSpeed, Response, Substeps
from .types import BustParams, BustState


def StepBust(
    state: BustState,
    params: BustParams,
    ticks: float,
    anchor: tuple[float, float, float],
) -> tuple[float, float] | None:
    """在相邻模型姿态之间插值锚点，分步推进胸部弹簧。

    :param state: 就地更新的弹簧状态；首次调用只初始化锚点关联，不积分。
    :param params: 弹簧、重力、阻尼和输出缩放参数。
    :param ticks: 本次推进的有限时长，一个 tick 为 1/60 秒。
    :param anchor: 本次采样的模型空间锚点坐标。
    :returns: 初始姿态或最后一个子步的 LR、UD 参数值；后续调用未产生子步时为 ``None``。
    """
    if state.group_first_tick:
        state.group_first_tick = False
        state.last_anchor = anchor
        return StepBustOnce(state, params, 0.0, anchor)

    result: tuple[float, float] | None = None
    for step, point in Substeps(ticks, state.last_anchor or anchor, anchor):
        result = StepBustOnce(state, params, step, point)
    state.last_anchor = anchor
    return result


def StepBustOnce(
    state: BustState,
    params: BustParams,
    ticks: float,
    anchor: tuple[float, float, float],
) -> tuple[float, float]:
    """以运动锚点为弹簧支点，执行一次半隐式欧拉积分。

    :param state: 就地更新的弹簧状态，保存支点、质点位置、速度和静止垂向偏移。
    :param params: 弹簧系数、沿 y 轴的重力、阻尼和输出缩放参数。
    :param ticks: 以 1/60 秒为单位的积分时长；非正时只处理支点并计算输出。
    :param anchor: 当前子步中由模型姿态决定的模型空间锚点。
    :returns: 按模型参数单位表示的水平 LR 和垂直 UD 值。
    """
    root, bob, velocity = state.root, state.bob, state.vel
    if state.controller_first_tick:
        # PSB 质点在控制器局部空间；记录锚点的初始偏移，不把首次挂接当作位移。
        state.root_delta[:] = root[0] - anchor[0], root[1] - anchor[1]
        state.controller_first_tick = False
    else:
        root[0] = anchor[0] + state.root_delta[0]
        root[1] = anchor[1] + state.root_delta[1]

    if ticks > 0.0:
        # 先更新速度再推进位置；阻尼用指数衰减，拆分子步时不会改变其总衰减量。
        damping = math.exp(-max(0.0, params.friction) * ticks)
        spring = params.spring
        velocity[0] = (velocity[0] + spring * (root[0] - bob[0]) * ticks) * damping
        velocity[1] = (velocity[1] + (spring * (root[1] - bob[1]) + params.gravity) * ticks) * damping
        velocity[2] = (velocity[2] + spring * (root[2] - bob[2]) * ticks) * damping
        ClampSpeed(velocity)
        bob[0] += velocity[0] * ticks
        bob[1] += velocity[1] * ticks
        bob[2] += velocity[2] * ticks

    return Response((bob[0] - root[0]) * params.scale_x), Response((bob[1] - root[1] - state.ofs) * params.scale_y)
