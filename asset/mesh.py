from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from .atlas import Atlas, AtlasCollection, AtlasError, Icon
from .geometry import (
    _IDENTITY_PATCH,
    _apply_transform,
    _bezier_grid,
    _blank_bounds,
    _Bounds,
    _combine_parent_meshes,
    _deform_points,
    _Deformer,
    _grid_topology,
    _layer_channels,
    _LayerMesh,
    _mesh_patch,
    _Scope,
    _Transform,
)
from .motion import (
    EmoteModelError,
    Timeline,
    _field,
    _flag,
    _frame_icon,
    _number,
    _parameter_frame,
    _select_frame,
    _whole,
)
from .psb import PsbDocument, PsbError, read_psb


@dataclass(frozen=True)
class DrawItem:
    """Item attribute proctol"""
    atlas_index: int
    vertices: np.ndarray
    opacity: float
    label: str = ""
    icon_name: str = ""
    depth: float = 0.0


class EmoteModel:
    """E-mote model with PSB metadata, timelines and layered mesh evaluation."""
    def __init__(self, path: str | Path, *, mesh_segments: int | None = None) -> None:
        """Read a PSB document and prepare metadata, atlases and timelines.

        :param path: .psb file path
        :param mesh_segments: fixed subdivision count, or None for size-adaptive grids
        :raises EmoteModelError: when the PSB or atlas data is not supported
        """
        # Decode the container first; everything below reads its parsed root object.
        self.path = Path(path)
        try:
            self.document: PsbDocument = read_psb(self.path)
        except (OSError, PsbError) as exc:
            raise EmoteModelError(f"cannot read PSB: {exc}") from exc

        self._root = self.document.root
        self.spec = self.document.spec

        # None keeps the adaptive grid; a fixed value is clamped to the supported range.
        self.mesh_segments = (
            None if mesh_segments is None else max(1, min(32, int(mesh_segments)))
        )

        # Atlas and texture-coordinate caches are shared by all layers of this model.
        try:
            self._atlas_collection = AtlasCollection(self.document)
        except AtlasError as exc:
            raise EmoteModelError(str(exc)) from exc

        self.atlases: list[Atlas] = self._atlas_collection.atlases
        self._texcoord_cache: dict[tuple[int, str, int], np.ndarray] = {}

        # Resolve the default character and motion, with a fallback for minimal models.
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

        # Flatten timelineControl into Timeline instances and per-channel key lists.
        self.timelines: list[Timeline] = []
        for entry in metadata.get("timelineControl") or []:
            if not isinstance(entry, dict) or not isinstance(entry.get("label"), str):
                continue

            tracks: dict[str, list[tuple[float, float, int, float]]] = {}
            track_ends: dict[str, float] = {}
            end_frame = 0.0
            for variable in entry.get("variableList") or []:
                if not isinstance(variable, dict) or not isinstance(variable.get("label"), str):
                    continue
                values = []
                track_end = 0.0

                for key in variable.get("frameList") or []:
                    if not isinstance(key, dict):
                        continue
                    end_frame = max(end_frame, _number(key.get("time"), 0.0))
                    track_end = max(track_end, _number(key.get("time"), 0.0))
                    content = key.get("content")

                    if isinstance(content, dict):
                        values.append(
                            (
                                _number(key.get("time"), 0.0),
                                _number(content.get("value"), 0.0),
                                _whole(key.get("type"), 0),
                                _number(content.get("easing"), 0.0),
                            )
                        )

                if values:
                    tracks[variable["label"]] = values
                    track_ends[variable["label"]] = track_end

            self.timelines.append(
                Timeline(
                    entry["label"],
                    _number(entry.get("lastTime"), 0.0),
                    _number(entry.get("loopBegin"), 0.0),
                    _number(entry.get("loopEnd"), 0.0),
                    _flag(entry.get("diff")),
                    tracks,
                    end_frame,
                    track_ends,
                )
            )

        self.chara_bounds = self._read_chara_bounds()

    def _read_chara_bounds(self) -> tuple[float, float, float, float] | None:
        """Return character bounds from the profile or screen size metadata."""
        # Prefer the authored profile marker, then fall back to the screen rectangle.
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
        """Find a motion dictionary by character and motion name."""
        actor = self.objects.get(chara)
        if not isinstance(actor, dict):
            return None

        motions = actor.get("motion")
        if not isinstance(motions, dict):
            return None

        motion = motions.get(name)
        return motion if isinstance(motion, dict) else None

    def _find_icon(self, source: str, name: str) -> tuple[int, Icon] | None:
        """Find an icon slice through the atlas collection."""
        return self._atlas_collection.find(source, name)

    def timeline_index(self, label: str | None) -> int | None:
        """Return the index for a timeline label.

        :param label: timeline label or None
        :returns: timeline index, or None for the default pose
        :raises EmoteModelError: when the label does not exist
        """
        if label is None:
            return None

        for index, timeline in enumerate(self.timelines):
            if timeline.label == label:
                return index

        raise EmoteModelError(f"timeline not found: {label}")

    def compute_variables(
        self,
        timeline_index: int | None,
        timeline_frame: float,
        variables: dict[str, float] | None = None,
    ) -> dict[str, float]:
        """Return effective variables for a timeline frame plus manual overrides.

        :param timeline_index: timeline index or None
        :param timeline_frame: timeline frame
        :param variables: manual variable overrides
        :returns: effective variable dictionary
        """
        result = {str(name): float(value) for name, value in (variables or {}).items()}
        if timeline_index is not None:
            timeline = self.timelines[timeline_index]
            timeline.apply_to(result, timeline_frame)

        return result

    def evaluate(
        self,
        base_frame: float,
        *,
        timeline_index: int | None = None,
        timeline_frame: float = 0.0,
        variables: dict[str, float] | None = None,
    ) -> list[DrawItem]:
        """Evaluate the layer tree at a frame.

        :param base_frame: frame for non-timeline motions
        :param timeline_index: timeline index or None
        :param timeline_frame: timeline frame
        :param variables: manual variable overrides
        :returns: draw items sorted by depth and priority
        """
        pose_variables = self.compute_variables(timeline_index, timeline_frame, variables)
        draws: list[DrawItem] = []
        priorities: list[int] = []

        # Walk the base motion once; children and sprites append into the shared lists.
        self._visit_motion(
            self.base_chara,
            self.base_motion,
            base_frame,
            _Transform(),
            None,
            pose_variables,
            draws,
            priorities,
            0,
        )

        # Depth is the primary key; priority is only a tie breaker inside the same depth.
        order = sorted(range(len(draws)), key=lambda index: (draws[index].depth, priorities[index]))
        return [draws[index] for index in order]

    @staticmethod
    def _count_layers(layers: list[dict[str, Any]]) -> int:
        """Count layers recursively, including all child layers."""
        total = 0
        for layer in layers:
            total += 1 + EmoteModel._count_layers(layer.get("children") or [])
        return total

    @staticmethod
    def _priority_at(motion: dict[str, Any], frame: float) -> list[int] | None:
        """Return the active layer priority list at the frame.

        :param motion: motion containing the priority curve
        :param frame: motion frame
        :returns: priority list, or None when no curve applies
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
        variables: dict[str, float],
        draws: list[DrawItem],
        priorities: list[int],
        depth: int,
    ) -> None:
        """Visit a motion and its layers, then apply priority reordering.

        :param chara: character name
        :param name: motion name
        :param frame: motion frame
        :param parent: parent transform
        :param parent_mesh: parent mesh state or None
        :param variables: effective E-mote variables
        :param draws: draw list to append to
        :param priorities: priority list to update
        :param depth: recursive motion depth
        """
        if depth > 48:
            raise EmoteModelError("motion recursion is too deep")

        motion = self._find_motion(chara, name)
        if motion is None:
            raise EmoteModelError(f"child motion not found: {chara}/{name}")

        frame = _parameter_frame(motion, motion, variables, frame)
        layers = [layer for layer in (motion.get("layer") or []) if isinstance(layer, dict)]

        # A priority curve only matters when it differs from the natural reverse draw order.
        priority = EmoteModel._priority_at(motion, frame)
        layer_count = EmoteModel._count_layers(layers)
        natural = list(range(layer_count - 1, -1, -1))
        scope = _Scope([], bool(priority is not None and priority != natural and len(priority) == layer_count))
        start = len(draws)

        for layer in layers:
            self._visit_layer(
                layer, motion, frame, parent, parent_mesh, variables, draws, priorities, scope, depth
            )

        if scope.reorder and priority is not None:
            valid = len(scope.groups) == len(priority) and sorted(priority) == list(range(len(priority)))
            if valid:
                # Re-rank the draws of each group, walking groups in reversed priority order.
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
        variables: dict[str, float],
        draws: list[DrawItem],
        priorities: list[int],
        scope: _Scope,
        depth: int,
    ) -> None:
        """Visit one layer and recurse into its sprite, child motion and children.

        :param layer: layer record
        :param motion: motion containing the layer
        :param frame: motion frame
        :param parent: parent transform
        :param parent_mesh: parent mesh state or None
        :param variables: effective E-mote variables
        :param draws: draw list to append to
        :param priorities: priority list to update
        :param scope: layer visit bookkeeping
        :param depth: recursive layer depth
        """
        if depth > 48:
            raise EmoteModelError("layer nesting is too deep")

        group_index = len(scope.groups)
        scope.groups.append([len(draws), len(draws)])
        pair = _select_frame(layer, motion, variables, frame)

        if pair is None:
            # No active key here, but children still inherit the same transform and mesh state.
            for child in layer.get("children") or []:
                if isinstance(child, dict):
                    self._visit_layer(
                        child, motion, frame, parent, parent_mesh,
                        variables, draws, priorities, scope, depth + 1,
                    )
            return

        ancestor = parent
        inheritance = _whole(layer.get("inheritMask"), 0x7FC)
        if _whole(layer.get("coordinate"), 0) not in (0, 1):
            raise EmoteModelError("unsupported E-mote coordinate mode")

        position, local_opacity, own_channels = _layer_channels(pair)
        current = _apply_transform(parent, layer, inheritance, position, local_opacity, own_channels)
        layer_type = _whole(layer.get("type"), 0)

        # Some layers let children inherit the parent's transform instead of this layer's.
        child_parent = ancestor if inheritance & 0x00400000 else current

        # Mesh state is constructed before the sprite call so children can reuse it.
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
            # Type 12 contributes mesh state only; type 0 also emits a draw item.
            self._collect_sprite(
                layer, pair, current, mesh_layer, draws, priorities, emit_draw=layer_type == 0
            )

        if layer_type == 3:
            # Child motions are stored as an icon reference plus an optional frame offset.
            content = pair[0]
            child = content.get("motion")
            time_offset = _number(child.get("timeOffset"), 0.0) if isinstance(child, dict) else 0.0
            source, icon = _frame_icon(pair)
            if source and icon:
                self._visit_motion(
                    source, icon, time_offset, child_parent, mesh_layer,
                    variables, draws, priorities, depth + 1,
                )
        elif layer_type not in (0, 1, 2, 5, 12):
            raise EmoteModelError(f"unsupported layer type: {layer_type}")

        if mesh_layer.link is None and mesh_layer.rigid_to_parent:
            # A rigid boundary without a Bezier patch still needs a sentinel deformer.
            mesh_layer.link = _Deformer(
                _Transform(), _Bounds(1.0, 1.0, 0.0, 0.0), _IDENTITY_PATCH,
                parent=mesh_layer.inherited, active=False, rigid_to_parent=True,
            )

        scope.groups[group_index][1] = len(draws)

        for child in layer.get("children") or []:
            if isinstance(child, dict):
                self._visit_layer(
                    child, motion, frame, child_parent, mesh_layer,
                    variables, draws, priorities, scope, depth + 1,
                )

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
        """Update mesh state and append draw items for one sprite layer.

        :param layer: layer record
        :param pair: selected layer frame pair
        :param transform: world transform in layer space
        :param mesh_layer: mesh state shared with children
        :param draws: draw list to append to
        :param priorities: priority list to update
        :param emit_draw: whether this layer contributes a visible sprite
        """
        source, icon_name = _frame_icon(pair)
        if not source or not icon_name:
            return

        # Read the mesh patch and mesh flags for this frame pair.
        patch = _mesh_patch(pair)
        mesh_type = _whole(layer.get("meshTransform"), 0)
        flags = _whole(layer.get("meshSyncChildMask"), 0)
        atlas_index = -1
        icon: Icon | None = None
        bounds: _Bounds | None = None

        # Resolve the atlas icon, or parse a blank layout descriptor for mesh-only layers.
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

        # ox/oy shift the frame bounds without changing the icon size.
        bounds = _Bounds(
            bounds.width,
            bounds.height,
            bounds.origin_x + _field(pair, "ox", 0.0),
            bounds.origin_y + _field(pair, "oy", 0.0),
        )

        # Only layers with a patch, meshTransform=1, child sync bit and visible opacity deform children.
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
                # Identity meshes skip the deformer chain and avoid pointless Bezier work each frame.
                mesh_layer.active = False
                mesh_layer.normalized = None
                mesh_layer.inherited = previous_inherited
                placed_patch = patch
            else:
                # Convert normalized patch control points to world space.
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

        # A draw is bent when it owns a deform or when an inherited deform is active.
        # With no deform at all a single quad is enough.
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

        # World-space grid points are then deformed by the inherited deformer chain.
        points = np.ascontiguousarray(
            np.stack((world_x.reshape(-1), world_y.reshape(-1)), axis=-1), dtype=np.float64
        )
        points = _deform_points(points, mesh_layer, (transform.x, transform.y))
        world_x = points[:, 0].reshape(segments + 1, segments + 1)
        world_y = points[:, 1].reshape(segments + 1, segments + 1)

        # UV arrays depend only on the atlas slot, icon and resolved segment count.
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

        # Final GPU layout: interleaved x, y, u, v ordered by triangle index.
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
    def unscaled_bounds(draws: list[DrawItem]) -> tuple[float, float, float, float] | None:
        """Return model-space bounds for a draw list.

        :param draws: evaluated draw items
        :returns: (left, top, right, bottom), or None when empty
        """
        if not draws:
            return None

        boxes = [(float(item.vertices[:, 0].min()), float(item.vertices[:, 1].min()),
                  float(item.vertices[:, 0].max()), float(item.vertices[:, 1].max())) for item in draws]
        return min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)
