from __future__ import annotations

import numpy as np

_ALPHA_CUTOFF = 0.001


def _sample_alpha(
    alpha: np.ndarray, u: float | np.ndarray, v: float | np.ndarray
) -> float | np.ndarray:
    """用 GL_LINEAR/CLAMP_TO_EDGE 的规则读取归一化 alpha，首行为 v=0。"""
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
