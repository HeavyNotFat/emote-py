from __future__ import annotations

import inspect
import random
import time
from collections.abc import Callable
from pathlib import Path

from ..asset import EmoteModelError
from .base import ModelBase


def _invoke_callback(callback: Callable[..., None] | None, *args: object) -> None:
    if callback is None:
        return
    try:
        signature = inspect.signature(callback)
    except (TypeError, ValueError):
        callback(*args)
        return
    positional = [
        parameter for parameter in signature.parameters.values()
        if parameter.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
    ]
    has_varargs = any(
        parameter.kind == inspect.Parameter.VAR_POSITIONAL for parameter in signature.parameters.values()
    )
    callback(*(args if has_varargs else args[:len(positional)]))


class PlaybackMixin(ModelBase):
    def _set_timeline(self, timeline: int | str | None) -> None:
        self._timeline_index = self._resolve_timeline(timeline, self._model)
        self._timeline_time = 0.0
        self._pose_dirty = True

    def SeekTimeline(self, frame: float) -> None:
        """将当前时间轴定位到指定帧，不改变播放状态。

        :param frame: 目标帧；非循环时间轴限制在有效范围内，循环时间轴会回绕
        :raises EmoteModelError: 没有选中时间轴
        """
        timeline = self.timeline
        if timeline is None:
            raise EmoteModelError("no timeline is selected")
        self._timeline_time = timeline.SampleTime(float(frame))
        self._pose_dirty = True

    def _play_timeline(self, timeline: int | str | None = None, *, restart: bool = True) -> bool:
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
        self.SetPlaying(True)
        return True

    def SetPlaying(self, playing: bool) -> None:
        """暂停或继续推进当前时间轴，不暂停已启用的效果。

        :param playing: 是否播放；继续播放已到末尾的非循环时间轴时从头开始
        """
        self._playing = bool(playing)
        timeline = self.timeline
        if (
            self._playing
            and timeline is not None
            and not timeline.loops
            and self._timeline_time >= timeline.duration > 0
        ):
            self._timeline_time = 0.0
            self._pose_dirty = True

    def SetSpeed(self, speed: float) -> None:
        """调整时间轴及动画效果的推进速度，不改变口型同步速度。

        :param speed: 速率倍率；1 为原速，负值按 0 处理
        """
        self._speed = max(0.0, float(speed))

    def _advance(self, seconds: float | None = None) -> bool:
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
        changed = self._lip_sync.Update(lip_elapsed)
        if dt == 0:
            self._pose_dirty |= changed
            return changed
        if self._playing and self._timeline_index is not None:
            timeline = self._model.timelines[self._timeline_index]
            next_time = timeline.SampleTime(self._timeline_time + dt * 60.0)
            if not timeline.loops and next_time >= timeline.duration > 0:
                self._playing = False
                self._finish_active_motion()
            if next_time != self._timeline_time:
                self._timeline_time = next_time
                changed = True
        if self._breath.Update(dt):
            changed = True
        if self._blink.Update(dt):
            changed = True
        if self._mouse_follow.enabled:
            self._sync_mouse_viewport()
            if self._mouse_follow.Update(dt):
                changed = True
        if self._physics.active:
            self._physics_seconds += dt
            changed = True
        if changed:
            self._pose_dirty = True
        return changed

    def Update(self, deltaSecs: float = -1.0) -> None:
        """推进当前时间轴和已启用的效果，不执行绘制。

        :param deltaSecs: 经过的秒数；负值或 None 使用单调时钟估算
        :raises ValueError: 活动口型同步的步长或播放器位置不是有限数值
        """
        if deltaSecs is None or deltaSecs < 0:
            self._advance(None)
        else:
            self._advance(float(deltaSecs))

    def UpdateMotion(self, deltaSecs: float) -> bool:
        """按指定时长推进时间轴及已启用的效果，而非仅更新动作。

        :param deltaSecs: 经过的秒数；负值按 0 处理
        :returns: 本次推进使姿态需要重算时为 True；未加载模型时为 False
        :raises ValueError: 活动口型同步的步长或播放器位置不是有限数值
        """
        return self._advance(float(deltaSecs))

    def UpdateDrag(self, deltaSecs: float) -> None:
        """兼容拖拽更新入口；推进整个播放状态，不单独更新指针跟随。

        :param deltaSecs: 经过的秒数；负值按 0 处理
        :raises ValueError: 活动口型同步的步长或播放器位置不是有限数值
        """
        self._advance(float(deltaSecs))

    def UpdateBreath(self, deltaSecs: float) -> None:
        """兼容呼吸更新入口；推进整个播放状态，不单独更新呼吸。

        :param deltaSecs: 经过的秒数；负值按 0 处理
        :raises ValueError: 活动口型同步的步长或播放器位置不是有限数值
        """
        self._advance(float(deltaSecs))

    def UpdateBlink(self, deltaSecs: float) -> None:
        """兼容眨眼更新入口；推进整个播放状态，不单独更新眨眼。

        :param deltaSecs: 经过的秒数；负值按 0 处理
        :raises ValueError: 活动口型同步的步长或播放器位置不是有限数值
        """
        self._advance(float(deltaSecs))

    def UpdateExpression(self, deltaSecs: float) -> None:
        """兼容表情更新入口；推进整个播放状态，不单独更新表情。

        :param deltaSecs: 经过的秒数；负值按 0 处理
        :raises ValueError: 活动口型同步的步长或播放器位置不是有限数值
        """
        self._advance(float(deltaSecs))

    def UpdatePhysics(self, deltaSecs: float) -> None:
        """兼容物理更新入口；推进整个播放状态，不单独更新物理。

        :param deltaSecs: 经过的秒数；负值按 0 处理
        :raises ValueError: 活动口型同步的步长或播放器位置不是有限数值
        """
        self._advance(float(deltaSecs))

    def UpdatePose(self, deltaSecs: float) -> None:
        """兼容姿态更新入口；推进整个播放状态，不立即重建几何。

        :param deltaSecs: 经过的秒数；负值按 0 处理
        :raises ValueError: 活动口型同步的步长或播放器位置不是有限数值
        """
        self._advance(float(deltaSecs))

    def SetAutoBreathEnable(self, enable: bool) -> None:
        """切换自动呼吸；没有可用参数的模型不会改变姿态。

        :param enable: 是否启用自动呼吸
        """
        if self._breath.SetEnable(enable):
            self._pose_dirty = True

    def SetAutoBlinkEnable(self, enable: bool) -> None:
        """设置是否按模型的眼部配置自动眨眼，切换时重置眨眼阶段。

        :param enable: 是否启用自动眨眼
        """
        self._set_blink_enabled(enable)

    def Touch(
        self,
        x: float,
        y: float,
        onStart: Callable[..., None] | None = None,
        onFinish: Callable[..., None] | None = None,
    ) -> None:
        """视口内的触点命中模型可见部分时，播放一个随机动作。

        :param x: 视口内的横坐标，单位为逻辑像素
        :param y: 视口内的纵坐标，单位为逻辑像素
        :param onStart: 可选的开始回调，约定同 :meth:`StartRandomMotion`
        :param onFinish: 可选的结束回调，约定同 :meth:`StartRandomMotion`
        """
        if self.HitTest(x, y):
            self.StartRandomMotion(onStart=onStart, onFinish=onFinish)

    def Drag(self, x: float, y: float) -> None:
        """更新指针跟随目标；未显式设置过跟随开关时自动启用跟随。

        :param x: 视口内的横坐标，单位为逻辑像素
        :param y: 视口内的纵坐标，单位为逻辑像素
        :raises ValueError: 指针坐标不是有限数值
        """
        if not self._mouse_follow_explicit:
            self._set_mouse_follow_enabled(True)
        self._set_mouse_position(float(x), float(y))

    def _find_motion_timeline(self, group: str, no: int) -> int | None:
        model = self._model
        if model is None:
            return None
        label = str(group)
        for index, timeline in enumerate(model.timelines):
            if timeline.label == label:
                return index
        exact = {f"{label}_{no}", f"{label}{no}", f"{label}/{no}"}
        for index, timeline in enumerate(model.timelines):
            if timeline.label in exact:
                return index
        matches = [index for index, timeline in enumerate(model.timelines) if timeline.label.startswith(label)]
        if 0 <= no < len(matches):
            return matches[no]
        if 0 <= no < len(model.timelines):
            return no
        return None

    def _begin_motion(
        self,
        index: int,
        group: str,
        no: int,
        onStart: Callable[..., None] | None,
        onFinish: Callable[..., None] | None,
    ) -> None:
        self._active_motion = (group, no, onStart, onFinish)
        _invoke_callback(onStart, group, no)
        self._play_timeline(index, restart=True)

    def _finish_active_motion(self) -> None:
        active = self._active_motion
        if active is None:
            return
        self._active_motion = None
        group, no, _, onFinish = active
        _invoke_callback(onFinish, group, no)

    def StartMotion(
        self,
        group: str,
        no: int = 0,
        priority: int = 3,
        onStart: Callable[..., None] | None = None,
        onFinish: Callable[..., None] | None = None,
    ) -> None:
        """从头播放匹配的时间轴；找不到时保留当前播放状态。

        优先匹配完整标签，其次匹配带编号的标签或按前缀查找，最后按编号查找全部时间轴。
        回调可以接收动作组和编号；手动停止不会触发结束回调。

        :param group: 时间轴标签或标签前缀
        :param no: 要匹配的编号或从 0 起算的索引；完整标签匹配优先
        :param priority: 保留的兼容参数，不用于调度；旧式调用可传入开始回调
        :param onStart: 播放前调用的可选回调
        :param onFinish: 非循环时间轴到达末尾时调用的可选回调
        """
        if callable(priority):
            if onFinish is None:
                onFinish = onStart
            onStart = priority
            priority = 3
        index = self._find_motion_timeline(group, no)
        if index is not None:
            self._begin_motion(index, str(group), int(no), onStart, onFinish)

    def StartRandomMotion(
        self,
        group: str | None = None,
        onStart: Callable[..., None] | None = None,
        onFinish: Callable[..., None] | None = None,
        *_, **__
    ) -> None:
        """从头播放一个随机时间轴；组名没有匹配项时从全部时间轴中选取。

        回调可以接收动作组和编号；未指定组时以选中的时间轴标签为组名，编号始终为 0。

        :param group: 优先选择标签等于此值或以此值开头的时间轴；None 不限制
        :param onStart: 播放前调用的可选回调
        :param onFinish: 非循环时间轴到达末尾时调用的可选回调
        :param _: 忽略的额外位置参数
        :param __: 忽略的额外关键字参数
        """
        model = self._model
        if model is None:
            return
        choices = list(range(len(model.timelines)))
        if group is not None:
            label = str(group)
            matched = [
                index for index in choices
                if model.timelines[index].label == label or model.timelines[index].label.startswith(label)
            ]
            if matched:
                choices = matched
        if not choices:
            return
        index = random.choice(choices)
        label = str(group) if group is not None else model.timelines[index].label
        self._begin_motion(index, label, 0, onStart, onFinish)

    def IsMotionFinished(self) -> bool:
        """查询动作接口是否仍有正在播放的动作。

        :returns: 没有活动动作或时间轴已暂停、停止时为 True，否则为 False
        """
        return self._active_motion is None or not self._playing

    def StopAllMotions(self) -> None:
        """停止播放并清除活动动作，不回退时间轴，也不调用结束回调。"""
        self._active_motion = None
        self.SetPlaying(False)

    def ResetPose(self) -> None:
        """取消时间轴选择，以模型默认姿态为基础，不清除效果或参数覆盖。"""
        self._set_timeline(None)

    @staticmethod
    def LoadExtraMotion(*_, **__) -> int:
        """保留外部动作加载的兼容入口，不读取或注册任何动作。

        :param _: 忽略的位置参数
        :param __: 忽略的关键字参数
        :returns: 固定为 0，不表示加载成功
        """
        return 0

    def GetMotionGroupCount(self) -> int:
        """按每条时间轴作为一个动作组的兼容规则统计数量。

        :returns: 时间轴总数；未加载模型时为 0
        """
        return len(self.timelines)

    def GetMotionCount(self, group: str) -> int:
        """统计给定动作组对应的时间轴，不使用播放方法的索引回退。

        :param group: 要匹配的时间轴标签或前缀
        :returns: 标签等于组名或以组名开头的时间轴数量
        """
        label = str(group)
        return sum(1 for timeline in self.timelines if timeline.label == label or timeline.label.startswith(label))

    @staticmethod
    def GetMotionSound(*_, **__) -> str:
        """保留动作音频查询的兼容入口；当前不关联音频文件。

        :param _: 忽略的位置参数
        :param __: 忽略的关键字参数
        :returns: 空字符串
        """
        return ""

    def GetMotions(self) -> dict[str, list[dict[str, str]]]:
        """按兼容动作格式列出模型的时间轴。

        :returns: 以时间轴标签为键的字典；每组仅含一个以该标签为 ``name`` 的动作
        """
        return {timeline.label: [{"name": timeline.label}] for timeline in self.timelines}

    def GetMotionGroups(self) -> dict[str, int]:
        """以时间轴标签作为组名列出兼容动作组。

        :returns: 从组名到动作数量的映射；每组的数量均为 1
        """
        return {timeline.label: 1 for timeline in self.timelines}

    def SetExpression(self, expressionID: str, fadeoutMs: float = -1.0) -> None:
        """记录表情标识；存在同名时间轴时从头播放该时间轴。

        :param expressionID: 表情标识，也是要匹配的完整时间轴标签
        :param fadeoutMs: 保留的淡出时长参数，单位为毫秒；当前忽略
        """
        self._expression_id = str(expressionID)
        model = self._model
        if model is None:
            return
        for index, timeline in enumerate(model.timelines):
            if timeline.label == self._expression_id:
                self._play_timeline(index, restart=True)
                return

    def SetRandomExpression(self, fadeoutMs: float = -1.0) -> str | None:
        """随机选择一条模型时间轴作为表情播放。

        :param fadeoutMs: 保留的淡出时长参数，单位为毫秒；当前忽略
        :returns: 所选时间轴的标签；无可用时间轴时为 None
        """
        model = self._model
        if model is None or not model.timelines:
            return None
        timeline = random.choice(model.timelines)
        self.SetExpression(timeline.label, fadeoutMs)
        return timeline.label

    def AddExpression(self, expressionId: str) -> None:
        """记录一个表情标识，不加载表情资源或开始播放。

        :param expressionId: 要记录的表情标识
        """
        self._expression_id = str(expressionId)

    def RemoveExpression(self, expressionId: str) -> None:
        """仅在标识匹配时清除当前表情记录，不影响时间轴播放。

        :param expressionId: 要清除的表情标识
        """
        if self._expression_id == str(expressionId):
            self._expression_id = None

    def ResetExpressions(self) -> None:
        """清除当前表情记录，不停止时间轴播放。"""
        self._expression_id = None

    def ResetExpression(self) -> None:
        """清除当前表情记录，行为与 :meth:`ResetExpressions` 相同。"""
        self._expression_id = None

    def GetExpressions(self) -> list[str]:
        """列出可作为表情播放的时间轴标签。

        :returns: 按模型顺序排列的标签列表；没有时间轴时为空列表
        """
        return [timeline.label for timeline in self.timelines]

    def LoadExtraExpression(self, id_: str, *_, **__) -> None:
        """兼容外部表情加载调用，只记录标识而不读取资源。

        :param id_: 要记录的表情标识
        :param _: 忽略的额外位置参数
        :param __: 忽略的额外关键字参数
        """
        self._expression_id = str(id_)

    @staticmethod
    def HasMocConsistencyFromFile(name: str | Path) -> bool:
        """兼容模型一致性检查调用；只检查路径，不读取或校验模型内容。

        :param name: 要检查的文件路径
        :returns: 路径指向现有普通文件时为 True，否则为 False
        """
        return Path(name).is_file()
