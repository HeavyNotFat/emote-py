from __future__ import annotations

from pathlib import Path

import numpy as np

from ..asset import EmoteModel, Timeline
from ..operation.physics import MAX_PHYSICS_PRECISION
from ..shader.gl_api import DEFAULT_BACKGROUND
from .appearance import AppearanceMixin
from .effects import EffectsMixin
from .geometry import GeometryMixin
from .hit import HitMixin
from .parameters import ParameterMixin
from .parts import PartMixin
from .playback import PlaybackMixin
from .view import ViewMixin


class Model(
    GeometryMixin,
    ParameterMixin,
    PartMixin,
    PlaybackMixin,
    ViewMixin,
    AppearanceMixin,
    EffectsMixin,
    HitMixin,
):
    """E-mote 模型、时间轴、视图与绘制状态。"""

    def __init__(
        self,
        path: str | Path | None = None,
        *,
        timeline: int | str | None = None,
        mouse_follow: bool = False,
        physics: bool = False,
        physics_precision: int = MAX_PHYSICS_PRECISION,
        physics_depth: int | None = None,
        blink: bool = False,
        background: tuple[int, ...] | None = DEFAULT_BACKGROUND,
        mesh_segments: int | None = None,
        max_depth: int = 256,
    ) -> None:
        super().__init__(
            background=background,
            mesh_segments=mesh_segments,
            max_depth=max_depth,
            mouse_follow=mouse_follow,
            physics=physics,
            physics_precision=physics_precision,
            physics_depth=physics_depth,
            blink=blink,
        )
        if path is not None:
            self.LoadModelJson(path)
            if timeline is not None:
                self._play_timeline(timeline)
        elif timeline is not None:
            raise ValueError("a model path is required to play a timeline")

    @property
    def model(self) -> EmoteModel | None:
        return self._model

    @property
    def timelines(self) -> list[Timeline]:
        return self._model.timelines if self._model is not None else []

    @property
    def timeline_index(self) -> int | None:
        return self._timeline_index

    @property
    def timeline(self) -> Timeline | None:
        if self._model is None or self._timeline_index is None:
            return None
        return self._model.timelines[self._timeline_index]

    @property
    def speed(self) -> float:
        return self._speed

    @speed.setter
    def speed(self, value: float) -> None:
        self.SetSpeed(value)

    @property
    def timeline_position(self) -> float:
        return self._timeline_time

    @property
    def is_playing(self) -> bool:
        return self._playing

    @property
    def last_evaluation_ms(self) -> float:
        return self._last_evaluation

    @property
    def max_depth(self) -> int:
        return self._max_depth

    @property
    def physics_enabled(self) -> bool:
        return self._physics.enabled

    @property
    def physics_precision(self) -> int:
        return self._physics.precision

    @property
    def physics_depth(self) -> int | None:
        return self._physics.depth

    @property
    def mouse_follow_enabled(self) -> bool:
        return self._mouse_follow.enabled

    @property
    def blink_enabled(self) -> bool:
        return self._blink.enabled

    @property
    def auto_breath_enabled(self) -> bool:
        """返回自动呼吸开关状态，即使当前模型不提供可用参数。"""
        return self._breath.enabled

    @property
    def scale(self) -> float:
        return self._scale

    @property
    def rotation(self) -> float:
        return self._rotation

    @property
    def pose_parameters(self) -> dict[str, float] | None:
        return self._last_pose_parameters

    @property
    def physics_outputs(self) -> dict[str, float]:
        return self._physics.outputs

    @property
    def physics_groups(self) -> dict[str, tuple[str, ...]]:
        return self._physics.groups

    @property
    def mouse_follow_targets(self) -> dict[str, float]:
        return self._mouse_follow.targets

    def Stats(self) -> tuple[int, int, int, float] | None:
        if self._model is None:
            return None
        return len(self._model.atlases), len(self._batches), self.vertex_count, self._last_evaluation

    def LoadModel(self, path: str | Path):
        model = EmoteModel(
            Path(path).expanduser().resolve(),
            mesh_segments=self._mesh_segments,
            max_depth=self._max_depth,
        )
        self._reset_model_state(model)
        bounds = model.chara_bounds
        if bounds is None:
            bounds = model.UnscaledBounds(model.Evaluate(0.0))
        if bounds is not None and bounds[2] > bounds[0] and bounds[3] > bounds[1]:
            self._fit_bounds = bounds
        self._pose_dirty = True
        self.RebuildGeometry()
        return model

    def LoadModelJson(self, path: str | Path, *_, **__) -> EmoteModel:
        return self.LoadModel(path)

    def ClearModel(self) -> None:
        self._reset_model_state(None)
        self._vertex_data = np.empty((0, 4), dtype=np.float32)
        self._batches = []
        self._geometry_version += 1
        self._pose_dirty = False

    def GetModelHomeDir(self) -> str:
        model = self._model
        if model is None:
            return ""
        return str(Path(getattr(model, "path", "")).expanduser().resolve().parent)

    @staticmethod
    def Version() -> int:
        return 3

    @staticmethod
    def IsV2() -> bool:
        return False

    @staticmethod
    def IsV3() -> bool:
        return True

    @staticmethod
    def CreateRenderer(*_, **__) -> None:
        return None

    @staticmethod
    def DestroyRenderer() -> None:
        return None
