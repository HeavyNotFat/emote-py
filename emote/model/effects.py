from __future__ import annotations

import math
import time
from collections.abc import Callable
from pathlib import Path

from ..asset import EmoteModelError
from .base import ModelBase


class EffectsMixin(ModelBase):
    def SetPhysics(self, enabled: bool = True) -> None:
        self._set_physics_enabled(enabled)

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
