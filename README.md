<div align="center">

# emote-py

![TITLE](./docs/title.png)

A Python OpenGL library with a desktop Viewer and CPU-side asset tools.

![Python](https://img.shields.io/badge/python-3.10%2B-3776AB?logo=python&logoColor=fff)
![License](https://img.shields.io/badge/license-MIT-blue)
![PRs Welcome](https://img.shields.io/badge/PRs-welcome-brightgreen)

[English](README.md)
|
[简体中文](README.zh-CN.md)
</div>

![Illustration of the emote-py pipeline: PSB assets, timeline curves, and an OpenGL mesh](docs/readme-banner.svg)

## Features

| If you want to… | What emote-py provides |
| - | - |
| **Preview a model without writing code** | Open a PSB in the [desktop Viewer](#desktop-viewer) and inspect the model as it plays. |
| **Render in your own app** | OpenGL 3.3 Core rendering and texture preprocessing for PyQt5, Tkinter, or another OpenGL host. |
| **Drive a pose or animation** | Play motions and expressions, seek timelines, and change playback speed. Adjust model parameters with weighted values or offsets, or add physics, pointer follow, breathing, and blinking. |
| **Work with assets without a window** | Parse PSB data, compress or restore internal resources, or [evaluate geometry and animation on the CPU](#asset-only-usage). |

## Requirements

- **Python 3.10 or newer.** Windows is the primary development platform.
- **For rendering:** a GPU and graphics driver that support OpenGL 3.3 Core. Asset-only use does not need an OpenGL context.

## Quick Start

### Desktop Viewer

![viewer](./docs/viewer.png)

In a source checkout, run these commands from the repository root:

```powershell
python -m pip install -e ".[viewer]"
python -m viewer
```

The Viewer opens the bundled sample if it is available. Pass a model path to choose a file at launch, or use `--empty` to start without a model:

```powershell
python -m viewer examples/chara.psb
python -m viewer --empty
```

After installing the Viewer extra, `emote-viewer` is an alternative launcher with the same arguments.

| Viewer tab | What you can do |
| - | - |
| **Parameters** | Adjust parameter values, weights, and additive offsets. Save or restore a snapshot for the current model. |
| **Motions** | Select a motion, then play, pause, or scrub it in the timeline bar. |
| **Effects** | Toggle auto-breath, auto-blink, pointer follow, and physics; tune physics precision and chain depth, or inspect hit-test results. |
| **Appearance** | Apply a tint or viewport alpha mask, and choose a transparent background. |
| **Parts** | Inspect model parts and adjust their opacity. |
| **Lip Sync** | Load a WAV file to preview mouth movement. |

Use **Save Screenshot** in the toolbar to export the viewport as PNG. Enable a transparent background under **Appearance** to preserve transparency in the PNG. The **PSB Tools** menu can compress or restore resources and save the result as a new PSB file.

### Python Library

Install the core library if you are embedding emote-py in your own app:

```powershell
python -m pip install emote-py
```

Load the sample PSB from the checkout or substitute the path to your own model:

```python
from emote import Model

model = Model()
model.LoadModelJson("examples/chara.psb")
model.Resize(640, 720)
model.SetScale(1.2)
model.Rotate(15)
width, height = model.GetModelSize()

# Inside your host's render callback, with its OpenGL context current:
model.Update()
model.Draw()
```

Call `Resize()` from the resize callback, then call `Update()` and `Draw()` on each frame. Call `Release()` before destroying the context, while it is still current.
`Draw()` can initialize GPU resources on its first call; if you call `Initialize()` explicitly, it also needs the current context.
Pass a fixed timestep in seconds to `Update()` or omit it to use wall-clock timing.

## Asset-Only Usage

Use `EmoteModel` and `ReadPsb` to inspect a PSB or evaluate a pose without an OpenGL context.

```python
from emote import EmoteModel, ReadPsb

model = EmoteModel("examples/chara.psb")
index = model.TimelineIndex("sample_00")
parameters = model.ComputeParameters(index, 24.0)
draws = model.Evaluate(0.0, timeline_index=index, timeline_frame=24.0)
bounds = model.UnscaledBounds(draws)
document = ReadPsb("examples/chara.psb")
```

## Examples and Tests

| Try it | Example |
| - | - |
| **Motion and effects** | [PyQt5 operation](examples/pyqt5_operation.py) · [Physics](examples/pyqt5_physics_example.py) |
| **Windows and materials** | [Transparent window](examples/pyqt5_translucent_background.py) · [Desktop pet](examples/pyqt5_desktop_pet.py) · [Color and mask](examples/pyqt5_color_mask.py) |
| **Interaction** | [Hit testing](examples/pyqt5_model_area.py) · [WAV lip sync](examples/pyqt5_lip_sync.py) |
| **Video export** | [PyQt5 canvas recording](examples/pyqt5_canvas_recording.py) |
| **PSB resources** | [Compression and restoration](examples/psb_compression.py) |

Run the demos from the repository root. For example:

```powershell
python examples/pyqt5_operation.py
python examples/pyqt5_physics_example.py
python examples/pyqt5_lip_sync.py
python examples/pyqt5_canvas_recording.py
```

The lip-sync example has only Play and Stop. It uses the bundled model and test WAV and drives `face_talk` (0–5). To use different assets or settings, edit the constants at the top of the script.

Canvas recording requires PyQt5 and FFmpeg with `libx264` on `PATH`. Load a model, choose **30 or 60 fps**, select a destination with **录制…** (Record), then click **停止并导出** (Stop and export). The MP4 contains the OpenGL canvas and its background, not the toolbar, desktop, or audio. Resizing the canvas or minimizing the window stops and saves the recording.

The [development guide (简体中文)](DEV.md) covers the dependencies for demos and tests. Test models default to `examples/chara.psb`; set `EMOTE_MODELS_DIR` or `EMOTE_TEST_MODEL` to override the location.

```powershell
python -m unittest tests.asset_test tests.bounds_test tests.effects_test tests.view_test
python -m unittest tests.compression_test tests.hit_test tests.lip_sync_test tests.material_test
python -m unittest tests.examples_test tests.transparent_test
python -m unittest tests.pyqt5_test -v
python tests\pyqt5_test.py --test
python tests\tkinter_test.py --timeline sample_全自動_test2 --smoke
```

## Public API

| Category | Names |
| - | - |
| Models | `Model`, `LAppModel`, `EmoteModel`, `EmoteModelError` |
| Parameters | `Parameter` |
| PSB | `ReadPsb`, `DecryptPsb`, `UnwrapPsb`, `Compress`, `Uncompress`, `PsbReader` |
| GPU | `GLBase`, `FRAGMENT_SHADER`, `VERTEX_SHADER` |

`Model` provides additional helpers: `SetPhysics`, `SetMouseFollow`,
`SetViewportOrigin`, `IsInModelArea`, `SetColor`, `SetMask`, `LipSyncAsync`, `StopLipSync`,
`FitView`, `PanBy`, `ZoomBy`, `SeekTimeline`, `SetPlaying`, `SetSpeed`, `ClearModel`, and `Stats`.

## Model API

### Loading and lifecycle

| Method | Description |
| - | - |
| `LoadModelJson(path)` | Loads a `.psb` model and rebuilds its geometry. |
| `GetModelHomeDir()` | Returns the directory containing the loaded model. |
| `ClearModel()` | Unloads the model while retaining OpenGL resources. |
| `ResetPose()` | Returns to the default pose without a timeline. |
| `Resize(width, height, device_pixel_ratio=1.0)` | Updates the logical viewport and DPR. |
| `SetBackground(color=None)` | Sets the RGBA background; `None` makes it transparent. |
| `Initialize()` / `Draw()` / `Release()` | Initializes resources, draws the current frame, and releases resources. |

### Timeline and motion

| Method | Description |
| - | - |
| `Update(deltaSecs=-1.0)` | Advances the timeline and enabled effects. |
| `UpdateMotion(deltaSecs)`, `UpdateDrag(deltaSecs)`, `UpdateBreath(deltaSecs)`, `UpdateBlink(deltaSecs)`, `UpdateExpression(deltaSecs)`, `UpdatePhysics(deltaSecs)`, `UpdatePose(deltaSecs)` | Compatibility entry points for the same frame update. Call just one per frame; `UpdateMotion()` also reports whether that update changed the pose. |
| `StartMotion(group, no=0, priority=3, onStart=None, onFinish=None)` | Starts a timeline by label, label prefix, or fallback index. |
| `StartRandomMotion(group=None, onStart=None, onFinish=None)` | Starts a random timeline. |
| `IsMotionFinished()` / `StopAllMotions()` | Queries or stops motion playback. |
| `GetMotionGroupCount()`, `GetMotionCount(group)`, `GetMotionSound(group, no)`, `GetMotions()`, `GetMotionGroups()` | Motion queries. |
| `SetExpression(expressionID, fadeoutMs=-1.0)` / `SetRandomExpression(fadeoutMs=-1.0)` | Starts a timeline as an expression. |
| `GetExpressions()`, `AddExpression(expressionId)`, `RemoveExpression(expressionId)`, `ResetExpression()`, `ResetExpressions()`, `LoadExtraExpression(id, path)` | Expression helpers. |
| `SeekTimeline(frame)`, `SetPlaying(playing)`, `SetSpeed(speed)` | Seeking and playback control. |

### Parameters

| Method | Description |
| - | - |
| `SetParameterValue(parameterId, value, weight=1.0)` | Writes a weighted value; final value = base × (1 − weight) + value × weight. |
| `AddParameterValue(parameterId, value)` | Adds a value to the current parameter. |
| `GetParameterCount()` / `GetParameter(index)` | Returns parameter count or a `Parameter` description. |
| `GetParamCount()`, `GetParamIds()`, `GetParamValueByIndex(index)`, `GetParamMaxByIndex(index)`, `GetParamMinByIndex(index)`, `GetParamDefaultByIndex(index)` | Indexed parameter queries. |
| `GetParamValueById(id)`, `GetParamMaxById(id)`, `GetParamMinById(id)`, `GetParamDefaultById(id)` | ID-based parameter queries. |
| `SetParamByIndex(index, value, weight=1.0)`, `SetParamById(id, value, weight=1.0)`, `AddParamByIndex(index, value)`, `AddParamById(id, value)` | Parameter setters. |
| `SetSaveParamByIndex`, `SetSaveParamById`, `AddSaveParamByIndex`, `AddSaveParamById`, `SaveParameters()`, `LoadParameters()`, `ResetAllParameters()` | Parameter state control. |
| `ResetParameter(parameter_id)` | Clears one parameter's manual override and additive offset without changing the saved snapshot. |

Parameters use E-mote parameter IDs directly, such as `head_LR`, `face_eye_open`, and `face_mouth_open`.
No parameter-name translation is performed.

### Parts, hit testing, and view

| Method | Description |
| - | - |
| `GetPartCount()`, `GetPartId(index)`, `GetPartIds()`, `SetPartOpacity(index, opacity)` | Part queries and opacity. |
| `GetPartScreenColor(index)`, `SetPartScreenColor(index, r, g, b, a)`, `GetPartMultiplyColor(index)`, `SetPartMultiplyColor(index, r, g, b, a)` | Part color state. |
| `GetDrawableIds()`, `GetDrawableVertices(index)`, `GetDrawableVertexCount(index)`, `GetDrawableVertexIndexCount(index)`, `GetDrawableIndices(index)`, `SetDrawableMultiplyColor(...)`, `SetDrawableScreenColor(...)` | Drawable queries and color state. |
| `HitTest(x, y)`, `HitPart(x, y, topOnly=False)`, `HitDrawable(x, y, topOnly=False)`, `IsAreaHit(area, x, y)`, `IsPartHit(index, x, y)`, `IsDrawableHit(index, x, y)`, `Touch(x, y, onStart=None, onFinish=None)` | Local viewport hit testing. |
| `IsInModelArea(x, y)` with `SetViewportOrigin(x, y)` | Global-coordinate hit testing. |
| `SetOffset(dx, dy)`, `SetOffsetX(x)`, `SetOffsetY(y)`, `SetScale(scale)`, `SetScaleX(scale)`, `SetScaleY(scale)`, `Rotate(degrees)`, `GetMvp()`, `GetCanvasSize()`, `GetCanvasSizePixel()`, `GetPixelsPerUnit()` | View controls. |
| `GetModelSize(*, clip_to_viewport=False)`, `GetModelBounds(*, clip_to_viewport=False)` | Return the tight `(width, height)` or `(left, top, right, bottom)` in logical pixels, with exclusive right and bottom edges. With no visible pixels, return `(0, 0)` or `None`, respectively. |
| `GetModelFixedSize()`, `GetModelFixedBounds()` | Return the model's fixed `(width, height)` or `(left, top, right, bottom)` in native model pixels. With no bounds, return `(0, 0)` or `None`, respectively. |
| `FitView()`, `PanBy(dx, dy)`, `ZoomBy(factor)` | Relative view controls. |
| `SetPhysics(enabled=True)`, `SetMouseFollow(enabled=True)`, `Drag(x, y)`, `SetAutoBreathEnable(enable)`, `SetAutoBlinkEnable(enable)` | Effect controls. |
| `SetColor(color=None)`, `SetMask(image=None, *, rect=None)` | Runtime tint and viewport alpha mask. |
| `LipSyncAsync(path, *, parameter=None, closed=None, opened=None, clock=None)`, `StopLipSync()` | Asynchronous WAV-driven mouth control. |

Neither measurement needs an OpenGL context. Dynamic bounds follow the current pose and view transform, sampling base-level texture alpha at logical pixel centers. Part opacity, tint alpha, and masks affect the result; the background and transparent padding do not. The same pose and material reuse the measurement. Pass `clip_to_viewport=True` to exclude pixels outside the viewport.

Use fixed bounds to reserve layout space. The first call combines the PSB's character marker with the mesh bounds of the default pose, sampled timeline poses, and individual parameter samples. It can include transparent texture padding. Subsequent calls use the cached value, regardless of animation, view transforms, viewport size, or masks. This is an estimate of the authored model range, not a mathematical guarantee for all subframes or combinations of runtime effects. Query it once before entering a render loop.

Automatic breathing is off by default. Use `model.SetAutoBreathEnable(True)` to turn it on, `model.SetAutoBreathEnable(False)` to turn it off, and `model.auto_breath_enabled` to read the setting. It prefers a dedicated breathing parameter and can fall back to small `body_UD` movements. If the model has neither, enabling it does not change the pose.

### Physics quality

With `physics=True`, the default is a 60 Hz target update rate and full chains. Both can be adjusted independently:

```python
model = Model("examples/chara.psb", physics=True, physics_precision=30, physics_depth=1)
model.SetPhysicsPrecision(60)
model.SetPhysicsDepth(None)
```

- `SetPhysicsPrecision(precision=60)` sets an integer target rate of 15 to 60 Hz for anchor sampling and output. It does not change the rendering rate or reset motion. Integration still uses substeps of at most 1/60 second.
- `SetPhysicsDepth(depth=None)` caps the simulated segments per hair or accessory chain. `None` uses all authored segments. Changing the cap resets physics state but retains output channels and does not limit bust springs or layer traversal.
- Read the current settings through `physics_precision` and `physics_depth`.

## License

emote-py is available under the [MIT License](LICENSE).

---

<div align="center">

<a href="https://www.star-history.com/?type=date&repos=HeavyNotFat%2Femote-py">
 <picture>
   <source media="(prefers-color-scheme: dark)" srcset="https://api.star-history.com/chart?repos=HeavyNotFat/emote-py&type=date&theme=dark&legend=top-left" />
   <source media="(prefers-color-scheme: light)" srcset="https://api.star-history.com/chart?repos=HeavyNotFat/emote-py&type=date&legend=top-left" />
   <img alt="Star History Chart" src="https://api.star-history.com/chart?repos=HeavyNotFat/emote-py&type=date&legend=top-left" />
 </picture>
</a>

<sub>If this project is helpful you, stared 🌟 it will be the best way to support</sub>

</div>
