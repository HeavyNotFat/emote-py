from __future__ import annotations

import numpy as np

ALPHA_CUTOFF = 0.001


def _nonzero_bounds(alpha: np.ndarray) -> tuple[int, int, int, int] | None:
    cols = np.flatnonzero(alpha.any(axis=0))
    if not cols.size:
        return None
    rows = np.flatnonzero(alpha.any(axis=1))
    return int(cols[0]), int(rows[0]), int(cols[-1]) + 1, int(rows[-1]) + 1


def SampleAlpha(
    alpha: np.ndarray, u: float | np.ndarray, v: float | np.ndarray
) -> float | np.ndarray:
    """按 GL_LINEAR 和 CLAMP_TO_EDGE 的规则对 Alpha 通道做双线性采样。

    :param alpha: 值在 0 至 255 之间的非空二维不透明度数组
    :param u: 归一化的横坐标，可为标量或可与 v 广播的数组
    :param v: 归一化的纵坐标，可为标量或可与 u 广播的数组；0 对应首行
    :returns: 0 至 1 的采样结果；标量坐标返回单值，否则返回数组
    :raises ValueError: alpha 不是二维数组
    """
    height, width = alpha.shape
    x = np.clip(np.asarray(u) * width - 0.5, 0, width - 1)
    y = np.clip(np.asarray(v) * height - 0.5, 0, height - 1)
    left, top = x.astype(np.intp), y.astype(np.intp)
    right = np.minimum(left + 1, width - 1)
    bottom = np.minimum(top + 1, height - 1)
    wx, wy = x - left, y - top
    upper = alpha[top, left] * (1 - wx) + alpha[top, right] * wx
    lower = alpha[bottom, left] * (1 - wx) + alpha[bottom, right] * wx
    return (upper * (1 - wy) + lower * wy) / 255.0
