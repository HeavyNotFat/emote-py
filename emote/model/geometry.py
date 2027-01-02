from __future__ import annotations

import math
import time

import numpy as np

from ..asset import EmoteModel
from ..asset.geometry import Transform
from .base import ModelBase


class GeometryMixin(ModelBase):
    def _view_transform(self) -> Transform:
        fit = 1.0
        pivot_x = pivot_y = 0.0
        x, y = self._pan
        if self._fit_bounds is not None:
            left, top, right, bottom = self._fit_bounds
            fit = min(self._width / (right - left), self._height / (bottom - top)) * 0.94
            pivot_x, pivot_y = (left + right) / 2.0, (top + bottom) / 2.0
            x += self._width / 2.0
            y += self._height / 2.0
        scale_x = self._scale * self._scale_x * fit
        scale_y = self._scale * self._scale_y * fit
        angle = math.radians(self._rotation)
        cos = math.cos(angle)
        sin = math.sin(angle)
        a, b, c, d = cos * scale_x, sin * scale_y, -sin * scale_x, cos * scale_y
        return Transform(
            a=a, b=b, c=c, d=d,
            x=x - a * pivot_x - c * pivot_y,
            y=y - b * pivot_x - d * pivot_y,
        )

    def _build_pose_parameters(self, model: EmoteModel) -> dict[str, float]:
        parameters = model.ComputeParameters(self._timeline_index, self._timeline_time, None)
        self._mouse_follow.Apply(parameters)
        self._blink.Apply(parameters)
        self._breath.Apply(parameters)
        if self._physics.active:
            def sample_anchors(labels: frozenset[str]) -> dict[str, tuple[float, float, float]]:
                # 使用上次的物理输出和手工覆盖采样锚点，避免在同一帧反复求解反馈。
                anchor_parameters = {**parameters, **self._physics.outputs}
                self._apply_parameter_overrides(anchor_parameters)
                return model.SampleSurfaceAnchors(0.0, labels, parameters=anchor_parameters)

            self._physics.Update(self._physics_seconds, sample_anchors)
            self._physics_seconds = 0.0
            parameters.update(self._physics.outputs)
        self._lip_sync.Apply(parameters)
        self._apply_parameter_overrides(parameters)
        return parameters

    def _rebuild_geometry(self) -> None:
        self.RebuildGeometry()

    def RebuildGeometry(self) -> None:
        """按当前姿态重建 CPU 顶点和绘制批次，不推进时间轴或上传 GPU 资源。"""
        model = self._model
        if model is None:
            self._pose_dirty = False
            return
        started = time.perf_counter()
        pose_parameters = self._build_pose_parameters(model)
        draws = model.Evaluate(0.0, parameters=pose_parameters)
        view = self._view_transform()
        vertex_count = sum(len(item.vertices) for item in draws)
        vertex_data = np.empty((vertex_count, 4), dtype=np.float32)
        batches: list[tuple[int, int, int, float]] = []
        part_ids: list[str] = []
        seen_parts: set[str] = set()
        offset = 0
        for item in draws:
            count = len(item.vertices)
            array = vertex_data[offset:offset + count]
            array[:, 0], array[:, 1] = view.point(item.vertices[:, 0], item.vertices[:, 1])
            array[:, 2:4] = item.vertices[:, 2:4]
            opacity = item.opacity * self._part_opacity.get(item.label, 1.0)
            batches.append((item.atlas_index, offset, count, opacity))
            offset += count
            if item.label and item.label not in seen_parts:
                seen_parts.add(item.label)
                part_ids.append(item.label)
        self._vertex_data = vertex_data
        self._batches = batches
        self._part_ids = part_ids
        self._last_evaluation = (time.perf_counter() - started) * 1000.0
        self._last_pose_parameters = pose_parameters
        self._geometry_version += 1
        self._pose_dirty = False

    def _texture_token(self) -> object:
        return self._model

    def _texture_sources(self) -> list:
        return self._model.atlases if self._model is not None else []
