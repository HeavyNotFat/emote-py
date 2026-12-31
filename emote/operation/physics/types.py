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
    """摆锤链的 PSB 参数：长度为模型空间单位，阻尼以 60 Hz tick 为基准。

    ``ud_eft`` 指定用于垂向输出的节点。``b_rate`` 和 ``v_bound`` 保留旧构造接口，
    当前的位置约束求解器不再使用这两个拉伸修正系数。
    """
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
    """从根到梢排列的可动节点。固定根不占用 ``bob`` 或 ``vel`` 的条目。"""
    bob: list[list[float]]
    vel: list[list[float]]
    ofs: float
    first_tick: bool = True
    root_offset: list[float] = field(default_factory=lambda: [0.0, 0.0, 0.0])
    last_anchor: tuple[float, float, float] | None = None
    bend_phase: float = 0.0
    bend_power: float = 0.0
    # 用于约束投影后重建速度，复用存储而不是每个子步为各节点创建新列表。
    previous: list[list[float]] = field(default_factory=list, init=False, repr=False, compare=False)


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
