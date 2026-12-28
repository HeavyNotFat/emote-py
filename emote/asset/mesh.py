from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from .atlas import Atlas, AtlasCollection, AtlasError, Icon
from .geometry import _IDENTITY_PATCH, _apply_transform, _bezier_grid, _blank_bounds, _Bounds
from .geometry import _combine_parent_meshes, _deform_points, _Deformer, _grid_topology
from .geometry import _layer_channels, _LayerMesh, _mesh_patch, _Scope, _Transform
from .motion import EmoteModelError, Timeline, _field, _flag, _frame_icon, _number, _parameter_frame
from .motion import _select_frame, _whole
from .psb import PsbDocument, PsbError, ReadPsb


@dataclass(frozen=True)
class DrawItem:
    """单条绘制项，包含图集索引、顶点与排序信息。"""
    atlas_index: int
    vertices: np.ndarray
    opacity: float
    label: str = ""
    icon_name: str = ""
    depth: float = 0.0


class EmoteModel:
    """E-mote 模型，负责 PSB 元数据、时间轴和分层网格求值。"""

    def __init__(self, path: str | Path, *, mesh_segments: int | None = None) -> None:
        """
        读取 PSB 文档并准备元数据、图集和时间轴。
        :param path: .psb 文件路径
        :param mesh_segments: 固定细分数；None 使用按图标尺寸自适应
        :raises EmoteModelError: PSB 或图集数据不受支持时抛出
        """
        # 先解析容器；后续步骤都基于解析出的根对象。
        self.path = Path(path)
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

        # 图集和纹理坐标缓存由该模型的所有图层共享。
        try:
            self._atlas_collection = AtlasCollection(self.document)
        except AtlasError as exc:
            raise EmoteModelError(str(exc)) from exc

        self.atlases: list[Atlas] = self._atlas_collection.atlases
        self._texcoord_cache: dict[tuple[int, str, int], np.ndarray] = {}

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

        # 将 timelineControl 整理为 Timeline 实例和逐通道关键帧列表。
        self.timelines: list[Timeline] = []
        for entry in metadata.get("timelineControl") or []:
            if not isinstance(entry, dict) or not isinstance(entry.get("label"), str): continue

            tracks: dict[str, list[tuple[float, float, int, float]]] = {}
            track_ends: dict[str, float] = {}
            end_frame = 0.0
            # PSB 元数据中的字段名仍是 variableList，这里同时兼容 parameterList。
            for parameter in entry.get("parameterList") or entry.get("variableList") or []:
                if not isinstance(parameter, dict) or not isinstance(parameter.get("label"), str): continue
                values = []
                track_end = 0.0

                for key in parameter.get("frameList") or []:
                    if not isinstance(key, dict): continue

                    end_frame = max(end_frame, _number(key.get("time"), 0.0))
                    track_end = max(track_end, _number(key.get("time"), 0.0))
                    content = key.get("content")

                    if not isinstance(content, dict): continue
                    values.append((_number(key.get("time"), 0.0), _number(content.get("value"), 0.0),
                                   _whole(key.get("type"), 0), _number(content.get("easing"), 0.0)))

                if not values: continue
                tracks[parameter["label"]] = values
                track_ends[parameter["label"]] = track_end

            self.timelines.append(Timeline(entry["label"],
                    _number(entry.get("lastTime"), 0.0), _number(entry.get("loopBegin"), 0.0), _number(entry.get("loopEnd"), 0.0),
                    _flag(entry.get("diff")), tracks, end_frame, track_ends))

        self.chara_bounds = self._read_chara_bounds()

    def _read_chara_bounds(self) -> tuple[float, float, float, float] | None:
        """从角色配置或屏幕尺寸读取角色边界。"""
        # 优先使用角色配置中的标记，否则回退到屏幕矩形。
        profile = self.metadata.get("charaProfile")
        if isinstance(profile, dict):
            marker = profile.get("pixelMarker")
            if isinstance(marker, dict):
                left, top = _number(marker.get("boundsLeft"), 0.0), _number(marker.get("boundsTop"), 0.0)
                right, bottom = _number(marker.get("boundsRight"), 0.0), _number(marker.get("boundsBottom"), 0.0)
                if right > left and bottom > top:
                    return left, top, right, bottom

        screen = self._root.get("screenSize")
        if isinstance(screen, dict):
            width, height = _number(screen.get("width"), 0.0), _number(screen.get("height"), 0.0)
            if width > 0 and height > 0:
                return -width / 2.0, -height / 2.0, width / 2.0, height / 2.0

        return None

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

    def _find_icon(self, source: str, name: str) -> tuple[int, Icon] | None:
        """通过图集集合查找图标切片。"""
        return self._atlas_collection.Find(source, name)

    def TimelineIndex(self, label: str | None) -> int | None:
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
        """计算时间轴帧与手工覆盖后的生效参数。

        :param timeline_index: 时间轴索引或 None
        :param timeline_frame: 时间轴帧
        :param parameters: 手工参数覆盖
        :returns: 生效参数字典
        """
        result = {str(name): float(value) for name, value in (parameters or {}).items()}
        if timeline_index is not None:
            timeline = self.timelines[timeline_index]
            timeline.ApplyTo(result, timeline_frame)

        return result

    def Evaluate(self, base_frame: float, *,
        timeline_index: int | None = None,
        timeline_frame: float = 0.0,
        parameters: dict[str, float] | None = None) -> list[DrawItem]:
        """对指定帧的图层树求值。

        :param base_frame: 非时间轴运动的帧
        :param timeline_index: 时间轴索引或 None
        :param timeline_frame: 时间轴帧
        :param parameters: 手工参数覆盖
        :returns: 按深度和优先级排序的绘制项
        """
        pose_parameters = self.ComputeParameters(timeline_index, timeline_frame, parameters)
        draws: list[DrawItem] = []
        priorities: list[int] = []

        # 只遍历一次基础运动；子运动和精灵会追加到共享列表。
        self._visit_motion(
            self.base_chara, self.base_motion,
            base_frame,
            _Transform(),
            None,
            pose_parameters, draws, priorities, 0,
        )

        # 深度是第一排序键；优先级只在同一深度内生效。
        order = sorted(range(len(draws)), key=lambda index: (draws[index].depth, priorities[index]))
        return [draws[index] for index in order]

    @staticmethod
    def _count_layers(layers: list[dict[str, Any]]) -> int:
        """递归统计所有子图层数量。"""
        total = 0
        for layer in layers:
            total += 1 + EmoteModel._count_layers(layer.get("children") or [])
        return total

    @staticmethod
    def _priority_at(motion: dict[str, Any], frame: float) -> list[int] | None:
        """返回当前帧生效的图层优先级列表。

        :param motion: 包含优先级曲线的运动
        :param frame: 运动帧
        :returns: 优先级列表；没有曲线生效时返回 None
        """
        content = None
        for key in motion.get("priority") or []:
            if _number(key.get("time"), 0.0) <= frame:
                value = key.get("content")
                content = value if isinstance(value, list) else None
            else:
                break

        if content is None:
            return None

        return [_whole(value, -1) for value in content]

    def _visit_motion(
        self,
        chara: str,
        name: str,
        frame: float,
        parent: _Transform,
        parent_mesh: _LayerMesh | None,
        parameters: dict[str, float],
        draws: list[DrawItem],
        priorities: list[int],
        depth: int,
    ) -> None:
        """访问运动及其图层，再按优先级重排。

        :param chara: 角色名
        :param name: 运动名
        :param frame: 运动帧
        :param parent: 父变换
        :param parent_mesh: 父网格状态或 None
        :param parameters: 生效的 E-mote 参数
        :param draws: 追加绘制项的列表
        :param priorities: 更新的优先级列表
        :param depth: 递归运动深度
        """
        if depth > 48:
            raise EmoteModelError("motion recursion is too deep")

        motion = self._find_motion(chara, name)
        if motion is None:
            raise EmoteModelError(f"child motion not found: {chara}/{name}")

        frame = _parameter_frame(motion, motion, parameters, frame)
        layers = [layer for layer in (motion.get("layer") or []) if isinstance(layer, dict)]

        # 优先级曲线与自然倒序不同时才有意义。
        priority = EmoteModel._priority_at(motion, frame)
        layer_count = EmoteModel._count_layers(layers)
        natural = list(range(layer_count - 1, -1, -1))
        scope = _Scope([], bool(priority is not None and priority != natural and len(priority) == layer_count))
        start = len(draws)

        for layer in layers:
            self._visit_layer(
                layer, motion, frame, parent, parent_mesh, parameters, draws, priorities, scope, depth
            )

        if scope.reorder and priority is not None:
            valid = len(scope.groups) == len(priority) and sorted(priority) == list(range(len(priority)))
            if valid:
                # 按优先级倒序依次重排各图层的绘制范围。
                reordered: list[int] = []
                for layer_index in reversed(priority):
                    lo, hi = scope.groups[layer_index]
                    reordered.extend(sorted(range(lo, hi), key=lambda index: priorities[index]))

                for rank, draw_index in enumerate(reordered):
                    priorities[draw_index] = start + rank

    def _visit_layer(
        self,
        layer: dict[str, Any],
        motion: dict[str, Any],
        frame: float,
        parent: _Transform,
        parent_mesh: _LayerMesh | None,
        parameters: dict[str, float],
        draws: list[DrawItem],
        priorities: list[int],
        scope: _Scope,
        depth: int,
    ) -> None:
        """访问一个图层并递归处理精灵、子运动和子图层。

        :param layer: 图层记录
        :param motion: 图层所属运动
        :param frame: 运动帧
        :param parent: 父变换
        :param parent_mesh: 父网格状态或 None
        :param parameters: 生效的 E-mote 参数
        :param draws: 追加绘制项的列表
        :param priorities: 更新的优先级列表
        :param scope: 图层访问记录
        :param depth: 递归图层深度
        """
        if depth > 48:
            raise EmoteModelError("layer nesting is too deep")

        group_index = len(scope.groups)
        scope.groups.append([len(draws), len(draws)])
        pair = _select_frame(layer, motion, parameters, frame)

        if pair is None:
            # 当前没有生效的关键帧，但子图层仍继承相同的变换和网格状态。
            for child in layer.get("children") or []:
                if isinstance(child, dict):
                    self._visit_layer(
                        child, motion, frame, parent, parent_mesh,
                        parameters, draws, priorities, scope, depth + 1,
                    )
            return

        ancestor = parent
        inheritance = _whole(layer.get("inheritMask"), 0x7FC)
        if _whole(layer.get("coordinate"), 0) not in (0, 1):
            raise EmoteModelError("unsupported E-mote coordinate mode")

        position, local_opacity, own_channels = _layer_channels(pair)
        current = _apply_transform(parent, layer, inheritance, position, local_opacity, own_channels)
        layer_type = _whole(layer.get("type"), 0)

        # 部分图层让子图层继承父级变换，而不是使用当前图层的变换。
        child_parent = ancestor if inheritance & 0x00400000 else current

        # 先构造网格状态，供精灵收集及后续子图层复用。
        mesh_layer = _LayerMesh(
            direct_parent=parent_mesh,
            inherited=parent_mesh.child_chain() if parent_mesh is not None else None,
            combine=_flag(layer.get("meshCombine")),
            rigid_to_parent=bool(
                parent_mesh is not None
                and parent_mesh.child_chain() is not None
                and not (inheritance & 0x02000000)
            ),
        )

        if layer_type in (0, 12):
            # type 12 只参与网格状态；type 0 还会生成绘制项。
            self._collect_sprite(
                layer, pair, current, mesh_layer, draws, priorities, emit_draw=layer_type == 0
            )

        if layer_type == 3:
            # 子运动以图标引用保存，并带有可选的帧偏移。
            content = pair[0]
            child = content.get("motion")
            time_offset = _number(child.get("timeOffset"), 0.0) if isinstance(child, dict) else 0.0
            source, icon = _frame_icon(pair)
            if source and icon:
                self._visit_motion(source, icon, time_offset, child_parent, mesh_layer, parameters, draws, priorities, depth + 1)
        elif layer_type not in (0, 1, 2, 5, 12):
            raise EmoteModelError(f"unsupported layer type: {layer_type}")

        if mesh_layer.link is None and mesh_layer.rigid_to_parent:
            # 没有贝塞尔曲面片的刚性边界仍需要一个哨兵变形器。
            mesh_layer.link = _Deformer(_Transform(), _Bounds(1.0, 1.0, 0.0, 0.0), _IDENTITY_PATCH,
                                        parent=mesh_layer.inherited, active=False, rigid_to_parent=True)

        scope.groups[group_index][1] = len(draws)

        for child in layer.get("children") or []:
            if not isinstance(child, dict): continue
            self._visit_layer(child, motion, frame, child_parent, mesh_layer, parameters, draws, priorities, scope, depth + 1)

    def _collect_sprite(
        self,
        layer: dict[str, Any],
        pair: tuple[dict[str, Any], dict[str, Any], float],
        transform: _Transform,
        mesh_layer: _LayerMesh,
        draws: list[DrawItem],
        priorities: list[int],
        *,
        emit_draw: bool,
    ) -> None:
        """更新网格状态并为单个精灵图层追加绘制项。

        :param layer: 图层记录
        :param pair: 选中的图层帧对
        :param transform: 世界变换
        :param mesh_layer: 与子图层共享的网格状态
        :param draws: 追加绘制项的列表
        :param priorities: 更新的优先级列表
        :param emit_draw: 该图层是否生成可见的绘制项
        """
        source, icon_name = _frame_icon(pair)
        if not source or not icon_name:
            return

        # 读取该帧对的网格曲面片和网格标志。
        patch = _mesh_patch(pair)
        mesh_type = _whole(layer.get("meshTransform"), 0)
        flags = _whole(layer.get("meshSyncChildMask"), 0)
        atlas_index = -1
        icon: Icon | None = None
        bounds: _Bounds | None = None

        # 解析图集图标；仅网格图层则解析空白布局描述。
        if source == "blank":
            if patch is not None:
                bounds = _blank_bounds(icon_name)
        else:
            found = self._find_icon(source, icon_name)
            if found is not None:
                atlas_index, icon = found
                if icon.width > 0 and icon.height > 0:
                    bounds = _Bounds(icon.width, icon.height, icon.origin_x, icon.origin_y)

        if bounds is None:
            return

        # ox/oy 调整帧边界，不改变图标尺寸。
        bounds = _Bounds(
            bounds.width,
            bounds.height,
            bounds.origin_x + _field(pair, "ox", 0.0),
            bounds.origin_y + _field(pair, "oy", 0.0),
        )

        # 只有带曲面片、meshTransform=1、子同步位且透明度可见的图层才会变形子级。
        mesh_layer.active = bool(patch is not None and mesh_type == 1 and flags & 8 and transform.opacity > 0)
        placed_patch = patch
        raw_effect = patch is not None and float(np.max(np.abs(patch - _IDENTITY_PATCH))) > 1e-5

        if mesh_layer.active and patch is not None:
            mesh_layer.normalized = patch.copy()
            previous_inherited = mesh_layer.inherited

            if mesh_layer.combine:
                placed_patch = _combine_parent_meshes(mesh_layer, patch.copy())
            else:
                placed_patch = patch

            if float(np.max(np.abs(placed_patch - _IDENTITY_PATCH))) <= 1e-5:
                # 恒等网格跳过变形链，避免每帧做无意义的贝塞尔求值。
                mesh_layer.active = False
                mesh_layer.normalized = None
                mesh_layer.inherited = previous_inherited
                placed_patch = patch
            else:
                # 把归一化曲面片控制点转换到世界坐标。
                control = placed_patch.reshape(16, 2)
                local_x = control[:, 0] * bounds.width - bounds.origin_x
                local_y = control[:, 1] * bounds.height - bounds.origin_y
                placed = np.empty(32, dtype=np.float64)
                placed[0::2] = transform.x + transform.a * local_x + transform.c * local_y
                placed[1::2] = transform.y + transform.b * local_x + transform.d * local_y
                mesh_layer.link = _Deformer(
                    rest=transform,
                    bounds=bounds,
                    placed=placed,
                    parent=mesh_layer.inherited,
                    active=True,
                    rigid_to_parent=mesh_layer.rigid_to_parent,
                )

        if not emit_draw or icon is None or atlas_index < 0 or transform.opacity <= 0:
            return

        # 图层自身有变形或继承了活跃变形时，绘制需要细分。
        # 完全没有变形时一个四边形就足够。
        bent = mesh_type == 1 and (mesh_layer.active or raw_effect)
        if bent or mesh_layer.inherited is not None:
            if self.mesh_segments is not None:
                segments = self.mesh_segments
            else:
                longest = max(bounds.width, bounds.height)
                segments = 3 if longest <= 180 else 4 if longest <= 420 else 6
        else:
            segments = 1

        u_grid, v_grid, flat_uv, triangle_indices, _ = _grid_topology(segments)

        if bent:
            assert placed_patch is not None
            warped_u, warped_v = _bezier_grid(placed_patch, segments)
        else:
            warped_u, warped_v = u_grid, v_grid

        local_x = warped_u * bounds.width - bounds.origin_x
        local_y = warped_v * bounds.height - bounds.origin_y
        world_x = transform.x + transform.a * local_x + transform.c * local_y
        world_y = transform.y + transform.b * local_x + transform.d * local_y

        # 世界坐标网格点随后经过继承的变形链。
        points = np.ascontiguousarray(
            np.stack((world_x.reshape(-1), world_y.reshape(-1)), axis=-1), dtype=np.float64
        )
        points = _deform_points(points, mesh_layer, (transform.x, transform.y))
        world_x = points[:, 0].reshape(segments + 1, segments + 1)
        world_y = points[:, 1].reshape(segments + 1, segments + 1)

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

        # 最终 GPU 布局：按三角形索引排列的交错 x、y、u、v。
        vertices = np.empty((len(points), 4), dtype=np.float64)
        vertices[:, 0] = world_x.reshape(-1)
        vertices[:, 1] = world_y.reshape(-1)
        vertices[:, 2:4] = tex_coords

        draws.append(
            DrawItem(
                atlas_index,
                vertices[triangle_indices].reshape(-1, 4),
                transform.opacity,
                str(layer.get("label", "")),
                icon_name,
                transform.z,
            )
        )

        priorities.append(len(priorities))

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
