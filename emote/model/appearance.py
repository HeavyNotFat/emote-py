from __future__ import annotations

import numpy as np

from .base import ModelBase


class AppearanceMixin(ModelBase):
    def SetColor(self, color: tuple[float, ...] | None = None) -> None:
        """为模型图层设置乘色，不改变背景。

        :param color: 0 至 255 的 RGB 或 RGBA；None 恢复原色与整体不透明度
        :raises ValueError: 颜色分量数量或范围无效
        """
        self._material.SetColor(color)

    def SetMask(
        self, image: np.ndarray | None = None, *, rect: tuple[float, float, float, float] | None = None
    ) -> None:
        """复制并设置视口 Alpha 遮罩；遮罩范围外不绘制模型。

        :param image: uint8 或布尔二维数组，或取 Alpha 通道的 RGBA 数组；None 关闭遮罩
        :param rect: 逻辑像素中的 (左, 上, 宽, 高)；None 随视口大小变化
        :raises ValueError: 遮罩形状、数据类型或矩形无效
        """
        self._material.SetMask(image, rect)
