from __future__ import annotations

import math
from itertools import accumulate, islice
from typing import Any

from .types import (
    BustControl,
    BustParams,
    BustRule,
    BustState,
    ChainControl,
    ChainRule,
    PendParams,
    PendState,
)

_FALLBACK = (0.0, 0.0, 0.0)


def _name(value: Any) -> str | None:
    """返回非空字符串参数名，否则返回 None。"""
    return value if isinstance(value, str) and value else None


def _number(value: Any, default: float = 0.0) -> float:
    """读取有限数值，类型错误或非有限时回退到默认值。"""
    if value is None:
        return default
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return default
    return number if math.isfinite(number) else default


def _vec3(value: Any) -> tuple[float, float, float]:
    """读取 PSB 的 x/y/z 向量字段。"""
    if not isinstance(value, dict):
        return _FALLBACK
    return _number(value.get("x")), _number(value.get("y")), _number(value.get("z"))


def _numbers(value: Any) -> list[float]:
    """读取标量或数值数组，空值返回空列表。"""
    if isinstance(value, (list, tuple)):
        return [_number(item) for item in value]
    return [] if value is None else [_number(value)]


def _vectors(value: Any) -> list[tuple[float, float, float]]:
    """读取向量数组。"""
    if not isinstance(value, (list, tuple)):
        return []
    return [_vec3(item) for item in value]


def _fit(values: list[float], count: int) -> tuple[float, ...]:
    """截断或补齐逐段数值数组。"""
    del values[count:]
    values.extend([1.0] * (count - len(values)))
    return tuple(values)


def BuildControls(
    metadata: dict[str, Any] | None,
    depth: int | None = None,
) -> tuple[list[BustControl], list[ChainControl]]:
    """从 PSB 规则建立胸部、头发和配件的运行状态。

    :param metadata: PSB 模型元数据；``None`` 时不创建控制对象。
    :param depth: 每条链从根部保留的最大段数；使用正整数，``None`` 表示保留全部段。
    :returns: 依次为弹簧和摆锤链控制对象的列表，各控制对象有独立的初始状态。
    """
    source = metadata if isinstance(metadata, dict) else {}
    bust: list[BustControl] = []
    chains: list[ChainControl] = []

    entries = source.get("bustControl")
    if isinstance(entries, (list, tuple)):
        for entry in entries:
            if (spring := _parse_bust(entry, "bust")) is not None:
                bust.append(spring)
    for category in ("hair", "parts"):
        entries = source.get(f"{category}Control")
        if isinstance(entries, (list, tuple)):
            for entry in entries:
                if (chain := _parse_chain(entry, category, depth)) is not None:
                    chains.append(chain)

    # 扩展控制必须具备相同的锚点和物理字段，不能把眨眼、表情等其他规则当作链。
    known = {"bustControl", "hairControl", "partsControl"}
    for key, entries in source.items():
        if not isinstance(key, str) or key in known or not key.endswith("Control"):
            continue
        if not isinstance(entries, (list, tuple)):
            continue
        category = key[:-7].lower() or key.lower()
        for entry in entries:
            if not isinstance(entry, dict) or not entry.get("baseLayer"):
                continue
            if "length" in entry or "friction_x" in entry or "bend_spd" in entry:
                if (chain := _parse_chain(entry, category, depth)) is not None:
                    chains.append(chain)
            elif "spring" in entry:
                if (spring := _parse_bust(entry, category)) is not None:
                    bust.append(spring)
    return bust, chains


def _parse_bust(entry: Any, category: str) -> BustControl | None:
    if not isinstance(entry, dict) or not bool(entry.get("enabled", 1)):
        return None
    param = entry.get("param")
    if not isinstance(param, dict):
        return None
    state = BustState(
        list(_vec3(param.get("op"))),
        list(_vec3(param.get("p"))),
        list(_vec3(param.get("pv"))),
        _number(param.get("ofs")),
    )
    params = BustParams(
        gravity=_number(entry.get("gravity")),
        spring=_number(entry.get("spring")),
        friction=_number(entry.get("friction")),
        scale_x=_number(entry.get("scale_x"), 1.0),
        scale_y=_number(entry.get("scale_y"), 1.0),
    )
    rule = BustRule(
        category,
        str(entry.get("baseLayer") or ""),
        _name(entry.get("var_lr")),
        _name(entry.get("var_ud")),
        params,
    )
    return BustControl(rule, state)


def _parse_chain(entry: Any, category: str, depth: int | None) -> ChainControl | None:
    if not isinstance(entry, dict) or not bool(entry.get("enabled", 1)):
        return None
    param = entry.get("param")
    if not isinstance(param, dict):
        return None

    root = _vec3(param.get("op"))
    positions = _vectors(param.get("p"))
    lengths = _numbers(entry.get("length"))
    if not lengths:
        if rest_points := _vectors(param.get("bp")):
            lengths = _distances(rest_points, root)
        elif positions:
            lengths = _distances(positions, _FALLBACK)
        else:
            return None

    # 降低深度只截断动态节点，不删除输出通道。末端通道仍使用原模型的缩放系数。
    scale_x = _fit(_numbers(entry.get("scale_x")), len(lengths))
    scale_y = _fit(_numbers(entry.get("scale_y")), len(lengths))
    if depth is not None:
        del lengths[depth:]
    count = len(lengths)
    ofs = _number(param.get("ofs"))
    del positions[count:]
    if len(positions) < count:
        positions.extend((root[0], root[1] + height - ofs, root[2])
                         for height in islice(accumulate(lengths), len(positions), None))
    velocities = _vectors(param.get("pv"))[:count]
    velocities.extend([_FALLBACK] * (count - len(velocities)))

    state = PendState(
        [list(point) for point in positions],
        [list(point) for point in velocities],
        ofs,
        root_offset=list(root),
        bend_phase=_number(param.get("bendR")),
        bend_power=_number(param.get("bendS")),
    )
    params = PendParams(
        gravity=_number(entry.get("gravity")),
        friction_x=_number(entry.get("friction_x")),
        friction_y=_number(entry.get("friction_y")),
        b_rate=_number(entry.get("b_rate")),
        v_bound=_number(entry.get("v_bound")),
        bend_spd=_number(entry.get("bend_spd")),
        bend_vol=_number(entry.get("bend_vol")),
        lengths=tuple(lengths),
        scale_x=scale_x,
        scale_y=scale_y,
        ud_eft=max(0, min(count - 1, int(_number(entry.get("ud_eft"))))),
    )
    rule = ChainRule(
        category,
        str(entry.get("baseLayer") or ""),
        _name(entry.get("var_lr")),
        _name(entry.get("var_lrm")),
        _name(entry.get("var_ud")),
        params,
    )
    return ChainControl(rule, state)


def _distances(points: list[tuple[float, float, float]], origin: tuple[float, float, float]) -> list[float]:
    distances = []
    for point in points:
        distances.append(math.dist(point, origin))
        origin = point
    return distances
