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
        if deltaSecs is None or deltaSecs < 0:
            self._advance(None)
        else:
            self._advance(float(deltaSecs))

    def UpdateMotion(self, deltaSecs: float) -> bool:
        return self._advance(float(deltaSecs))

    def UpdateDrag(self, deltaSecs: float) -> None:
        self._advance(float(deltaSecs))

    def UpdateBreath(self, deltaSecs: float) -> None:
        self._advance(float(deltaSecs))

    def UpdateBlink(self, deltaSecs: float) -> None:
        self._advance(float(deltaSecs))

    def UpdateExpression(self, deltaSecs: float) -> None:
        self._advance(float(deltaSecs))

    def UpdatePhysics(self, deltaSecs: float) -> None:
        self._advance(float(deltaSecs))

    def UpdatePose(self, deltaSecs: float) -> None:
        self._advance(float(deltaSecs))

    def SetAutoBreath(self, on: bool) -> None:
        """兼容旧版自动呼吸开关。

        :param on: 是否启用自动呼吸
        """
        self.SetAutoBreathEnable(on)

    def SetAutoBreathEnable(self, enable: bool) -> None:
        """切换自动呼吸；没有可用参数的模型不会改变姿态。

        :param enable: 是否启用自动呼吸
        """
        if self._breath.SetEnable(enable):
            self._pose_dirty = True

    def SetAutoBlink(self, on: bool) -> None:
        self._set_blink_enabled(on)

    def SetAutoBlinkEnable(self, enable: bool) -> None:
        self._set_blink_enabled(enable)

    def SetAutoEyeBlinkEnable(self, enable: bool) -> None:
        self._set_blink_enabled(enable)

    def Touch(
        self,
        x: float,
        y: float,
        onStart: Callable[..., None] | None = None,
        onFinish: Callable[..., None] | None = None,
    ) -> None:
        if self.HitTest(x, y):
            self.StartRandomMotion(onStart=onStart, onFinish=onFinish)

    def Drag(self, x: float, y: float) -> None:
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
        priority: int = 3,
        onStart: Callable[..., None] | None = None,
        onFinish: Callable[..., None] | None = None,
    ) -> None:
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
        return self._active_motion is None or not self._playing

    def StopAllMotions(self) -> None:
        self._active_motion = None
        self.SetPlaying(False)

    def ResetPose(self) -> None:
        self._set_timeline(None)

    def LoadExtraMotion(self, group: str, path: str | Path) -> int:
        return 0

    def GetMotionGroupCount(self) -> int:
        return len(self.timelines)

    def GetMotionCount(self, group: str) -> int:
        label = str(group)
        return sum(1 for timeline in self.timelines if timeline.label == label or timeline.label.startswith(label))

    def GetMotionSound(self, group: str, no: int) -> str:
        return ""

    def GetMotions(self) -> dict[str, list[dict[str, str]]]:
        return {timeline.label: [{"name": timeline.label}] for timeline in self.timelines}

    def GetMotionGroups(self) -> dict[str, int]:
        return {timeline.label: 1 for timeline in self.timelines}

    def SetExpression(self, expressionID: str, fadeoutMs: float = -1.0) -> None:
        self._expression_id = str(expressionID)
        model = self._model
        if model is None:
            return
        for index, timeline in enumerate(model.timelines):
            if timeline.label == self._expression_id:
                self._play_timeline(index, restart=True)
                return

    def SetRandomExpression(self, fadeoutMs: float = -1.0) -> str | None:
        model = self._model
        if model is None or not model.timelines:
            return None
        timeline = random.choice(model.timelines)
        self.SetExpression(timeline.label, fadeoutMs)
        return timeline.label

    def AddExpression(self, expressionId: str) -> None:
        self._expression_id = str(expressionId)

    def RemoveExpression(self, expressionId: str) -> None:
        if self._expression_id == str(expressionId):
            self._expression_id = None

    def ResetExpressions(self) -> None:
        self._expression_id = None

    def ResetExpression(self) -> None:
        self._expression_id = None

    def GetExpressions(self) -> list[str]:
        return [timeline.label for timeline in self.timelines]

    def LoadExtraExpression(self, id: str, path: str | Path) -> None:
        self._expression_id = str(id)

    def HasMocConsistencyFromFile(self, name: str | Path) -> bool:
        return Path(name).is_file()
