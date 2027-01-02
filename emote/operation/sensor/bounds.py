from __future__ import annotations

from collections.abc import Callable, Sequence

import numpy as np

from ...asset.atlas import Atlas
from ...asset.sampling import ALPHA_CUTOFF, SampleAlpha, _nonzero_bounds

_Bounds = tuple[int, int, int, int]
_SampleOpacity = float | Callable[[np.ndarray, np.ndarray], float | np.ndarray]
_STRIP_WIDTH = 8
_CROSS_TILE = 512
_TEXTURE_PROBE_AREA = 1024


def _union(bounds: _Bounds | None, measured: _Bounds | None) -> _Bounds | None:
    if bounds is None or measured is None:
        return measured if bounds is None else bounds
    return (
        min(bounds[0], measured[0]), min(bounds[1], measured[1]),
        max(bounds[2], measured[2]), max(bounds[3], measured[3]),
    )


def _texture_limits(
    triangle: np.ndarray,
    alpha: np.ndarray,
    low: np.ndarray,
    high: np.ndarray,
    regions: dict[tuple[int, int, int, int, int], _Bounds | None],
    atlas_index: int,
) -> tuple[np.ndarray, np.ndarray] | None:
    height, width = alpha.shape
    uv_low, uv_high = triangle[:, 2:].min(axis=0), triangle[:, 2:].max(axis=0)
    tex_lo = np.array((uv_low[0] * width, (1.0 - uv_high[1]) * height)) - 0.5
    tex_hi = np.array((uv_high[0] * width, (1.0 - uv_low[1]) * height)) - 0.5
    extent = np.array((width, height))
    x0, y0 = np.floor(np.clip(tex_lo - 1e-9, 0, extent - 1)).astype(np.intp)
    last_texels = np.floor(np.clip(tex_hi + 1e-9, 0, extent - 1)).astype(np.intp)
    x1, y1 = np.minimum(last_texels + 2, extent)
    key = (atlas_index, x0, y0, x1, y1)
    if key not in regions:
        regions[key] = _nonzero_bounds(alpha[y0:y1, x0:x1])
    support = regions[key]
    if support is None:
        return None

    left, top, right, bottom = support
    if (left, top, right, bottom) == (0, 0, x1 - x0, y1 - y0):
        return low, high
    left, top, right, bottom = left + x0, top + y0, right + x0, bottom + y0
    # 线性滤波可见范围比非零像素多半个纹素；图集页边缘还可能向外钳制。
    u0 = max(uv_low[0], (left - 0.5) / width) if left else uv_low[0]
    u1 = min(uv_high[0], (right + 0.5) / width) if right < width else uv_high[0]
    v0 = max(uv_low[1], 1.0 - (bottom + 0.5) / height) if bottom < height else uv_low[1]
    v1 = min(uv_high[1], 1.0 - (top - 0.5) / height) if top else uv_high[1]

    a, b, c = triangle
    ab, ac = b - a, c - a
    determinant = ab[2] * ac[3] - ab[3] * ac[2]
    uv_range = max(abs(ab[2]), abs(ab[3]), abs(ac[2]), abs(ac[3]))
    if abs(determinant) <= 1e-7 * uv_range ** 2 or np.max(np.abs(triangle[:, :2])) >= 1e7:
        return low, high
    if u0 > u1 or v0 > v1:
        return None

    u = np.array((u0, u1))[:, None] - a[2]
    v = np.array((v0, v1)) - a[3]
    wb = ((u * ac[3] - v * ac[2]) / determinant).ravel()
    wc = ((v * ab[2] - u * ab[3]) / determinant).ravel()
    xy = a[:2] + wb[:, None] * ab[:2] + wc[:, None] * ac[:2]
    # 该矩形只用于粗筛，留出一像素抵消逆变换舍入；最终仍按原坐标采样。
    lower = np.maximum(low, np.ceil(xy.min(axis=0) - 1.5))
    upper = np.minimum(high, np.floor(xy.max(axis=0) + 0.5) + 1)
    return lower, upper


def _scan_edge(
    a: np.ndarray,
    ab: np.ndarray,
    ac: np.ndarray,
    area: float,
    alpha: np.ndarray,
    opacity: float,
    sample_opacity: _SampleOpacity,
    low: np.ndarray,
    high: np.ndarray,
    axis: int,
    descending: bool,
    bound: int | None,
) -> _Bounds | None:
    cross = 1 - axis
    first, last = int(low[axis]), int(high[axis])
    if bound is not None:
        if descending:
            first = max(first, bound)
        else:
            last = min(last, bound)
    cross_first, cross_last = int(low[cross]), int(high[cross])
    strip_width = _STRIP_WIDTH
    while first < last:
        strip_lo = max(first, last - strip_width) if descending else first
        strip_hi = last if descending else min(last, first + strip_width)
        primary = np.arange(strip_lo, strip_hi, dtype=np.float64)[:, None] + (0.5 - a[axis])
        measured = None
        for cross_lo in range(cross_first, cross_last, _CROSS_TILE):
            cross_hi = min(cross_lo + _CROSS_TILE, cross_last)
            secondary = np.arange(cross_lo, cross_hi, dtype=np.float64) + (0.5 - a[cross])
            dx, dy = (primary, secondary) if axis == 0 else (secondary, primary)
            wb = (dx * ac[1] - dy * ac[0]) / area
            wc = (dy * ab[0] - dx * ab[1]) / area
            along, across = np.nonzero((wb >= 0.0) & (wc >= 0.0) & (wb + wc <= 1.0))
            if not along.size:
                continue

            primary_pixels, secondary_pixels = along + strip_lo, across + cross_lo
            xs, ys = (primary_pixels, secondary_pixels) if axis == 0 else (secondary_pixels, primary_pixels)
            effective_opacity = opacity
            if callable(sample_opacity):
                effective_opacity *= sample_opacity(xs + 0.5, ys + 0.5)
                if not np.any(effective_opacity > ALPHA_CUTOFF):
                    continue
            weights_b, weights_c = wb[along, across], wc[along, across]
            u = a[2] + weights_b * ab[2] + weights_c * ac[2]
            v = a[3] + weights_b * ab[3] + weights_c * ac[3]
            visible = SampleAlpha(alpha, u, 1.0 - v) * effective_opacity > ALPHA_CUTOFF
            if not visible.any():
                continue

            xs, ys = xs[visible], ys[visible]
            found = (int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1)
            measured = _union(measured, found)
            on_outer_line = found[axis + 2] == strip_hi if descending else found[axis] == strip_lo
            if on_outer_line:
                break
        if measured is not None:
            return measured
        if descending:
            last = strip_lo
        else:
            first = strip_hi
        strip_width = min(strip_width * 2, 32)
    return None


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
    :param sample_opacity: 整体不透明度，或按逻辑坐标采样整体不透明度和遮罩的函数
    :param clip: 可选的半开裁剪矩形
    :returns: (左, 上, 右, 下)；没有可见像素时为 None
    """
    blocks, layers = [], []
    constant = 1.0 if callable(sample_opacity) else sample_opacity
    for atlas_index, offset, count, opacity in batches:
        opacity *= constant
        if opacity <= ALPHA_CUTOFF or count < 3:
            continue
        triangles = vertices[offset:offset + count - count % 3].reshape(-1, 3, 4)
        blocks.append(triangles)
        layers.extend([(atlas_index, opacity)] * len(triangles))
    if not blocks:
        return None

    triangles = np.concatenate(blocks, dtype=np.float64)
    finite = np.isfinite(triangles).all(axis=(1, 2))
    if not finite.all():
        triangles = triangles[finite]
        layers = [layers[i] for i in np.flatnonzero(finite)]
    a, b, c = triangles.swapaxes(0, 1)
    ab, ac = b - a, c - a
    areas = ab[:, 0] * ac[:, 1] - ab[:, 1] * ac[:, 0]
    xy = triangles[..., :2]
    # 坐标落在像素中心，返回值使用半开区间以便直接裁剪。
    low = np.ceil(xy.min(axis=1) - 0.5)
    high = np.floor(xy.max(axis=1) - 0.5) + 1
    if clip is not None:
        low = np.maximum(low, clip[:2])
        high = np.minimum(high, clip[2:])
    valid = np.flatnonzero((low < high).all(axis=1) & (areas != 0))
    alphas = [atlas.pixels[..., 3] for atlas in atlases]
    regions: dict[tuple[int, int, int, int, int], _Bounds | None] = {}
    limits: dict[int, tuple[np.ndarray, np.ndarray] | None] = {}

    bounds = None
    # 按几何极值排序，一旦其余三角形不可能推远该边，就不再读纹理。
    for axis in (0, 1):
        for descending in (False, True):
            side = axis + 2 if descending else axis
            edge = high[:, axis] if descending else low[:, axis]
            order = np.argsort(-edge[valid] if descending else edge[valid])
            for index in valid[order]:
                bound = None if bounds is None else bounds[side]
                if bound is not None and (edge[index] <= bound if descending else edge[index] >= bound):
                    break
                atlas_index, opacity = layers[index]
                if index not in limits:
                    if (high[index] - low[index]).prod() >= _TEXTURE_PROBE_AREA:
                        limits[index] = _texture_limits(
                            triangles[index], alphas[atlas_index], low[index], high[index], regions, atlas_index,
                        )
                    else:
                        limits[index] = low[index], high[index]
                box = limits[index]
                if box is None or not (box[0] < box[1]).all():
                    continue
                measured = _scan_edge(
                    a[index], ab[index], ac[index], float(areas[index]), alphas[atlas_index], opacity,
                    sample_opacity, box[0], box[1], axis, descending, bound,
                )
                bounds = _union(bounds, measured)
    return bounds
