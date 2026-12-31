from __future__ import annotations

import numpy as np

from .base import ModelBase


class AppearanceMixin(ModelBase):
    def SetColor(self, color: tuple[float, ...] | None = None) -> None:
        """对模型图层乘上 RGB/RGBA，不改变窗口背景。"""
        self._material.SetColor(color)

    def SetMask(
        self, image: np.ndarray | None = None, *, rect: tuple[float, float, float, float] | None = None
    ) -> None:
        """设置按视口投影的 Alpha 遮罩；遮罩范围外不绘制模型。"""
        self._material.SetMask(image, rect)
