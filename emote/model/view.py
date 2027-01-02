from __future__ import annotations

import math

from ..operation.sensor.bounds import VisibleBounds
from .base import ModelBase


class ViewMixin(ModelBase):
    @property
    def scale_x(self) -> float:
        """返回横向缩放倍率，不包含整体倍率和自动适配。"""
        return self._scale_x

    @property
    def scale_y(self) -> float:
        """返回纵向缩放倍率，不包含整体倍率和自动适配。"""
        return self._scale_y

    @property
    def offset(self) -> tuple[float, float]:
        """返回视图平移量 (横向, 纵向)，单位为逻辑像素。"""
        return self._pan[0], self._pan[1]

    @staticmethod
    def _positive_scale(value: float) -> float:
        value = float(value)
        if not math.isfinite(value) or value <= 0.0:
            raise ValueError("scale must be finite and greater than 0")
        return value

    def SetOffset(self, dx: float, dy: float) -> None:
        """替换视图的绝对平移量，不在当前位置上累加。

        :param dx: 水平平移量，单位为逻辑像素，向右为正
        :param dy: 垂直平移量，单位为逻辑像素，向下为正
        """
        self._pan = [float(dx), float(dy)]
        self._pose_dirty = True

    def SetOffsetX(self, x: float) -> None:
        """替换水平平移，保留垂直平移。

        :param x: 水平平移量，单位为逻辑像素
        """
        self._pan[0] = float(x)
        self._pose_dirty = True

    def SetOffsetY(self, y: float) -> None:
        """替换垂直平移，保留水平平移。

        :param y: 垂直平移量，单位为逻辑像素
        """
        self._pan[1] = float(y)
        self._pose_dirty = True

    def SetScale(self, scale: float) -> None:
        """设置整体缩放倍率，与自动适配和单轴倍率相乘。

        :param scale: 新的整体倍率，不是相对当前值的增量
        :raises ValueError: 倍率不是有限正数
        """
        self._scale = self._positive_scale(scale)
        self._pose_dirty = True

    def SetScaleX(self, scale: float) -> None:
        """设置水平方向的附加缩放倍率，不改变纵向倍率。

        :param scale: 新的横向倍率
        :raises ValueError: 倍率不是有限正数
        """
        self._scale_x = self._positive_scale(scale)
        self._pose_dirty = True

    def SetScaleY(self, scale: float) -> None:
        """设置垂直方向的附加缩放倍率，不改变横向倍率。

        :param scale: 新的纵向倍率
        :raises ValueError: 倍率不是有限正数
        """
        self._scale_y = self._positive_scale(scale)
        self._pose_dirty = True

    def Rotate(self, degrees: float) -> None:
        """设置绝对旋转角度，不在现有角度上累加。

        :param degrees: 顺时针角度，单位为度，自动归一到 [0, 360)
        :raises ValueError: 角度不是有限数值
        """
        degrees = float(degrees)
        if not math.isfinite(degrees):
            raise ValueError("rotation must be finite")
        degrees %= 360.0
        if degrees != self._rotation:
            self._rotation = degrees
            self._pose_dirty = True
    
    @staticmethod
    def GetMvp() -> tuple[float, ...]:
        """返回兼容的 MVP；实际视图变换已经应用到 CPU 顶点。

        :returns: 展平的 4×4 单位矩阵
        """
        return 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0

    def GetCanvasSize(self) -> tuple[float, float]:
        """查询画布而非模型尺寸。

        :returns: 以逻辑像素为单位的 (宽, 高)
        """
        return float(self._width), float(self._height)

    def GetCanvasSizePixel(self) -> tuple[float, float]:
        """查询考虑设备像素比的画布尺寸。

        :returns: 逻辑尺寸乘设备像素比所得的 (宽, 高)，不取整
        """
        return float(self._width) * self._dpr, float(self._height) * self._dpr

    def GetModelBounds(self, *, clip_to_viewport: bool = False) -> tuple[int, int, int, int] | None:
        """按当前姿态和视图，在 CPU 上测量模型的可见像素边界。

        使用基础级纹理的 Alpha，不读取帧缓冲或测量背景。开启遮罩时，遮罩参与测量。

        :param clip_to_viewport: 是否排除画布外的像素
        :returns: 视口逻辑像素中的 (左, 上, 右, 下)，右下不含；无可见像素时为 None
        """
        if self._model is None:
            return None
        if self._pose_dirty:
            self.RebuildGeometry()

        width, height = self._width, self._height
        return VisibleBounds(
            self._vertex_data, self._batches, self._model.atlases,
            sample_opacity=lambda x, y: self._material.AlphaAt(x, y, width, height),
            clip=(0, 0, width, height) if clip_to_viewport else None,
        )

    def GetModelSize(self, *, clip_to_viewport: bool = False) -> tuple[int, int]:
        """返回当前模型的紧贴宽高，不计背景或透明留白。

        :param clip_to_viewport: 是否只测量画布内的可见部分
        :returns: 逻辑像素中的 (宽, 高)；无可见像素时为 (0, 0)
        """
        bounds = self.GetModelBounds(clip_to_viewport=clip_to_viewport)
        if bounds is None:
            return 0, 0
        left, top, right, bottom = bounds
        return right - left, bottom - top

    @staticmethod
    def GetPixelsPerUnit() -> int:
        """返回兼容接口的单位换算，不计算缩放或设备像素比。

        :returns: 固定为 1
        """
        return 1

    def FitView(self) -> None:
        """重新适配视口，并重置缩放、旋转和平移。"""
        self._scale = 1.0
        self._scale_x = 1.0
        self._scale_y = 1.0
        self._rotation = 0.0
        self._pan = [0.0, 0.0]
        self._pose_dirty = True

    def PanBy(self, dx: float, dy: float) -> None:
        """在当前平移的基础上移动视图。

        :param dx: 水平增量，向右为正，单位为逻辑像素
        :param dy: 垂直增量，向下为正，单位为逻辑像素
        """
        self._pan[0] += float(dx)
        self._pan[1] += float(dy)
        self._pose_dirty = True

    def ZoomBy(self, factor: float) -> None:
        """在当前整体倍率上进行相对缩放，结果限制到 0.1 至 8。

        :param factor: 用于相乘的缩放因子
        :raises ValueError: 缩放因子不是有限正数
        """
        scale = self._scale * self._positive_scale(factor)
        self._scale = min(8.0, max(0.1, scale))
        self._pose_dirty = True
