from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class BustParams:
    """胸部弹簧参数，以 60 Hz 步长为时间基准。

    :param gravity: 沿 y 轴施加的重力加速度（模型空间单位/tick²）。
    :param spring: 决定单位位移产生多少恢复加速度的弹簧系数。
    :param friction: 每 tick 的速度阻尼系数；负值按零处理。
    :param scale_x: 水平位移转换为 LR 参数前使用的缩放系数。
    :param scale_y: 扣除静止偏移后的垂向位移转换为 UD 参数前使用的缩放系数。
    """

    gravity: float
    spring: float
    friction: float
    scale_x: float
    scale_y: float


@dataclass
class BustState:
    """单个胸部弹簧的可变模拟状态。

    :param root: 弹簧支点的模型空间 x、y、z 坐标。
    :param bob: 弹簧质点的模型空间 x、y、z 坐标。
    :param vel: 质点的三分量速度（模型空间单位/tick）。
    :param ofs: 静止姿态下质点相对于支点的垂向偏移（模型空间单位）。
    :param group_first_tick: 是否尚未初始化用于子步插值的锚点。
    :param controller_first_tick: 是否仍需记录支点相对于锚点的初始偏移。
    :param root_delta: 初次挂接时记录的支点相对于锚点的 x、y 偏移。
    :param last_anchor: 上一次采样的模型空间锚点；未记录或锚点失效时为 ``None``。
    """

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
    """摆锤链的 PSB 参数，以 60 Hz 步长为时间基准。

    :param gravity: 沿 y 轴施加的重力加速度（模型空间单位/tick²）。
    :param friction_x: 每 tick 施加于 x、z 分量的阻尼系数；负值按零处理。
    :param friction_y: 每 tick 施加于 y 分量的阻尼系数；负值按零处理。
    :param b_rate: 为旧构造接口保留的拉伸修正参数，当前求解不使用。
    :param v_bound: 为旧构造接口保留的约束参数，当前求解不使用。
    :param bend_spd: 附加弯曲的相位速度（弧度/tick）；零表示不产生附加弯曲。
    :param bend_vol: 附加弯曲对水平输出的振幅，单位为模型参数值。
    :param lengths: 从固定根到链梢排列的目标段长（模型空间单位）。
    :param scale_x: 水平位移缩放系数，首项用于近根输出，末项用于梢端输出。
    :param scale_y: 按可动节点排列的垂向位移缩放系数。
    :param ud_eft: 用于垂向输出的可动节点索引，从零开始，超界时选最近的有效节点。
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
    """摆锤链的可变状态；节点和速度均不含固定根。

    :param bob: 从根到梢排列的可动节点 x、y、z 坐标；首次挂接后为模型空间坐标。
    :param vel: 按同样顺序排列的三分量速度（模型空间单位/tick）。
    :param ofs: 从固定根的 y 坐标中扣除的静止垂向补偿（模型空间单位）。
    :param first_tick: 是否仍需将初始节点坐标挂接到锚点。
    :param root_offset: 固定根相对于图层锚点的模型空间 x、y、z 偏移，未扣除垂向补偿。
    :param last_anchor: 上一次步进所用的模型空间锚点，未记录或锚点失效时为 ``None``。
    :param bend_phase: 附加弯曲的当前相位（弧度）。
    :param bend_power: 附加弯曲的归一化强度，0 表示无附加弯曲。
    :ivar previous: 积分前的节点坐标缓冲区，用于约束修正后重建速度。
    """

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
    """将胸部弹簧模拟结果绑定到模型参数。

    :param category: 物理规则的类别名，用于归组输出。
    :param base_layer: 提供运动锚点的图层标签；空字符串表示以模型空间原点为锚点。
    :param var_lr: 写入水平输出的参数标签；``None`` 表示不写该通道。
    :param var_ud: 写入垂向输出的参数标签；``None`` 表示不写该通道。
    :param params: 此规则使用的胸部弹簧参数。
    """

    category: str
    base_layer: str
    var_lr: str | None
    var_ud: str | None
    params: BustParams


@dataclass(frozen=True)
class ChainRule:
    """将头发或配件的摆锤链模拟结果绑定到模型参数。

    :param category: 物理规则的类别名，用于归组输出。
    :param base_layer: 提供运动锚点的图层标签；空字符串表示以模型空间原点为锚点。
    :param var_lr: 写入链梢水平输出的参数标签；``None`` 表示不写该通道。
    :param var_lrm: 写入近根水平输出的参数标签；``None`` 表示不写该通道。
    :param var_ud: 写入选定节点垂向输出的参数标签；``None`` 表示不写该通道。
    :param params: 此规则使用的摆锤链参数。
    """

    category: str
    base_layer: str
    var_lr: str | None
    var_lrm: str | None
    var_ud: str | None
    params: PendParams


@dataclass
class BustControl:
    """一条可独立推进的胸部弹簧控制。

    :param rule: 绑定锚点和输出通道的胸部物理规则。
    :param state: 随步进就地更新的弹簧状态。
    """

    rule: BustRule
    state: BustState


@dataclass
class ChainControl:
    """一条可独立推进的摆锤链控制。

    :param rule: 绑定锚点和输出通道的链条规则。
    :param state: 随步进就地更新的链条状态。
    """

    rule: ChainRule
    state: PendState
