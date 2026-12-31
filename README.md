A Python library for rendering E-mote models with OpenGL, featuring built-in PSB parsing, texture preprocessing,
animation playback, and model evaluation.

**Documentation:** English | [简体中文](README.zh-CN.md)

## Features

- **OpenGL Rendering** — OpenGL 3.3 Core rendering.
- **PSB Support** — PSB parsing, decryption, and resource compression.
- **Animation Playback** — Timelines, motions, expressions, seeking, and speed control.
- **Effects** — Physics, pointer follow, and automatic blink.
- **Parameter Control** — Weighted parameter assignment, additive values, and parameter queries.
- **Model Evaluation** — CPU-side geometry and animation evaluation without OpenGL.
- **GUI Integration** — PyQt5, Tkinter, and other OpenGL hosts.

## Requirements

| Requirement      | Version / Specification                |
|------------------|----------------------------------------|
| Python           | 3.10 or higher                         |
| GPU              | OpenGL 3.3 Core support                |
| Graphics Driver  | A driver supporting OpenGL 3.3 Core    |
| Operating System | Windows (primary development platform) |

## Installation

```powershell
python -m pip install emote-py
```

## Quick Start

```python
from emote import Model

model = Model()
model.LoadModelJson("examples/chara.psb")
model.Resize(640, 720)
model.SetScale(1.2)
model.Rotate(15)

model.Update()
model.Draw()
```

`Draw()`, `Initialize()`, and `Release()` require a current OpenGL context.
Call `Resize()` from the resize callback, `Update()` and `Draw()` each frame, and `Release()` before closing the context.
`Update(seconds)` accepts a fixed timestep; omit it to use wall-clock timing.

## Public API

| Category    | Names                                                                                     |
|-------------|-------------------------------------------------------------------------------------------|
| Models      | `Model`, `LAppModel`, `EmoteModel`, `EmoteModelError`                                     |
| Parameters  | `Parameter`                                                                               |
| PSB         | `ReadPsb`, `DecryptPsb`, `UnwrapPsb`, `Compress`, `Uncompress`, `PsbReader`               |
| GPU         | `GLBase`, `FRAGMENT_SHADER`, `VERTEX_SHADER`                                              |

Renamed extension helpers provide additional model capabilities: `SetPhysics`, `SetMouseFollow`,
`SetViewportOrigin`, `IsInModelArea`, `SetColor`, `SetMask`, `LipSyncAsync`, `StopLipSync`,
`FitView`, `PanBy`, `ZoomBy`, `SeekTimeline`, `SetPlaying`, `SetSpeed`, `ClearModel`, and `Stats`.

## Model API

### Loading and lifecycle

| Method | Description |
|---|---|
| `LoadModelJson(path)` | Loads a `.psb` model and rebuilds its geometry. |
| `GetModelHomeDir()` | Returns the directory containing the loaded model. |
| `ClearModel()` | Unloads the model while retaining OpenGL resources. |
| `ResetPose()` | Returns to the default pose without a timeline. |
| `Resize(width, height, device_pixel_ratio=1.0)` | Updates the logical viewport and DPR. |
| `SetBackground(color=None)` | Sets the RGBA background; `None` makes it transparent. |
| `Initialize()` / `Draw()` / `Release()` | Initializes resources, draws the current frame, and releases resources. |

### Timeline and motion

| Method | Description |
|---|---|
| `Update(deltaSecs=-1.0)` | Advances the timeline and enabled effects. |
| `UpdateMotion(deltaSecs)`, `UpdateDrag(deltaSecs)`, `UpdateBreath(deltaSecs)`, `UpdateBlink(deltaSecs)`, `UpdateExpression(deltaSecs)`, `UpdatePhysics(deltaSecs)`, `UpdatePose(deltaSecs)` | Advance the corresponding subsystem. |
| `StartMotion(group, no=0, priority=3, onStart=None, onFinish=None)` | Starts a timeline by label, label prefix, or fallback index. |
| `StartRandomMotion(group=None, priority=3, onStart=None, onFinish=None)` | Starts a random timeline. |
| `IsMotionFinished()` / `StopAllMotions()` | Queries or stops motion playback. |
| `GetMotionGroupCount()`, `GetMotionCount(group)`, `GetMotionSound(group, no)`, `GetMotions()`, `GetMotionGroups()` | Motion queries. |
| `SetExpression(expressionID, fadeoutMs=-1.0)` / `SetRandomExpression(fadeoutMs=-1.0)` | Starts a timeline as an expression. |
| `GetExpressions()`, `AddExpression(expressionId)`, `RemoveExpression(expressionId)`, `ResetExpression()`, `ResetExpressions()`, `LoadExtraExpression(id, path)` | Expression helpers. |
| `SeekTimeline(frame)`, `SetPlaying(playing)`, `SetSpeed(speed)` | Seeking and playback control. |

### Parameters

| Method | Description |
|---|---|
| `SetParameterValue(parameterId, value, weight=1.0)` | Writes a weighted value; final value = base × (1 − weight) + value × weight. |
| `AddParameterValue(parameterId, value)` | Adds a value to the current parameter. |
| `GetParameterCount()` / `GetParameter(index)` | Returns parameter count or a `Parameter` description. |
| `GetParamCount()`, `GetParamIds()`, `GetParamValueByIndex(index)`, `GetParamMaxByIndex(index)`, `GetParamMinByIndex(index)`, `GetParamDefaultByIndex(index)` | Indexed parameter queries. |
| `GetParamValueById(id)`, `GetParamMaxById(id)`, `GetParamMinById(id)`, `GetParamDefaultById(id)` | ID-based parameter queries. |
| `SetParamByIndex(index, value, weight=1.0)`, `SetParamById(id, value, weight=1.0)`, `AddParamByIndex(index, value)`, `AddParamById(id, value)` | Parameter setters. |
| `SetSaveParamByIndex`, `SetSaveParamById`, `AddSaveParamByIndex`, `AddSaveParamById`, `SaveParameters()`, `LoadParameters()`, `ResetAllParameters()` | Parameter state control. |

Parameters use E-mote parameter IDs directly, such as `head_LR`, `face_eye_open`, and `face_mouth_open`.
No parameter-name translation is performed.

### Parts, hit testing, and view

| Method | Description |
|---|---|
| `GetPartCount()`, `GetPartId(index)`, `GetPartIds()`, `SetPartOpacity(index, opacity)` | Part queries and opacity. |
| `GetPartScreenColor(index)`, `SetPartScreenColor(index, r, g, b, a)`, `GetPartMultiplyColor(index)`, `SetPartMultiplyColor(index, r, g, b, a)` | Part color state. |
| `GetDrawableIds()`, `GetDrawableVertices(index)`, `GetDrawableVertexCount(index)`, `GetDrawableVertexIndexCount(index)`, `GetDrawableIndices(index)`, `SetDrawableMultiplyColor(...)`, `SetDrawableScreenColor(...)` | Drawable queries and color state. |
| `HitTest(x, y)`, `HitPart(x, y, topOnly=False)`, `HitDrawable(x, y, topOnly=False)`, `IsAreaHit(area, x, y)`, `IsPartHit(index, x, y)`, `IsDrawableHit(index, x, y)`, `Touch(x, y, onStart=None, onFinish=None)` | Local viewport hit testing. |
| `IsInModelArea(x, y)` with `SetViewportOrigin(x, y)` | Global-coordinate hit testing. |
| `SetOffset(dx, dy)`, `SetOffsetX(x)`, `SetOffsetY(y)`, `SetScale(scale)`, `SetScaleX(scale)`, `SetScaleY(scale)`, `Rotate(degrees)`, `GetMvp()`, `GetCanvasSize()`, `GetCanvasSizePixel()`, `GetPixelsPerUnit()` | View controls. |
| `FitView()`, `PanBy(dx, dy)`, `ZoomBy(factor)` | Relative view controls. |
| `SetPhysics(enabled=True)`, `SetMouseFollow(enabled=True)`, `Drag(x, y)`, `SetAutoBreathEnable(enable)`, `SetAutoBlinkEnable(enable)`, `SetAutoBlink(on)`, `SetAutoBreath(on)`, `SetAutoEyeBlinkEnable(enable)` | Effect controls. |
| `SetColor(color=None)`, `SetMask(image=None, *, rect=None)` | Runtime tint and viewport alpha mask. |
| `LipSyncAsync(path, *, parameter=None, closed=None, opened=None, clock=None)`, `StopLipSync()` | Asynchronous WAV-driven mouth control. |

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

## Asset-Only Usage

OpenGL is not required for PSB inspection or CPU-side evaluation.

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

```powershell
python -m unittest tests.asset_test tests.effects_test tests.view_test
python -m unittest tests.compression_test tests.hit_test tests.lip_sync_test tests.material_test
python -m unittest tests.examples_test tests.transparent_test
python -m unittest tests.pyqt5_test -v
python tests\pyqt5_test.py --test
python tests\tkinter_test.py --timeline sample_全自動_test2 --smoke
```

Run the PyQt5 demo with `python examples/pyqt5_operation.py`.
Run the dedicated physics demo with `python examples/pyqt5_physics_example.py`.
The `examples` directory also contains transparent-window, desktop-pet, hit-testing, color/mask, lip-sync,
physics, and PSB compression demos. Test models default to `examples/chara.psb`; set `EMOTE_MODELS_DIR` or
`EMOTE_TEST_MODEL` to override the location.

## License

See [LICENSE](LICENSE) for the full license text.
