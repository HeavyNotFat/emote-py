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
        """切换模型的物理摆动；修改开关时重置累积的模拟状态。

        :param enabled: 是否启用物理模拟
        """
        self._set_physics_enabled(enabled)

    def SetPhysicsPrecision(self, precision: int = MAX_PHYSICS_PRECISION) -> None:
        """调整物理锚点采样和输出频率，不打断正在进行的摆动。

        :param precision: 15 到 60 Hz 的整数；默认 60 Hz
        :raises ValueError: 频率不是指定范围内的整数
        """
        self._physics.SetPrecision(precision)

    def SetPhysicsDepth(self, depth: int | None = None) -> None:
        """限制每条物理链从根开始模拟的段数，切换时重新初始化物理。

        :param depth: 正整数；None 表示使用模型定义的全部段
        :raises ValueError: 深度不是正整数或 None
        """
        if self._physics.SetDepth(depth):
            self._physics_seconds = 0.0
            self._pose_dirty = True

    def SetMouseFollow(self, enabled: bool = True) -> None:
        """显式设置指针跟随开关，使后续 :meth:`Drag` 不再自动开启跟随。

        :param enabled: 是否让模型的视线、头部和身体朝向随指针变化
        """
        self._mouse_follow_explicit = True
        self._set_mouse_follow_enabled(enabled)

    def SetViewportOrigin(self, x: float, y: float) -> None:
        """设置全局命中测试使用的视口左上角，不移动模型。

        :param x: 左上角的全局横坐标，单位为逻辑像素
        :param y: 左上角的全局纵坐标，单位为逻辑像素
        :raises ValueError: 视口原点坐标不是有限数值
        """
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
        """异步分析 WAV 并启用口型同步；音频由调用方自行播放。

        :param path: 本地未压缩整数 PCM WAV 文件的路径
        :param parameter: 嘴部控制参数的标签；省略时从模型中自动选择
        :param closed: 闭嘴参数值；省略时使用模型参数范围的下限
        :param opened: 张嘴参数值；省略时使用模型参数范围的上限
        :param clock: 播放器位置回调，返回距 WAV 开头的秒数；省略时按帧间隔推进
        :returns: WAV 时长（秒）；分析请求被取代或失效时为 0.0
        :raises EmoteModelError: 尚未加载模型
        :raises TypeError: 播放器时钟不可调用，或端点的类型不支持转换为浮点数
        :raises ValueError: 嘴部参数、端点或 WAV 数据无效
        :raises OSError: 无法打开或读取 WAV 文件
        """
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
        """清除口型覆盖并使尚未完成的分析失效，不停止宿主播放的音频。"""
        self._lip_sync.Reset()
        self._lip_started_at = None
        self._pose_dirty = True
