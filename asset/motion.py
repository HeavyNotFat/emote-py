from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, TypeVar

import numpy as np

_Number = TypeVar("_Number", float, np.ndarray)


class EmoteModelError(ValueError):
    """Raised when a PSB model is invalid or uses an unsupported feature."""


@dataclass
class Timeline:
    """TimeLine attribute proctol and process"""
    label: str
    last_time: float
    loop_begin: float
    loop_end: float
    diff: bool
    tracks: dict[str, list[tuple[float, float, int, float]]]
    end_frame: float = 0.0
    track_ends: dict[str, float] = field(default_factory=dict)

    @property
    def loops(self) -> bool:
        """Return whether the timeline has a valid loop range."""
        return self.loop_end > self.loop_begin >= 0

    @property
    def duration(self) -> float:
        """Return the timeline duration in frames."""
        return max(self.last_time if self.last_time >= 0 else self.end_frame, 0.0)

    def sample_time(self, frame: float) -> float:
        """Clamp or loop-wrap a timeline frame.

        :param frame: input timeline frame
        :returns: frame inside the valid timeline range
        """
        frame = max(0.0, frame)
        # Loop ranges wrap; one-shot timelines stop at their duration.
        if self.loops:
            span = self.loop_end - self.loop_begin
            if frame >= self.loop_end:
                frame = self.loop_begin + (frame - self.loop_begin) % span
        else:
            frame = min(frame, self.duration)

        return frame

    def variables_at(self, frame: float) -> dict[str, float]:
        """Sample all timeline channels from a zero base.

        :param frame: timeline frame
        :returns: channel values at the frame
        """
        frame = self.sample_time(frame)
        result: dict[str, float] = {}

        for label, values in self.tracks.items():
            end = self.track_ends.get(label, self.end_frame)
            result[label] = _sample_scalar_track(values, end, frame, 0.0)

        return result

    def apply_to(self, target: dict[str, float], frame: float) -> None:
        """Apply this timeline to a variable dictionary in place.

        :param target: base variable values to update
        :param frame: timeline frame
        """
        frame = self.sample_time(frame)

        for label, values in self.tracks.items():
            end = self.track_ends.get(label, self.end_frame)
            # Diff timelines start from zero and are added to the current variables.
            initial = 0.0 if self.diff else target.get(label, 0.0)
            value = _sample_scalar_track(values, end, frame, initial)
            target[label] = target.get(label, 0.0) + value if self.diff else value


def _number(value: Any, default: float = 0.0) -> float:
    """Read a PSB numeric field as float."""
    return default if value is None else float(value)


def _whole(value: Any, default: int = 0) -> int:
    """Read a PSB numeric field as int."""
    return default if value is None else int(value)


def _flag(value: Any) -> bool:
    """Read a PSB flag as bool."""
    return bool(value)


def _lerp(first: _Number, last: _Number, fraction: float) -> _Number:
    """Linearly interpolate two scalar values."""
    return first + (last - first) * fraction


def _sample_scalar_track(
    values: list[tuple[float, float, int, float]], end_time: float, frame: float, initial: float
) -> float:
    """Sample one timeline variable channel.

    E-mote keys start a transition from the current value to the key value. The transition lasts until the frame before the next key and uses the stored easing exponent.

    :param values: (time, value, type, easing) key tuples
    :param end_time: time of the terminal key
    :param frame: timeline frame
    :param initial: value before the first key
    :returns: channel value at the frame
    """
    # E-mote timeline keys start a transition to the key value; it lasts until
    # the frame before the next key, not the usual between-key interpolation.
    current = float(initial)
    count = len(values)

    for index, (key_time, key_value, _, easing) in enumerate(values):
        if frame < key_time:
            break

        next_time = values[index + 1][0] if index + 1 < count else end_time
        duration = next_time - key_time - 1.0

        if duration <= 0:
            current = key_value
            continue

        elapsed = frame - key_time + (0.0 if index == 0 else 1.0)
        if elapsed <= 0:
            continue

        if elapsed >= duration:
            current = key_value
            continue

        fraction = elapsed / duration

        # Positive easing is an ease-in exponent; negative easing is an ease-out exponent.
        if easing > 0:
            fraction **= 1.0 + easing
        elif easing < 0:
            fraction **= 1.0 / (1.0 - easing)

        current += (key_value - current) * fraction

    return current


def _parameter_frame(owner: dict[str, Any], motion: dict[str, Any], variables: dict[str, float], frame: float) -> float:
    """Convert the controlling variable to a local parameter frame.

    :param owner: layer or motion record that owns the parameterize index
    :param motion: motion containing the parameter table
    :param variables: effective E-mote variables
    :param frame: incoming layer or motion frame
    :returns: parameterized local frame
    :raises EmoteModelError: when the parameter index is invalid
    """
    index = owner.get("parameterize")
    if index is None:
        return frame

    parameters = motion.get("parameter") or []
    param_index = _whole(index, -1)
    if param_index < 0 or param_index >= len(parameters):
        raise EmoteModelError(f"invalid motion parameter index: {index!r}")

    parameter = parameters[param_index]
    if not _flag(parameter.get("enabled", 1)):
        return frame

    name = parameter.get("id")
    start = _number(parameter.get("rangeBegin"), 0.0)
    end = _number(parameter.get("rangeEnd"), 0.0)
    divisions = _number(parameter.get("division"), 0.0)
    value = variables.get(name, 0.0) if isinstance(name, str) else 0.0

    # Discrete variables snap to whole numbers before the range mapping.
    if _flag(parameter.get("discretization", 0)):
        value = float(int(value))

    # Clamp to the parameter range; rangeBegin may be greater than rangeEnd.
    value = min(max(value, min(start, end)), max(start, end))
    if end == start or divisions <= 0:
        return 0.0

    return divisions * (value - start) / (end - start)


def _select_frame(
    layer: dict[str, Any], motion: dict[str, Any], variables: dict[str, float], frame: float
) -> tuple[dict[str, Any], dict[str, Any], float] | None:
    """Select the key at frame and prepare a type 3 interpolation pair.

    :param layer: layer record
    :param motion: motion containing the parameter table
    :param variables: effective E-mote variables
    :param frame: incoming layer frame
    :returns: (first, second, fraction), or None when no key is active
    """
    frame = _parameter_frame(layer, motion, variables, frame)
    frames = layer.get("frameList") or []
    if not frames:
        return None

    # Find the last key whose time is not after the frame.
    lo, hi = 0, len(frames)
    while lo < hi:
        mid = (lo + hi) // 2
        if _number(frames[mid].get("time"), 0.0) <= frame:
            lo = mid + 1
        else:
            hi = mid

    index = lo - 1
    if index < 0:
        return None

    current = frames[index]
    first = current.get("content")
    if not isinstance(first, dict):
        return None

    # Only type 3 keys interpolate toward the next key; other types hold.
    if index + 1 >= len(frames) or _whole(current.get("type"), 0) != 3:
        return first, first, 0.0

    following = frames[index + 1]
    second = following.get("content")
    if not isinstance(second, dict):
        return first, first, 0.0
    start = _number(current.get("time"), 0.0)
    end = _number(following.get("time"), 0.0)
    if end <= start:
        return first, first, 0.0

    fraction = min(1.0, max(0.0, (frame - start) / (end - start)))
    return first, second, fraction


def _field(pair: tuple[dict[str, Any], dict[str, Any], float], key: str, default: float) -> float:
    """Read a frame field and interpolate it across the selected key pair."""
    first, second, fraction = pair
    a = _number(first.get(key), default)
    if second is first:
        return a
    b = _number(second.get(key), default)
    return _lerp(a, b, fraction)


def _frame_icon(pair: tuple[dict[str, Any], dict[str, Any], float]) -> tuple[str, str]:
    """Return the source name and icon name of a selected frame pair."""
    first = pair[0]
    src, icon = first.get("src"), first.get("icon")
    return (src if isinstance(src, str) else "", icon if isinstance(icon, str) else "")
