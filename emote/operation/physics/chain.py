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

    if ticks <= 1.1920929e-7:
        return None

    result: tuple[float, float, float] | None = None
    for step, point in Substeps(ticks, state.last_anchor or anchor, anchor):
        result = StepPendOnce(state, params, step, point)
    state.last_anchor = anchor
    return result


def StepPendOnce(
    state: PendState,
    params: PendParams,
    ticks: float,
    anchor: tuple[float, float, float],
) -> tuple[float, float, float]:
    """执行一次链条积分，用双向长度约束求解后写出参数。

    原元数据中的 ``b_rate`` 与 ``v_bound`` 保留在参数对象中；新求解器用迭代
    长度约束替代原来的单向拉伸修正，由根节点固定和等质量分配隐式处理约束。
    """
    count = len(state.bob)
    if count == 0:
        return 0.0, 0.0, 0.0

    lengths = list(params.lengths[:count])
    if len(lengths) < count:
        lengths.extend([0.0] * (count - len(lengths)))

    root = [
        anchor[0] + state.root_offset[0],
        anchor[1] + state.root_offset[1] - state.ofs,
        anchor[2] + state.root_offset[2],
    ]
    step = max(0.0, float(ticks))
    if step > 0.0:
        previous = [point.copy() for point in state.bob]
        damp_x = math.exp(-max(0.0, params.friction_x) * step)
        damp_y = math.exp(-max(0.0, params.friction_y) * step)
        for index, point in enumerate(state.bob):
            velocity = state.vel[index]
            velocity[1] += params.gravity * step
            velocity[0] *= damp_x
            velocity[1] *= damp_y
            velocity[2] *= damp_x
            ClampSpeed(velocity)
            point[0] = previous[index][0] + velocity[0] * step
            point[1] = previous[index][1] + velocity[1] * step
            point[2] = previous[index][2] + velocity[2] * step

        SolveLengths(state.bob, root, lengths)

        inverse = 1.0 / step
        for index, point in enumerate(state.bob):
            velocity = state.vel[index]
            velocity[0] = (point[0] - previous[index][0]) * inverse
            velocity[1] = (point[1] - previous[index][1]) * inverse
            velocity[2] = (point[2] - previous[index][2]) * inverse
            ClampSpeed(velocity)
    else:
        SolveLengths(state.bob, root, lengths)

    rest_heights = []
    height = 0.0
    for length in lengths:
        height += length
        rest_heights.append(height)

    front = state.bob[0]
    back = state.bob[-1]
    vertical_index = max(0, min(count - 1, int(params.ud_eft)))
    vertical = state.bob[vertical_index]
    var_ud = Response(
        (vertical[1] - root[1] - rest_heights[vertical_index]) * params.scale_y[vertical_index]
    )
    bend = PendulumBend(state, params, step, var_ud)
    scale_front = params.scale_x[0]
    scale_back = params.scale_x[-1]
    middle = Response((front[0] - root[0]) * scale_front) + bend
    tip = Response((back[0] - root[0]) * scale_back) - bend
    outputs = (tip, middle, var_ud)
    if all(abs(value) <= 0.01 for value in outputs):
        return 0.0, 0.0, 0.0
    return outputs


def SolveLengths(
    points: list[list[float]],
    root: list[float],
    lengths: list[float],
) -> None:
    """用迭代位置约束保持每一段的长度，根节点固定。"""
    for _ in range(_CONSTRAINT_ITERATIONS):
        for index, length in enumerate(lengths):
            parent = root if index == 0 else points[index - 1]
            child = points[index]
            dx = child[0] - parent[0]
            dy = child[1] - parent[1]
            dz = child[2] - parent[2]
            distance = math.sqrt(dx * dx + dy * dy + dz * dz)
            if distance < _LENGTH_EPSILON:
                child[1] = parent[1] + length
                child[0] = parent[0]
                child[2] = parent[2]
                continue
            correction = (distance - length) / distance
            if index == 0:
                child[0] -= dx * correction
                child[1] -= dy * correction
                child[2] -= dz * correction
            else:
                child[0] -= dx * correction * 0.5
                child[1] -= dy * correction * 0.5
                child[2] -= dz * correction * 0.5
                parent[0] += dx * correction * 0.5
                parent[1] += dy * correction * 0.5
                parent[2] += dz * correction * 0.5


def PendulumBend(
    state: PendState,
    params: PendParams,
    ticks: float,
    vertical: float,
) -> float:
    """推进并返回摆锤的弯曲振荡偏移。"""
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
