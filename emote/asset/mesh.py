from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Set
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path
from typing import Any

import numpy as np

from .atlas import Atlas, AtlasCollection, AtlasError, Icon
from .extent import _sample_fixed_bounds
from .geometry import IDENTITY_PATCH, ApplyTransform, BezierGrid, BlankBounds, Bounds
from .geometry import CombineParentMeshes, DeformPoints, Deformer, GridTopology
from .geometry import LayerChannels, LayerMesh, MeshPatch, Transform
from .motion import (
    EmoteModelError, Timeline, Field, FrameIcon, Number, ParameterFrame, SelectFrame, Whole,
)
from .psb import PsbDocument, PsbError, ReadPsb

DEFAULT_MAX_DEPTH = 256


@dataclass(frozen=True)
class DrawItem:
    """单条绘制项，包含图集索引、顶点与排序信息。"""
    atlas_index: int
    vertices: np.ndarray
    opacity: float
    label: str = ""
    icon_name: str = ""
    depth: float = 0.0


@dataclass
class _Evaluation:
    """整次姿态求值共享的参数与输出。"""
    parameters: dict[str, float]
    anchors: dict[str, tuple[float, float, float]] | None
    surface_anchors: dict[str, tuple[float, float, float]] | None
    surface_anchor_labels: Set[str] | None
    surface_paths: set[int] | None = None
    draws: list[DrawItem] = field(default_factory=list)
    priorities: list[int] = field(default_factory=list)
    surface_points: list[np.ndarray] = field(default_factory=list)
    surface_depth: int = 0


@dataclass(frozen=True)
class _MotionScope:
    """单个运动的采样帧与图层排序范围；子运动另设作用域。"""
    motion: dict[str, Any]
    frame: float
    groups: list[tuple[int, int]] | None


class EmoteModel:
    """E-mote 模型，负责 PSB 元数据、时间轴和分层网格求值。"""

    def __init__(
        self,
        path: str | Path,
        *,
        mesh_segments: int | None = None,
        max_depth: int = DEFAULT_MAX_DEPTH,
    ) -> None:
        """读取 PSB 文档并准备元数据、图集和时间轴。

        :param path: .psb 文件路径
        :param mesh_segments: 固定细分数，限制在 1 至 32；None 时按图标尺寸自适应
        :param max_depth: 子图层与子运动共用的递归深度上限；默认 256
        :raises EmoteModelError: 文件读取失败，PSB 或图集数据不受支持，或缺少模型元数据或默认运动
        :raises ValueError: max_depth 小于 1 时抛出
        """
        self.path = Path(path)
        self.max_depth = int(max_depth)
        if self.max_depth < 1:
            raise ValueError("max_depth must be at least 1")
        try:
            self.document: PsbDocument = ReadPsb(self.path)
        except (OSError, PsbError) as exc:
            raise EmoteModelError(f"cannot read PSB: {exc}") from exc

        self._root = self.document.root
        self.spec = self.document.spec

        # None 表示自适应网格；固定值会限制在支持范围内。
        self.mesh_segments = (
            None if mesh_segments is None else max(1, min(32, int(mesh_segments)))
        )

        try:
            self._atlas_collection = AtlasCollection(self.document)
        except AtlasError as exc:
            raise EmoteModelError(str(exc)) from exc

        self.atlases: list[Atlas] = self._atlas_collection.atlases
        self._texcoord_cache: dict[tuple[int, str, int], np.ndarray] = {}
        self._surface_plan: tuple[frozenset[str], set[int]] | None = None

        # 解析默认角色与运动；最小模型会回退到第一个条目。
        metadata = self._root.get("metadata")
        if not isinstance(metadata, dict):
            raise EmoteModelError("PSB is missing E-mote metadata")

        self.metadata = metadata
        base = metadata.get("base") or {}
        base_chara: str | None = base.get("chara") if isinstance(base, dict) else None
        base_motion: str | None = base.get("motion") if isinstance(base, dict) else None
        objects = self._root.get("object")
        if not isinstance(objects, dict) or not objects:
            raise EmoteModelError("PSB is missing E-mote object motion data")

        self.objects = objects
        if not isinstance(base_chara, str) or not isinstance(base_motion, str):
            chara, data = next(iter(objects.items()))
            motions = data.get("motion") if isinstance(data, dict) else None
            if not isinstance(motions, dict) or not motions:
                raise EmoteModelError("PSB is missing the base motion")
            base_chara = str(chara)
            base_motion = str(next(iter(motions)))

        if not self._find_motion(base_chara, base_motion):
            raise EmoteModelError(f"base motion not found: {base_chara}/{base_motion}")

        self.base_chara: str = base_chara
        self.base_motion: str = base_motion

        self.timelines: list[Timeline] = []
        for entry in metadata.get("timelineControl") or []:
            if not isinstance(entry, dict) or not isinstance(entry.get("label"), str):
                continue

            tracks: dict[str, list[tuple[float, float, int, float]]] = {}
            track_ends: dict[str, float] = {}
            end_frame = 0.0
            # PSB 元数据中的字段名仍是 variableList，这里同时兼容 parameterList。
            for parameter in entry.get("parameterList") or entry.get("variableList") or []:
                if not isinstance(parameter, dict) or not isinstance(parameter.get("label"), str):
                    continue
                values = []
                track_end = 0.0

                for key in parameter.get("frameList") or []:
                    if not isinstance(key, dict):
                        continue

                    time = Number(key.get("time"), 0.0)
                    track_end = max(track_end, time)
                    content = key.get("content")
                    if isinstance(content, dict):
                        values.append((
                            time,
                            Number(content.get("value"), 0.0),
                            Whole(key.get("type"), 0),
                            Number(content.get("easing"), 0.0),
                        ))

                end_frame = max(end_frame, track_end)
                if values:
                    tracks[parameter["label"]] = values
                    track_ends[parameter["label"]] = track_end

            self.timelines.append(Timeline(
                entry["label"],
                Number(entry.get("lastTime"), 0.0),
                Number(entry.get("loopBegin"), 0.0),
                Number(entry.get("loopEnd"), 0.0),
                bool(entry.get("diff")),
                tracks,
                end_frame,
                track_ends,
            ))

        self.chara_bounds = self._read_chara_bounds()

    def _read_chara_marker(self) -> tuple[float, float, float, float] | None:
        profile = self.metadata.get("charaProfile")
        if isinstance(profile, dict):
            marker = profile.get("pixelMarker")
            if isinstance(marker, dict):
                left, top = Number(marker.get("boundsLeft"), 0.0), Number(marker.get("boundsTop"), 0.0)
                right, bottom = Number(marker.get("boundsRight"), 0.0), Number(marker.get("boundsBottom"), 0.0)
                if right > left and bottom > top and all(map(math.isfinite, (left, top, right, bottom))):
                    return left, top, right, bottom
        return None

    def _read_chara_bounds(self) -> tuple[float, float, float, float] | None:
        """读取用于视口适配的角色边界，允许回退到作者画布。"""
        marker = self._read_chara_marker()
        if marker is not None:
            return marker
        screen = self._root.get("screenSize")
        if isinstance(screen, dict):
            width, height = Number(screen.get("width"), 0.0), Number(screen.get("height"), 0.0)
            if width > 0 and height > 0:
                return -width / 2.0, -height / 2.0, width / 2.0, height / 2.0

        return None

    @cached_property
    def _fixed_render_bounds(self) -> tuple[int, int, int, int] | None:
        return _sample_fixed_bounds(self, self._read_chara_marker())

    def _find_motion(self, chara: str, name: str) -> dict[str, Any] | None:
        """按角色名和运动名查找运动字典。"""
        actor = self.objects.get(chara)
        if not isinstance(actor, dict):
            return None

        motions = actor.get("motion")
        if not isinstance(motions, dict):
            return None

        motion = motions.get(name)
        return motion if isinstance(motion, dict) else None

    def TimelineIndex(self, label: str | None = None) -> int | None:
        """返回时间轴标签对应的索引。

        :param label: 时间轴标签或 None
        :returns: 时间轴索引；None 表示默认姿态
        :raises EmoteModelError: 标签不存在时抛出
        """
        if label is None:
            return None

        for index, timeline in enumerate(self.timelines):
            if timeline.label == label:
                return index

        raise EmoteModelError(f"timeline not found: {label}")

    def ComputeParameters(
        self,
        timeline_index: int | None,
        timeline_frame: float,
        parameters: dict[str, float] | None = None,
    ) -> dict[str, float]:
        """在基础参数的副本上应用时间轴，计算该帧的生效参数。

        :param timeline_index: 时间轴列表索引；None 表示不应用时间轴
        :param timeline_frame: 时间轴帧
        :param parameters: 应用时间轴前的基础参数；None 表示无基础参数
        :returns: 生效参数字典
        :raises IndexError: 时间轴索引超出列表范围
        """
        result = {str(name): float(value) for name, value in (parameters or {}).items()}
        if timeline_index is not None:
            timeline = self.timelines[timeline_index]
            timeline.ApplyTo(result, timeline_frame)

        return result

    def Evaluate(
        self,
        base_frame: float,
        *,
        timeline_index: int | None = None,
        timeline_frame: float = 0.0,
        parameters: dict[str, float] | None = None,
        anchors: dict[str, tuple[float, float, float]] | None = None,
        surface_anchors: dict[str, tuple[float, float, float]] | None = None,
        surface_anchor_labels: Set[str] | None = None,
    ) -> list[DrawItem]:
        """对指定帧的图层树求值。

        :param base_frame: 非时间轴运动的帧
        :param timeline_index: 时间轴列表索引；None 表示不应用时间轴
        :param timeline_frame: 时间轴帧
        :param parameters: 应用时间轴前的基础参数
        :param anchors: 可选的输出字典；按标签记录有有效关键帧的图层的 (x, y, z) 位置
        :param surface_anchors: 可选的输出字典；记录子树绘制顶点的中心，空子树记录变形后的图层原点
        :param surface_anchor_labels: 仅收集这些标签的表面锚点；None 表示全部
        :returns: 按深度和优先级排序的绘制项
        :raises IndexError: 时间轴索引超出列表范围
        :raises EmoteModelError: 遇到无效参数索引、缺失运动、不受支持的图层配置或过深嵌套
        """
        evaluation = _Evaluation(
            self.ComputeParameters(timeline_index, timeline_frame, parameters),
            anchors,
            surface_anchors,
            surface_anchor_labels,
        )

        self._visit_motion(
            self.base_chara, self.base_motion, base_frame, Transform(), None, evaluation, depth=0
        )

        draws = evaluation.draws
        order = sorted(
            range(len(draws)), key=lambda index: (draws[index].depth, evaluation.priorities[index])
        )
        return [draws[index] for index in order]

    def SampleSurfaceAnchors(
        self,
        base_frame: float,
        labels: Set[str],
        *,
        parameters: dict[str, float] | None = None,
    ) -> dict[str, tuple[float, float, float]]:
        """采样指定图层的表面锚点，不生成绘制批次。

        :param base_frame: 非时间轴运动的帧
        :param labels: 需要采样的图层标签
        :param parameters: 已合成的姿态参数
        :returns: 本帧出现的图层及其锚点；未出现的图层不写入
        :raises EmoteModelError: 求值遇到无效参数索引、缺失运动、不受支持的图层配置或过深嵌套
        """
        if not labels:
            return {}
        if self._surface_plan is None or self._surface_plan[0] != labels:
            self._surface_plan = (frozenset(labels), self._surface_paths(labels))

        anchors: dict[str, tuple[float, float, float]] = {}
        self._visit_motion(
            self.base_chara, self.base_motion, base_frame, Transform(), None,
            _Evaluation(parameters or {}, None, anchors, labels, self._surface_plan[1]), depth=0,
        )
        return anchors

    def _surface_paths(self, labels: Set[str]) -> set[int]:
        # 只缓存 PSB 层级，不缓存每帧的姿态。通过所有关键帧记录子运动入口，避免
        # 切换姿态或服饰时漏掉新出现的锚点；在反向传播时去重，递归引用也能终止。
        parents: defaultdict[int, list[int]] = defaultdict(list)
        required: set[int] = set()
        layers: list[tuple[int, dict[str, Any]]] = []
        for actor in self.objects.values():
            motions = actor.get("motion") if isinstance(actor, dict) else None
            if not isinstance(motions, dict):
                continue
            for motion in motions.values():
                if isinstance(motion, dict):
                    layers.extend((id(motion), layer) for layer in motion.get("layer") or []
                                  if isinstance(layer, dict))
        visited: set[int] = set()
        while layers:
            parent, layer = layers.pop()
            index = id(layer)
            parents[index].append(parent)
            if index in visited:
                continue
            visited.add(index)
            label = layer.get("label")
            if isinstance(label, str) and label in labels:
                required.add(index)
            layers.extend((index, child) for child in layer.get("children") or [] if isinstance(child, dict))
            if Whole(layer.get("type"), 0) != 3:
                continue
            for frame in layer.get("frameList") or []:
                content = frame.get("content") if isinstance(frame, dict) else None
                if not isinstance(content, dict):
                    continue
                source, name = content.get("src"), content.get("icon")
                if isinstance(source, str) and isinstance(name, str) and source and name:
                    motion = self._find_motion(source, name)
                    if motion is not None:
                        parents[id(motion)].append(index)

        pending = list(required)
        while pending:
            for parent in parents.get(pending.pop(), ()):
                if parent not in required:
                    required.add(parent)
                    pending.append(parent)
        return required

    @staticmethod
    def _priority_at(motion: dict[str, Any], frame: float) -> list[int] | None:
        """返回当前帧生效的图层优先级列表。

        :param motion: 包含优先级曲线的运动
        :param frame: 运动帧
        :returns: 优先级列表；没有曲线生效时返回 None
        """
        content = None
        for key in motion.get("priority") or []:
            if Number(key.get("time"), 0.0) <= frame:
                value = key.get("content")
                content = value if isinstance(value, list) else None
            else:
                break

        if content is None:
            return None

        return [Whole(value, -1) for value in content]

    def _visit_motion(
        self,
        chara: str,
        name: str,
        frame: float,
        parent: Transform,
        parent_mesh: LayerMesh | None,
        evaluation: _Evaluation,
        depth: int,
    ) -> None:
        """访问运动及其图层，再按该运动的优先级重排。"""
        if depth > self.max_depth:
            raise EmoteModelError(
                f"motion recursion is too deep: {depth} > {self.max_depth}"
            )

        motion = self._find_motion(chara, name)
        if motion is None:
            raise EmoteModelError(f"child motion not found: {chara}/{name}")

        frame = ParameterFrame(motion, motion, evaluation.parameters, frame)
        priority = self._priority_at(motion, frame) if evaluation.surface_paths is None else None
        groups: list[tuple[int, int]] | None = None
        if priority:
            indices = range(len(priority))
            if priority != list(reversed(indices)) and sorted(priority) == list(indices):
                groups = []

        scope = _MotionScope(motion, frame, groups)
        rank = len(evaluation.draws)
        for layer in motion.get("layer") or []:
            if isinstance(layer, dict):
                # 根图层与所属运动同深，不重复消耗递归额度。
                self._visit_layer(layer, scope, parent, parent_mesh, evaluation, depth)

        if groups is None or priority is None or len(groups) != len(priority):
            return

        priorities = evaluation.priorities
        for layer_index in reversed(priority):
            lo, hi = groups[layer_index]
            # 子运动的多条绘制项仍沿用它自己的相对优先级。
            for draw_index in sorted(range(lo, hi), key=priorities.__getitem__):
                priorities[draw_index] = rank
                rank += 1

    def _visit_layer(
        self,
        layer: dict[str, Any],
        scope: _MotionScope,
        parent: Transform,
        parent_mesh: LayerMesh | None,
        evaluation: _Evaluation,
        depth: int,
    ) -> None:
        """求值一个图层，再递归处理它的子图层。"""
        anchors_only = evaluation.surface_paths is not None
        if evaluation.surface_paths is not None and not evaluation.surface_depth:
            if id(layer) not in evaluation.surface_paths:
                return
        if depth > self.max_depth:
            raise EmoteModelError(
                f"layer nesting is too deep: {depth} > {self.max_depth}"
            )

        start = len(evaluation.surface_points) if anchors_only else len(evaluation.draws)
        frame = ParameterFrame(layer, scope.motion, evaluation.parameters, scope.frame)
        pair = SelectFrame(layer, frame)
        surface_anchors = evaluation.surface_anchors
        surface_anchor: tuple[str, Transform, LayerMesh] | None = None

        if pair is not None:
            inheritance = Whole(layer.get("inheritMask"), 0x7FC)
            if Whole(layer.get("coordinate"), 0) not in (0, 1):
                raise EmoteModelError("unsupported E-mote coordinate mode")

            position, local_opacity, own_channels = LayerChannels(pair)
            current = ApplyTransform(parent, layer, inheritance, position, local_opacity, own_channels)
            layer_type = Whole(layer.get("type"), 0)
            label = layer.get("label")
            if evaluation.anchors is not None and isinstance(label, str) and label:
                evaluation.anchors[label] = (current.x, current.y, current.z)

            if not inheritance & 0x00400000:
                parent = current

            inherited = parent_mesh.ChildChain() if parent_mesh is not None else None
            mesh_layer = LayerMesh(
                direct_parent=parent_mesh,
                inherited=inherited,
                combine=bool(layer.get("meshCombine")),
                rigid_to_parent=inherited is not None and not (inheritance & 0x02000000),
            )
            if (surface_anchors is not None and isinstance(label, str) and label
                    and (evaluation.surface_anchor_labels is None or label in evaluation.surface_anchor_labels)):
                surface_anchor = (label, current, mesh_layer)
                evaluation.surface_depth += 1

            if layer_type in (0, 12):
                self._collect_sprite(
                    layer, pair, current, mesh_layer, evaluation, emit_draw=layer_type == 0
                )
            elif layer_type == 3:
                motion_ref = pair[0].get("motion")
                time_offset = (
                    Number(motion_ref.get("timeOffset"), 0.0) if isinstance(motion_ref, dict) else 0.0
                )
                source, icon = FrameIcon(pair)
                if source and icon:
                    self._visit_motion(
                        source, icon, time_offset, parent, mesh_layer, evaluation, depth + 1
                    )
            elif layer_type not in (1, 2, 5):
                raise EmoteModelError(f"unsupported layer type: {layer_type}")

            if mesh_layer.link is None and mesh_layer.rigid_to_parent:
                # 即使该图层没有曲面片，子图层仍需识别刚性边界。
                mesh_layer.link = Deformer(
                    Transform(), Bounds(1.0, 1.0, 0.0, 0.0), IDENTITY_PATCH,
                    parent=mesh_layer.inherited, active=False, rigid_to_parent=True,
                )
            parent_mesh = mesh_layer

        if scope.groups is not None:
            # 没有绘制项的图层也占一个优先级位置；子图层另计。
            scope.groups.append((start, len(evaluation.draws)))

        for child in layer.get("children") or []:
            if isinstance(child, dict):
                self._visit_layer(child, scope, parent, parent_mesh, evaluation, depth + 1)

        if surface_anchor is not None and surface_anchors is not None:
            label, current, mesh_layer = surface_anchor
            evaluation.surface_depth -= 1
            points = (evaluation.surface_points[start:] if anchors_only
                      else [item.vertices[:, :2] for item in evaluation.draws[start:]])
            if points:
                x, y = np.concatenate(points).mean(axis=0)
            else:
                x, y = DeformPoints(
                    np.array([[current.x, current.y]], dtype=np.float64),
                    mesh_layer,
                    (current.x, current.y),
                )[0]
            surface_anchors[label] = (float(x), float(y), current.z)

    def _collect_sprite(
        self,
        layer: dict[str, Any],
        pair: tuple[dict[str, Any], dict[str, Any], float],
        transform: Transform,
        mesh_layer: LayerMesh,
        evaluation: _Evaluation,
        *,
        emit_draw: bool,
    ) -> None:
        """更新精灵图层的网格；仅可绘制的图层追加绘制项。"""
        if transform.opacity <= 0.0:
            return
        emit_draw = emit_draw and (evaluation.surface_paths is None or evaluation.surface_depth > 0)
        mesh_type = Whole(layer.get("meshTransform"), 0)
        deform_children = mesh_type == 1 and Whole(layer.get("meshSyncChildMask"), 0) & 8
        if not emit_draw and not deform_children:
            return
        source, icon_name = FrameIcon(pair)
        if not source or not icon_name:
            return

        patch = MeshPatch(pair) if mesh_type == 1 else None
        atlas_index = -1
        icon: Icon | None = None
        bounds: Bounds | None = None

        if source == "blank":
            if patch is not None:
                bounds = BlankBounds(icon_name)
        else:
            found = self._atlas_collection.Find(source, icon_name)
            if found is not None:
                atlas_index, icon = found
                if icon.width > 0 and icon.height > 0:
                    bounds = Bounds(icon.width, icon.height, icon.origin_x, icon.origin_y)

        if bounds is None:
            return

        bounds = Bounds(
            bounds.width,
            bounds.height,
            bounds.origin_x + Field(pair, "ox", 0.0),
            bounds.origin_y + Field(pair, "oy", 0.0),
        )

        placed_patch = patch
        if patch is not None and deform_children:
            previous_inherited = mesh_layer.inherited

            if mesh_layer.combine:
                placed_patch = CombineParentMeshes(mesh_layer, patch)

            if float(np.max(np.abs(placed_patch - IDENTITY_PATCH))) <= 1e-5:
                # 恒等网格跳过变形链，避免每帧做无意义的贝塞尔求值。
                mesh_layer.inherited = previous_inherited
                placed_patch = patch
            else:
                mesh_layer.active = True
                mesh_layer.normalized = patch
                control = placed_patch.reshape(16, 2)
                local_x = control[:, 0] * bounds.width - bounds.origin_x
                local_y = control[:, 1] * bounds.height - bounds.origin_y
                placed = np.empty(32, dtype=np.float64)
                placed[0::2], placed[1::2] = transform.point(local_x, local_y)
                mesh_layer.link = Deformer(
                    rest=transform,
                    bounds=bounds,
                    placed=placed,
                    parent=mesh_layer.inherited,
                    active=True,
                    rigid_to_parent=mesh_layer.rigid_to_parent,
                )

        if not emit_draw or icon is None:
            return

        # 没有形变时一个四边形就足够。
        bent = mesh_layer.active or (patch is not None and float(np.max(np.abs(patch - IDENTITY_PATCH))) > 1e-5)
        if bent or mesh_layer.inherited is not None:
            if self.mesh_segments is not None:
                segments = self.mesh_segments
            else:
                longest = max(bounds.width, bounds.height)
                segments = 3 if longest <= 180 else 4 if longest <= 420 else 6
        else:
            segments = 1

        u_grid, v_grid, flat_uv, triangle_indices, weights = GridTopology(segments)

        if bent:
            assert placed_patch is not None
            warped_u, warped_v = BezierGrid(placed_patch, weights)
        else:
            warped_u, warped_v = u_grid, v_grid

        local_x = warped_u * bounds.width - bounds.origin_x
        local_y = warped_v * bounds.height - bounds.origin_y
        world_x, world_y = transform.point(local_x, local_y)

        points = np.ascontiguousarray(
            np.stack((world_x.reshape(-1), world_y.reshape(-1)), axis=-1), dtype=np.float64
        )
        points = DeformPoints(points, mesh_layer, (transform.x, transform.y))
        if evaluation.surface_paths is not None:
            # 仍按三角网格中的顶点重复次数计权，才能和完整求值得到同一中心。
            evaluation.surface_points.append(points[triangle_indices])
            return

        # UV 数组只取决于图集页、图标和解析出的细分数。
        atlas = self.atlases[atlas_index]
        texcoord_key = (atlas_index, icon_name, segments)
        tex_coords = self._texcoord_cache.get(texcoord_key)
        if tex_coords is None:
            tex_coords = np.stack(
                (
                    ((icon.left + flat_uv[:, 0] * icon.width) / atlas.width),
                    1.0 - ((icon.top + flat_uv[:, 1] * icon.height) / atlas.height),
                ),
                axis=-1,
            )
            self._texcoord_cache[texcoord_key] = tex_coords

        vertices = np.empty((len(points), 4), dtype=np.float64)
        vertices[:, :2] = points
        vertices[:, 2:4] = tex_coords

        evaluation.draws.append(
            DrawItem(
                atlas_index,
                vertices[triangle_indices],
                transform.opacity,
                str(layer.get("label", "")),
                icon_name,
                transform.z,
            )
        )

        evaluation.priorities.append(len(evaluation.priorities))

    @staticmethod
    def UnscaledBounds(draws: list[DrawItem]) -> tuple[float, float, float, float] | None:
        """返回绘制列表的模型空间边界。

        :param draws: 已求值的绘制项
        :returns: (left, top, right, bottom)；空列表返回 None
        """
        if not draws:
            return None

        boxes = [(float(item.vertices[:, 0].min()), float(item.vertices[:, 1].min()),
                  float(item.vertices[:, 0].max()), float(item.vertices[:, 1].max())) for item in draws]
        return min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)
