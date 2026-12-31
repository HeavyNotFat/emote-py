from __future__ import annotations

import math

from .solver import ClampSpeed, Response, Substeps
from .types import PendParams, PendState

_CONSTRAINT_ITERATIONS = 6
_LENGTH_EPSILON = 1e-9
_PEND_BEND_POWER_STEP = 0.03125
_PEND_BEND_TRIGGER_VALUE = 28.0


def StepPend(
    state: PendState,
    params: PendParams,
    ticks: float,
    anchor: tuple[float, float, float],
) -> tuple[float, float, float] | None:
    """按固定子步推进一条链条规则并返回最后一步的 LR、LRM、UD 输出。"""
    if state.first_tick:
        for bob in state.bob:
            bob[0] += anchor[0]
            bob[1] += anchor[1]
            bob[2] += anchor[2]
        state.last_anchor = anchor
        state.first_tick = False
        return StepPendOnce(state, params, 0.0, anchor)

    result: tuple[float, float, float] | None = None
    for step, point in Substeps(ticks, state.last_anchor or anchor, anchor):
        result = StepPendOnce(state, params, step, point)
    if result is not None:
        state.last_anchor = anchor
    return result


def StepPendOnce(
    state: PendState,
    params: PendParams,
    ticks: float,
    anchor: tuple[float, float, float],
) -> tuple[float, float, float]:
    """预测节点位置、投影长度约束，再由校正后的位置重建速度。

    :param state: 按根到梢排列的模型空间节点与速度
    :param params: 逐段长度、输出缩放、重力、阻尼及弯曲参数
    :param ticks: 子步长度；0 只投影初始姿态并读取输出
    :param anchor: 当前子步的固定锚点
    :returns: 末端 LR、近根 LRM、选定节点 UD
    """
    points = state.bob
    if not points:
        return 0.0, 0.0, 0.0

    lengths = params.lengths
    if len(lengths) != len(points):
        lengths = tuple(lengths[:len(points)]) + (0.0,) * max(0, len(points) - len(lengths))

    # ofs 来自 PSB 的静止垂向补偿，折入根位置后仍可用段长作为约束的静止长度。
    root = [
        anchor[0] + state.root_offset[0],
        anchor[1] + state.root_offset[1] - state.ofs,
        anchor[2] + state.root_offset[2],
    ]
    ticks = max(0.0, ticks)
    if ticks:
        if len(state.previous) != len(points):
            state.previous = [[0.0, 0.0, 0.0] for _ in points]
        damp_x = math.exp(-max(0.0, params.friction_x) * ticks)
        damp_y = math.exp(-max(0.0, params.friction_y) * ticks)
        gravity = params.gravity * ticks
        for point, velocity, previous in zip(points, state.vel, state.previous):
            previous[:] = point
            velocity[1] += gravity
            velocity[0] *= damp_x
            velocity[1] *= damp_y
            velocity[2] *= damp_x
            ClampSpeed(velocity)
            point[0] += velocity[0] * ticks
            point[1] += velocity[1] * ticks
            point[2] += velocity[2] * ticks

    SolveLengths(points, root, lengths)

    if ticks:
        # 约束修正改变了位置，也必须反馈到速度；否则下一步会再次预测到错误一侧。
        inverse = 1.0 / ticks
        for point, velocity, previous in zip(points, state.vel, state.previous):
            velocity[0] = (point[0] - previous[0]) * inverse
            velocity[1] = (point[1] - previous[1]) * inverse
            velocity[2] = (point[2] - previous[2]) * inverse
            ClampSpeed(velocity)

    vertical_index = max(0, min(len(points) - 1, int(params.ud_eft)))
    var_ud = Response(
        (points[vertical_index][1] - root[1] - sum(lengths[:vertical_index + 1])) * params.scale_y[vertical_index]
    )
    bend = _pendulum_bend(state, params, ticks, var_ud)
    middle = Response((points[0][0] - root[0]) * params.scale_x[0]) + bend
    tip = Response((points[-1][0] - root[0]) * params.scale_x[-1]) - bend
    if abs(tip) <= 0.01 and abs(middle) <= 0.01 and abs(var_ud) <= 0.01:
        return 0.0, 0.0, 0.0
    return tip, middle, var_ud


def SolveLengths(
    points: list[list[float]],
    root: list[float],
    lengths: tuple[float, ...],
) -> None:
    """就地迭代位置约束，既修正拉长也修正压短。

    根节点的逆质量为 0，因此根段的误差全由子节点修正；其余两端质量相同，
    各承担一半。沿链就地投影会影响邻段长度，所以要迭代，而不是只做一次。
    """
    for _ in range(_CONSTRAINT_ITERATIONS):
        parent = root
        for child, length in zip(points, lengths):
            dx = child[0] - parent[0]
            dy = child[1] - parent[1]
            dz = child[2] - parent[2]
            distance = math.sqrt(dx * dx + dy * dy + dz * dz)
            if distance < _LENGTH_EPSILON:
                # 重合节点没有可用的约束方向，沿重力方向拉开，避免除零。
                child[:] = parent[0], parent[1] + length, parent[2]
            else:
                correction = (distance - length) / distance
                if parent is not root:
                    correction *= 0.5
                dx *= correction
                dy *= correction
                dz *= correction
                child[0] -= dx
                child[1] -= dy
                child[2] -= dz
                if parent is not root:
                    parent[0] += dx
                    parent[1] += dy
                    parent[2] += dz
            parent = child


def _pendulum_bend(
    state: PendState,
    params: PendParams,
    ticks: float,
    vertical: float,
) -> float:
    """根据垂向冲击激发附加弯曲，并让振幅在平静时衰减至零。"""
    if params.bend_spd == 0.0 or params.bend_vol == 0.0:
        return 0.0
    if abs(vertical) <= _PEND_BEND_TRIGGER_VALUE:
        state.bend_power = max(0.0, state.bend_power - _PEND_BEND_POWER_STEP * ticks)
    else:
        state.bend_power = min(1.0, state.bend_power + _PEND_BEND_POWER_STEP * ticks)
    state.bend_phase = (
        state.bend_phase + params.bend_spd * state.bend_power * ticks
    ) % math.tau
    return math.sin(state.bend_phase) * state.bend_power * params.bend_vol
