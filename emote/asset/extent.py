from __future__ import annotations

import math
from typing import TYPE_CHECKING

import numpy as np

from .motion import Timeline
from .sampling import ALPHA_CUTOFF

if TYPE_CHECKING:
    from .mesh import EmoteModel

_POSE_LIMIT = 384
_Pose = tuple[tuple[str, float], ...]


def _spread(values: set[float], count: int) -> list[float]:
    ordered = sorted(values)
    if len(ordered) <= count:
        return ordered
    return [ordered[i * (len(ordered) - 1) // (count - 1)] for i in range(count)]


def _timeline_frames(timeline: Timeline) -> list[float]:
    end = math.nextafter(timeline.loop_end, 0.0) if timeline.loops else timeline.duration
    if not math.isfinite(end) or end <= 0.0:
        return [0.0]

    frames = {end * (i / 8) for i in range(9)}
    if timeline.loops:
        frames.add(timeline.loop_begin)
    transitions = set()
    for label, keys in timeline.tracks.items():
        stops = [key[0] for key in keys[1:]] + [timeline.track_ends.get(label, timeline.end_frame)]
        for index, (key, stop) in enumerate(zip(keys, stops)):
            start = key[0]
            # 参数在下一关键帧之前结束过渡，短暂姿态可能落在等距样本之间。
            finish = max(start, stop - (1.0 if index == 0 else 2.0))
            transitions.update(time for time in (start, finish) if 0.0 < time < end)
    frames.update(_spread(transitions - frames, 4))
    return sorted(frames)


def _parameter_samples(model: EmoteModel) -> dict[str, set[float]]:
    samples: dict[str, set[float]] = {}
    for group in ("variableList", "parameterList"):
        for item in model.metadata.get(group) or ():
            if not isinstance(item, dict) or not isinstance(item.get("label"), str):
                continue
            values = samples.setdefault(item["label"], set())
            for key in item.get("frameList") or ():
                number = key.get("frame") if isinstance(key, dict) else None
                if isinstance(number, (int, float)) and math.isfinite(number):
                    values.add(float(number))

    for actor in model.objects.values():
        motions = actor.get("motion") if isinstance(actor, dict) else None
        if not isinstance(motions, dict):
            continue
        for motion in motions.values():
            if not isinstance(motion, dict):
                continue
            for item in motion.get("parameter") or ():
                if not isinstance(item, dict) or not item.get("enabled", 1) or not isinstance(item.get("id"), str):
                    continue
                values = samples.setdefault(item["id"], set())
                for key in ("rangeBegin", "rangeEnd"):
                    number = item.get(key)
                    if isinstance(number, (int, float)) and math.isfinite(number):
                        values.add(float(number))
    return samples


def _select_poses(poses: list[_Pose]) -> list[_Pose]:
    if len(poses) <= _POSE_LIMIT:
        return poses
    labels = sorted({key for pose in poses for key, _ in pose})
    if len(poses) * len(labels) > 2_000_000:
        return [poses[i * (len(poses) - 1) // (_POSE_LIMIT - 1)] for i in range(_POSE_LIMIT)]

    columns = {key: index for index, key in enumerate(labels)}
    values = np.zeros((len(poses), len(labels)))
    for row, pose in enumerate(poses):
        for key, value in pose:
            values[row, columns[key]] = value

    # 先保留单通道极端，再填充差异最大的组合姿态，不在近似重复的帧上花预算。
    indices = list(dict.fromkeys([0, *values.argmin(axis=0).tolist(), *values.argmax(axis=0).tolist()]))
    if len(indices) >= _POSE_LIMIT:
        indices.sort()
        return [poses[indices[i * (len(indices) - 1) // (_POSE_LIMIT - 1)]] for i in range(_POSE_LIMIT)]
    with np.errstate(over="ignore"):
        values /= np.maximum(np.ptp(values, axis=0), 1.0)
    distance = np.full(len(poses), np.inf)

    def update(index: int) -> None:
        delta = values - values[index]
        np.minimum(distance, np.einsum("ij,ij->i", delta, delta), out=distance)

    for index in indices:
        update(index)
    while len(indices) < _POSE_LIMIT:
        candidate = int(distance.argmax())
        if distance[candidate] == 0.0:
            break
        indices.append(candidate)
        update(candidate)
    return [poses[i] for i in indices]


def _sample_fixed_bounds(
    model: EmoteModel, marker: tuple[float, float, float, float] | None,
) -> tuple[int, int, int, int] | None:
    low = np.array(marker[:2] if marker is not None else (np.inf, np.inf), dtype=np.float64)
    high = np.array(marker[2:] if marker is not None else (-np.inf, -np.inf), dtype=np.float64)
    poses: dict[_Pose, None] = {(): None}

    for index, timeline in enumerate(model.timelines):
        for frame in _timeline_frames(timeline):
            parameters = model.ComputeParameters(index, frame)
            if all(map(math.isfinite, parameters.values())):
                poses[tuple(sorted((key, value) for key, value in parameters.items() if value != 0.0))] = None
    for label, values in _parameter_samples(model).items():
        for value in _spread(values, 5):
            if value != 0.0:
                poses[((label, value),)] = None

    for pose in _select_poses(list(poses)):
        items = [item.vertices[:, :2] for item in model.Evaluate(0.0, parameters=dict(pose))
                 if item.opacity > ALPHA_CUTOFF and item.vertices.size]
        if items:
            points = np.concatenate(items)
            points = points[np.isfinite(points).all(axis=1)]
            if points.size:
                np.minimum(low, points.min(axis=0), out=low)
                np.maximum(high, points.max(axis=0), out=high)

    if not (high > low).all():
        return None
    return math.floor(low[0]), math.floor(low[1]), math.ceil(high[0]), math.ceil(high[1])
