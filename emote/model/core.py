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
        """创建模型，可在不初始化 OpenGL 的情况下立即加载 PSB。

        :param path: PSB 文件路径；None 创建空模型
        :param timeline: 加载后播放的时间轴名称或索引；None 使用默认姿态
        :param mouse_follow: 是否启用指针跟随
        :param physics: 是否启用模型物理
        :param physics_precision: 物理锚点采样与输出频率，15 至 60 Hz
        :param physics_depth: 每条物理链模拟的段数上限；None 使用完整链条
        :param blink: 是否启用自动眨眼
        :param background: 0 至 255 的 RGB 或 RGBA；None 表示透明背景
        :param mesh_segments: 网格细分数；None 按图标尺寸自适应
        :param max_depth: 图层和子运动允许的最大递归深度
        :raises EmoteModelError: 无法加载模型或找不到指定的时间轴名称
        :raises IndexError: 时间轴索引超出范围
        :raises TypeError: 时间轴不是名称、整数索引或 None
        :raises ValueError: 有时间轴但没有模型路径，或背景、递归深度或物理配置无效
        """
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
        """返回已加载的资源模型；未加载时为 None。"""
        return self._model

    @property
    def timelines(self) -> list[Timeline]:
        """返回当前模型的时间轴列表；未加载时为空。"""
        return self._model.timelines if self._model is not None else []

    @property
    def timeline_index(self) -> int | None:
        """返回选中时间轴的零基索引；没有选中时为 None。"""
        return self._timeline_index

    @property
    def timeline(self) -> Timeline | None:
        """返回选中的时间轴，暂停时也可查询；没有选中时为 None。"""
        if self._model is None or self._timeline_index is None:
            return None
        return self._model.timelines[self._timeline_index]

    @property
    def speed(self) -> float:
        """返回时间轴及动画效果使用的播放速度倍率。"""
        return self._speed

    @speed.setter
    def speed(self, value: float) -> None:
        """设置播放速度倍率。

        :param value: 新的速度倍率；负值按 0 处理
        """
        self.SetSpeed(value)

    @property
    def timeline_position(self) -> float:
        """返回时间轴当前位置，单位为时间轴帧。"""
        return self._timeline_time

    @property
    def is_playing(self) -> bool:
        """返回播放开关状态，不代表模型已选中时间轴。"""
        return self._playing

    @property
    def last_evaluation_ms(self) -> float:
        """返回最近一次 CPU 姿态求值和几何重建耗时，单位为毫秒。"""
        return self._last_evaluation

    @property
    def max_depth(self) -> int:
        """返回图层与子运动求值共用的递归深度上限。"""
        return self._max_depth

    @property
    def physics_enabled(self) -> bool:
        """返回物理开关状态，即使模型没有物理配置。"""
        return self._physics.enabled

    @property
    def physics_precision(self) -> int:
        """返回物理锚点采样与参数输出的目标频率，单位为 Hz。"""
        return self._physics.precision

    @property
    def physics_depth(self) -> int | None:
        """返回每条物理链的模拟段数上限；None 表示使用完整链条。"""
        return self._physics.depth

    @property
    def mouse_follow_enabled(self) -> bool:
        """返回指针跟随开关状态。"""
        return self._mouse_follow.enabled

    @property
    def blink_enabled(self) -> bool:
        """返回自动眨眼开关状态。"""
        return self._blink.enabled

    @property
    def auto_breath_enabled(self) -> bool:
        """返回自动呼吸开关状态，即使当前模型不提供可用参数。"""
        return self._breath.enabled

    @property
    def scale(self) -> float:
        """返回整体视图缩放倍率，不包含自动适配和单轴倍率。"""
        return self._scale

    @property
    def rotation(self) -> float:
        """返回当前顺时针视图角度，单位为度，范围为 [0, 360)。"""
        return self._rotation

    @property
    def pose_parameters(self) -> dict[str, float] | None:
        """返回最近一次求值所使用的姿态参数；未求值时为 None。"""
        return self._last_pose_parameters

    @property
    def physics_outputs(self) -> dict[str, float]:
        """返回物理系统最近一次发布的参数值。"""
        return self._physics.outputs

    @property
    def physics_groups(self) -> dict[str, tuple[str, ...]]:
        """返回各物理类别所驱动的参数名。"""
        return self._physics.groups

    @property
    def mouse_follow_targets(self) -> dict[str, float]:
        """返回指针跟随的目标参数值，而非当前平滑后的值。"""
        return self._mouse_follow.targets

    def Stats(self) -> tuple[int, int, int, float] | None:
        """查询最近一次几何求值的绘制统计，不触发重建。

        :returns: (图集数, 批次数, 顶点数, CPU 求值毫秒数)；未加载时为 None
        """
        if self._model is None:
            return None
        return len(self._model.atlases), len(self._batches), self.vertex_count, self._last_evaluation

    def LoadModel(self, path: str | Path):
        """加载 PSB，重置动作、参数覆盖和视图，再求值默认姿态。

        :param path: PSB 文件路径
        :returns: 已加载的资源模型
        :raises EmoteModelError: 无法读取、解析或求值该模型
        """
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
        """通过兼容入口加载 PSB，而非 JSON 文件。

        :param path: PSB 文件路径
        :param _: 不使用的额外位置参数
        :param __: 不使用的额外关键字参数
        :returns: 已加载的资源模型
        :raises EmoteModelError: 无法读取、解析或求值该模型
        """
        return self.LoadModel(path)

    def ClearModel(self) -> None:
        """卸载模型并清除绘制几何，不销毁 OpenGL 渲染器。"""
        self._reset_model_state(None)
        self._vertex_data = np.empty((0, 4), dtype=np.float32)
        self._batches = []
        self._geometry_version += 1
        self._pose_dirty = False

    def GetModelHomeDir(self) -> str:
        """查询已加载模型所在的目录。

        :returns: 目录的绝对路径；未加载模型时为空字符串
        """
        model = self._model
        if model is None:
            return ""
        return str(Path(getattr(model, "path", "")).expanduser().resolve().parent)

    @staticmethod
    def Version() -> int:
        """查询兼容接口的主版本。

        :returns: 兼容接口版本 3，不是 Python 包的发行版本
        """
        return 3

    @staticmethod
    def IsV2() -> bool:
        """检查是否为 V2 兼容接口。

        :returns: 固定为 False
        """
        return False

    @staticmethod
    def IsV3() -> bool:
        """检查是否为 V3 兼容接口。

        :returns: 固定为 True
        """
        return True

    @staticmethod
    def CreateRenderer(*_, **__) -> None:
        """保留兼容入口，不创建资源；实际初始化由 Initialize 或 Draw 完成。

        :param _: 不使用的位置参数
        :param __: 不使用的关键字参数
        """
        return None

    @staticmethod
    def DestroyRenderer() -> None:
        """保留兼容入口，不销毁资源；使用 Release 释放渲染器。"""
        return None
