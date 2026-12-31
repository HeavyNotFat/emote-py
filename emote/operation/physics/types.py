from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class BustParams:
    """胸部弹簧的一组参数。"""
    gravity: float
    spring: float
    friction: float
    scale_x: float
    scale_y: float


@dataclass
class BustState:
    """单个胸部弹簧的当前位置、速度和首次步进标志。"""
    root: list[float]
    bob: list[float]
    vel: list[float]
    ofs: float
    group_first_tick: bool = True
    controller_first_tick: bool = True
    root_delta: list[float] = field(default_factory=lambda: [0.0, 0.0])
    last_anchor: tuple[float, float, float] | None = None


@dataclass(frozen=True)
class PendParams:
    """一条头发或配饰摆锤链的物理参数。"""
    gravity: float
    friction_x: float
    friction_y: float
    b_rate: float
    v_bound: float
    bend_spd: float
    bend_vol: float
    lengths: tuple[float, ...]
    scale_x: tuple[float, ...]
    scale_y: tuple[float, ...]
    ud_eft: int


@dataclass
class PendState:
    """一条摆锤链的节点位置、速度、弯曲相位和首次步进标志。"""
    bob: list[list[float]]
    vel: list[list[float]]
    ofs: float
    first_tick: bool = True
    root_offset: list[float] = field(default_factory=lambda: [0.0, 0.0, 0.0])
    last_anchor: tuple[float, float, float] | None = None
    bend_phase: float = 0.0
    bend_power: float = 0.0


@dataclass(frozen=True)
class BustRule:
    """一条胸部物理控制规则。"""
    category: str
    base_layer: str
    var_lr: str | None
    var_ud: str | None
    params: BustParams


@dataclass(frozen=True)
class ChainRule:
    """一条头发或配件物理控制规则。"""
    category: str
    base_layer: str
    var_lr: str | None
    var_lrm: str | None
    var_ud: str | None
    params: PendParams


@dataclass
class BustControl:
    """胸部规则及其运行时状态。"""
    rule: BustRule
    state: BustState


@dataclass
class ChainControl:
    """链条规则及其运行时状态。"""
    rule: ChainRule
    state: PendState
