A Python library for rendering E-mote models with OpenGL, featuring built-in PSB parsing, texture preprocessing,
animation playback, and model evaluation.

**Documentation:** English | [简体中文](README.zh-CN.md)

## Features

- **OpenGL Rendering** — Hardware-accelerated rendering using OpenGL 3.3 Core.
- **PSB Support** — Built-in PSB parsing, decryption, and container decompression.
- **Animation Playback** — Timeline selection, playback, seeking, speed control, and interpolation.
- **Operation Systems** — Optional physics, pointer follow, and automatic blink.
- **Parameter Overrides** — Manually override animation parameters at runtime.
- **Model Evaluation** — Evaluate model geometry and animation states without requiring OpenGL.
- **Texture Processing** — Built-in atlas handling, texture preprocessing, and upload.
- **GUI Integration** — Designed to work with PyQt5, Tkinter, and other OpenGL-compatible applications.

## Requirements

| Requirement      | Version / Specification                |
|------------------|----------------------------------------|
| Python           | 3.10 or higher                         |
| GPU              | OpenGL 3.3 Core support                |
| Graphics Driver  | A driver supporting OpenGL 3.3 Core    |
| Operating System | Windows (primary development platform) |

## Installation

Clone or navigate to the project directory:

```powershell
cd D:\Desktop\PyCharmProjects\Projects\Emote-Py
```

Install the required dependencies:

```powershell
python -m pip install -r requirements.txt
```

Install Emote-Py as an editable Python package:

```powershell
python -m pip install -e .
```

To install the development and testing dependencies as well:

```powershell
python -m pip install -e ".[test]"
```

## Quick Start

```python
from emote import EmoteGL

gl = EmoteGL("examples/chara.psb", timeline="sample_00")
gl.Resize(640, 720)
gl.SetRotation(15)
gl.SetScale(1.2)
```

Call `gl.Render()` in the host's OpenGL paint callback. It tracks elapsed time and initializes OpenGL resources on the first frame.

The `emote` package exports the following public APIs:

| Category      | Public Names                         |
|---------------|--------------------------------------|
| OpenGL        | `EmoteGL`, `GLBase`                  |
| Models        | `EmoteModel`, `EmoteModelError`      |
| Animation     | `Timeline`                           |
| Rendering     | `DrawItem`                           |
| Textures      | `Atlas`, `AtlasCollection`           |
| PSB Utilities | `ReadPsb`, `DecryptPsb`, `UnwrapPsb`, `Compress`, `Uncompress` |
| PSB Parsing   | `PsbReader`                          |

# OpenGL Rendering

## EmoteGL Overview

`EmoteGL` provides the main interface for rendering E-mote models.

It assumes that the calling thread already has a current OpenGL 3.3 Core context (or a compatible context supporting
GLSL 3.3 Core).

`Render()`, `Draw()`, `Initialize()`, and `Release()` require the associated OpenGL context to be current.
Create `EmoteGL(path, timeline=...)`, call `Resize()` from the resize callback, call `Render()` each frame, and call `Release()` before closing the context.
Pass `Render(seconds)` for a fixed timestep. To separate simulation and rendering, use `Advance(seconds)` followed by `Draw()` instead of calling `Render()` for that frame.

## Lifecycle and Basic Rendering

`GLBase` provides the following public methods. `EmoteGL` inherits all of them.

| Method                                          | Description                                                                                                                 |
|-------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------|
| `Initialize()`                                  | Creates shader programs, VAOs, VBOs, and texture resources. Requires a current OpenGL context.                              |
| `Resize(width, height, device_pixel_ratio=1.0)` | Updates the logical viewport size and device pixel ratio. The viewport and projection are updated during the next `Draw()`. |
| `SetBackground(color=None)`                     | Accepts RGB or RGBA tuples with components in `0..255`. `None` clears to transparent. |
| `Draw()`                                        | Draws the current pose without advancing the animation. |
| `Release()`                                     | Releases textures, buffers, VAOs, and shader programs.                                                                      |

`EmoteGL.Render(seconds=None)` advances animation and draws in one call. Automatic timing starts at zero on the first frame and caps later steps at 0.1 seconds.

## Model Management

| Method            | Description                                                                                                                                       |
|-------------------|---------------------------------------------------------------------------------------------------------------------------------------------------|
| `LoadModel(path, *, timeline=None)` | Loads a `.psb` model and resets its pose and view. Pass a timeline index or label to play it immediately. Returns an `EmoteModel`. |
| `ClearModel()`    | Unloads the current model while preserving OpenGL resources. Subsequent draw calls only clear the framebuffer.                                    |
| `Stats()`         | Returns `(atlas_count, layer_count, vertex_count, last_evaluation_ms)`, or `None` if no model is loaded.                                          |

`LoadModel()` only rebuilds CPU-side geometry data. Textures are uploaded during the next `Draw()` call.

Consequently, models can be loaded either before or after `Initialize()`, and can be switched at runtime.

## Animation and Timelines

`EmoteGL` supports timeline selection, playback, seeking, pausing, and playback speed control.

### Timeline Methods

| Method                                            | Description                                                                                                                                          |
|---------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------|
| `SetTimeline(index_or_label)`                     | Selects a timeline by index or label and resets its position to frame 0. Passing `None` restores the default pose.                                   |
| `SeekTimeline(frame)`                             | Moves to the specified frame. Negative values are clamped to 0. Looping timelines wrap within their loop range.                                      |
| `PlayTimeline(index_or_label=None, restart=True)` | Selects and starts playing a timeline. If `None` is provided, the currently selected timeline is used.                                               |
| `SetPlaying(playing)`                             | Pauses or resumes playback. Resuming a non-looping timeline at its end restarts it from the beginning.                                               |
| `SetSpeed(speed)`                                 | Sets the playback speed multiplier. Negative values are clamped to 0.                                                                                |
| `Advance(seconds=None)`                           | Advances the timeline and effects without drawing. Returns whether anything needs redrawing; omit seconds for automatic timing. |

### Timeline Evaluation

Timeline keyframes represent transitions from the current value to the target value specified by the keyframe.

A transition continues until the frame immediately preceding the next keyframe.

The interpolation system also supports easing through an `easing` exponent.

The timeline uses 60 frames per second as a unit of time. The host still schedules repaints.

Example:

```python
gl.PlayTimeline("待機ループ00", restart=True)
gl.Advance(1.0 / 60.0)
```

This advances the animation by approximately one frame.

## Manual Parameter Overrides

Animation variables can be overridden manually using `SetParameter()`.

These parameters correspond to E-mote variables and can be used to modify the evaluated pose without changing the
original model file.

```python
gl.SetParameter("head_UD", 30.0)
gl.SetParameter("face_eye_open", 20.0)

gl.Draw()
```

To clear all manual overrides:

```python
gl.ClearParameter()
```

**Important:**

- Manual overrides do not modify the original model file.
- Overrides are not persisted.
- Calling `LoadModel()` clears all manual overrides.

## View Controls

| Method           | Description                                                                                                            |
|------------------|------------------------------------------------------------------------------------------------------------------------|
| `FitView()`      | Fits the model to the viewport and resets rotation, scale, and translation. |
| `SetRotation(degrees)` | Sets an absolute angle around the model center. Positive angles rotate clockwise. |
| `SetScale(scale)` | Sets an absolute multiplier relative to the fitted model size. `1` is the fitted size, `0.5` is half; must be finite and positive. |
| `PanBy(dx, dy)`  | Translates the view by the specified viewport pixel offsets.                                                           |
| `ZoomBy(factor)` | Multiplies the current scale and clamps the result to `0.1..8.0`. |

## Physics, Pointer Follow and Automatic Blink

Effects are disabled by default. Pass `mouse_follow=True`, `blink=True`, or `physics=True` when constructing `EmoteGL`, or toggle them at runtime:

| Method | Description |
| --- | --- |
| `SetPhysics(enabled=True)` | Toggles simulation for bust, hair, and accessories. |
| `SetMouseFollow(enabled=True)` | Toggles pointer follow using coordinates supplied by the host. |
| `SetMousePosition(x, y)` | Sets the pointer target in logical pixels relative to the top-left of the viewport. |
| `SetBlink(enabled=True)` | Toggles automatic blinking. |

Read-only state: `physics_enabled`, `mouse_follow_enabled`, `blink_enabled`. The older long-form toggle methods remain available.

```python
gl.SetMouseFollow()
gl.SetBlink()
gl.SetPhysics()
```

The host calls `SetMousePosition(x, y)` when the pointer moves. Convert screen coordinates to viewport coordinates first; do not multiply logical coordinates by the device pixel ratio. `Render()` or `Advance()` eases toward the latest position. The library does not read the system cursor.
Effects continue when the timeline is paused and stop when playback speed is zero. `SetParameter()` values take precedence over effects.

Run the operation demo with [examples/pyqt5_operation.py](examples/pyqt5_operation.py); press `P`, `M` and `B` to toggle physics, pointer follow and automatic blink. Window transparency is demonstrated separately in [examples/pyqt5_translucent_background.py](examples/pyqt5_translucent_background.py) and does not involve the operation systems.

## Global Hit Testing, Tint, and Masks

```python
import numpy as np

gl.SetViewportOrigin(window_x, window_y)
gl.SetColor((255, 210, 190, 230))
gl.SetMask(np.array([[255, 0]], dtype=np.uint8), rect=(0, 0, 320, 400))
hit = gl.IsInModelArea(screen_x, screen_y)
```

- `IsInModelArea(x, y)` takes global **logical screen pixels**. Update the viewport's global top-left with `SetViewportOrigin()` when it is created or moved, including moves between displays. Use `widget.mapToGlobal(QPoint(0, 0))` in Qt, as in the desktop pet example. `SetMousePosition()` still takes viewport-local coordinates.
- Hit testing uses the transformed mesh, base-level atlas alpha, layer opacity and the mask. It does not require an OpenGL context and does not test occlusion by other windows. GPU mipmaps can slightly change the edge of a heavily minified model.
- `SetColor()` multiplies model RGB/RGBA in `0..255` without affecting the window background. Call with no argument to reset.
- `SetMask()` accepts a `uint8` or `bool` mask, either a 2D alpha plane or RGBA (alpha only). The optional viewport-local `(x, y, width, height)` rectangle clips the model outside its bounds and defaults to the whole viewport. Call with no argument to reset. This runtime mask does not interpret embedded PSB masking metadata.

## Asynchronous Lip Sync

```python
duration = await gl.LipSyncAsync("speech.wav", clock=player_position_seconds)
# Play the same WAV in the host, and keep calling gl.Render().
# gl.StopLipSync() releases the override early.
```

`LipSyncAsync()` analyzes local 8/16/24/32-bit integer PCM WAV audio on a worker thread. It drives mouth opening from audio energy; it does not play audio or recognize phonemes. Pass a playback-position callback in seconds for synchronization, or omit it to advance by frame time independently of the animation speed. The default labels are `face_mouth_open` and `mouth_open`; use `parameter`, `closed`, and `opened` for other models. Ending, stopping, or loading a new model releases the override. Explicit `SetParameter()` values take precedence.

`no usable lip sync parameter` means the default control name or a valid range was not found. In the [lip-sync example](examples/pyqt5_lip_sync.py), select the model's actual mouth control and verify that the two endpoint values differ. Use another model if the current one has no mouth control.

## Public Properties

### Model and Animation State

| Property           | Type                 | Description                                                        |
|--------------------|----------------------|--------------------------------------------------------------------|
| `model`            | `EmoteModel \| None` | Currently loaded model.                                            |
| `timelines`        | `list[Timeline]`     | All timelines available in the current model.                      |
| `timeline`         | `Timeline \| None`   | Currently selected timeline.                                       |
| `timeline_index`   | `int \| None`        | Index of the selected timeline. `None` indicates the default pose. |
| `timeline_position` | `float`             | Current timeline position in frames. |
| `is_playing`       | `bool`               | Whether timeline playback is active. |
| `speed`            | `float`              | Playback speed multiplier. Readable and writable.                  |

### Rendering State

| Property           | Type    | Description                                                                |
|--------------------|---------|----------------------------------------------------------------------------|
| `last_evaluation_ms` | `float` | CPU time in milliseconds spent rebuilding the current geometry. |
| `is_initialized`   | `bool`  | Whether OpenGL resources have been initialized. |
| `vertex_count`     | `int`   | Number of currently buffered vertices. |
| `draw_calls`       | `int`   | Number of currently buffered rendering batches. |
| `max_depth`        | `int`   | Maximum recursion depth of the layer and motion tree. |
| `scale`, `rotation` | `float` | Current zoom multiplier and rotation angle. |

**Naming conventions:**

Only public methods use PascalCase. Properties, parameters, and internal implementations use `snake_case`. Update old property references, for example `gl.IsPlaying` to `gl.is_playing` and `gl.TimelinePosition` to `gl.timeline_position`.

To look up a timeline index by its label, use:

```python
model.TimelineIndex("sample_00")
```

# GUI Integration

## PyQt5 Integration

`EmoteGL` can be integrated directly into a `QOpenGLWidget`.

The host application only needs to forward the appropriate OpenGL lifecycle callbacks.

The timer only requests a repaint; `Render()` handles animation timing:

```python
from PyQt5.QtCore import QTimer
from PyQt5.QtWidgets import QOpenGLWidget
from emote import EmoteGL


class EmoteView(QOpenGLWidget):

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self.gl = EmoteGL("examples/chara.psb", timeline="sample_00", mouse_follow=True)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.update)
        self._timer.start(16)

    def mouseMoveEvent(self, event):
        pos = event.localPos()
        self.gl.SetMousePosition(pos.x(), pos.y())
        super().mouseMoveEvent(event)

    def resizeGL(self, width, height):
        self.gl.Resize(width, height, self.devicePixelRatioF())

    def paintGL(self):
        self.gl.Render()

    def closeEvent(self, event):
        self._timer.stop()
        if self.isValid():
            self.makeCurrent()
            try:
                self.gl.Release()
            finally:
                self.doneCurrent()
        super().closeEvent(event)
```

A complete PyQt5 integration, demonstration window, and 13 automated Qt tests are available in:

- [`tests/pyqt5_test.py`](tests/pyqt5_test.py)
- [`tests/tkinter_test.py`](tests/tkinter_test.py)

Both integrations exclusively use the public `EmoteGL` API. Neither directly manipulates shaders or VAOs.

### Transparent Windows and Desktop Pets

Use `EmoteGL(..., background=None)` or `SetBackground()` to clear to transparent. Before showing the window, the Qt host must also request an 8-bit alpha buffer and make its top-level window translucent and frameless. The demos resize the window instead of entering native fullscreen. On Windows they leave one logical pixel at the bottom: an exact screen fit can trigger the [fullscreen OpenGL compositing limitation](https://doc.qt.io/archives/qt-5.15/windows-issues.html#fullscreen-opengl-based-windows) even for a borderless window.

```powershell
python examples/pyqt5_desktop_pet.py
```

Press `F11` in either the [transparent window demo](examples/pyqt5_translucent_background.py) or the [desktop pet demo](examples/pyqt5_desktop_pet.py) to toggle borderless fullscreen and restore the original bounds.

## Tkinter Integration

A Tkinter integration is also provided:

```powershell
python tests\tkinter_test.py
```

See `tests/tkinter_test.py` for the complete implementation.

# Asset-Only Usage

OpenGL is not required if you only need to load, inspect, or evaluate model assets.

`EmoteModel` provides a CPU-side interface for timeline evaluation, parameter computation, and geometry generation.

## Loading and Evaluating a Model

```python
from emote import EmoteModel

model = EmoteModel(
    r"examples/chara.psb",
    mesh_segments=None
)

index = model.TimelineIndex("sample_00")

parameters = model.ComputeParameters(
    index,
    24.0,
    {"head_UD": 30.0}
)

draws = model.Evaluate(
    0.0,
    timeline_index=index,
    timeline_frame=24.0,
    parameters={"head_UD": 30.0}
)

for item in draws:
    print(
        item.label,
        item.icon_name,
        item.atlas_index,
        item.opacity,
        item.depth
    )

    print(item.vertices.shape)  # (N, 4): x, y, u, v

bounds = model.UnscaledBounds(draws)
```

### Mesh Subdivision

The `mesh_segments` argument controls mesh subdivision.

| Value   | Behavior                                                           |
|---------|--------------------------------------------------------------------|
| `None`  | Automatically determines subdivision based on icon dimensions.     |
| Integer | Uses a fixed number of subdivisions, clamped to the `1..32` range. |

### Recursion Depth

Layer and child-motion traversal uses a safety limit. The default is `256`; some complex models have legitimate layers deeper than 48, so use `max_depth` for deeper trees:

```python
model = EmoteModel("chocola-lolita.pure.psb", max_depth=512)
gl = EmoteGL(max_depth=512)
```

`max_depth` must be at least 1. If the limit is exceeded, `EmoteModelError` includes the current depth and the configured limit. `gl.max_depth` returns the value given to `EmoteGL`.

### DrawItem Data

`Evaluate()` returns a list of `DrawItem` instances sorted by depth and priority.

Each item's `vertices` array has the following structure:

| Column | Description              |
|--------|--------------------------|
| `0`    | Model-space X coordinate |
| `1`    | Model-space Y coordinate |
| `2`    | Texture U coordinate     |
| `3`    | Texture V coordinate     |

The resulting array has the shape `(N, 4)`.

`UnscaledBounds(draws)` returns the model-space bounding box:

```text
(left, top, right, bottom)
```

It returns `None` if no valid bounds can be calculated.

## EmoteModel API

| Method                                                                              | Description                                                                                             |
|-------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------|
| `TimelineIndex(label=None)`                                                         | Returns the index of a timeline matching the specified label. Returns `None` when no label is provided. |
| `ComputeParameters(timeline_index, timeline_frame, parameters=None)`                | Computes the effective parameter dictionary after applying timeline evaluation and manual overrides.    |
| `Evaluate(base_frame, *, timeline_index=None, timeline_frame=0.0, parameters=None)` | Evaluates the model's layer hierarchy and returns an ordered list of `DrawItem` instances.              |
| `UnscaledBounds(draws)`                                                             | Calculates the model-space bounding box of the evaluated draw items.                                    |

## Timeline API

`Timeline` also exposes methods for direct timeline evaluation:

| Method / Property        | Description                                              |
|--------------------------|----------------------------------------------------------|
| `SampleTime(frame)`      | Samples the timeline at the specified frame.             |
| `ParametersAt(frame)`    | Returns the parameters evaluated at the specified frame. |
| `ApplyTo(target, frame)` | Applies the timeline state to the specified target.      |
| `loops`                  | Indicates whether the timeline loops.                    |
| `duration`               | Total timeline duration in frames.                       |

# PSB Utilities

The following PSB utilities are exported directly from the `emote` package.

| Function                     | Description                              |
|------------------------------|------------------------------------------|
| `ReadPsb(path, key=None)`    | Reads and parses a PSB file.             |
| `UnwrapPsb(data)`            | Unwraps supported PSB container formats. |
| `DecryptPsb(data, key=None)` | Decrypts PSB data.                       |
| `Compress(source, destination, *, level=9)` | Shrinks internal resource chunks losslessly and outputs a `.psb` file. |
| `Uncompress(source, destination)` | Restores the original PSB byte for byte. |

```python
from emote import Compress, EmoteGL, Uncompress

Compress("character.psb", "character-small.psb")
gl = EmoteGL("character-small.psb")
Uncompress("character-small.psb", "character-restored.psb")
```

Compression replaces only resource chunks where there is a net saving. It preserves the `PSB\0` signature and the original model data, without using ZIP or resampling textures. It supports bare, unencrypted PSB v2/v3/v4 up to 512 MiB. Incompressible input is copied unchanged, and the destination must differ from the source. **The compressed output uses the GeMote resource extension**: this library loads it directly, but third-party tools should receive the file produced by `Uncompress()`.

For lower-level parsing operations, use `PsbReader`:

```python
from emote import PsbReader

reader = PsbReader(data)
result = reader.Parse()
```

# Testing and Examples

## Feature Examples

Run each example as a standalone script in an IDE or from the project root. No arguments are required, and all four feature demos use opaque windows. The hit-testing and color scripts load `examples/chara.psb` by default; edit their `MODEL_PATH` to use a different model.

- [Model hit testing](examples/pyqt5_model_area.py): move the pointer between the model and the background to see its global coordinates and hit status.
- [Asynchronous lip sync](examples/pyqt5_lip_sync.py): open a model, choose or enter its mouth control, check the endpoints, and choose a PCM WAV. Click **播放并同步** (Play and sync). Audio playback requires QtMultimedia.
- [Color and mask](examples/pyqt5_color_mask.py): toggle warm tint and a left-half alpha mask independently.
- [PSB compression and restoration](examples/psb_compression.py): select the source and a new output path in the window. Compress or restore and compare the file sizes.

```powershell
python examples/pyqt5_model_area.py
python examples/pyqt5_lip_sync.py
python examples/pyqt5_color_mask.py
python examples/psb_compression.py
```

## Running Automated Tests

Install the testing dependencies first:

```powershell
python -m pip install -e ".[test]"
```

Run the test suite:

```powershell
python -m unittest tests.pyqt5_test -v
python -m unittest tests.effects_test -v
python -m unittest -v tests.compression_test tests.hit_test tests.lip_sync_test tests.material_test
python -m unittest -v tests.examples_test
```

`tests.effects_test` covers physics, pointer follow, automatic blinking and effect switches without an OpenGL context. The two physics integration-step unit tests run without a sample model; the model-dependent tests skip when the model is missing.

Alternatively, run the individual test scripts:

```powershell
python tests\pyqt5_test.py --test
```

```powershell
python tests\tkinter_test.py --timeline sample_全自動_test2 --smoke
```

## Running the PyQt5 Demo

Launch the default demonstration window:

```powershell
python tests\pyqt5_test.py
```

Launch with a specific timeline:

```powershell
python tests\pyqt5_test.py --timeline 待機ループ00
```

## Running the Tkinter Demo

Launch the default demonstration window:

```powershell
python tests\tkinter_test.py
```

Launch with a specific timeline:

```powershell
python tests\tkinter_test.py --timeline 待機ループ00
```

### Test Assets

Tests require a local E-mote model.

By default, the test scripts look for:

```text
examples/chara.psb
```

You can specify a different model directory or file using the following environment variables:

| Environment Variable | Description                               |
|----------------------|-------------------------------------------|
| `EMOTE_MODELS_DIR`   | Overrides the model asset directory.      |
| `EMOTE_TEST_MODEL`   | Specifies an alternative test model file. |

**Model assets are not included in the Git repository.**

# Supported Features and Limitations

Emote-Py implements a subset of the E-mote runtime functionality. It is not a complete replacement for the official E-mote
engine.

## Supported Features

| Category          | Supported Functionality                                                                              |
|-------------------|------------------------------------------------------------------------------------------------------|
| PSB Formats       | Raw `PSB\0`, LZ4, PSZ, MDF, and GeMote lossless resource compression. |
| Texture Formats   | RGBA8 atlases, `ems` RGBA byte order, and `win` BGRA byte order.                                     |
| Layer Hierarchy   | Recursive sub-motions (`type 3`) and parameterized `frameList` evaluation.                           |
| Keyframes         | Type 3 interpolated keyframes and type 2 discrete keyframes.                                         |
| Transformations   | Translation, rotation, scaling, and skew.                                                            |
| Inheritance       | Inheritance masks and `meshCombine` parent mesh chains.                                              |
| Mesh Deformation  | Bicubic Bézier deformation using 16 control points.                                                  |
| Rendering Order   | Depth and priority sorting.                                                                          |
| Animation         | Timeline easing, differential timelines, and automatic stopping at the end of non-looping timelines. |
| Operations        | Physics, pointer follow, model hit testing, automatic blink, and asynchronous amplitude-based lip sync. |
| Texture Rendering | Alpha blending, linear filtering, mipmaps, model tint, and viewport alpha masking. |
| Display           | High-DPI support and automatic viewport fitting.                                                     |
| Interaction       | Model drag-and-drop, panning, and zooming.                                                           |

## Unsupported Features

The following functionality is not currently implemented:

| Category             | Unsupported Functionality                                                             |
|----------------------|---------------------------------------------------------------------------------------|
| Lip Sync             | Phoneme recognition and viseme mapping. |
| Transitions          | `transitionControl`.                                                                  |
| Expressions          | Selector expressions.                                                                 |
| Masking              | Embedded PSB templates and per-layer masking. |
| Blending             | Non-standard blending modes.                                                          |
| Color Processing     | Embedded PSB vertex coloring and grayscale effects. |
| Rendering Modes      | Panorama rendering.                                                                   |
| Mesh Synchronization | Synchronized child transformations in `meshSyncChildMask`.                            |
| Coordinate Systems   | XZ coordinate mode.                                                                   |
| Texture Compression  | Compressed texture formats such as DXT5/BC3 and PNG.                                  |

### Operation Systems

Physics uses 60 Hz substeps, blinking follows `eyeControl`, and lip sync uses the supplied WAV's audio energy. Wind, external forces, and `transitionControl` are not implemented. `SetParameter()` supports manual overrides.

Unsupported model features and data types raise explicit errors rather than being silently ignored.

# License

The Emote-Py source code is licensed under the **MIT License**.

See [`LICENSE`](LICENSE) for the full license text.

Model assets are not covered by the project's MIT License. Their copyright and usage rights remain with their respective
authors and original projects.

Please ensure that you comply with the applicable licenses when using or distributing model assets.
