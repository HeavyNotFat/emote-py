from __future__ import annotations

from dataclasses import dataclass, field
from functools import cache
from typing import Any

import numpy as np

from .motion import _flag, _lerp, _number, _whole


@dataclass(frozen=True)
class _Channels:
    """Local transform channel values before matrix construction."""
    angle: float = 0.0
    scale_x: float = 1.0
    scale_y: float = 1.0
    slant_x: float = 0.0
    slant_y: float = 0.0
    flip_x: bool = False
    flip_y: bool = False


@dataclass(frozen=True)
class _Transform:
    """Accumulated translation, affine matrix, depth and opacity."""
    a: float = 1.0
    b: float = 0.0
    c: float = 0.0
    d: float = 1.0
    x: float = 0.0
    y: float = 0.0
    z: float = 0.0
    opacity: float = 1.0
    channels: _Channels = _Channels()

    def point(self, u: float, v: float) -> tuple[float, float]:
        """Transform a local point.

        :param u: local x coordinate
        :param v: local y coordinate
        :returns: transformed (x, y) tuple
        """
        return self.x + self.a * u + self.c * v, self.y + self.b * u + self.d * v


@dataclass(frozen=True)
class _Bounds:
    """Layer pixel bounds and its origin offset."""
    width: float
    height: float
    origin_x: float
    origin_y: float


@dataclass
class _Deformer:
    """Bezier deformer linked along a layer mesh chain."""
    rest: _Transform
    bounds: _Bounds
    placed: np.ndarray
    parent: _Deformer | None
    active: bool
    rigid_to_parent: bool
    matrix: np.ndarray = field(init=False, repr=False)
    inverse: tuple[float, float, float, float, float, float] | None = field(
        init=False, repr=False, default=None
    )

    def __post_init__(self) -> None:
        """Unpack the Bezier patch and cache the inverse rest transform."""
        self.matrix = self.placed.reshape(4, 4, 2)

        # Precompute the inverse rest transform; every point warp uses it.
        a, b, c, d = self.rest.a, self.rest.b, self.rest.c, self.rest.d
        determinant = a * d - b * c
        if abs(determinant) >= 1e-12:
            self.inverse = (d / determinant, -c / determinant, -b / determinant,
                            a / determinant, self.rest.x, self.rest.y)

    def warp_points(self, points: np.ndarray) -> np.ndarray:
        """Warp points through this Bezier deformer.

        :param points: (N, 2) float array in layer space
        :returns: (N, 2) warped float array
        """
        if self.inverse is None:
            return points

        # Undo the accumulated transform, then normalise to the patch bounds.
        ia, ib, ic, id_, rest_x, rest_y = self.inverse
        dx = points[:, 0] - rest_x
        dy = points[:, 1] - rest_y
        local_x = ia * dx + ib * dy
        local_y = ic * dx + id_ * dy
        u = (local_x + self.bounds.origin_x) / self.bounds.width
        v = (local_y + self.bounds.origin_y) / self.bounds.height

        # Cubic Bernstein weights along both patch axes.
        wu = np.stack(((1 - u) ** 3, 3 * u * (1 - u) ** 2, 3 * u ** 2 * (1 - u), u ** 3), axis=-1)
        wv = np.stack(((1 - v) ** 3, 3 * v * (1 - v) ** 2, 3 * v ** 2 * (1 - v), v ** 3), axis=-1)
        return np.einsum("nr,rcx,nc->nx", wv, self.matrix, wu)


@dataclass
class _LayerMesh:
    """Mesh state shared with child layers during traversal."""
    direct_parent: _LayerMesh | None
    inherited: _Deformer | None
    combine: bool
    rigid_to_parent: bool
    normalized: np.ndarray | None = None
    link: _Deformer | None = None
    active: bool = False

    def child_chain(self) -> _Deformer | None:
        """Return the deformer chain passed to child layers."""
        return self.link if self.link is not None else self.inherited


@dataclass
class _Scope:
    """Layer visit bookkeeping used by priority reordering."""
    groups: list[list[int]]
    reorder: bool = False


def _layer_channels(pair: tuple[dict[str, Any], dict[str, Any], float]) -> tuple[list[float], float, _Channels]:
    """Read position, opacity and channels from a selected frame pair."""
    first, second, fraction = pair
    a = first.get("coord") or []

    if second is first:
        # Static key: no interpolation, read every channel directly.
        position = [
            _number(a[0], 0.0) if len(a) > 0 else 0.0,
            _number(a[1], 0.0) if len(a) > 1 else 0.0,
            _number(a[2], 0.0) if len(a) > 2 else 0.0,
        ]
        channels = _Channels(
            angle=_number(first.get("angle"), 0.0),
            scale_x=_number(first.get("zx"), 1.0),
            scale_y=_number(first.get("zy"), 1.0),
            slant_x=_number(first.get("sx"), 0.0),
            slant_y=_number(first.get("sy"), 0.0),
            flip_x=_flag(first.get("fx")),
            flip_y=_flag(first.get("fy")),
        )
        opacity = min(255.0, max(0.0, _number(first.get("opa"), 255.0))) / 255.0
        return position, opacity, channels

    # Type 3 layer keys interpolate all channels toward the following key.
    b = second.get("coord") if second is not first else None
    position = []
    for index in range(3):
        start = _number(a[index] if index < len(a) else 0, 0.0)
        end = _number(b[index] if isinstance(b, list) and index < len(b) else start, start)
        position.append(_lerp(start, end, fraction))

    # Use the shortest angular path across the 0/360 boundary.
    angle = _number(first.get("angle"), 0.0)
    angle_b = _number(second.get("angle"), 0.0)
    if angle_b - angle > 180.0:
        angle_b -= 360.0
    elif angle - angle_b > 180.0:
        angle_b += 360.0
    angle = _lerp(angle, angle_b, fraction)
    if angle < 0:
        angle += 360.0
    elif angle >= 360.0:
        angle -= 360.0

    zx_a, zx_b = _number(first.get("zx"), 1.0), _number(second.get("zx"), 1.0)
    zy_a, zy_b = _number(first.get("zy"), 1.0), _number(second.get("zy"), 1.0)
    slant_a, slant_b = _number(first.get("sx"), 0.0), _number(second.get("sx"), 0.0)
    slant_c, slant_d = _number(first.get("sy"), 0.0), _number(second.get("sy"), 0.0)
    opacity = min(255.0, max(0.0, _lerp(
        _number(first.get("opa"), 255.0), _number(second.get("opa"), 255.0), fraction
    ))) / 255.0
    channels = _Channels(
        angle=angle,
        scale_x=_lerp(zx_a, zx_b, fraction),
        scale_y=_lerp(zy_a, zy_b, fraction),
        slant_x=_lerp(slant_a, slant_b, fraction),
        slant_y=_lerp(slant_c, slant_d, fraction),
        flip_x=_flag(first.get("fx")),
        flip_y=_flag(first.get("fy")),
    )
    return position, opacity, channels


def _layer_matrix(channels: _Channels, layer: dict[str, Any]) -> tuple[float, float, float, float]:
    """Build the 2x2 transform matrix using the layer transform order."""
    if (
        channels.angle == 0
        and channels.scale_x == 1
        and channels.scale_y == 1
        and channels.slant_x == 0
        and channels.slant_y == 0
        and not channels.flip_x
        and not channels.flip_y
    ):
        return 1.0, 0.0, 0.0, 1.0

    a, b, c, d = 1.0, 0.0, 0.0, 1.0
    order = layer.get("transformOrder") or [0, 3, 2, 1]

    # Apply flip, rotation, scale and slant in the layer-declared order.
    for raw in order[:4]:
        op = _whole(raw, 0)
        old_a, old_b, old_c, old_d = a, b, c, d
        if op == 0:
            if channels.flip_x:
                a, c = -a, -c
            if channels.flip_y:
                b, d = -b, -d
        elif op == 1 and channels.angle != 0:
            radians = channels.angle * 0.017453292519943295
            co, si = np.cos(radians), np.sin(radians)
            a = co * old_a - si * old_b
            b = si * old_a + co * old_b
            c = co * old_c - si * old_d
            d = si * old_c + co * old_d
        elif op == 2:
            a = old_a * channels.scale_x
            b = old_b * channels.scale_y
            c = old_c * channels.scale_x
            d = old_d * channels.scale_y
        elif op == 3 and (channels.slant_x != 0 or channels.slant_y != 0):
            a = old_a + channels.slant_x * old_b
            b = old_b + channels.slant_y * old_a
            c = old_c + channels.slant_x * old_d
            d = old_d + channels.slant_y * old_c
    return float(a), float(b), float(c), float(d)


def _apply_transform(
    parent: _Transform,
    layer: dict[str, Any],
    inheritance: int,
    position: list[float],
    opacity: float,
    own: _Channels,
) -> _Transform:
    """Resolve inheritance and return the accumulated transform for one layer."""
    px, py = parent.point(position[0], position[1])
    inherit_matrix = (inheritance & 0x1FC) == 0x1FC

    # Neutral local channels with full inheritance reuse the parent matrix.
    if (
        inherit_matrix
        and own.angle == 0
        and own.scale_x == 1
        and own.scale_y == 1
        and own.slant_x == 0
        and own.slant_y == 0
        and not own.flip_x
        and not own.flip_y
    ):
        if inheritance & 0x400:
            opacity *= parent.opacity

        return _Transform(
            parent.a, parent.b, parent.c, parent.d, px, py,
            parent.z + position[2], opacity, parent.channels,
        )

    inherited = parent.channels
    # Merge channel values according to the inheritance bitmask.
    flip_x = own.flip_x ^ inherited.flip_x if inheritance & 4 else own.flip_x
    flip_y = own.flip_y ^ inherited.flip_y if inheritance & 8 else own.flip_y
    angle = own.angle + inherited.angle if inheritance & 16 else own.angle
    scale_x = own.scale_x * inherited.scale_x if inheritance & 32 else own.scale_x
    scale_y = own.scale_y * inherited.scale_y if inheritance & 64 else own.scale_y
    slant_x = own.slant_x + inherited.slant_x if inheritance & 128 else own.slant_x
    slant_y = own.slant_y + inherited.slant_y if inheritance & 256 else own.slant_y
    combined = _Channels(angle, scale_x, scale_y, slant_x, slant_y, flip_x, flip_y)
    a, b, c, d = _layer_matrix(own if inherit_matrix else combined, layer)

    if inherit_matrix:
        pa, pb, pc, pd = parent.a, parent.b, parent.c, parent.d
        a, b, c, d = (
            pa * a + pc * b,
            pb * a + pd * b,
            pa * c + pc * d,
            pb * c + pd * d,
        )

    if inheritance & 0x400:
        opacity *= parent.opacity

    return _Transform(float(a), float(b), float(c), float(d), px, py, parent.z + position[2], opacity, combined)


_GRID_CACHE: dict[int, tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]] = {}


def _grid_topology(
    segments: int,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Return cached grid coordinates, triangle indices and Bezier weights."""
    cached = _GRID_CACHE.get(segments)
    if cached is not None:
        return cached

    coordinates = np.linspace(0.0, 1.0, segments + 1)
    weights = np.stack(
        ((1.0 - coordinates) ** 3, 3.0 * coordinates * (1.0 - coordinates) ** 2,
         3.0 * coordinates ** 2 * (1.0 - coordinates), coordinates ** 3),
        axis=-1,
    )

    u_grid = np.broadcast_to(coordinates[None, :], (segments + 1, segments + 1))
    v_grid = np.broadcast_to(coordinates[:, None], (segments + 1, segments + 1))

    # Two triangles per grid cell, sharing the top-left/bottom-left diagonal.
    top_left = (
        np.arange(segments)[:, None] * (segments + 1) + np.arange(segments)[None, :]
    ).reshape(-1)
    bottom_left = top_left + segments + 1

    triangle_indices = np.stack(
        (
            top_left, bottom_left, top_left + 1,
            top_left + 1, bottom_left, bottom_left + 1,
        ),
        axis=1,
    ).reshape(-1)
    flat_uv = np.stack((u_grid.reshape(-1), v_grid.reshape(-1)), axis=-1)

    result = (u_grid, v_grid, flat_uv, triangle_indices, weights)
    _GRID_CACHE[segments] = result
    return result


def _bezier_grid(patch: np.ndarray, segments: int) -> tuple[np.ndarray, np.ndarray]:
    """Evaluate a 4x4 cubic Bezier patch on a regular grid."""
    weights = _grid_topology(segments)[4]
    matrix = np.asarray(patch, dtype=np.float64).reshape(4, 4, 2)

    # Evaluate both coordinates with the same row/column weights.
    x = weights @ matrix[:, :, 0] @ weights.T
    y = weights @ matrix[:, :, 1] @ weights.T
    return x, y


_IDENTITY_PATCH = np.array(
    # Default control grid: each point maps to its u/v fraction on the icon.
    [(index % 4) / 3.0 if component == 0 else (index // 4) / 3.0
     for index in range(16) for component in (0, 1)],
    dtype=np.float64,
)


def _mesh_patch(pair: tuple[dict[str, Any], dict[str, Any], float]) -> np.ndarray | None:
    """Read and interpolate the 16 Bezier control points of a frame pair."""
    first, second, fraction = pair
    # A mesh patch needs 16 xy control points; a missing side falls back to identity.
    mesh_a: dict[str, Any] | None = first.get("mesh") if isinstance(first.get("mesh"), dict) else None
    mesh_b: dict[str, Any] | None = (
        second.get("mesh") if second is not first and isinstance(second.get("mesh"), dict) else mesh_a
    )
    raw_a: list[Any] | None = mesh_a.get("bp") if mesh_a else None
    raw_b: list[Any] | None = mesh_b.get("bp") if mesh_b else None
    if not isinstance(raw_a, list) or len(raw_a) < 32:
        raw_a = None
    if not isinstance(raw_b, list) or len(raw_b) < 32:
        raw_b = None

    if raw_a is None and raw_b is None:
        return None

    patch_a = np.asarray(raw_a[:32] if raw_a is not None else _IDENTITY_PATCH, dtype=np.float64)
    patch_b = np.asarray(raw_b[:32] if raw_b is not None else _IDENTITY_PATCH, dtype=np.float64)
    if second is first:
        return patch_a.copy()

    return _lerp(patch_a, patch_b, fraction)


@cache
def _blank_bounds(descriptor: str) -> _Bounds | None:
    """Parse a blank icon descriptor into its layout bounds."""
    # Blank icons are only layout placeholders: "width:height:originX:originY".
    parts = descriptor.split(":")
    if len(parts) != 4:
        return None
    try:
        width, height, origin_x, origin_y = (float(part) for part in parts)
    except ValueError:
        return None

    if width <= 0 or height <= 0:
        return None

    return _Bounds(width, height, origin_x, origin_y)


def _combine_parent_meshes(layer_mesh: _LayerMesh, patch: np.ndarray) -> np.ndarray:
    """Merge active parent patches into this patch and hide consumed parent links."""
    direct_parent = layer_mesh.direct_parent

    while direct_parent is not None:
        if direct_parent.active and direct_parent.normalized is not None:
            # The merged patch already contains parent deformation, so consumed parents must stay out of the warp chain.
            if layer_mesh.inherited is not None and layer_mesh.inherited is direct_parent.link:
                layer_mesh.inherited = layer_mesh.inherited.parent

            patch = direct_parent.normalized + patch - _IDENTITY_PATCH

        if not direct_parent.combine:
            break

        direct_parent = direct_parent.direct_parent

    return patch


def _rigid_tail(layer_mesh: _LayerMesh) -> _Deformer | None:
    """Find the rigid deformer that ends the ordinary deformation chain."""
    boundary = layer_mesh.inherited
    if boundary is None:
        return None

    if not layer_mesh.rigid_to_parent:
        while boundary is not None and not boundary.rigid_to_parent:
            boundary = boundary.parent

        if boundary is not None:
            boundary = boundary.parent

    return boundary


def _deform_points(
    points: np.ndarray,
    layer_mesh: _LayerMesh,
    anchor: tuple[float, float],
) -> np.ndarray:
    """Warp points through the active deformer chain and apply rigid-tail correction.

    :param points: (N, 2) float array in world space
    :param layer_mesh: mesh state of the layer owning the points
    :param anchor: layer translation used for the rigid anchor
    :returns: deformed (N, 2) float array
    """
    parent = layer_mesh.inherited
    if parent is None:
        return points

    tail = _rigid_tail(layer_mesh)
    link: _Deformer | None = parent

    # Deform the geometry up to the rigid boundary.
    while link is not None and link is not tail:
        if link.active:
            points = link.warp_points(points)
        link = link.parent

    if tail is None:
        return points

    # Beyond the boundary, points follow the movement of the layer anchor.
    anchor_points = np.array([[anchor[0], anchor[1]]], dtype=np.float64)
    start = anchor_points.copy()
    link = parent
    while link is not None and link is not tail:
        if link.active:
            start = link.warp_points(start)
        link = link.parent

    target = start
    link = tail
    while link is not None:
        if link.active:
            target = link.warp_points(target)
        link = link.parent

    return points + (target - start)
