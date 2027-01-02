from __future__ import annotations

from dataclasses import dataclass, field
from functools import cache
from typing import Any, TypeVar

import numpy as np

from .motion import Lerp, Number, Whole

_Coordinate = TypeVar("_Coordinate", float, np.ndarray)


@dataclass(frozen=True)
class Channels:
    """构造矩阵前的局部变换通道。"""
    angle: float = 0.0
    scale_x: float = 1.0
    scale_y: float = 1.0
    slant_x: float = 0.0
    slant_y: float = 0.0
    flip_x: bool = False
    flip_y: bool = False


NEUTRAL_CHANNELS = Channels()


@dataclass(frozen=True)
class Transform:
    """累积的平移、仿射矩阵、深度和透明度。"""
    a: float = 1.0
    b: float = 0.0
    c: float = 0.0
    d: float = 1.0
    x: float = 0.0
    y: float = 0.0
    z: float = 0.0
    opacity: float = 1.0
    channels: Channels = NEUTRAL_CHANNELS

    def point(self, u: _Coordinate, v: _Coordinate) -> tuple[_Coordinate, _Coordinate]:
        """将局部点或网格坐标变换到世界空间。

        :param u: 局部 x 坐标或坐标数组
        :param v: 局部 y 坐标或坐标数组
        :returns: 变换后的 (x, y)
        """
        return self.x + self.a * u + self.c * v, self.y + self.b * u + self.d * v


@dataclass(frozen=True)
class Bounds:
    """图层像素边界及其原点偏移。"""
    width: float
    height: float
    origin_x: float
    origin_y: float


@dataclass
class Deformer:
    """沿图层网格链连接的贝塞尔变形器。"""
    rest: Transform
    bounds: Bounds
    placed: np.ndarray
    parent: Deformer | None
    active: bool
    rigid_to_parent: bool
    matrix: np.ndarray = field(init=False, repr=False)
    inverse: tuple[float, float, float, float, float, float] | None = field(
        init=False, repr=False, default=None
    )

    def __post_init__(self) -> None:
        """展开贝塞尔曲面片并缓存静止变换的逆矩阵。"""
        self.matrix = self.placed.reshape(4, 4, 2)

        # 预计算静止变换的逆矩阵；每次点变形都会用到。
        a, b, c, d = self.rest.a, self.rest.b, self.rest.c, self.rest.d
        determinant = a * d - b * c
        if abs(determinant) >= 1e-12:
            self.inverse = (d / determinant, -c / determinant, -b / determinant,
                            a / determinant, self.rest.x, self.rest.y)

    def WarpPoints(self, points: np.ndarray) -> np.ndarray:
        """通过该贝塞尔变形器扭曲点集。

        :param points: 待变形的 (N, 2) 世界坐标数组
        :returns: 变形后的 (N, 2) 数组；静止变换没有可用逆矩阵时返回原数组
        """
        if self.inverse is None:
            return points

        # 先撤销累积变换，再归一化到曲面片边界。
        ia, ib, ic, id_, rest_x, rest_y = self.inverse
        dx = points[:, 0] - rest_x
        dy = points[:, 1] - rest_y
        local_x = ia * dx + ib * dy
        local_y = ic * dx + id_ * dy
        u = (local_x + self.bounds.origin_x) / self.bounds.width
        v = (local_y + self.bounds.origin_y) / self.bounds.height

        # 两个曲面片轴向的三次 Bernstein 权重。
        wu = np.stack(((1 - u) ** 3, 3 * u * (1 - u) ** 2, 3 * u ** 2 * (1 - u), u ** 3), axis=-1)
        wv = np.stack(((1 - v) ** 3, 3 * v * (1 - v) ** 2, 3 * v ** 2 * (1 - v), v ** 3), axis=-1)
        return np.einsum("nr,rcx,nc->nx", wv, self.matrix, wu)


@dataclass
class LayerMesh:
    """遍历期间与子图层共享的网格状态。"""
    direct_parent: LayerMesh | None
    inherited: Deformer | None
    combine: bool
    rigid_to_parent: bool
    normalized: np.ndarray | None = None
    link: Deformer | None = None
    active: bool = False

    def ChildChain(self) -> Deformer | None:
        """返回传递给子图层的变形链。"""
        return self.link if self.link is not None else self.inherited


def LayerChannels(pair: tuple[dict[str, Any], dict[str, Any], float]) -> tuple[list[float], float, Channels]:
    """从选中帧对读取位置、不透明度和变换通道。

    :param pair: 起始帧、结束帧的内容字典与插值比例
    :returns: (局部 [x, y, z] 位置, 归一化不透明度, 局部变换通道)
    """
    first, second, fraction = pair
    a = first.get("coord") or []

    if second is first:
        position = [
            Number(a[index], 0.0) if index < len(a) else 0.0 for index in range(3)
        ]
        channels = Channels(
            angle=Number(first.get("angle"), 0.0),
            scale_x=Number(first.get("zx"), 1.0),
            scale_y=Number(first.get("zy"), 1.0),
            slant_x=Number(first.get("sx"), 0.0),
            slant_y=Number(first.get("sy"), 0.0),
            flip_x=bool(first.get("fx")),
            flip_y=bool(first.get("fy")),
        )
        opacity = min(255.0, max(0.0, Number(first.get("opa"), 255.0))) / 255.0
        return position, opacity, channels

    b = second.get("coord")
    position = []
    for index in range(3):
        start = Number(a[index] if index < len(a) else 0, 0.0)
        end = Number(b[index] if isinstance(b, list) and index < len(b) else start, start)
        position.append(Lerp(start, end, fraction))

    # 角度沿最短路径跨越 0/360 边界。
    angle = Number(first.get("angle"), 0.0)
    angle_b = Number(second.get("angle"), 0.0)
    if angle_b - angle > 180.0:
        angle_b -= 360.0
    elif angle - angle_b > 180.0:
        angle_b += 360.0
    angle = Lerp(angle, angle_b, fraction)
    if angle < 0:
        angle += 360.0
    elif angle >= 360.0:
        angle -= 360.0

    zx_a, zx_b = Number(first.get("zx"), 1.0), Number(second.get("zx"), 1.0)
    zy_a, zy_b = Number(first.get("zy"), 1.0), Number(second.get("zy"), 1.0)
    slant_a, slant_b = Number(first.get("sx"), 0.0), Number(second.get("sx"), 0.0)
    slant_c, slant_d = Number(first.get("sy"), 0.0), Number(second.get("sy"), 0.0)
    opacity = min(255.0, max(0.0, Lerp(
        Number(first.get("opa"), 255.0), Number(second.get("opa"), 255.0), fraction
    ))) / 255.0
    channels = Channels(
        angle=angle,
        scale_x=Lerp(zx_a, zx_b, fraction),
        scale_y=Lerp(zy_a, zy_b, fraction),
        slant_x=Lerp(slant_a, slant_b, fraction),
        slant_y=Lerp(slant_c, slant_d, fraction),
        flip_x=bool(first.get("fx")),
        flip_y=bool(first.get("fy")),
    )
    return position, opacity, channels


def LayerMatrix(channels: Channels, layer: dict[str, Any]) -> tuple[float, float, float, float]:
    """按图层指定的顺序构造 2×2 变换矩阵。

    :param channels: 参与矩阵计算的旋转、缩放、倾斜和翻转通道
    :param layer: 可通过 ``transformOrder`` 指定变换顺序的图层记录
    :returns: (a, b, c, d)，对应矩阵的两行 (a, c) 和 (b, d)
    """
    if channels == NEUTRAL_CHANNELS:
        return 1.0, 0.0, 0.0, 1.0

    a, b, c, d = 1.0, 0.0, 0.0, 1.0
    order = layer.get("transformOrder") or [0, 3, 2, 1]

    for raw in order[:4]:
        op = Whole(raw, 0)
        old_a, old_b, old_c, old_d = a, b, c, d
        if op == 0:
            if channels.flip_x:
                a, c = -a, -c
            if channels.flip_y:
                b, d = -b, -d
        elif op == 1 and channels.angle != 0:
            radians = channels.angle * 0.017453292519943295
            co, si = np.cos(radians), np.sin(radians)
            a = co * old_a - si * old_b
            b = si * old_a + co * old_b
            c = co * old_c - si * old_d
            d = si * old_c + co * old_d
        elif op == 2:
            a = old_a * channels.scale_x
            b = old_b * channels.scale_y
            c = old_c * channels.scale_x
            d = old_d * channels.scale_y
        elif op == 3 and (channels.slant_x != 0 or channels.slant_y != 0):
            a = old_a + channels.slant_x * old_b
            b = old_b + channels.slant_y * old_a
            c = old_c + channels.slant_x * old_d
            d = old_d + channels.slant_y * old_c
    return float(a), float(b), float(c), float(d)


def ApplyTransform(
    parent: Transform,
    layer: dict[str, Any],
    inheritance: int,
    position: list[float],
    opacity: float,
    own: Channels,
) -> Transform:
    """解析继承掩码并返回该图层累积后的变换。

    :param parent: 父图层的累积变换
    :param layer: 提供变换顺序的当前图层记录
    :param inheritance: 指定哪些变换通道和不透明度从父图层继承的掩码
    :param position: 局部位置 [x, y, z]
    :param opacity: 归一化的局部不透明度
    :param own: 当前图层的局部变换通道
    :returns: 累积变换，包含世界空间的位置、矩阵、深度、不透明度和变换通道
    """
    px, py = parent.point(position[0], position[1])
    inherit_matrix = (inheritance & 0x1FC) == 0x1FC
    if inheritance & 0x400:
        opacity *= parent.opacity

    if inherit_matrix and own == NEUTRAL_CHANNELS:
        return Transform(
            parent.a, parent.b, parent.c, parent.d, px, py,
            parent.z + position[2], opacity, parent.channels,
        )

    inherited = parent.channels
    flip_x = own.flip_x ^ inherited.flip_x if inheritance & 4 else own.flip_x
    flip_y = own.flip_y ^ inherited.flip_y if inheritance & 8 else own.flip_y
    angle = own.angle + inherited.angle if inheritance & 16 else own.angle
    scale_x = own.scale_x * inherited.scale_x if inheritance & 32 else own.scale_x
    scale_y = own.scale_y * inherited.scale_y if inheritance & 64 else own.scale_y
    slant_x = own.slant_x + inherited.slant_x if inheritance & 128 else own.slant_x
    slant_y = own.slant_y + inherited.slant_y if inheritance & 256 else own.slant_y
    combined = Channels(angle, scale_x, scale_y, slant_x, slant_y, flip_x, flip_y)
    a, b, c, d = LayerMatrix(own if inherit_matrix else combined, layer)

    if inherit_matrix:
        pa, pb, pc, pd = parent.a, parent.b, parent.c, parent.d
        a, b, c, d = (
            pa * a + pc * b,
            pb * a + pd * b,
            pa * c + pc * d,
            pb * c + pd * d,
        )

    return Transform(float(a), float(b), float(c), float(d), px, py, parent.z + position[2], opacity, combined)


@cache
def GridTopology(
    segments: int,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """取得缓存的网格坐标、三角形索引和贝塞尔权重，同段数的结果不应就地修改。

    :param segments: 网格每个轴的细分段数
    :returns: (u 网格, v 网格, 展平的 UV 对, 展平的三角形顶点索引, 单轴三次贝塞尔权重)
    """
    coordinates = np.linspace(0.0, 1.0, segments + 1)
    weights = np.stack(
        ((1.0 - coordinates) ** 3, 3.0 * coordinates * (1.0 - coordinates) ** 2,
         3.0 * coordinates ** 2 * (1.0 - coordinates), coordinates ** 3),
        axis=-1,
    )

    u_grid = np.broadcast_to(coordinates[None, :], (segments + 1, segments + 1))
    v_grid = np.broadcast_to(coordinates[:, None], (segments + 1, segments + 1))

    top_left = (
        np.arange(segments)[:, None] * (segments + 1) + np.arange(segments)[None, :]
    ).reshape(-1)
    bottom_left = top_left + segments + 1

    triangle_indices = np.stack(
        (
            top_left, bottom_left, top_left + 1,
            top_left + 1, bottom_left, bottom_left + 1,
        ),
        axis=1,
    ).reshape(-1)
    flat_uv = np.stack((u_grid.reshape(-1), v_grid.reshape(-1)), axis=-1)

    return u_grid, v_grid, flat_uv, triangle_indices, weights


def BezierGrid(patch: np.ndarray, weights: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """在规则网格上计算 4×4 三次贝塞尔曲面片。

    :param patch: 以 x、y 交错排列的 16 个控制点
    :param weights: 形状为 (N, 4) 的单轴贝塞尔权重，两个轴使用同一数组
    :returns: 分别保存 x 和 y 坐标的两个 (N, N) 网格
    :raises ValueError: 控制点数组不能重塑为 (4, 4, 2)，或权重维度不匹配
    """
    matrix = np.asarray(patch, dtype=np.float64).reshape(4, 4, 2)

    x = weights @ matrix[:, :, 0] @ weights.T
    y = weights @ matrix[:, :, 1] @ weights.T
    return x, y


IDENTITY_PATCH = np.array(
    [(index % 4) / 3.0 if component == 0 else (index // 4) / 3.0
     for index in range(16) for component in (0, 1)],
    dtype=np.float64,
)


def MeshPatch(pair: tuple[dict[str, Any], dict[str, Any], float]) -> np.ndarray | None:
    """读取并插值帧对中的 16 个贝塞尔控制点。

    :param pair: 起始帧、结束帧的内容字典与插值比例
    :returns: x、y 坐标交错排列的一维控制点数组；两帧均无足够控制点数据时返回 None
    """
    first, second, fraction = pair
    mesh_a = first.get("mesh")
    mesh_b = second.get("mesh")
    # 第二帧没有网格描述时沿用首帧，而不是插值到恒等网格。
    if not isinstance(mesh_b, dict):
        mesh_b = mesh_a

    raw_a = mesh_a.get("bp") if isinstance(mesh_a, dict) else None
    raw_b = mesh_b.get("bp") if isinstance(mesh_b, dict) else None
    if not isinstance(raw_a, list) or len(raw_a) < 32:
        raw_a = None
    if not isinstance(raw_b, list) or len(raw_b) < 32:
        raw_b = None

    if raw_a is None and raw_b is None:
        return None

    patch_a = np.asarray(raw_a[:32] if raw_a is not None else IDENTITY_PATCH, dtype=np.float64)
    if second is first:
        return patch_a

    patch_b = np.asarray(raw_b[:32] if raw_b is not None else IDENTITY_PATCH, dtype=np.float64)
    return Lerp(patch_a, patch_b, fraction)


@cache
def BlankBounds(descriptor: str) -> Bounds | None:
    """从空白图标描述字符串解析布局边界。

    :param descriptor: 格式为 ``width:height:originX:originY`` 的描述字符串
    :returns: 解析后的边界；格式错误或宽、高非正时返回 None
    """
    # 空白图标只占布局位置：格式为 width:height:originX:originY。
    parts = descriptor.split(":")
    if len(parts) != 4:
        return None
    try:
        width, height, origin_x, origin_y = (float(part) for part in parts)
    except ValueError:
        return None

    if width <= 0 or height <= 0:
        return None

    return Bounds(width, height, origin_x, origin_y)


def CombineParentMeshes(layer_mesh: LayerMesh, patch: np.ndarray) -> np.ndarray:
    """合并活跃父级曲面片，并把已合并父级移出变形链。

    :param layer_mesh: 记录父图层网格及继承链的图层状态，其继承链起点可能更新
    :param patch: 当前图层的一维控制点坐标数组
    :returns: 合并后的控制点；没有合并时返回原数组
    """
    direct_parent = layer_mesh.direct_parent

    while direct_parent is not None:
        if direct_parent.active and direct_parent.normalized is not None:
            # 合并后的曲面片已包含父级形变，被合并的父级必须移出变形链。
            if layer_mesh.inherited is not None and layer_mesh.inherited is direct_parent.link:
                layer_mesh.inherited = layer_mesh.inherited.parent

            patch = direct_parent.normalized + patch - IDENTITY_PATCH

        if not direct_parent.combine:
            break

        direct_parent = direct_parent.direct_parent

    return patch


def RigidTail(layer_mesh: LayerMesh) -> Deformer | None:
    """找到仅移动图层锚点的变形链尾段。

    :param layer_mesh: 记录继承链和刚性关系的图层网格状态
    :returns: 尾段的第一个变形器；没有刚性尾段时返回 None
    """
    boundary = layer_mesh.inherited

    if not layer_mesh.rigid_to_parent:
        while boundary is not None and not boundary.rigid_to_parent:
            boundary = boundary.parent

        if boundary is not None:
            boundary = boundary.parent

    return boundary


def DeformPoints(
    points: np.ndarray,
    layer_mesh: LayerMesh,
    anchor: tuple[float, float],
) -> np.ndarray:
    """沿活跃变形链扭曲点，并应用刚性尾段修正。

    :param points: (N, 2) 世界坐标数组
    :param layer_mesh: 图层所属的网格状态
    :param anchor: 用于刚性锚点的图层平移
    :returns: 变形后的 (N, 2) 数组
    """
    parent = layer_mesh.inherited
    if parent is None:
        return points

    tail = RigidTail(layer_mesh)
    link: Deformer | None = parent

    # 先沿变形链处理到刚性边界。
    while link is not None and link is not tail:
        if link.active:
            points = link.WarpPoints(points)
        link = link.parent

    if tail is None:
        return points

    # 刚性边界之外的点跟随图层锚点移动。
    start = np.array([anchor], dtype=np.float64)
    link = parent
    while link is not None and link is not tail:
        if link.active:
            start = link.WarpPoints(start)
        link = link.parent

    target = start
    link = tail
    while link is not None:
        if link.active:
            target = link.WarpPoints(target)
        link = link.parent

    return points + (target - start)
