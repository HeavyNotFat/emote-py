from __future__ import annotations

from .base import ModelBase


class PartMixin(ModelBase):
    def GetPartCount(self) -> int:
        return len(self._part_ids)

    def GetPartId(self, index: int) -> str:
        return self._part_ids[int(index)]

    def GetPartIds(self) -> list[str]:
        return list(self._part_ids)

    def SetPartOpacity(self, index: int, opacity: float) -> None:
        if not 0 <= index < len(self._part_ids):
            raise IndexError(index)
        self._part_opacity[self._part_ids[index]] = min(1.0, max(0.0, float(opacity)))
        self._pose_dirty = True

    def SetPartScreenColor(self, index: int, r: float, g: float, b: float, a: float) -> None:
        part = self.GetPartId(index)
        multiply, _ = self._part_colors.get(part, ((1.0, 1.0, 1.0, 1.0), (1.0, 1.0, 1.0, 1.0)))
        self._part_colors[part] = (multiply, (float(r), float(g), float(b), float(a)))

    def GetPartScreenColor(self, index: int) -> list[float]:
        part = self.GetPartId(index)
        return list(self._part_colors.get(part, ((1.0,) * 4, (1.0,) * 4))[1])

    def SetPartMultiplyColor(self, index: int, r: float, g: float, b: float, a: float) -> None:
        part = self.GetPartId(index)
        _, screen = self._part_colors.get(part, ((1.0, 1.0, 1.0, 1.0), (1.0, 1.0, 1.0, 1.0)))
        self._part_colors[part] = ((float(r), float(g), float(b), float(a)), screen)

    def GetPartMultiplyColor(self, index: int) -> list[float]:
        part = self.GetPartId(index)
        return list(self._part_colors.get(part, ((1.0,) * 4, (1.0,) * 4))[0])

    def GetDrawableIds(self) -> list[str]:
        return self.GetPartIds()

    def GetDrawableVertices(self, index: int) -> list[float]:
        return []

    def GetDrawableVertexCount(self, index: int) -> int:
        return 0

    def GetDrawableVertexIndexCount(self, index: int) -> int:
        return 0

    def GetDrawableIndices(self, index: int) -> list[int]:
        return []

    def SetDrawableMultiplyColor(self, index: int, r: float, g: float, b: float, a: float) -> None:
        return None

    def SetDrawableScreenColor(self, index: int, r: float, g: float, b: float, a: float) -> None:
        return None
