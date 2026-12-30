from __future__ import annotations

import math
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from typing import Any

_EPSILON_TICKS = 1.1920929e-7
_MAX_SUBSTEP_TICKS = 1.1
_PEND_BEND_POWER_STEP = 0.03125
_PEND_BEND_TRIGGER_VALUE = 28.0


def _number(value: Any, default: float = 0.0) -> float:
    """读取数值字段，缺失时返回默认值。"""
    return default if value is None else float(value)


def _vec3(value: Any, fallback: tuple[float, float, float] = (0.0, 0.0, 0.0)) -> tuple[float, float, float]:
    """读取 PSB 的 x/y/z 向量字段。"""
    if not isinstance(value, dict):
        return fallback
    return (
        _number(value.get("x"), fallback[0]),
        _number(value.get("y"), fallback[1]),
        _number(value.get("z"), fallback[2]),
    )


def _pair(value: Any, fallback: tuple[float, float]) -> tuple[float, float]:
    """读取 PSB 的两元素数值数组。"""
    if not isinstance(value, (list, tuple)) or len(value) < 2:
        return fallback
    return float(value[0]), float(value[1])


def _vector_list(value: Any, fallback: list[list[float]]) -> list[list[float]]:
    """读取两段物理控制点的 x/y/z 列表。"""
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        return [item.copy() for item in fallback]
    result: list[list[float]] = []
    for item, initial in zip(value, fallback):
        vx, vy, vz = _vec3(item, (initial[0], initial[1], initial[2]))
        result.append([vx, vy, vz])
    return result


def _output_response(value: float) -> float:
    """把物理偏移压缩到 E-mote 的输出范围。"""
    scale = math.pi / 80.0
    return math.atan(1.15 * value * scale) / scale


def _substeps(ticks: float, previous: tuple[float, float, float], anchor: tuple[float, float, float]) -> Iterator[tuple[float, tuple[float, float, float]]]:
    elapsed = 0.0
    while ticks - _EPSILON_TICKS > elapsed:
        step = min(ticks - elapsed, _MAX_SUBSTEP_TICKS)
        elapsed += step
        ratio = min(1.0, max(0.0, elapsed / ticks))
        # 跨多个子步时，锚点沿上一帧到当前帧的位置逐步移动。
        yield step, (
            previous[0] + (anchor[0] - previous[0]) * ratio,
            previous[1] + (anchor[1] - previous[1]) * ratio,
            previous[2] + (anchor[2] - previous[2]) * ratio,
        )


def _length3(value: tuple[float, float, float]) -> float:
    """返回三维向量的长度。"""
    return math.sqrt(value[0] * value[0] + value[1] * value[1] + value[2] * value[2])


@dataclass(frozen=True)
class _BustParams:
    """胸部弹簧的一组参数。"""
    gravity: float
    spring: float
    friction: float
    scale_x: float
    scale_y: float


@dataclass(frozen=True)
class _PendParams:
    """头发和配件两段摆锤的一组参数。"""
    gravity: float
    friction_x: float
    friction_y: float
    b_rate: float
    v_bound: float
    bend_spd: float
    bend_vol: float
    lengths: tuple[float, float]
    scale_x: tuple[float, float]
    scale_y: tuple[float, float]
    ud_eft: int


@dataclass
class _BustState:
    """单个胸部弹簧的当前位置、速度和首次步进标志。"""
    root: list[float]
    bob: list[float]
    vel: list[float]
    ofs: float
    group_first_tick: bool = True
    controller_first_tick: bool = True
    root_delta: list[float] = field(default_factory=lambda: [0.0, 0.0])
    last_anchor: tuple[float, float, float] | None = None


@dataclass
class _PendState:
    """单个两段摆锤的当前位置、速度、弯曲相位和首次步进标志。"""
    bob: list[list[float]]
    vel: list[list[float]]
    ofs: float
    first_tick: bool = True
    root_offset: list[float] = field(default_factory=lambda: [0.0, 0.0, 0.0])
    last_anchor: tuple[float, float, float] | None = None
    bend_phase: float = 0.0
    bend_power: float = 0.0


@dataclass
class _BustControl:
    """一条胸部物理控制规则及其运行状态。"""
    base_layer: str
    var_lr: str | None
    var_ud: str | None
    params: _BustParams
    state: _BustState


@dataclass
class _PendControl:
    """一条头发或配件物理控制规则及其运行状态。"""
    base_layer: str
    var_lr: str | None
    var_lrm: str | None
    var_ud: str | None
    params: _PendParams
    state: _PendState


class PhysicsSystem:
    """E-mote 的胸部、头发和配件摆动模拟。

    调用方用当前姿态获取锚点，再通过 :meth:`Update` 更新 :attr:`outputs`。
    """

    def __init__(self) -> None:
        """创建未启用且未加载物理规则的物理系统。"""
        self._enabled = False
        self._metadata: dict[str, Any] = {}
        self._bust: list[_BustControl] = []
        self._pend: list[_PendControl] = []
        self._outputs: dict[str, float] = {}
        self._primed = False

    @property
    def enabled(self) -> bool:
        """返回物理系统是否启用。"""
        return self._enabled

    @property
    def outputs(self) -> dict[str, float]:
        """返回最近一次物理步进写出的参数字典。"""
        return self._outputs

    @property
    def anchor_labels(self) -> set[str]:
        """返回需要从图层求值中采集位置的 baseLayer 名称。"""
        labels = {control.base_layer for control in self._bust if control.base_layer}
        labels.update(control.base_layer for control in self._pend if control.base_layer)
        return labels

    def _reset(self, metadata: dict[str, Any] | None = None) -> None:
        """重新读取模型物理配置并重置所有弹簧状态。

        :param metadata: PSB 的 metadata 字典；None 表示清空规则
        """
        self._metadata = metadata if isinstance(metadata, dict) else {}
        self._reload()

    def _set_enabled(self, enabled: bool) -> bool:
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

    def _update(self, seconds: float, anchors: Mapping[str, tuple[float, float, float]]) -> None:
        """按经过时间推进物理模拟并更新输出参数。

        :param seconds: 经过的秒数，内部按 60 Hz 的 tick 进行固定子步进
        :param anchors: 物理 baseLayer 名称到当前图层 (x, y, z) 位置的映射
        """
        if not self._enabled:
            return

        ticks = max(0.0, float(seconds)) * 60.0
        if not self._primed:
            self._step_all(0.0, anchors)
            self._primed = True
        if ticks > _EPSILON_TICKS:
            self._step_all(ticks, anchors)

    Reset = _reset
    SetEnable = _set_enabled
    Update = _update

    def _reload(self) -> None:
        """从 metadata 重新建立所有控制规则和初始状态。"""
        self._bust = []
        self._pend = []
        self._outputs = {}
        self._primed = False
        metadata = self._metadata

        for value in metadata.get("bustControl") or []:
            if not isinstance(value, dict) or not bool(value.get("enabled", 1)):
                continue
            raw_param = value.get("param")
            param = raw_param if isinstance(raw_param, dict) else {}
            root = _vec3(param.get("op"))
            bob = _vec3(param.get("p"))
            vel = _vec3(param.get("pv"))
            state = _BustState(list(root), list(bob), list(vel), _number(param.get("ofs")))
            params = _BustParams(
                gravity=_number(value.get("gravity")),
                spring=_number(value.get("spring")),
                friction=_number(value.get("friction")),
                scale_x=_number(value.get("scale_x"), 1.0),
                scale_y=_number(value.get("scale_y"), 1.0),
            )
            self._bust.append(_BustControl(
                str(value.get("baseLayer") or ""),
                _name(value.get("var_lr")),
                _name(value.get("var_ud")),
                params,
                state,
            ))

        for key in ("hairControl", "partsControl"):
            for value in metadata.get(key) or []:
                if not isinstance(value, dict) or not bool(value.get("enabled", 1)):
                    continue
                raw_param = value.get("param")
                param = raw_param if isinstance(raw_param, dict) else {}
                lengths = _pair(value.get("length"), (0.0, 0.0))
                root = _vec3(param.get("op"))
                rest0 = [root[0], root[1] + lengths[0], root[2]]
                rest1 = [rest0[0], rest0[1] + lengths[1], rest0[2]]
                pend_state = _PendState(
                    bob=_vector_list(param.get("p"), [rest0, rest1]),
                    vel=_vector_list(param.get("pv"), [[0.0, 0.0, 0.0], [0.0, 0.0, 0.0]]),
                    ofs=_number(param.get("ofs")),
                    root_offset=list(root),
                    bend_phase=_number(param.get("bendR")),
                    bend_power=_number(param.get("bendS")),
                )
                pend_params = _PendParams(
                    gravity=_number(value.get("gravity")),
                    friction_x=_number(value.get("friction_x")),
                    friction_y=_number(value.get("friction_y")),
                    b_rate=_number(value.get("b_rate")),
                    v_bound=_number(value.get("v_bound")),
                    bend_spd=_number(value.get("bend_spd")),
                    bend_vol=_number(value.get("bend_vol")),
                    lengths=lengths,
                    scale_x=_pair(value.get("scale_x"), (1.0, 1.0)),
                    scale_y=_pair(value.get("scale_y"), (1.0, 1.0)),
                    ud_eft=max(0, min(1, int(_number(value.get("ud_eft"))))),
                )
                self._pend.append(_PendControl(
                    str(value.get("baseLayer") or ""),
                    _name(value.get("var_lr")),
                    _name(value.get("var_lrm")),
                    _name(value.get("var_ud")),
                    pend_params,
                    pend_state,
                ))

    def _step_all(
        self,
        ticks: float,
        anchors: Mapping[str, tuple[float, float, float]],
    ) -> None:
        """对所有已启用的控制规则执行一次固定子步进。"""
        for bust_control in self._bust:
            anchor = _anchor_for(anchors, bust_control.base_layer)
            bust_result = _step_bust(bust_control.state, bust_control.params, ticks, anchor)
            if bust_result is None:
                continue
            lr, ud = bust_result
            if bust_control.var_lr:
                self._outputs[bust_control.var_lr] = lr
            if bust_control.var_ud:
                self._outputs[bust_control.var_ud] = ud

        for pend_control in self._pend:
            anchor = _anchor_for(anchors, pend_control.base_layer)
            pend_result = _step_pend(pend_control.state, pend_control.params, ticks, anchor)
            if pend_result is None:
                continue
            names = (pend_control.var_lr, pend_control.var_lrm, pend_control.var_ud)
            for name, value in zip(names, pend_result):
                if name:
                    self._outputs[name] = value


def _name(value: Any) -> str | None:
    """把可选参数名规范为字符串或 None。"""
    return str(value) if isinstance(value, str) and value else None


def _anchor_for(
    anchors: Mapping[str, tuple[float, float, float]], label: str
) -> tuple[float, float, float]:
    """读取 baseLayer 锚点，缺失时使用与参考运行时相同的原点。"""
    if not label:
        return (0.0, 0.0, 0.0)
    value = anchors.get(label)
    if value is None:
        return (0.0, 0.0, 0.0)
    return float(value[0]), float(value[1]), float(value[2])


def _step_bust(
    state: _BustState,
    params: _BustParams,
    ticks: float,
    anchor: tuple[float, float, float],
) -> tuple[float, float] | None:
    """按固定子步进推进一条胸部弹簧规则并返回最后一步的 LR/UD 输出。"""
    if state.group_first_tick:
        state.group_first_tick = False
        first_result = _step_bust_once(state, params, 0.0, anchor)
        state.last_anchor = anchor
        return first_result

    result: tuple[float, float] | None = None
    for step, point in _substeps(ticks, state.last_anchor or anchor, anchor):
        result = _step_bust_once(state, params, step, point)
    state.last_anchor = anchor
    return result


def _step_bust_once(
    state: _BustState,
    params: _BustParams,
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

    for index in range(3):
        displacement = state.root[index] - state.bob[index]
        state.vel[index] += params.spring * ticks * displacement
    state.vel[1] += params.gravity * ticks

    damp = 1.0 - params.friction * ticks
    for index in range(3):
        state.vel[index] *= damp
        state.bob[index] += ticks * state.vel[index]

    out_x = state.root[0] - state.bob[0]
    out_y = state.root[1] - state.bob[1]
    lr = _output_response(-out_x * params.scale_x)
    ud = _output_response((-out_y - state.ofs) * params.scale_y)
    return lr, ud


def _step_pend(
    state: _PendState,
    params: _PendParams,
    ticks: float,
    anchor: tuple[float, float, float],
) -> tuple[float, float, float] | None:
    """按固定子步进推进一条摆锤规则并返回最后一步的 LR、LRM、UD 输出。"""
    if state.first_tick:
        for bob in state.bob:
            bob[0] += anchor[0]
            bob[1] += anchor[1]
            bob[2] += anchor[2]
        state.last_anchor = anchor
        state.first_tick = False
        return _step_pend_once(state, params, 0.0, anchor)

    if ticks <= _EPSILON_TICKS:
        return None

    result: tuple[float, float, float] | None = None
    for step, point in _substeps(ticks, state.last_anchor or anchor, anchor):
        result = _step_pend_once(state, params, step, point)
    state.last_anchor = anchor
    return result


def _step_pend_once(
    state: _PendState,
    params: _PendParams,
    ticks: float,
    anchor: tuple[float, float, float],
) -> tuple[float, float, float]:
    """执行一次两段摆锤积分并应用弯曲与静默门限。"""
    root = [
        anchor[0] + state.root_offset[0],
        anchor[1] + state.root_offset[1],
        anchor[2] + state.root_offset[2],
    ]
    rest0 = [root[0], root[1] + params.lengths[0], root[2]]
    rest1 = [rest0[0], rest0[1] + params.lengths[1], rest0[2]]
    rest = (rest0, rest1)

    for index in range(2):
        hinge = root if index == 0 else state.bob[0]
        b = state.bob[index]
        hinge_to_bob = (b[0] - hinge[0], b[1] - hinge[1], b[2] - hinge[2])
        distance = _length3(hinge_to_bob)
        segment_length = max(params.lengths[index], 0.0)

        if distance > segment_length and distance > 0.015625:
            inward = (
                -hinge_to_bob[0] / distance,
                -hinge_to_bob[1] / distance,
                -hinge_to_bob[2] / distance,
            )
            excess = distance - segment_length
            if index == 0:
                for axis in range(3):
                    state.vel[index][axis] += inward[axis] * excess * params.b_rate * ticks
            else:
                for axis in range(3):
                    b[axis] += inward[axis] * excess
                radial_velocity = (
                    state.vel[index][0] * inward[0]
                    + state.vel[index][1] * inward[1]
                    + state.vel[index][2] * inward[2]
                )
                for axis in range(3):
                    state.vel[index][axis] += (
                        inward[axis] * (-radial_velocity * params.v_bound * ticks)
                    )

        state.vel[index][1] += params.gravity * ticks
        state.vel[index][0] -= state.vel[index][0] * params.friction_x * ticks
        state.vel[index][1] -= state.vel[index][1] * params.friction_y * ticks
        for axis in range(3):
            state.bob[index][axis] += state.vel[index][axis] * ticks

    d0 = (rest[0][0] - state.bob[0][0], rest[0][1] - state.bob[0][1], rest[0][2] - state.bob[0][2])
    d1 = (rest[1][0] - state.bob[1][0], rest[1][1] - state.bob[1][1], rest[1][2] - state.bob[1][2])
    ud_displacement = d0[1] if params.ud_eft == 0 else d1[1]
    var_ud = _output_response(
        (state.ofs - ud_displacement) * params.scale_y[params.ud_eft]
    )
    bend = _pendulum_bend(state, params.bend_spd, params.bend_vol, ticks, var_ud)
    tip = _output_response(-d1[0] * params.scale_x[1]) + bend
    middle = _output_response(-d0[0] * params.scale_x[0]) - bend
    outputs = (tip, middle, var_ud)
    if all(abs(value) <= 0.01 for value in outputs):
        return 0.0, 0.0, 0.0
    return outputs


def _pendulum_bend(
    state: _PendState,
    bend_spd: float,
    bend_vol: float,
    ticks: float,
    vertical: float,
) -> float:
    """推进并返回摆锤的弯曲振荡偏移。"""
    if bend_spd == 0.0 or bend_vol == 0.0:
        return 0.0
    if abs(vertical) <= _PEND_BEND_TRIGGER_VALUE:
        state.bend_power = max(0.0, state.bend_power - _PEND_BEND_POWER_STEP * ticks)
    else:
        state.bend_power = min(1.0, state.bend_power + _PEND_BEND_POWER_STEP * ticks)
    state.bend_phase = (
        state.bend_phase + bend_spd * state.bend_power * ticks
    ) % math.tau
    return math.sin(state.bend_phase) * state.bend_power * bend_vol
