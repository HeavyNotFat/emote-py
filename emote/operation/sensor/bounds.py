from __future__ import annotations

import math
from collections.abc import Callable, Sequence

import numpy as np

from ...asset.atlas import Atlas
from ...asset.sampling import ALPHA_CUTOFF, SampleAlpha

_Bounds = tuple[int, int, int, int]
_SampleOpacity = Callable[[np.ndarray, np.ndarray], float | np.ndarray]
_TILE_SIZE = 128


def _contains(outer: _Bounds | None, inner: _Bounds) -> bool:
    return outer is not None and (
        outer[0] <= inner[0] and outer[1] <= inner[1]
        and outer[2] >= inner[2] and outer[3] >= inner[3]
    )


def _extend_bounds(
    triangle: np.ndarray,
    alpha: np.ndarray,
    opacity: float,
    sample_opacity: _SampleOpacity,
    clip: _Bounds | None,
    bounds: _Bounds | None,
) -> _Bounds | None:
    if not np.isfinite(triangle).all():
        return bounds

    a, b, c = triangle
    ab, ac = b - a, c - a
    area = ab[0] * ac[1] - ab[1] * ac[0]
    if area == 0.0:
        return bounds

    # 测量像素中心，但返回可直接用作裁剪矩形的半开边界。
    left, top = (math.ceil(value - 0.5) for value in triangle[:, :2].min(axis=0))
    right, bottom = (math.floor(value - 0.5) + 1 for value in triangle[:, :2].max(axis=0))
    if clip is not None:
        left, top = max(left, clip[0]), max(top, clip[1])
        right, bottom = min(right, clip[2]), min(bottom, clip[3])
    if left >= right or top >= bottom or _contains(bounds, (left, top, right, bottom)):
        return bounds

    # 分块限制内存开销；已有边界内部的块不会改变结果。
    for y0 in range(top, bottom, _TILE_SIZE):
        y1 = min(y0 + _TILE_SIZE, bottom)
        dy = np.arange(y0, y1, dtype=np.float64)[:, None] + (0.5 - a[1])
        for x0 in range(left, right, _TILE_SIZE):
            x1 = min(x0 + _TILE_SIZE, right)
            if _contains(bounds, (x0, y0, x1, y1)):
                continue
            dx = np.arange(x0, x1, dtype=np.float64) + (0.5 - a[0])
            wb = (dx * ac[1] - dy * ac[0]) / area
            wc = (dy * ab[0] - dx * ab[1]) / area
            rows, cols = np.nonzero((wb >= 0.0) & (wc >= 0.0) & (wb + wc <= 1.0))
            if not rows.size:
                continue

            effective_opacity = opacity * sample_opacity(x0 + cols + 0.5, y0 + rows + 0.5)
            if not np.any(effective_opacity > ALPHA_CUTOFF):
                continue
            u, v = (a[2:] + wb[rows, cols, None] * ab[2:] + wc[rows, cols, None] * ac[2:]).T
            visible = SampleAlpha(alpha, u, 1.0 - v) * effective_opacity > ALPHA_CUTOFF
            if not visible.any():
                continue

            xs, ys = cols[visible], rows[visible]
            measured = (x0 + int(xs.min()), y0 + int(ys.min()),
                        x0 + int(xs.max()) + 1, y0 + int(ys.max()) + 1)
            bounds = measured if bounds is None else (
                min(bounds[0], measured[0]), min(bounds[1], measured[1]),
                max(bounds[2], measured[2]), max(bounds[3], measured[3]),
            )

    return bounds


def VisibleBounds(
    vertices: np.ndarray,
    batches: Sequence[tuple[int, int, int, float]],
    atlases: Sequence[Atlas],
    *,
    sample_opacity: _SampleOpacity,
    clip: _Bounds | None,
) -> _Bounds | None:
    """测量通过片元 Alpha 阈值的逻辑像素边界。

    :param vertices: 投影后的三角形顶点，每行依次为 x、y、u、v
    :param batches: 各批次的图集索引、首顶点、顶点数和不透明度
    :param atlases: 使用自顶向下行序的 RGBA8 图集
    :param sample_opacity: 按逻辑坐标采样整体不透明度和遮罩
    :param clip: 可选的半开裁剪矩形
    :returns: (左, 上, 右, 下)；没有可见像素时为 None
    """
    bounds = None
    for atlas_index, offset, count, opacity in batches:
        if opacity <= ALPHA_CUTOFF or count < 3:
            continue

        alpha = atlases[atlas_index].pixels[..., 3]
        block = vertices[offset:offset + count - count % 3].astype(np.float64, copy=False)
        for triangle in block.reshape(-1, 3, 4):
            bounds = _extend_bounds(triangle, alpha, opacity, sample_opacity, clip, bounds)
    return bounds
