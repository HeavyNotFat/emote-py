from __future__ import annotations

import time
from pathlib import Path

import numpy as np

from asset import EmoteModel, EmoteModelError, Timeline

from .gl_api import GLBase
from .shaders import FRAGMENT_SHADER, VERTEX_SHADER


class EmoteGL(GLBase):
    """E-mote model, timeline and view state; OpenGL details live in GLBase."""

    VERTEX_SHADER = VERTEX_SHADER
    FRAGMENT_SHADER = FRAGMENT_SHADER

    def __init__(self, *, mesh_segments: int | None = None) -> None:
        """Create the E-mote backend with optional fixed mesh subdivisions.

        :param mesh_segments: fixed grid subdivision count, or None for size-adaptive grids
        """
        super().__init__()

        # None selects the size-adaptive grid; a fixed count overrides the heuristic.
        self._mesh_segments = None if mesh_segments is None else int(mesh_segments)

        # Model and timeline state.
        self._model: EmoteModel | None = None
        self._timeline_index: int | None = None
        self._timeline_time = 0.0
        self._playing = True
        self._speed = 1.0

        # Manual variable overrides and view transform.
        self._variables: dict[str, float] = {}
        self._zoom = 1.0
        self._pan = [0.0, 0.0]
        self._fit_bounds: tuple[float, float, float, float] | None = None
        self._last_evaluation = 0.0
        self._last_pose_variables: dict[str, float] | None = None

    @property
    def model(self) -> EmoteModel | None:
        """Return the loaded EmoteModel, or None."""
        return self._model

    @property
    def timelines(self) -> list[Timeline]:
        """Return the loaded model timelines."""
        return self._model.timelines if self._model is not None else []

    @property
    def timeline_index(self) -> int | None:
        """Return the active timeline index, or None for the default pose."""
        return self._timeline_index

    @property
    def timeline(self) -> Timeline | None:
        """Return the active Timeline, or None."""
        if self._model is None or self._timeline_index is None:
            return None
        return self._model.timelines[self._timeline_index]

    @property
    def timeline_pos(self) -> float:
        """Return the current timeline frame."""
        return self._timeline_time

    @property
    def is_playing(self) -> bool:
        """Return whether playback is advancing automatically."""
        return self._playing

    @property
    def speed(self) -> float:
        """Return the playback speed multiplier."""
        return self._speed

    @speed.setter
    def speed(self, value: float) -> None:
        """Set the playback speed multiplier.

        :param value: new speed multiplier
        """
        self.set_speed(value)

    @property
    def last_evaluation_ms(self) -> float:
        """Return the CPU time of the last geometry rebuild in milliseconds."""
        return self._last_evaluation

    def stats_text(self) -> str:
        """Return the status line with atlas, layer, vertex and evaluation information."""
        if self._model is None:
            return "未加载模型"
        return (
            f"图集 {len(self._model.atlases)}  ·  图层 {len(self._batches)}  ·  "
            f"顶点 {self.vertex_count:,}  ·  求值 {self._last_evaluation:.1f} ms"
        )

    def load_model(self, path: str | Path) -> EmoteModel:
        """Load a PSB model and switch to its default pose.

        :param path: .psb file path
        :returns: parsed EmoteModel
        :raises EmoteModelError: when the model or atlas is not supported
        """
        # Build the model before touching state, so a failed load keeps the current pose visible.
        model = EmoteModel(Path(path).expanduser().resolve(), mesh_segments=self._mesh_segments)
        self._model = model
        self._timeline_index = None
        self._timeline_time = 0.0
        self._variables.clear()
        self._zoom = 1.0
        self._pan = [0.0, 0.0]
        self._fit_bounds = None
        self._last_pose_variables = None

        # Fit and stage the default pose; actual GL uploads happen on the next draw().
        self._update_fit_bounds()
        self._pose_dirty = True
        self._rebuild_geometry()
        return model

    def clear_model(self) -> None:
        """Unload the current model while keeping initialized OpenGL objects."""
        self._model = None
        self._timeline_index = None
        self._timeline_time = 0.0
        self._variables.clear()
        self._zoom = 1.0
        self._pan = [0.0, 0.0]
        self._fit_bounds = None

        # Drop CPU geometry and force the next draw to upload an empty vertex buffer.
        self._vertex_data = np.empty((0, 4), dtype=np.float32)
        self._batches = []
        self._geometry_version += 1
        self._uploaded_version = -1
        self._pose_dirty = False
        self._last_pose_variables = None

    def _resolve_timeline(self, timeline: int | str | None) -> int | None:
        """Convert a timeline index, label or None into an index.

        :param timeline: timeline index, label or None
        :returns: resolved index or None
        :raises EmoteModelError: when no model is loaded or the label is unknown
        :raises TypeError: when the value is neither an index, label nor None
        :raises IndexError: when the index is outside the timeline list
        """
        if timeline is None:
            return None

        if self._model is None:
            raise EmoteModelError("no model is loaded")

        if isinstance(timeline, str):
            return self._model.timeline_index(timeline)

        if isinstance(timeline, bool) or not isinstance(timeline, int):
            raise TypeError("timeline must be an index, label or None")

        if timeline < 0 or timeline >= len(self._model.timelines):
            raise IndexError(timeline)
        return timeline

    def set_timeline(self, timeline: int | str | None) -> None:
        """Select a timeline by index or label; None returns to the default pose.

        :param timeline: timeline index, label or None
        :raises EmoteModelError: when no model is loaded or the label is unknown
        """
        self._timeline_index = self._resolve_timeline(timeline)
        self._timeline_time = 0.0
        self._pose_dirty = True

    def seek_timeline(self, frame: float) -> None:
        """Set the current timeline frame.

        :param frame: timeline frame; negative values are clamped to zero
        :raises EmoteModelError: when no timeline is selected
        """
        timeline = self.timeline
        if timeline is None:
            raise EmoteModelError("no timeline is selected")

        self._timeline_time = timeline.sample_time(max(0.0, float(frame)))
        self._pose_dirty = True

    def play_timeline(self, timeline: int | str | None = None, *, restart: bool = True) -> bool:
        """Select and start a timeline; keep the current one when omitted.

        :param timeline: timeline index, label or None to keep the current choice
        :param restart: whether to start again from frame zero
        :returns: whether a playable timeline is selected
        """
        if self._model is None:
            return False

        if timeline is not None:
            self.set_timeline(timeline)

        if self._timeline_index is None:
            return False

        if restart:
            self._timeline_time = 0.0
            self._pose_dirty = True

        self.set_playing(True)
        return True

    def set_playing(self, playing: bool) -> None:
        """Set the playback state; a finished non-loop timeline restarts when played again."""
        self._playing = bool(playing)
        timeline = self.timeline

        # A finished one-shot timeline starts again when play is pressed.
        if (
            self._playing
            and timeline is not None
            and not timeline.loops
            and timeline.duration > 0
            and self._timeline_time >= timeline.duration
        ):
            self._timeline_time = 0.0
            self._pose_dirty = True

    def set_speed(self, speed: float) -> None:
        """Set the timeline playback speed multiplier.

        :param speed: speed multiplier; negative values become zero
        """
        self._speed = max(0.0, float(speed))

    def advance(self, seconds: float) -> bool:
        """Advance the current timeline by real elapsed seconds.

        :param seconds: elapsed seconds, converted internally at 60 frames per second
        :returns: whether the pose variables changed
        """
        if not self._playing or self._model is None or self._timeline_index is None:
            return False

        timeline = self._model.timelines[self._timeline_index]
        dt = max(0.0, float(seconds)) * self._speed
        if dt == 0 or timeline.duration <= 0:
            return False

        # Convert seconds to timeline frames and wrap looped timelines or clamp one-shot ones.
        next_time = timeline.sample_time(self._timeline_time + dt * 60.0)
        if not timeline.loops and next_time >= timeline.duration:
            self._playing = False

        if next_time == self._timeline_time:
            return False

        self._timeline_time = next_time

        # Only dirty the geometry when the effective variables actually changed.
        variables = self._model.compute_variables(self._timeline_index, self._timeline_time, self._variables)
        if variables == self._last_pose_variables:
            return False

        self._pose_dirty = True
        return True

    def set_variable(self, name: str, value: float) -> None:
        """Set one manual E-mote variable override.

        :param name: model variable name, for example head_LR
        :param value: variable value
        """
        self._variables[str(name)] = float(value)
        self._pose_dirty = True

    def clear_variables(self) -> None:
        """Clear all manual variable overrides."""
        self._variables.clear()
        self._pose_dirty = True

    def fit_view(self) -> None:
        """Fit the model into the viewport again and clear zoom and pan."""
        self._zoom = 1.0
        self._pan = [0.0, 0.0]
        self._pose_dirty = True

    def pan_by(self, dx: float, dy: float) -> None:
        """Pan the view by viewport pixels.

        :param dx: horizontal pixel offset
        :param dy: vertical pixel offset
        """
        self._pan[0] += float(dx)
        self._pan[1] += float(dy)
        self._pose_dirty = True

    def zoom_by(self, factor: float) -> None:
        """Zoom around the viewport center.

        :param factor: zoom multiplier, must be greater than 0
        :raises ValueError: when the factor is not positive
        """
        factor = float(factor)
        if factor <= 0:
            raise ValueError("factor must be greater than 0")

        self._zoom = min(8.0, max(0.1, self._zoom * factor))
        self._pose_dirty = True

    def _update_fit_bounds(self) -> None:
        """Compute character bounds used by automatic fit from metadata or a default evaluation."""
        if self._model is None:
            self._fit_bounds = None
            return

        # Prefer the character marker; fall back to the actual default-pose bounds.
        bounds = self._model.chara_bounds
        if bounds is None:
            draws = self._model.evaluate(0.0)
            bounds = self._model.unscaled_bounds(draws)

        if bounds is not None and bounds[2] > bounds[0] and bounds[3] > bounds[1]:
            self._fit_bounds = bounds

    def _view_parameters(self) -> tuple[float, float, float]:
        """Return scale, horizontal pan and vertical pan for the current viewport and zoom."""
        if self._fit_bounds is None:
            return 1.0, 0.0, 0.0

        # Fit inside the viewport with a 6% margin, then apply zoom and the pan offset.
        left, top, right, bottom = self._fit_bounds
        scale = min(self._width / (right - left), self._height / (bottom - top)) * 0.94 * self._zoom
        pan_x = self._width / 2.0 - (left + right) / 2.0 * scale + self._pan[0]
        pan_y = self._height / 2.0 - (top + bottom) / 2.0 * scale + self._pan[1]
        return scale, pan_x, pan_y

    def _rebuild_geometry(self) -> None:
        """Evaluate the pose and stage view-projected interleaved vertex batches."""
        if self._model is None:
            self._vertex_data = np.empty((0, 4), dtype=np.float32)
            self._batches = []
            self._pose_dirty = False
            return

        started = time.perf_counter()
        pose_variables = self._model.compute_variables(
            self._timeline_index, self._timeline_time, self._variables
        )

        # Evaluate at the base frame; the timeline variables are already in pose_variables.
        draws = self._model.evaluate(
            0.0,
            timeline_index=self._timeline_index,
            timeline_frame=self._timeline_time,
            variables=self._variables,
        )

        scale, pan_x, pan_y = self._view_parameters()
        arrays: list[np.ndarray] = []
        batches: list[tuple[int, int, int, float]] = []
        offset = 0

        # Model-space xy becomes viewport pixels; uv coordinates stay untouched.
        for item in draws:
            array = np.empty_like(item.vertices, dtype=np.float32)
            array[:, 0] = item.vertices[:, 0] * scale + pan_x
            array[:, 1] = item.vertices[:, 1] * scale + pan_y
            array[:, 2:4] = item.vertices[:, 2:4]
            arrays.append(array)
            count = len(array)
            batches.append((item.atlas_index, offset, count, item.opacity))
            offset += count

        # All batches share one interleaved VBO; only the start offset differs.
        self._vertex_data = (
            np.ascontiguousarray(np.concatenate(arrays, axis=0))
            if arrays
            else np.empty((0, 4), dtype=np.float32)
        )
        self._batches = batches

        # Stats and versioning tell GLBase whether the next draw must re-upload the VBO.
        self._last_evaluation = (time.perf_counter() - started) * 1000.0
        self._last_pose_variables = pose_variables
        self._geometry_version += 1
        self._pose_dirty = False

    def _texture_token(self) -> object:
        """Use the loaded model identity as the texture cache token."""
        return self._model

    def _texture_sources(self) -> list:
        """Return the loaded model atlases."""
        return self._model.atlases if self._model is not None else []
