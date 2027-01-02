from __future__ import annotations

from ..asset.sampling import ALPHA_CUTOFF
from ..operation.sensor.hit_test import HitTest
from .base import ModelBase


class HitMixin(ModelBase):
    def _hit_local(self, x: float, y: float) -> bool:
        model = self._model
        if model is None:
            return False
        x, y = float(x), float(y)
        if not (0 <= x < self._width and 0 <= y < self._height):
            return False
        alpha = float(self._material.AlphaAt(x, y, self._width, self._height))
        if alpha <= ALPHA_CUTOFF:
            return False
        if self._pose_dirty:
            self.RebuildGeometry()
        return HitTest(x, y, self._vertex_data, self._batches, model.atlases, alpha=alpha)

    def HitTest(self, x: float, y: float) -> str:
        """检测视口内的点是否落在模型可见区域。

        :param x: 视口局部逻辑横坐标
        :param y: 视口局部逻辑纵坐标
        :returns: 命中时为兼容标签 TapHead，否则为空字符串
        """
        return "TapHead" if self._hit_local(x, y) else ""

    def IsInModelArea(self, x: float, y: float) -> bool:
        """用 SetViewportOrigin 设置的原点换算全局坐标后检测可见区域。

        :param x: 全局逻辑横坐标
        :param y: 全局逻辑纵坐标
        :returns: 换算后的点是否在视口内且命中模型
        """
        return self._hit_local(float(x) - self._viewport_origin[0], float(y) - self._viewport_origin[1])

    def HitPart(self, x: float, y: float, topOnly: bool = False) -> list[str]:
        """检测整体模型命中，并返回兼容的部件结果，不定位实际被点中的部件。

        :param x: 视口局部逻辑横坐标
        :param y: 视口局部逻辑纵坐标
        :param topOnly: 兼容参数，不参与判断
        :returns: 命中时包含首个已记录的部件 ID；未命中或无部件时为空列表
        """
        if not self._hit_local(x, y):
            return []
        return self.GetPartIds()[:1]

    def HitDrawable(self, x: float, y: float, topOnly: bool = False) -> list[str]:
        """复用整体模型的部件命中结果，不单独检测 drawable。

        :param x: 视口局部逻辑横坐标
        :param y: 视口局部逻辑纵坐标
        :param topOnly: 兼容参数，不参与判断
        :returns: 与 HitPart 相同的部件 ID 列表
        """
        return self.HitPart(x, y, topOnly)

    def IsAreaHit(self, area: str, x: float, y: float) -> bool:
        """检查整个模型的可见区域，不区分命中区标签。

        :param area: 兼容的区域名，不参与判断
        :param x: 视口局部逻辑横坐标
        :param y: 视口局部逻辑纵坐标
        :returns: 是否命中模型
        """
        return self._hit_local(x, y)

    def IsPartHit(self, index: int, x: float, y: float) -> bool:
        """检查整个模型的可见区域，不区分部件。

        :param index: 兼容的部件索引，不参与判断
        :param x: 视口局部逻辑横坐标
        :param y: 视口局部逻辑纵坐标
        :returns: 是否命中模型
        """
        return self._hit_local(x, y)

    def IsDrawableHit(self, index: int, x: float, y: float) -> bool:
        """检查整个模型的可见区域，不区分 drawable。

        :param index: 兼容的 drawable 索引，不参与判断
        :param x: 视口局部逻辑横坐标
        :param y: 视口局部逻辑纵坐标
        :returns: 是否命中模型
        """
        return self._hit_local(x, y)
