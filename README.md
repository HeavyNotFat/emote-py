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
import emote

gl = emote.EmoteGL()
model = emote.EmoteModel(r"path/to/home")
```

The `emote` package exports the following public APIs:

| Category      | Public Names                         |
|---------------|--------------------------------------|
| OpenGL        | `EmoteGL`, `GLBase`                  |
| Models        | `EmoteModel`, `EmoteModelError`      |
| Animation     | `Timeline`                           |
| Rendering     | `DrawItem`                           |
| Textures      | `Atlas`, `AtlasCollection`           |
| PSB Utilities | `ReadPsb`, `DecryptPsb`, `UnwrapPsb` |
| PSB Parsing   | `PsbReader`                          |

# OpenGL Rendering

## EmoteGL Overview

`EmoteGL` provides the main interface for rendering E-mote models.

It assumes that the calling thread already has a current OpenGL 3.3 Core context (or a compatible context supporting
GLSL 3.3 Core).

All OpenGL operations, including `Initialize()`, `Draw()`, and `Release()`, must be executed within the lifetime of the
associated OpenGL context.

### Recommended Execution Order

```text
Initialize
    ↓
Resize
    ↓
LoadModel
    ↓
SetTimeline / PlayTimeline
    ↓
Advance
    ↓
Draw
    ↓
Release
```

### Minimal Rendering Example

```python
import time
from emote import EmoteGL

gl = EmoteGL()

gl.Initialize()
gl.Resize(width, height, dpr)
gl.SetBackground((24, 28, 38, 255))

gl.LoadModel(r"examples\chara.psb")
gl.SetTimeline("sample_00")
gl.SeekTimeline(24.0)
gl.SetParameter("head_UD", 30.0)

last = time.perf_counter()


def on_frame():
    global last

    now = time.perf_counter()
    gl.Advance(now - last)
    gl.Draw()
    last = now


gl.Release()
```

`Draw()` automatically initializes OpenGL resources if they have not already been initialized.

Geometry is rebuilt on demand using dirty flags and version tracking. Calling `Advance()` without a pose change and
without enabled automatic effects does not trigger unnecessary geometry reconstruction.

## Lifecycle and Basic Rendering

`GLBase` provides the following public methods. `EmoteGL` inherits all of them.

| Method                                          | Description                                                                                                                 |
|-------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------|
| `Initialize()`                                  | Creates shader programs, VAOs, VBOs, and texture resources. Requires a current OpenGL context.                              |
| `Resize(width, height, device_pixel_ratio=1.0)` | Updates the logical viewport size and device pixel ratio. The viewport and projection are updated during the next `Draw()`. |
| `SetBackground(color)`                          | Sets the background color. Accepts RGB or RGBA tuples with component values in the `0..255` range.                          |
| `Draw()`                                        | Renders one frame to the currently bound framebuffer.                                                                       |
| `Release()`                                     | Releases textures, buffers, VAOs, and shader programs.                                                                      |

## Model Management

| Method            | Description                                                                                                                                       |
|-------------------|---------------------------------------------------------------------------------------------------------------------------------------------------|
| `LoadModel(path)` | Loads a `.psb` model, switches to its default pose, and resets the timeline, parameters, zoom, and translation. Returns an `EmoteModel` instance. |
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
| `Advance(seconds)`                                | Advances the timeline and enabled automatic effects using elapsed real time (60 FPS internally). Returns whether anything needs redrawing.           |

### Timeline Evaluation

Timeline keyframes represent transitions from the current value to the target value specified by the keyframe.

A transition continues until the frame immediately preceding the next keyframe.

The interpolation system also supports easing through an `easing` exponent.

`Advance()` does not wait for a real-time 60 FPS timer. Instead, the application supplies the actual elapsed time
between frames.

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
| `FitView()`      | Fits the model to the viewport using its character bounds and resets zoom and translation.                             |
| `PanBy(dx, dy)`  | Translates the view by the specified viewport pixel offsets.                                                           |
| `ZoomBy(factor)` | Scales the view around the viewport center. The factor must be greater than 0. The supported zoom range is `0.1..8.0`. |

## Physics, Pointer Follow and Automatic Blink

The three operation systems live in `emote.operation` and are disabled by default. Each can be switched independently: `emote.operation.physics` (`PhysicsSystem`), `emote.operation.sensor` (`MouseFollowSystem`) and `emote.operation.automation` (`BlinkSystem`).

| Method | Description |
| --- | --- |
| `SetPhysicsSystemEnable(enabled)` | Enables spring and two-segment pendulum simulation for bust, hair and accessory bones. |
| `SetMouseFollowEnable(enabled)` | Enables pointer-follow mapping. |
| `SetMousePosition(x, y)` | Sets the pointer position in logical viewport pixels (the same coordinates as mouse events). |
| `SetBlinkEyeEnable(enabled)` | Enables automatic blinking from the model's `eyeControl` metadata. |

Read-only state: `PhysicsSystemEnabled`, `MouseFollowEnabled`, `BlinkEyeEnabled`.

```python
gl.SetMousePosition(event.x(), event.y())
gl.SetMouseFollowEnable(True)
gl.SetBlinkEyeEnable(True)
gl.SetPhysicsSystemEnable(True)

gl.Advance(seconds)
gl.Draw()
```

Pointer follow maps the pointer relative to the view center (plus pan) onto the model's `face_eye_*`, `head_*` and `body_*` parameters. The offset is normalized by the viewport half-size, uses reduced amplitudes, and eases toward its target with exponential smoothing driven by `Advance()`. Automatic blink blends `face_eye_open` according to `eyeControl` (`blinkIntervalMin/Max`, `blinkFrameCount`, `beginFrame`, `endFrame`). Physics uses `bustControl`, `hairControl` and `partsControl` and samples `baseLayer` anchors from the current pose. `Advance()` drives physics, pointer easing and blinking even when timeline playback is paused; they respect `SetSpeed()`. `SetParameter()` values take final precedence over automatic effects, and `LoadModel()` resets the simulation states while keeping each switch value.

Run the operation demo with [examples/pyqt5_operation.py](examples/pyqt5_operation.py); press `P`, `M` and `B` to toggle physics, pointer follow and automatic blink. Window transparency is demonstrated separately in [examples/pyqt5_translucent_background.py](examples/pyqt5_translucent_background.py) and does not involve the operation systems.

## Public Properties

### Model and Animation State

| Property           | Type                 | Description                                                        |
|--------------------|----------------------|--------------------------------------------------------------------|
| `model`            | `EmoteModel \| None` | Currently loaded model.                                            |
| `timelines`        | `list[Timeline]`     | All timelines available in the current model.                      |
| `timeline`         | `Timeline \| None`   | Currently selected timeline.                                       |
| `TimelineIndex`    | `int \| None`        | Index of the selected timeline. `None` indicates the default pose. |
| `TimelinePosition` | `float`              | Current timeline position in frames.                               |
| `IsPlaying`        | `bool`               | Whether timeline playback is active.                               |
| `speed`            | `float`              | Playback speed multiplier. Readable and writable.                  |

### Rendering State

| Property           | Type    | Description                                                                |
|--------------------|---------|----------------------------------------------------------------------------|
| `LastEvaluationMS` | `float` | CPU time in milliseconds spent on the most recent geometry reconstruction. |
| `IsInitialized`    | `bool`  | Whether OpenGL resources have been initialized.                            |
| `VertexCount`      | `int`   | Number of currently buffered vertices.                                     |
| `DrawCalls`        | `int`   | Number of currently buffered rendering batches.                            |

**Naming conventions:**

Public methods and multi-word properties use PascalCase. Single-word properties remain lowercase.

Note that `TimelineIndex` is a property representing the currently selected timeline index.

To look up a timeline index by its label, use:

```python
model.TimelineIndex("sample_00")
```

# GUI Integration

## PyQt5 Integration

`EmoteGL` can be integrated directly into a `QOpenGLWidget`.

The host application only needs to forward the appropriate OpenGL lifecycle callbacks.

The following example demonstrates a basic integration without mouse interaction or error handling:

```python
from PyQt5.QtWidgets import QOpenGLWidget
from emote import EmoteGL


class EmoteView(QOpenGLWidget):

    def __init__(self, parent=None):
        super().__init__(parent)
        self.gl = EmoteGL()

    def initializeGL(self):
        self.gl.Initialize()
        self.gl.LoadModel(r"examples\chara.psb")
        self.gl.PlayTimeline("待機ループ00")

    def resizeGL(self, width, height):
        self.gl.Resize(width, height, self.devicePixelRatioF())

    def paintGL(self):
        self.gl.Draw()

    def advanceFrame(self, seconds):
        if self.gl.Advance(seconds):
            self.update()

    def closeEvent(self, event):
        self.makeCurrent()
        self.gl.Release()
        self.doneCurrent()
        super().closeEvent(event)
```

A complete PyQt5 integration, demonstration window, and 13 automated Qt tests are available in:

- [`tests/pyqt5_test.py`](tests/pyqt5_test.py)
- [`tests/tkinter_test.py`](tests/tkinter_test.py)

Both integrations exclusively use the public `EmoteGL` API. Neither directly manipulates shaders or VAOs.

### Transparent Windows and Desktop Pets

The library does not depend on a UI framework, so it only controls the OpenGL side of transparency: set the clear color alpha to 0 with `SetBackground((0, 0, 0, 0))`. The host must also request an alpha surface format and make its window translucent and frameless.

```python
from PyQt5.Qt import Qt
from PyQt5.QtGui import QSurfaceFormat

fmt = QSurfaceFormat()
fmt.setVersion(3, 3)
fmt.setProfile(QSurfaceFormat.CoreProfile)
fmt.setAlphaBufferSize(8)
fmt.setSwapBehavior(QSurfaceFormat.DoubleBuffer)

self.setFormat(fmt)                              # 8-bit alpha surface
self.setWindowFlags(Qt.FramelessWindowHint)
self.setAttribute(Qt.WA_TranslucentBackground, True)
self.setAttribute(Qt.WA_NoSystemBackground, True)
self.setAutoFillBackground(False)
self.gl.SetBackground((0, 0, 0, 0))              # EmoteGL side
```

Call these before the widget is first shown. A complete PyQt5 example with a timer, drag handling and animation is in [examples/pyqt5_translucent_background.py](examples/pyqt5_translucent_background.py).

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

`max_depth` must be at least 1. If the limit is exceeded, `EmoteModelError` includes the current depth and the configured limit. `gl.MaxDepth` returns the value given to `EmoteGL`.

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

For lower-level parsing operations, use `PsbReader`:

```python
from emote import PsbReader

reader = PsbReader(data)
result = reader.Parse()
```

# Testing and Examples

## Running Automated Tests

Install the testing dependencies first:

```powershell
python -m pip install -e ".[test]"
```

Run the test suite:

```powershell
python -m unittest tests.pyqt5_test -v
python -m unittest tests.effects_test -v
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
| PSB Formats       | Raw `PSB\0`, LZ4 frames, PSZ, and MDF containers.                                                    |
| Texture Formats   | RGBA8 atlases, `ems` RGBA byte order, and `win` BGRA byte order.                                     |
| Layer Hierarchy   | Recursive sub-motions (`type 3`) and parameterized `frameList` evaluation.                           |
| Keyframes         | Type 3 interpolated keyframes and type 2 discrete keyframes.                                         |
| Transformations   | Translation, rotation, scaling, and skew.                                                            |
| Inheritance       | Inheritance masks and `meshCombine` parent mesh chains.                                              |
| Mesh Deformation  | Bicubic Bézier deformation using 16 control points.                                                  |
| Rendering Order   | Depth and priority sorting.                                                                          |
| Animation         | Timeline easing, differential timelines, and automatic stopping at the end of non-looping timelines. |
| Operations        | Opt-in bust/hair/accessory physics, pointer follow, and automatic blinking.                            |
| Texture Rendering | Standard alpha blending, linear filtering, and mipmaps.                                              |
| Display           | High-DPI support and automatic viewport fitting.                                                     |
| Interaction       | Model drag-and-drop, panning, and zooming.                                                           |

## Unsupported Features

The following functionality is not currently implemented:

| Category             | Unsupported Functionality                                                             |
|----------------------|---------------------------------------------------------------------------------------|
| Lip Sync             | Automatic lip synchronization.                                                         |
| Transitions          | `transitionControl`.                                                                  |
| Expressions          | Selector expressions.                                                                 |
| Masking              | Templates and clipping masks.                                                         |
| Blending             | Non-standard blending modes.                                                          |
| Color Processing     | Vertex coloring, grayscale effects, and color tinting.                                |
| Rendering Modes      | Panorama rendering.                                                                   |
| Mesh Synchronization | Synchronized child transformations in `meshSyncChildMask`.                            |
| Coordinate Systems   | XZ coordinate mode.                                                                   |
| Texture Compression  | Compressed texture formats such as DXT5/BC3 and PNG.                                  |

### Operation Systems

The optional operation systems cover the model's `bustControl`, `hairControl`, `partsControl` and `eyeControl` metadata, plus pointer input supplied by the host. Physics uses the same 60 Hz fixed substeps as the E-mote model; automatic blink follows the `eyeControl` timing fields. Wind, outer force, automatic lip synchronization and `transitionControl` are not implemented. Physical output parameters can still be assigned manually with `SetParameter()`.

Unsupported model features and data types raise explicit errors rather than being silently ignored.

# License

The Emote-Py source code is licensed under the **MIT License**.

See [`LICENSE`](LICENSE) for the full license text.

Model assets are not covered by the project's MIT License. Their copyright and usage rights remain with their respective
authors and original projects.

Please ensure that you comply with the applicable licenses when using or distributing model assets.
