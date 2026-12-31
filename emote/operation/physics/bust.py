from __future__ import annotations

from .solver import Integrate, Response, Substeps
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
        first = StepBustOnce(state, params, 0.0, anchor)
        state.last_anchor = anchor
        return first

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
    """执行一次胸部弹簧积分并写出平滑后的输出值。"""
    if state.controller_first_tick:
        state.root_delta = [state.root[0] - anchor[0], state.root[1] - anchor[1]]
        state.controller_first_tick = False
    else:
        state.root[0] = anchor[0] + state.root_delta[0]
        state.root[1] = anchor[1] + state.root_delta[1]

    if ticks > 0:
        force = [
            params.spring * (state.root[0] - state.bob[0]),
            params.spring * (state.root[1] - state.bob[1]) + params.gravity,
            params.spring * (state.root[2] - state.bob[2]),
        ]
        Integrate(
            state.bob,
            state.vel,
            force,
            params.friction,
            params.friction,
            ticks,
        )

    out_x = state.root[0] - state.bob[0]
    out_y = state.root[1] - state.bob[1]
    lr = Response(-out_x * params.scale_x)
    ud = Response((-out_y - state.ofs) * params.scale_y)
    return lr, ud
