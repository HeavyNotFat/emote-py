from __future__ import annotations

import math
import time
from collections.abc import Callable
from pathlib import Path

import numpy as np

from ..asset import EmoteModel, EmoteModelError, Timeline
from ..asset._sampling import _ALPHA_CUTOFF
from ..asset.geometry import _Transform
from ..operation import BlinkSystem, MouseFollowSystem, PhysicsSystem
from ..operation.lip_sync import _LipSync
from ..operation.sensor.hit_test import _hit_test
from .gl_api import GLBase, _DEFAULT_BACKGROUND
from .shaders import FRAGMENT_SHADER, VERTEX_SHADER


class EmoteGL(GLBase):
    """E-mote 模型、时间轴和视图状态；OpenGL 细节由 GLBase 处理。"""

    VERTEX_SHADER = VERTEX_SHADER
    FRAGMENT_SHADER = FRAGMENT_SHADER

    def __init__(
        self,
        path: str | Path | None = None,
        *,
        timeline: int | str | None = None,
        mouse_follow: bool = False,
        physics: bool = False,
        blink: bool = False,
        background: tuple[int, ...] | None = _DEFAULT_BACKGROUND,
        mesh_segments: int | None = None,
        max_depth: int = 256,
    ) -> None:
        """创建 E-mote 后端；可在建立 OpenGL 上下文前加载模型。

        :param path: 可选的模型路径；省略后可用 :meth:`LoadModel` 加载
        :param timeline: 加载后立即播放的时间轴索引或标签
        :param mouse_follow: 是否跟随宿主通过 :meth:`SetMousePosition` 传入的指针
        :param physics: 是否启用物理演算
        :param blink: 是否启用自动眨眼
        :param background: 背景色；None 表示透明
        :param mesh_segments: 固定网格细分数；None 使用按尺寸自适应的网格
        :param max_depth: 图层与运动树允许的最大递归深度
        :raises ValueError: 深度无效，或在没有模型路径时指定时间轴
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

        self._parameters: dict[str, float] = {}
        self._scale = 1.0
        self._rotation = 0.0
        self._pan = [0.0, 0.0]
        self._viewport_origin = (0.0, 0.0)
        self._fit_bounds: tuple[float, float, float, float] | None = None
        self._last_evaluation = 0.0
        self._last_pose_parameters: dict[str, float] | None = None

        self._physics = PhysicsSystem()
        self._blink = BlinkSystem()
        self._mouse_follow = MouseFollowSystem()
        self._lip_sync = _LipSync()
        self._lip_started_at: float | None = None
        self._physics_seconds = 0.0

        self._physics._set_enabled(physics)
        self._blink._set_enabled(blink)
        self._mouse_follow._set_enabled(mouse_follow)
        if path is not None:
            self._load_model(path, timeline=timeline)
        elif timeline is not None:
            raise ValueError("a model path is required to play a timeline")

    @property
    def model(self) -> EmoteModel | None:
        """返回当前加载的 EmoteModel；未加载时为 None。"""
        return self._model

    @property
    def timelines(self) -> list[Timeline]:
        """返回当前模型的时间轴列表。"""
        return self._model.timelines if self._model is not None else []

    @property
    def timeline_index(self) -> int | None:
        """返回当前时间轴索引；None 表示默认姿态。"""
        return self._timeline_index

    @property
    def timeline(self) -> Timeline | None:
        """返回当前 Timeline；未选择时为 None。"""
        if self._model is None or self._timeline_index is None:
            return None
        return self._model.timelines[self._timeline_index]

    @property
    def speed(self) -> float:
        """返回播放速度倍率。"""
        return self._speed

    @speed.setter
    def speed(self, value: float) -> None:
        """设置播放速度倍率。

        :param value: 新的速度倍率
        """
        self._set_speed(value)

    @property
    def timeline_position(self) -> float:
        """返回当前时间轴帧。"""
        return self._timeline_time

    @property
    def is_playing(self) -> bool:
        """返回时间轴是否正在自动推进。"""
        return self._playing

    @property
    def last_evaluation_ms(self) -> float:
        """返回最近一次几何重建的 CPU 耗时（毫秒）。"""
        return self._last_evaluation

    @property
    def max_depth(self) -> int:
        """返回图层与运动树的递归深度上限。"""
        return self._max_depth

    @property
    def physics_enabled(self) -> bool:
        """返回物理系统是否启用。"""
        return self._physics.enabled

    @property
    def mouse_follow_enabled(self) -> bool:
        """返回指针跟随是否启用。"""
        return self._mouse_follow.enabled

    @property
    def blink_enabled(self) -> bool:
        """返回自动眨眼是否启用。"""
        return self._blink.enabled

    @property
    def scale(self) -> float:
        return self._scale

    @property
    def rotation(self) -> float:
        return self._rotation

    def Stats(self) -> tuple[int, int, int, float] | None:
        """返回图集数、图层数、顶点数和求值耗时；未加载模型时返回 None。"""
        if self._model is None:
            return None
        return (
            len(self._model.atlases), len(self._batches),
            self.vertex_count, self._last_evaluation
        )

    def _load_model(self, path: str | Path, *, timeline: int | str | None = None) -> EmoteModel:
        """加载模型；若指定时间轴，则加载后立即播放。

        :param path: .psb 文件路径
        :param timeline: 可选的时间轴索引或标签
        :returns: 已解析的 EmoteModel
        :raises EmoteModelError: 模型或图集不受支持时抛出
        """
        # 先构造模型再修改状态，加载失败时仍保留当前姿态可见。
        model = EmoteModel(
            Path(path).expanduser().resolve(),
            mesh_segments=self._mesh_segments,
            max_depth=self._max_depth,
        )
        index = self._resolve_timeline(timeline, model)
        self._reset_model_state(model)

        bounds = model.chara_bounds
        if bounds is None:
            bounds = model._unscaled_bounds(model._evaluate(0.0))
        if bounds is not None and bounds[2] > bounds[0] and bounds[3] > bounds[1]:
            self._fit_bounds = bounds

        if index is not None:
            self._timeline_index = index
            self._playing = True
        self._pose_dirty = True
        self._rebuild_geometry()
        return model

    LoadModel = _load_model

    def ClearModel(self) -> None:
        """卸载当前模型，同时保留已初始化的 OpenGL 对象。"""
        self._reset_model_state(None)
        self._vertex_data = np.empty((0, 4), dtype=np.float32)
        self._batches = []
        self._geometry_version += 1
        self._pose_dirty = False

    def _reset_model_state(self, model: EmoteModel | None) -> None:
        self._model = model
        self._timeline_index = None
        self._timeline_time = 0.0
        self._last_frame_time = None
        self._parameters.clear()
        self._scale = 1.0
        self._rotation = 0.0
        self._pan = [0.0, 0.0]
        self._fit_bounds = None
        self._last_pose_parameters = None
        metadata = model.metadata if model is not None else None
        self._physics._reset(metadata)
        self._blink._reset(metadata)
        self._mouse_follow._reset(metadata)
        self._lip_sync._reset()
        self._lip_started_at = None
        self._physics_seconds = 0.0

    def _set_timeline(self, timeline: int | str | None) -> None:
        """按索引或标签选择时间轴；传入 None 回到默认姿态。

        :param timeline: 时间轴索引、标签或 None
        :raises EmoteModelError: 未加载模型或标签不存在时抛出
        """
        self._timeline_index = self._resolve_timeline(timeline, self._model)
        self._timeline_time = 0.0
        self._pose_dirty = True

    SetTimeline = _set_timeline

    def SeekTimeline(self, frame: float) -> None:
        """设置当前时间轴帧。

        :param frame: 时间轴帧；负数按 0 处理
        :raises EmoteModelError: 没有选中时间轴时抛出
        """
        timeline = self.timeline
        if timeline is None:
            raise EmoteModelError("no timeline is selected")

        self._timeline_time = timeline._sample_time(float(frame))
        self._pose_dirty = True

    def PlayTimeline(self, timeline: int | str | None = None, *, restart: bool = True) -> bool:
        """选择并开始播放时间轴；省略参数时保留当前选择。

        :param timeline: 时间轴索引、标签或 None
        :param restart: 是否从第 0 帧重新开始
        :returns: 是否存在可播放的时间轴
        """
        if self._model is None:
            return False

        index = self._timeline_index
        if timeline is not None:
            index = self._resolve_timeline(timeline, self._model)
        if index is None:
            return False

        if index != self._timeline_index or restart:
            self._timeline_index = index
            self._timeline_time = 0.0
            self._pose_dirty = True

        self._set_playing(True)
        return True

    def _set_playing(self, playing: bool) -> None:
        """设置播放状态；播放结束后再次调用可从头重播非循环时间轴。"""
        self._playing = bool(playing)
        timeline = self.timeline

        # 播放结束的单次时间轴会在再次播放时从头开始。
        if (
            self._playing
            and timeline is not None
            and not timeline.loops
            and self._timeline_time >= timeline.duration > 0
        ):
            self._timeline_time = 0.0
            self._pose_dirty = True

    SetPlaying = _set_playing

    def _set_speed(self, speed: float) -> None:
        """设置时间轴播放速度倍率。

        :param speed: 速度倍率；负数按 0 处理
        """
        self._speed = max(0.0, float(speed))

    SetSpeed = _set_speed

    def _advance(self, seconds: float | None = None) -> bool:
        """按真实经过秒数推进时间轴和已启用的自动动画。

        :param seconds: 经过的秒数；省略则自动计时，单步最多 0.1 秒
        :returns: 是否发生了需要重绘的可见状态变化
        """
        if self._model is None:
            return False

        if seconds is None:
            now = time.perf_counter()
            previous = self._last_frame_time
            elapsed = max(0.0, now - previous) if previous is not None else 0.0
            self._last_frame_time = now
            dt = min(elapsed, 0.1) * self._speed
            lip_elapsed = elapsed
            if self._lip_started_at is not None:
                start = self._lip_started_at
                if previous is not None:
                    start = max(previous, start)
                lip_elapsed = max(0.0, now - start)
        else:
            self._last_frame_time = None
            lip_elapsed = max(0.0, float(seconds))
            dt = lip_elapsed * self._speed

        self._lip_started_at = None
        changed = self._lip_sync._update(lip_elapsed)
        if dt == 0:
            self._pose_dirty |= changed
            return changed

        if self._playing and self._timeline_index is not None:
            timeline = self._model.timelines[self._timeline_index]
            next_time = timeline._sample_time(self._timeline_time + dt * 60.0)
            if not timeline.loops and next_time >= timeline.duration > 0:
                self._playing = False
            if next_time != self._timeline_time:
                self._timeline_time = next_time
                changed = True

        if self._blink._update(dt):
            changed = True
        if self._mouse_follow.enabled:
            self._sync_mouse_viewport()
            if self._mouse_follow._update(dt):
                changed = True
        if self._physics.enabled:
            self._physics_seconds += dt
            changed = True

        if changed:
            self._pose_dirty = True
        return changed

    Advance = _advance

    def Render(self, seconds: float | None = None) -> None:
        """在当前 OpenGL 上下文中推进并绘制一帧。

        :param seconds: 经过的秒数；省略则自动计时，无需先调用 Advance
        """
        self._advance(seconds)
        self._draw()

    def SetParameter(self, name: str, value: float) -> None:
        """设置一个手工 E-mote 参数覆盖。

        :param name: 参数名，例如 head_LR
        :param value: 参数值
        """
        self._parameters[str(name)] = float(value)
        self._pose_dirty = True

    def ClearParameter(self) -> None:
        """清除全部手工参数覆盖。"""
        self._parameters.clear()
        self._pose_dirty = True

    def SetPhysics(self, enabled: bool = True) -> None:
        """打开或关闭物理演算。

        物理系统默认关闭。启用后，下一次重建几何时会先求值锚点，再按
        ``Advance()`` 累计的时间推进胸、头发和配件的摆动。

        :param enabled: 是否启用物理演算
        """
        if self._physics._set_enabled(enabled):
            self._physics_seconds = 0.0
            self._pose_dirty = True

    SetPhysicsSystemEnable = SetPhysics

    def SetMouseFollow(self, enabled: bool = True) -> None:
        """打开或关闭指针跟随。

        位置通过 :meth:`SetMousePosition` 由宿主提供；没有坐标时不覆盖动画参数。

        :param enabled: 是否启用指针跟随
        """
        if self._mouse_follow._set_enabled(enabled):
            self._pose_dirty = True

    SetMouseFollowEnable = SetMouseFollow

    def SetMousePosition(self, x: float, y: float) -> None:
        """设置指针跟随的目标，由 :meth:`Render` 或 :meth:`Advance` 平滑更新。

        :param x: 相对于视口左上角的逻辑像素 x 坐标
        :param y: 相对于视口左上角的逻辑像素 y 坐标
        :raises ValueError: 坐标不是有限值时抛出
        """
        x, y = float(x), float(y)
        if not (math.isfinite(x) and math.isfinite(y)):
            raise ValueError("mouse position must be finite")
        self._sync_mouse_viewport()
        self._mouse_follow._set_pointer(x, y)

    def SetViewportOrigin(self, x: float, y: float) -> None:
        """记录视口左上角的全局逻辑像素坐标，供 :meth:`IsInModelArea` 使用。

        :param x: 视口左上角的全局 x 坐标
        :param y: 视口左上角的全局 y 坐标
        :raises ValueError: 坐标不是有限值时抛出
        """
        origin = (float(x), float(y))
        if not all(map(math.isfinite, origin)):
            raise ValueError("viewport origin must be finite")
        self._viewport_origin = origin

    def IsInModelArea(self, x: float, y: float) -> bool:
        """判断屏幕位置是否命中模型的可见区域；无需 OpenGL 上下文。

        :param x: 屏幕全局逻辑像素 x 坐标
        :param y: 屏幕全局逻辑像素 y 坐标
        :returns: 是否命中当前姿态中未被遮罩或透明度剔除的模型网格
        """
        model = self._model
        if model is None:
            return False
        x = float(x) - self._viewport_origin[0]
        y = float(y) - self._viewport_origin[1]
        if not (0 <= x < self._width and 0 <= y < self._height):
            return False
        alpha = self._material._alpha_at(x, y, self._width, self._height)
        if alpha <= _ALPHA_CUTOFF:
            return False
        if self._pose_dirty:
            self._rebuild_geometry()
        return _hit_test(x, y, self._vertex_data, self._batches, model.atlases, alpha=alpha)

    async def LipSyncAsync(
        self,
        path: str | Path,
        *,
        parameter: str | None = None,
        closed: float | None = None,
        opened: float | None = None,
        clock: Callable[[], float] | None = None,
    ) -> float:
        """异步分析 PCM WAV，随后在帧循环中按音量驱动嘴部，不播放音频。

        :param path: PCM WAV 路径
        :param parameter: 口型参数名；省略时在模型中自动查找
        :param closed: 闭嘴数值；省略时自动取模型范围
        :param opened: 张嘴数值；省略时自动取模型范围
        :param clock: 返回播放器位置（秒）的回调；省略时用帧间隔推进
        :returns: 音频时长（秒）；请求作废时返回 0
        :raises EmoteModelError: 没有加载模型时抛出
        """
        if self._model is None:
            raise EmoteModelError("no model is loaded")
        duration = await self._lip_sync._start(
            path, self._model.metadata, parameter=parameter, closed=closed, opened=opened, clock=clock,
        )
        if duration > 0.0:
            self._lip_started_at = time.perf_counter()
            self._pose_dirty = True
        return duration

    def StopLipSync(self) -> None:
        """停止口型并恢复原来的嘴部参数，未完成的分析不会生效。"""
        self._lip_sync._reset()
        self._lip_started_at = None
        self._pose_dirty = True

    def SetBlink(self, enabled: bool = True) -> None:
        """打开或关闭自动眨眼。

        自动眨眼默认关闭；启用后读取模型的 eyeControl 元数据，按随机间隔
        推进闭眼、保持和睁眼阶段。

        :param enabled: 是否启用自动眨眼
        """
        if self._blink._set_enabled(enabled):
            self._pose_dirty = True

    SetBlinkEyeEnable = SetBlink

    def SetColor(self, color: tuple[float, ...] | None = None) -> None:
        """对模型图层乘上 RGB/RGBA，不改变窗口背景。

        :param color: 0..255 的 RGB 或 RGBA；None 恢复原色
        :raises ValueError: 分量个数或范围无效时抛出
        """
        self._material._set_color(color)

    def SetMask(
        self, image: np.ndarray | None = None, *, rect: tuple[float, float, float, float] | None = None
    ) -> None:
        """设置按视口投影的 Alpha 遮罩；遮罩范围外不绘制模型。

        :param image: uint8/bool 灰度图或 RGBA 数组；None 清除遮罩
        :param rect: 相对于视口的 (x, y, 宽, 高)；省略时覆盖整个视口
        :raises ValueError: 图像类型、形状或范围无效时抛出
        """
        self._material._set_mask(image, rect)

    def FitView(self) -> None:
        """重新适配视口，并重置缩放、旋转和平移。"""
        self._scale = 1.0
        self._rotation = 0.0
        self._pan = [0.0, 0.0]
        self._pose_dirty = True

    def PanBy(self, dx: float, dy: float) -> None:
        """按视口像素平移视图。

        :param dx: 水平像素偏移
        :param dy: 垂直像素偏移
        """
        self._pan[0] += float(dx)
        self._pan[1] += float(dy)
        self._pose_dirty = True

    def SetRotation(self, degrees: float) -> None:
        """围绕模型中心设置绝对旋转角度。

        :param degrees: 角度；正值顺时针，0 表示不旋转
        :raises ValueError: 角度不是有限值时抛出
        """
        degrees = float(degrees)
        if not math.isfinite(degrees):
            raise ValueError("rotation must be finite")
        degrees %= 360.0
        if degrees != self._rotation:
            self._rotation = degrees
            self._pose_dirty = True

    def SetScale(self, scale: float) -> None:
        """围绕模型中心设置相对于自动适配尺寸的绝对倍率。

        :param scale: 有限正数；1 表示自动适配尺寸
        :raises ValueError: 倍率不是有限正数时抛出
        """
        self._set_scale(self._positive_scale(scale))

    def ZoomBy(self, factor: float) -> None:
        """在当前倍率上进行相对缩放。

        :param factor: 缩放倍率，必须大于 0
        :raises ValueError: 倍率不是有限正数时抛出
        """
        scale = self._scale * self._positive_scale(factor)
        self._set_scale(min(8.0, max(0.1, scale)))

    @staticmethod
    def _positive_scale(value: float) -> float:
        value = float(value)
        if not math.isfinite(value) or value <= 0.0:
            raise ValueError("scale must be finite and greater than 0")
        return value

    def _set_scale(self, scale: float) -> None:
        if scale != self._scale:
            self._scale = scale
            self._pose_dirty = True

    @staticmethod
    def _resolve_timeline(timeline: int | str | None, model: EmoteModel | None) -> int | None:
        """把时间轴索引、标签或 None 转换为索引。

        :param timeline: 时间轴索引、标签或 None
        :param model: 时间轴所属模型
        :returns: 解析后的索引或 None
        :raises EmoteModelError: 未加载模型或标签不存在时抛出
        :raises TypeError: 既不是索引、标签也不是 None 时抛出
        :raises IndexError: 索引越界时抛出
        """
        if timeline is None:
            return None

        if model is None:
            raise EmoteModelError("no model is loaded")

        if isinstance(timeline, str):
            return model._timeline_index(timeline)

        if isinstance(timeline, bool) or not isinstance(timeline, int):
            raise TypeError("timeline must be an index, label or None")

        if timeline < 0 or timeline >= len(model.timelines):
            raise IndexError(timeline)
        return timeline

    def _sync_mouse_viewport(self) -> None:
        self._mouse_follow._set_viewport(
            self._width,
            self._height,
            self._width / 2.0 + self._pan[0],
            self._height / 2.0 + self._pan[1],
        )

    def _view_transform(self) -> _Transform:
        scale = self._scale
        pivot_x = pivot_y = 0.0
        x, y = self._pan
        if self._fit_bounds is not None:
            left, top, right, bottom = self._fit_bounds
            # 自动适配以未旋转的边界为准，避免转动时模型大小变化。
            scale *= min(self._width / (right - left), self._height / (bottom - top)) * 0.94
            pivot_x, pivot_y = (left + right) / 2.0, (top + bottom) / 2.0
            x += self._width / 2.0
            y += self._height / 2.0

        angle = math.radians(self._rotation)
        cos = math.cos(angle) * scale
        sin = math.sin(angle) * scale
        return _Transform(
            a=cos, b=sin, c=-sin, d=cos,
            x=x - cos * pivot_x + sin * pivot_y,
            y=y - sin * pivot_x - cos * pivot_y,
        )

    def _build_pose_parameters(self, model: EmoteModel) -> dict[str, float]:
        parameters = model._compute_parameters(
            self._timeline_index, self._timeline_time, self._parameters
        )
        self._mouse_follow._apply(parameters)
        self._blink._apply(parameters)
        if self._physics.enabled:
            # 锚点取自上一轮物理输出叠加后的姿态；手工参数始终优先。
            anchors = dict.fromkeys(self._physics.anchor_labels, (0.0, 0.0, 0.0))
            anchor_parameters = {**parameters, **self._physics.outputs, **self._parameters}
            model._evaluate(0.0, parameters=anchor_parameters, anchors=anchors)
            self._physics._update(self._physics_seconds, anchors)
            self._physics_seconds = 0.0
            parameters.update(self._physics.outputs)
        self._lip_sync._apply(parameters)
        parameters.update(self._parameters)
        return parameters

    def _rebuild_geometry(self) -> None:
        """求值当前姿态并生成经过视口投影的交错顶点批次。"""
        model = self._model
        if model is None:
            self._pose_dirty = False
            return

        started = time.perf_counter()
        pose_parameters = self._build_pose_parameters(model)
        draws = model._evaluate(0.0, parameters=pose_parameters)

        view = self._view_transform()
        vertex_count = sum(len(item.vertices) for item in draws)
        vertex_data = np.empty((vertex_count, 4), dtype=np.float32)
        batches: list[tuple[int, int, int, float]] = []
        offset = 0

        for item in draws:
            count = len(item.vertices)
            array = vertex_data[offset:offset + count]
            array[:, 0], array[:, 1] = view.point(item.vertices[:, 0], item.vertices[:, 1])
            array[:, 2:4] = item.vertices[:, 2:4]
            batches.append((item.atlas_index, offset, count, item.opacity))
            offset += count

        self._vertex_data = vertex_data
        self._batches = batches

        self._last_evaluation = (time.perf_counter() - started) * 1000.0
        self._last_pose_parameters = pose_parameters
        self._geometry_version += 1
        self._pose_dirty = False

    def _release(self) -> None:
        super()._release()
        if self._lip_sync.active:
            self._pose_dirty = True
        self._lip_sync._reset()
        self._lip_started_at = None
        self._last_frame_time = None

    def _texture_token(self) -> object:
        """以当前模型实例作为纹理缓存令牌。"""
        return self._model

    def _texture_sources(self) -> list:
        """返回当前模型的图集列表。"""
        return self._model.atlases if self._model is not None else []
