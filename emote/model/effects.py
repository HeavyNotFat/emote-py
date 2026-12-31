from __future__ import annotations

import math
import time
from collections.abc import Callable
from pathlib import Path

from ..asset import EmoteModelError
from ..operation.physics import MAX_PHYSICS_PRECISION
from .base import ModelBase


class EffectsMixin(ModelBase):
    def SetPhysics(self, enabled: bool = True) -> None:
        self._set_physics_enabled(enabled)

    def SetPhysicsPrecision(self, precision: int = MAX_PHYSICS_PRECISION) -> None:
        """调整物理锚点采样和输出频率，不打断正在进行的摆动。

        :param precision: 15 到 60 Hz；默认 60 Hz
        """
        self._physics.SetPrecision(precision)

    def SetPhysicsDepth(self, depth: int | None = None) -> None:
        """限制每条物理链从根开始模拟的段数，切换时重新初始化物理。

        :param depth: 正整数；None 表示使用模型定义的全部段
        """
        if self._physics.SetDepth(depth):
            self._physics_seconds = 0.0
            self._pose_dirty = True

    def SetMouseFollow(self, enabled: bool = True) -> None:
        self._mouse_follow_explicit = True
        self._set_mouse_follow_enabled(enabled)

    def SetViewportOrigin(self, x: float, y: float) -> None:
        origin = (float(x), float(y))
        if not all(map(math.isfinite, origin)):
            raise ValueError("viewport origin must be finite")
        self._viewport_origin = origin

    async def LipSyncAsync(
        self,
        path: str | Path,
        *,
        parameter: str | None = None,
        closed: float | None = None,
        opened: float | None = None,
        clock: Callable[[], float] | None = None,
    ) -> float:
        if self._model is None:
            raise EmoteModelError("no model is loaded")
        duration = await self._lip_sync.Start(
            path, self._model.metadata, parameter=parameter, closed=closed, opened=opened, clock=clock,
        )
        if duration > 0.0:
            self._lip_started_at = time.perf_counter()
            self._pose_dirty = True
        return duration

    def StopLipSync(self) -> None:
        self._lip_sync.Reset()
        self._lip_started_at = None
        self._pose_dirty = True
