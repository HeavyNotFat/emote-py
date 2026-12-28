from __future__ import annotations

import time
from pathlib import Path

import numpy as np

from ..asset import EmoteModel, EmoteModelError, Timeline
from .gl_api import GLBase
from .shaders import FRAGMENT_SHADER, VERTEX_SHADER


class EmoteGL(GLBase):
    """E-mote 模型、时间轴和视图状态；OpenGL 细节由 GLBase 处理。"""

    VERTEX_SHADER = VERTEX_SHADER
    FRAGMENT_SHADER = FRAGMENT_SHADER

    def __init__(self, *, mesh_segments: int | None = None) -> None:
        """创建可选的固定细分网格的 E-mote 后端。

        :param mesh_segments: 固定网格细分数；None 使用按尺寸自适应的网格
        """
        super().__init__()

        # None 表示按尺寸自适应网格；固定值会覆盖该启发式。
        self._mesh_segments = None if mesh_segments is None else int(mesh_segments)

        # 模型与时间轴状态。
        self._model: EmoteModel | None = None
        self._timeline_index: int | None = None
        self._timeline_time = 0.0
        self._playing = True
        self._speed = 1.0

        # 手工参数覆盖和视图变换。
        self._parameters: dict[str, float] = {}
        self._zoom = 1.0
        self._pan = [0.0, 0.0]
        self._fit_bounds: tuple[float, float, float, float] | None = None
        self._last_evaluation = 0.0
        self._last_pose_parameters: dict[str, float] | None = None

    @property
    def model(self) -> EmoteModel | None:
        """返回当前加载的 EmoteModel；未加载时为 None。"""
        return self._model

    @property
    def timelines(self) -> list[Timeline]:
        """返回当前模型的时间轴列表。"""
        return self._model.timelines if self._model is not None else []

    @property
    def TimelineIndex(self) -> int | None:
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
        self.SetSpeed(value)

    @property
    def TimelinePosition(self) -> float:
        """返回当前时间轴帧。"""
        return self._timeline_time

    @property
    def IsPlaying(self) -> bool:
        """返回时间轴是否正在自动推进。"""
        return self._playing

    @property
    def LastEvaluationMS(self) -> float:
        """返回最近一次几何重建的 CPU 耗时（毫秒）。"""
        return self._last_evaluation

    def Stats(self) -> tuple[int, int, int, float] | None:
        """返回图集数、图层数、顶点数和求值耗时；未加载模型时返回 None。"""
        if self._model is None:
            return None
        return (
            len(self._model.atlases), len(self._batches),
            self.VertexCount, self._last_evaluation
        )

    def LoadModel(self, path: str | Path) -> EmoteModel:
        """加载 PSB 模型并切换到默认姿态。

        :param path: .psb 文件路径
        :returns: 已解析的 EmoteModel
        :raises EmoteModelError: 模型或图集不受支持时抛出
        """
        # 先构造模型再修改状态，加载失败时仍保留当前姿态可见。
        model = EmoteModel(Path(path).expanduser().resolve(), mesh_segments=self._mesh_segments)
        self._model = model
        self._timeline_index = None
        self._timeline_time = 0.0
        self._parameters.clear()
        self._zoom = 1.0
        self._pan = [0.0, 0.0]
        self._fit_bounds = None
        self._last_pose_parameters = None

        # 适配并暂存默认姿态；实际的 GL 上传发生在下一次 Draw()。
        self._update_fit_bounds()
        self._pose_dirty = True
        self._rebuild_geometry()
        return model

    def ClearModel(self) -> None:
        """卸载当前模型，同时保留已初始化的 OpenGL 对象。"""
        self._model = None
        self._timeline_index = None
        self._timeline_time = 0.0
        self._parameters.clear()
        self._zoom = 1.0
        self._pan = [0.0, 0.0]
        self._fit_bounds = None

        # 丢弃 CPU 几何数据，并强制下一次绘制上传空顶点缓冲。
        self._vertex_data = np.empty((0, 4), dtype=np.float32)
        self._batches = []
        self._geometry_version += 1
        self._uploaded_version = -1
        self._pose_dirty = False
        self._last_pose_parameters = None

    def SetTimeline(self, timeline: int | str | None) -> None:
        """按索引或标签选择时间轴；传入 None 回到默认姿态。

        :param timeline: 时间轴索引、标签或 None
        :raises EmoteModelError: 未加载模型或标签不存在时抛出
        """
        self._timeline_index = self._resolve_timeline(timeline)
        self._timeline_time = 0.0
        self._pose_dirty = True

    def SeekTimeline(self, frame: float) -> None:
        """设置当前时间轴帧。

        :param frame: 时间轴帧；负数按 0 处理
        :raises EmoteModelError: 没有选中时间轴时抛出
        """
        timeline = self.timeline
        if timeline is None:
            raise EmoteModelError("no timeline is selected")

        self._timeline_time = timeline.SampleTime(max(0.0, float(frame)))
        self._pose_dirty = True

    def PlayTimeline(self, timeline: int | str | None = None, *, restart: bool = True) -> bool:
        """选择并开始播放时间轴；省略参数时保留当前选择。

        :param timeline: 时间轴索引、标签或 None
        :param restart: 是否从第 0 帧重新开始
        :returns: 是否存在可播放的时间轴
        """
        if self._model is None:
            return False

        if timeline is not None:
            self.SetTimeline(timeline)

        if self._timeline_index is None:
            return False

        if restart:
            self._timeline_time = 0.0
            self._pose_dirty = True

        self.SetPlaying(True)
        return True

    def SetPlaying(self, playing: bool) -> None:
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

    def SetSpeed(self, speed: float) -> None:
        """设置时间轴播放速度倍率。

        :param speed: 速度倍率；负数按 0 处理
        """
        self._speed = max(0.0, float(speed))

    def Advance(self, seconds: float) -> bool:
        """按真实经过秒数推进当前时间轴。

        :param seconds: 经过的秒数，内部按 60 帧/秒换算
        :returns: 姿态参数是否发生变化
        """
        if not self._playing or self._model is None or self._timeline_index is None:
            return False

        timeline = self._model.timelines[self._timeline_index]
        dt = max(0.0, float(seconds)) * self._speed
        if dt == 0 or timeline.duration <= 0:
            return False

        # 把秒换算为时间轴帧；循环时间轴会回绕，单次时间轴会截断。
        next_time = timeline.SampleTime(self._timeline_time + dt * 60.0)
        if not timeline.loops and next_time >= timeline.duration:
            self._playing = False

        if next_time == self._timeline_time:
            return False

        self._timeline_time = next_time

        # 只有生效参数确实改变时才标记几何需要重建。
        parameters = self._model.ComputeParameters(self._timeline_index, self._timeline_time, self._parameters)
        if parameters == self._last_pose_parameters:
            return False

        self._pose_dirty = True
        return True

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

    def FitView(self) -> None:
        """重新把模型适配到视口，并清除缩放和平移。"""
        self._zoom = 1.0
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

    def ZoomBy(self, factor: float) -> None:
        """以视口中心为锚点缩放。

        :param factor: 缩放倍率，必须大于 0
        :raises ValueError: 倍率不是正数时抛出
        """
        factor = float(factor)
        if factor <= 0:
            raise ValueError("factor must be greater than 0")

        self._zoom = min(8.0, max(0.1, self._zoom * factor))
        self._pose_dirty = True

    def _resolve_timeline(self, timeline: int | str | None) -> int | None:
        """把时间轴索引、标签或 None 转换为索引。

        :param timeline: 时间轴索引、标签或 None
        :returns: 解析后的索引或 None
        :raises EmoteModelError: 未加载模型或标签不存在时抛出
        :raises TypeError: 既不是索引、标签也不是 None 时抛出
        :raises IndexError: 索引越界时抛出
        """
        if timeline is None:
            return None

        if self._model is None:
            raise EmoteModelError("no model is loaded")

        if isinstance(timeline, str):
            return self._model.TimelineIndex(timeline)

        if isinstance(timeline, bool) or not isinstance(timeline, int):
            raise TypeError("timeline must be an index, label or None")

        if timeline < 0 or timeline >= len(self._model.timelines):
            raise IndexError(timeline)
        return timeline

    def _update_fit_bounds(self) -> None:
        """从元数据或默认求值计算自动适配使用的角色边界。"""
        if self._model is None:
            self._fit_bounds = None
            return

        # 优先使用角色标记，否则回退到默认姿态的实际边界。
        bounds = self._model.chara_bounds
        if bounds is None:
            draws = self._model.Evaluate(0.0)
            bounds = self._model.UnscaledBounds(draws)

        if bounds is not None and bounds[2] > bounds[0] and bounds[3] > bounds[1]:
            self._fit_bounds = bounds

    def _view_parameters(self) -> tuple[float, float, float]:
        """返回当前视口、缩放和平移对应的缩放值、水平平移和垂直平移。"""
        if self._fit_bounds is None:
            return 1.0, 0.0, 0.0

        # 在视口内保留 6% 边距适配，再应用缩放和平移。
        left, top, right, bottom = self._fit_bounds
        scale = min(self._width / (right - left), self._height / (bottom - top)) * 0.94 * self._zoom
        pan_x = self._width / 2.0 - (left + right) / 2.0 * scale + self._pan[0]
        pan_y = self._height / 2.0 - (top + bottom) / 2.0 * scale + self._pan[1]
        return scale, pan_x, pan_y

    def _rebuild_geometry(self) -> None:
        """求值当前姿态并生成经过视口投影的交错顶点批次。"""
        if self._model is None:
            self._vertex_data = np.empty((0, 4), dtype=np.float32)
            self._batches = []
            self._pose_dirty = False
            return

        started = time.perf_counter()
        pose_parameters = self._model.ComputeParameters(
            self._timeline_index, self._timeline_time, self._parameters
        )

        # 在基础帧求值；时间轴参数已经包含在 pose_parameters 中。
        draws = self._model.Evaluate(
            0.0,
            timeline_index=self._timeline_index,
            timeline_frame=self._timeline_time,
            parameters=self._parameters,
        )

        scale, pan_x, pan_y = self._view_parameters()
        arrays: list[np.ndarray] = []
        batches: list[tuple[int, int, int, float]] = []
        offset = 0

        # 模型空间 xy 转换为视口像素；uv 坐标保持不变。
        for item in draws:
            array = np.empty_like(item.vertices, dtype=np.float32)
            array[:, 0] = item.vertices[:, 0] * scale + pan_x
            array[:, 1] = item.vertices[:, 1] * scale + pan_y
            array[:, 2:4] = item.vertices[:, 2:4]
            arrays.append(array)
            count = len(array)
            batches.append((item.atlas_index, offset, count, item.opacity))
            offset += count

        # 所有批次共享一个交错 VBO，只有起始偏移不同。
        self._vertex_data = (
            np.ascontiguousarray(np.concatenate(arrays, axis=0))
            if arrays
            else np.empty((0, 4), dtype=np.float32)
        )
        self._batches = batches

        # 统计和版本号用于告知 GLBase 下一次是否需要重新上传 VBO。
        self._last_evaluation = (time.perf_counter() - started) * 1000.0
        self._last_pose_parameters = pose_parameters
        self._geometry_version += 1
        self._pose_dirty = False

    def _texture_token(self) -> object:
        """以当前模型实例作为纹理缓存令牌。"""
        return self._model

    def _texture_sources(self) -> list:
        """返回当前模型的图集列表。"""
        return self._model.atlases if self._model is not None else []
