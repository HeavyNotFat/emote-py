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
        alpha = self._material.AlphaAt(x, y, self._width, self._height)
        if alpha <= ALPHA_CUTOFF:
            return False
        if self._pose_dirty:
            self.RebuildGeometry()
        return HitTest(x, y, self._vertex_data, self._batches, model.atlases, alpha=alpha)

    def HitTest(self, x: float, y: float) -> str:
        return "TapHead" if self._hit_local(x, y) else ""

    def IsInModelArea(self, x: float, y: float) -> bool:
        return self._hit_local(float(x) - self._viewport_origin[0], float(y) - self._viewport_origin[1])

    def HitPart(self, x: float, y: float, topOnly: bool = False) -> list[str]:
        if not self._hit_local(x, y):
            return []
        return self.GetPartIds()[:1]

    def HitDrawable(self, x: float, y: float, topOnly: bool = False) -> list[str]:
        return self.HitPart(x, y, topOnly)

    def IsAreaHit(self, area: str, x: float, y: float) -> bool:
        return self._hit_local(x, y)

    def IsPartHit(self, index: int, x: float, y: float) -> bool:
        return self._hit_local(x, y)

    def IsDrawableHit(self, index: int, x: float, y: float) -> bool:
        return self._hit_local(x, y)
