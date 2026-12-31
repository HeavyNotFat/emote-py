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
    """按固定子步推进一条胸部弹簧规则并返回最后一步的 LR/UD 输出。"""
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

    :param state: 保存支点、质点位置、速度和静止垂向偏移的状态
    :param params: 拉回支点的弹簧系数、下向重力、阻尼和输出缩放
    :param ticks: 积分长度，单位为一个 60 Hz 步长
    :param anchor: 当前子步中由模型姿态决定的锚点
    :returns: 用模型参数单位表示的 LR 和 UD 值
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
