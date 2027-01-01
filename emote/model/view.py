from __future__ import annotations

import math

from .base import ModelBase


class ViewMixin(ModelBase):
    @property
    def scale_x(self) -> float:
        return self._scale_x

    @property
    def scale_y(self) -> float:
        return self._scale_y

    @property
    def offset(self) -> tuple[float, float]:
        return self._pan[0], self._pan[1]

    @staticmethod
    def _positive_scale(value: float) -> float:
        value = float(value)
        if not math.isfinite(value) or value <= 0.0:
            raise ValueError("scale must be finite and greater than 0")
        return value

    def SetOffset(self, dx: float, dy: float) -> None:
        self._pan = [float(dx), float(dy)]
        self._pose_dirty = True

    def SetOffsetX(self, x: float) -> None:
        self._pan[0] = float(x)
        self._pose_dirty = True

    def SetOffsetY(self, y: float) -> None:
        self._pan[1] = float(y)
        self._pose_dirty = True

    def SetScale(self, scale: float) -> None:
        self._scale = self._positive_scale(scale)
        self._pose_dirty = True

    def SetScaleX(self, scale: float) -> None:
        self._scale_x = self._positive_scale(scale)
        self._pose_dirty = True

    def SetScaleY(self, scale: float) -> None:
        self._scale_y = self._positive_scale(scale)
        self._pose_dirty = True

    def Rotate(self, degrees: float) -> None:
        degrees = float(degrees)
        if not math.isfinite(degrees):
            raise ValueError("rotation must be finite")
        degrees %= 360.0
        if degrees != self._rotation:
            self._rotation = degrees
            self._pose_dirty = True
    
    @staticmethod
    def GetMvp() -> tuple[float, ...]:
        return 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0

    def GetCanvasSize(self) -> tuple[float, float]:
        return float(self._width), float(self._height)

    def GetCanvasSizePixel(self) -> tuple[float, float]:
        return float(self._width) * self._dpr, float(self._height) * self._dpr

    @staticmethod
    def GetPixelsPerUnit() -> int:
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
        """按视口像素平移视图。"""
        self._pan[0] += float(dx)
        self._pan[1] += float(dy)
        self._pose_dirty = True

    def ZoomBy(self, factor: float) -> None:
        """在当前倍率上进行相对缩放。"""
        scale = self._scale * self._positive_scale(factor)
        self._scale = min(8.0, max(0.1, scale))
        self._pose_dirty = True
