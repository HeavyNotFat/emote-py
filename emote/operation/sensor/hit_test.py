from __future__ import annotations

import math
from collections.abc import Sequence

import numpy as np

from ...asset.sampling import ALPHA_CUTOFF, SampleAlpha
from ...asset.atlas import Atlas


def _cross(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    return a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0]


def HitTest(
    x: float,
    y: float,
    vertices: np.ndarray,
    batches: list[tuple[int, int, int, float]],
    atlases: Sequence[Atlas],
    *,
    alpha: float = 1.0,
) -> bool:
    """检测视口坐标是否落在模型的可见片元上，纹理仅采样基础级。

    :param x: 视口内的逻辑像素横坐标
    :param y: 视口内的逻辑像素纵坐标
    :param vertices: 投影后的三角形顶点，每行依次为逻辑像素 x、y 和纹理坐标 u、v。
    :param batches: 各绘制批次的图集索引、首顶点位置、顶点数和不透明度，按绘制顺序排列。
    :param atlases: 使用自顶向下行序的 RGBA8 图集
    :param alpha: 该点的模型整体不透明度乘以遮罩采样值，范围为 0 至 1
    :returns: 至少一个片元的合成不透明度严格大于阈值时为 ``True``；非有限坐标直接返回 ``False``。
    :raises IndexError: 候选片元的绘制批次引用了不存在的图集。
    """
    if alpha <= ALPHA_CUTOFF or not (math.isfinite(x) and math.isfinite(y)):
        return False

    point = np.array((x, y), dtype=np.float64)
    for atlas_index, offset, count, opacity in reversed(batches):
        opacity *= alpha
        if opacity <= ALPHA_CUTOFF or count < 3:
            continue

        block = vertices[offset:offset + count - count % 3]
        xs, ys = block[:, :2].T
        if not (xs.min() <= x <= xs.max() and ys.min() <= y <= ys.max()):
            continue

        triangles = block.reshape(-1, 3, 4)
        a, b, c = triangles[..., :2].astype(np.float64, copy=False).swapaxes(0, 1)
        # 直接用顶点求面积，避免减去查询点后的舍入误差把共线三角形误判为可见。
        areas = _cross(b - a, c - a)
        a, b, c = a - point, b - point, c - point
        weights = np.column_stack((_cross(b, c), _cross(c, a), _cross(a, b)))
        totals = weights.sum(axis=1)
        inside = (totals != 0.0) & (
            ((areas > 0.0) & (weights >= 0.0).all(axis=1))
            | ((areas < 0.0) & (weights <= 0.0).all(axis=1))
        )
        if not inside.any():
            continue

        weights = weights[inside] / totals[inside, None]
        u, v = (triangles[inside, :, 2:] * weights[..., None]).sum(axis=1).T
        texel_alpha = SampleAlpha(atlases[atlas_index].pixels[..., 3], u, 1.0 - v)
        if (texel_alpha * opacity > ALPHA_CUTOFF).any():
            return True

    return False
