from __future__ import annotations

import math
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


def Name(value: Any) -> str | None:
    """返回非空字符串参数名，否则返回 None。"""
    return value if isinstance(value, str) and value else None


def Number(value: Any, default: float = 0.0) -> float:
    """读取有限数值，类型错误或非有限时回退到默认值。"""
    if value is None:
        return default
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return default
    return number if math.isfinite(number) else default


def Vec3(value: Any, fallback: tuple[float, float, float] = _FALLBACK) -> tuple[float, float, float]:
    """读取 PSB 的 x/y/z 向量字段。"""
    if not isinstance(value, dict):
        return fallback
    return (
        Number(value.get("x"), fallback[0]),
        Number(value.get("y"), fallback[1]),
        Number(value.get("z"), fallback[2]),
    )


def Numbers(value: Any) -> list[float]:
    """读取标量或数值数组，空值返回空列表。"""
    if isinstance(value, (list, tuple)):
        return [Number(item) for item in value]
    if value is None:
        return []
    return [Number(value)]


def Vecs(value: Any) -> list[tuple[float, float, float]]:
    """读取向量数组。"""
    if not isinstance(value, (list, tuple)):
        return []
    return [Vec3(item) for item in value]


def Fit(values: list[float], count: int, default: float) -> tuple[float, ...]:
    """截断或补齐逐段数值数组。"""
    result = values[:count]
    result.extend([default] * (count - len(result)))
    return tuple(result)


def BuildControls(
    metadata: dict[str, Any] | None,
) -> tuple[list[BustControl], list[ChainControl]]:
    """把 PSB 元数据中的胸部、头发、配件和扩展物理规则解析成控制对象。"""
    source = metadata if isinstance(metadata, dict) else {}
    bust: list[BustControl] = []
    chains: list[ChainControl] = []

    for entry in source.get("bustControl") or []:
        control = ParseBust(entry, "bust")
        if control is not None:
            bust.append(control)
    for key, category in (("hairControl", "hair"), ("partsControl", "parts")):
        for entry in source.get(key) or []:
            control = ParseChain(entry, category)
            if control is not None:
                chains.append(control)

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
            param = entry.get("param")
            if not isinstance(param, dict):
                continue
            if "length" in entry or "friction_x" in entry or "bend_spd" in entry:
                control = ParseChain(entry, category)
                if control is not None:
                    chains.append(control)
            elif "spring" in entry:
                control = ParseBust(entry, category)
                if control is not None:
                    bust.append(control)
    return bust, chains


def ParseBust(entry: Any, category: str) -> BustControl | None:
    if not isinstance(entry, dict) or not bool(entry.get("enabled", 1)):
        return None
    param = entry.get("param")
    if not isinstance(param, dict):
        return None
    ofs = Number(param.get("ofs"))
    root = Vec3(param.get("op"))
    state = BustState(
        list(root),
        list(Vec3(param.get("p"))),
        list(Vec3(param.get("pv"))),
        ofs,
    )
    params = BustParams(
        gravity=Number(entry.get("gravity")),
        spring=Number(entry.get("spring")),
        friction=Number(entry.get("friction")),
        scale_x=Number(entry.get("scale_x"), 1.0),
        scale_y=Number(entry.get("scale_y"), 1.0),
    )
    rule = BustRule(
        category,
        str(entry.get("baseLayer") or ""),
        Name(entry.get("var_lr")),
        Name(entry.get("var_ud")),
        params,
    )
    return BustControl(rule, state)


def ParseChain(entry: Any, category: str) -> ChainControl | None:
    if not isinstance(entry, dict) or not bool(entry.get("enabled", 1)):
        return None
    param = entry.get("param")
    if not isinstance(param, dict):
        return None

    lengths = Numbers(entry.get("length"))
    rest_points = Vecs(param.get("bp"))
    positions = Vecs(param.get("p"))
    velocities = Vecs(param.get("pv"))
    if lengths:
        count = len(lengths)
    elif rest_points:
        count = len(rest_points)
        lengths = _Distances(rest_points, Vec3(param.get("op")))
    elif positions:
        count = len(positions)
        lengths = _Distances(positions, _FALLBACK)
    else:
        return None
    if count == 0:
        return None

    ofs = Number(param.get("ofs"))
    root = Vec3(param.get("op"))
    lengths = Fit(lengths, count, 0.0)
    scale_x = Fit(Numbers(entry.get("scale_x")), count, 1.0)
    scale_y = Fit(Numbers(entry.get("scale_y")), count, 1.0)
    rest = []
    height = 0.0
    for length in lengths:
        height += length
        rest.append((root[0], root[1] + height - ofs, root[2]))
    fittable_positions = list(positions[:count])
    while len(fittable_positions) < count:
        fittable_positions.append(rest[len(fittable_positions)])
    fittable_velocities = list(velocities[:count])
    while len(fittable_velocities) < count:
        fittable_velocities.append(_FALLBACK)

    state = PendState(
        [list(point) for point in fittable_positions],
        [list(point) for point in fittable_velocities],
        ofs,
        root_offset=list(root),
        bend_phase=Number(param.get("bendR")),
        bend_power=Number(param.get("bendS")),
    )
    params = PendParams(
        gravity=Number(entry.get("gravity")),
        friction_x=Number(entry.get("friction_x")),
        friction_y=Number(entry.get("friction_y")),
        b_rate=Number(entry.get("b_rate")),
        v_bound=Number(entry.get("v_bound")),
        bend_spd=Number(entry.get("bend_spd")),
        bend_vol=Number(entry.get("bend_vol")),
        lengths=lengths,
        scale_x=scale_x,
        scale_y=scale_y,
        ud_eft=max(0, min(count - 1, int(Number(entry.get("ud_eft"))))),
    )
    rule = ChainRule(
        category,
        str(entry.get("baseLayer") or ""),
        Name(entry.get("var_lr")),
        Name(entry.get("var_lrm")),
        Name(entry.get("var_ud")),
        params,
    )
    return ChainControl(rule, state)


def _Distances(points: list[tuple[float, float, float]], origin: tuple[float, float, float]) -> list[float]:
    distances = []
    previous = origin
    for point in points:
        distance = math.sqrt(
            (point[0] - previous[0]) ** 2
            + (point[1] - previous[1]) ** 2
            + (point[2] - previous[2]) ** 2
        )
        distances.append(distance)
        previous = point
    return distances
