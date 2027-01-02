from __future__ import annotations

import math

from ..asset import EmoteModel, EmoteModelError
from ..operation import BlinkSystem, BreathSystem, MouseFollowSystem, PhysicsSystem
from ..operation.lip_sync import LipSync
from ..operation.physics import MAX_PHYSICS_PRECISION
from ..shader.gl_api import DEFAULT_BACKGROUND, GLBase
from ..shader.material import AlphaMask
from ..shader.shaders import FRAGMENT_SHADER, VERTEX_SHADER


class ModelBase(GLBase):
    """共享模型状态与跨模块辅助逻辑。"""

    VERTEX_SHADER = VERTEX_SHADER
    FRAGMENT_SHADER = FRAGMENT_SHADER

    def __init__(
        self,
        *,
        background: tuple[int, ...] | None = DEFAULT_BACKGROUND,
        mesh_segments: int | None = None,
        max_depth: int = 256,
        mouse_follow: bool = False,
        physics: bool = False,
        physics_precision: int = MAX_PHYSICS_PRECISION,
        physics_depth: int | None = None,
        blink: bool = False,
    ) -> None:
        """创建各模型扩展共用的初始状态，不创建 GPU 资源。

        :param background: 0 至 255 的 RGB 或 RGBA；None 表示透明背景
        :param mesh_segments: 网格细分数；None 按图标尺寸自适应
        :param max_depth: 图层和子运动允许的最大递归深度，至少为 1
        :param mouse_follow: 指针跟随初始开关
        :param physics: 物理模拟初始开关
        :param physics_precision: 物理锚点采样与输出频率，15 至 60 Hz
        :param physics_depth: 每条物理链的模拟段数上限；None 使用完整链条
        :param blink: 自动眨眼初始开关
        :raises ValueError: 背景、递归深度或物理配置无效
        """
        super().__init__(background=background)
        self._mesh_segments = None if mesh_segments is None else int(mesh_segments)
        self._max_depth = int(max_depth)
        if self._max_depth < 1:
            raise ValueError("max_depth must be at least 1")
        self._model: EmoteModel | None = None
        self._timeline_index: int | None = None
        self._timeline_time = 0.0
        self._playing = True
        self._speed = 1.0
        self._last_frame_time: float | None = None
        self._weighted_parameters: dict[str, tuple[float, float]] = {}
        self._parameter_offsets: dict[str, float] = {}
        self._saved_parameters: tuple[dict[str, tuple[float, float]], dict[str, float]] | None = None
        self._part_opacity: dict[str, float] = {}
        self._part_ids: list[str] = []
        self._part_colors: dict[str, tuple[tuple[float, ...], tuple[float, ...]]] = {}
        self._active_motion: tuple[str, int, object, object] | None = None
        self._expression_id: str | None = None
        self._scale = 1.0
        self._scale_x = 1.0
        self._scale_y = 1.0
        self._rotation = 0.0
        self._pan = [0.0, 0.0]
        self._viewport_origin = (0.0, 0.0)
        self._fit_bounds: tuple[float, float, float, float] | None = None
        self._bounds_stamp: tuple[int, float, AlphaMask | None] | None = None
        self._bounds_cache: dict[bool, tuple[int, int, int, int] | None] = {}
        self._last_evaluation = 0.0
        self._last_pose_parameters: dict[str, float] | None = None
        self._physics = PhysicsSystem(precision=physics_precision, depth=physics_depth)
        self._blink = BlinkSystem()
        self._breath = BreathSystem()
        self._mouse_follow = MouseFollowSystem()
        self._lip_sync = LipSync()
        self._lip_started_at: float | None = None
        self._physics_seconds = 0.0
        self._mouse_follow_explicit = False
        self._physics.SetEnable(physics)
        self._blink.SetEnable(blink)
        self._mouse_follow.SetEnable(mouse_follow)

    def _resolve_timeline(self, timeline: int | str | None, model: EmoteModel | None) -> int | None:
        if timeline is None:
            return None
        if model is None:
            raise EmoteModelError("no model is loaded")
        if isinstance(timeline, str):
            return model.TimelineIndex(timeline)
        if isinstance(timeline, bool) or not isinstance(timeline, int):
            raise TypeError("timeline must be an index, label or None")
        if timeline < 0 or timeline >= len(model.timelines):
            raise IndexError(timeline)
        return timeline

    def _sync_mouse_viewport(self) -> None:
        self._mouse_follow.SetViewport(
            self._width,
            self._height,
            self._width / 2.0 + self._pan[0],
            self._height / 2.0 + self._pan[1],
        )

    def _set_physics_enabled(self, enabled: bool) -> None:
        if self._physics.SetEnable(enabled):
            self._physics_seconds = 0.0
            self._pose_dirty = True

    def _set_mouse_follow_enabled(self, enabled: bool) -> None:
        if self._mouse_follow.SetEnable(enabled):
            self._pose_dirty = True

    def _set_mouse_position(self, x: float, y: float) -> None:
        x, y = float(x), float(y)
        if not (math.isfinite(x) and math.isfinite(y)):
            raise ValueError("mouse position must be finite")
        self._sync_mouse_viewport()
        self._mouse_follow.SetPointer(x, y)

    def _set_blink_enabled(self, enabled: bool) -> None:
        if self._blink.SetEnable(enabled):
            self._pose_dirty = True

    def _apply_parameter_overrides(self, parameters: dict[str, float]) -> None:
        for label, (value, weight) in self._weighted_parameters.items():
            current = parameters.get(label, 0.0)
            parameters[label] = current * (1.0 - weight) + value * weight
        for label, offset in self._parameter_offsets.items():
            parameters[label] = parameters.get(label, 0.0) + offset

    def _reset_model_state(self, model: EmoteModel | None) -> None:
        self._model = model
        self._timeline_index = None
        self._timeline_time = 0.0
        self._last_frame_time = None
        self._weighted_parameters.clear()
        self._parameter_offsets.clear()
        self._saved_parameters = None
        self._part_opacity.clear()
        self._part_ids = []
        self._part_colors.clear()
        self._active_motion = None
        self._expression_id = None
        self._scale = 1.0
        self._scale_x = 1.0
        self._scale_y = 1.0
        self._rotation = 0.0
        self._pan = [0.0, 0.0]
        self._fit_bounds = None
        self._bounds_stamp = None
        self._bounds_cache.clear()
        self._last_pose_parameters = None
        metadata = model.metadata if model is not None else None
        self._physics.Reset(metadata)
        self._blink.Reset(metadata)
        self._breath.Reset(metadata)
        self._mouse_follow.Reset(metadata)
        self._lip_sync.Reset()
        self._lip_started_at = None
        self._physics_seconds = 0.0

    def _on_release(self) -> None:
        if self._lip_sync.active:
            self._pose_dirty = True
        self._lip_sync.Reset()
        self._lip_started_at = None
        self._last_frame_time = None
