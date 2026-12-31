一个通过 OpenGL 渲染 E-mote 模型的 Python 库，内置 PSB 解析、纹理预处理、动画播放与模型求值。

**文档：** [English](README.md) | 简体中文

## 功能特性

- **OpenGL 渲染**：基于 OpenGL 3.3 Core。
- **PSB 支持**：解析、解密、容器解包与内部资源压缩。
- **动画播放**：时间轴、动作、表情、定位与速度控制。
- **效果系统**：物理、指针跟随与自动眨眼。
- **参数控制**：带权重赋值、累加与参数查询。
- **模型求值**：无需 OpenGL 即可求值几何与动画状态。
- **GUI 集成**：可配合 PyQt5、Tkinter 等 OpenGL 宿主使用。

## 环境要求

| 要求项 | 版本 / 规格 |
|--------|-------------|
| Python | 3.10 或更高版本 |
| GPU | 支持 OpenGL 3.3 Core |
| 显卡驱动 | 支持 OpenGL 3.3 Core |
| 操作系统 | Windows（主要开发平台） |

## 安装

```powershell
python -m pip install emote-py
```

## 快速上手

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

`Draw()`、`Initialize()` 和 `Release()` 需要当前 OpenGL 上下文。尺寸回调中调用 `Resize()`，
每帧调用 `Update()` 与 `Draw()`，关闭前调用 `Release()`。`Update(seconds)` 可传固定步长；省略时使用墙钟计时。

## 公开接口

| 类别 | 名称 |
|------|------|
| 模型 | `Model`、`LAppModel`、`EmoteModel`、`EmoteModelError` |
| 参数 | `Parameter` |
| PSB | `ReadPsb`、`DecryptPsb`、`UnwrapPsb`、`Compress`、`Uncompress`、`PsbReader` |
| 渲染底层 | `GLBase`、`FRAGMENT_SHADER`、`VERTEX_SHADER` |

`Model` 还提供扩展能力：`SetPhysics`、`SetMouseFollow`、`SetViewportOrigin`、`IsInModelArea`、
`SetColor`、`SetMask`、`LipSyncAsync`、`StopLipSync`、`FitView`、`PanBy`、`ZoomBy`、`SeekTimeline`、
`SetPlaying`、`SetSpeed`、`ClearModel`、`Stats`。

## 模型接口

### 加载与生命周期

| 方法 | 说明 |
|------|------|
| `LoadModelJson(path)` | 加载 `.psb` 模型并重建几何。 |
| `GetModelHomeDir()` | 返回模型所在目录。 |
| `ClearModel()` | 卸载模型，保留 OpenGL 资源。 |
| `ResetPose()` | 回到默认姿态，不播放时间轴。 |
| `Resize(width, height, device_pixel_ratio=1.0)` | 更新逻辑视口与 DPR。 |
| `SetBackground(color=None)` | 设置 RGBA 背景；`None` 表示透明。 |
| `Initialize()`、`Draw()`、`Release()` | 初始化资源、绘制当前帧、释放资源。 |

### 时间轴与动作

| 方法 | 说明 |
|------|------|
| `Update(deltaSecs=-1.0)` | 推进时间轴与已启用的效果。 |
| `UpdateMotion(deltaSecs)`、`UpdateDrag(deltaSecs)`、`UpdateBreath(deltaSecs)`、`UpdateBlink(deltaSecs)`、`UpdateExpression(deltaSecs)`、`UpdatePhysics(deltaSecs)`、`UpdatePose(deltaSecs)` | 推进对应子系统。 |
| `StartMotion(group, no=0, priority=3, onStart=None, onFinish=None)` | 按标签、标签前缀或回退索引播放时间轴。 |
| `StartRandomMotion(group=None, priority=3, onStart=None, onFinish=None)` | 随机播放一个时间轴。 |
| `IsMotionFinished()`、`StopAllMotions()` | 查询或停止动作。 |
| `GetMotionGroupCount()`、`GetMotionCount(group)`、`GetMotionSound(group, no)`、`GetMotions()`、`GetMotionGroups()` | 动作查询。 |
| `SetExpression(expressionID, fadeoutMs=-1.0)`、`SetRandomExpression(fadeoutMs=-1.0)` | 将时间轴作为表情播放。 |
| `GetExpressions()`、`AddExpression(expressionId)`、`RemoveExpression(expressionId)`、`ResetExpression()`、`ResetExpressions()`、`LoadExtraExpression(id, path)` | 表情辅助接口。 |
| `SeekTimeline(frame)`、`SetPlaying(playing)`、`SetSpeed(speed)` | 定位与播放控制。 |

### 参数

| 方法 | 说明 |
|------|------|
| `SetParameterValue(parameterId, value, weight=1.0)` | 带权重写入；最终值 = 基础值 × (1 − weight) + 传入值 × weight。 |
| `AddParameterValue(parameterId, value)` | 在当前值上累加。 |
| `GetParameterCount()`、`GetParameter(index)` | 返回参数数量或 `Parameter` 描述。 |
| `GetParamCount()`、`GetParamIds()`、`GetParamValueByIndex(index)`、`GetParamMaxByIndex(index)`、`GetParamMinByIndex(index)`、`GetParamDefaultByIndex(index)` | 按索引查询参数。 |
| `GetParamValueById(id)`、`GetParamMaxById(id)`、`GetParamMinById(id)`、`GetParamDefaultById(id)` | 按 ID 查询参数。 |
| `SetParamByIndex(index, value, weight=1.0)`、`SetParamById(id, value, weight=1.0)`、`AddParamByIndex(index, value)`、`AddParamById(id, value)` | 参数设置。 |
| `SetSaveParamByIndex`、`SetSaveParamById`、`AddSaveParamByIndex`、`AddSaveParamById`、`SaveParameters()`、`LoadParameters()`、`ResetAllParameters()` | 参数状态控制。 |

参数直接使用 E-mote 参数名，例如 `head_LR`、`face_eye_open`、`face_mouth_open`，不做参数名转换。

### 部件、命中与视图

| 方法 | 说明 |
|------|------|
| `GetPartCount()`、`GetPartId(index)`、`GetPartIds()`、`SetPartOpacity(index, opacity)` | 部件查询与不透明度。 |
| `GetPartScreenColor(index)`、`SetPartScreenColor(index, r, g, b, a)`、`GetPartMultiplyColor(index)`、`SetPartMultiplyColor(index, r, g, b, a)` | 部件颜色状态。 |
| `GetDrawableIds()`、`GetDrawableVertices(index)`、`GetDrawableVertexCount(index)`、`GetDrawableVertexIndexCount(index)`、`GetDrawableIndices(index)`、`SetDrawableMultiplyColor(...)`、`SetDrawableScreenColor(...)` | drawable 查询与颜色状态。 |
| `HitTest(x, y)`、`HitPart(x, y, topOnly=False)`、`HitDrawable(x, y, topOnly=False)`、`IsAreaHit(area, x, y)`、`IsPartHit(index, x, y)`、`IsDrawableHit(index, x, y)`、`Touch(x, y, onStart=None, onFinish=None)` | 视口局部命中测试。 |
| `IsInModelArea(x, y)` 与 `SetViewportOrigin(x, y)` | 全局坐标命中测试。 |
| `SetOffset(dx, dy)`、`SetOffsetX(x)`、`SetOffsetY(y)`、`SetScale(scale)`、`SetScaleX(scale)`、`SetScaleY(scale)`、`Rotate(degrees)`、`GetMvp()`、`GetCanvasSize()`、`GetCanvasSizePixel()`、`GetPixelsPerUnit()` | 视图控制。 |
| `FitView()`、`PanBy(dx, dy)`、`ZoomBy(factor)` | 相对视图控制。 |
| `SetPhysics(enabled=True)`、`SetMouseFollow(enabled=True)`、`Drag(x, y)`、`SetAutoBreathEnable(enable)`、`SetAutoBlinkEnable(enable)`、`SetAutoBlink(on)`、`SetAutoBreath(on)`、`SetAutoEyeBlinkEnable(enable)` | 效果控制。 |
| `SetColor(color=None)`、`SetMask(image=None, *, rect=None)` | 运行时乘色与视口 Alpha 遮罩。 |
| `LipSyncAsync(path, *, parameter=None, closed=None, opened=None, clock=None)`、`StopLipSync()` | 异步 WAV 驱动口型。 |

### 物理精度与深度

启用 `physics=True` 后，默认以 60 Hz 为目标更新物理，并模拟每条链的全部段。两项设置可以独立调整：

```python
model = Model("examples/chara.psb", physics=True, physics_precision=30, physics_depth=1)
model.SetPhysicsPrecision(60)  # 恢复最高精度
model.SetPhysicsDepth(None)    # 恢复完整链条
```

- `SetPhysicsPrecision(precision=60)`：设置锚点采样和物理输出的目标频率，可选 15 到 60 Hz 的整数。
  降低频率会减少 CPU 取样，不限制渲染帧率，也不会重置当前摆动。积分子步仍不超过 1/60 秒。
- `SetPhysicsDepth(depth=None)`：限制每条头发或配件链从根开始模拟的段数，接受正整数或 `None`。
  变更时重置物理状态，不移除原有输出参数，不影响胸部弹簧或模型图层的递归深度。
- 可用 `physics_precision` 和 `physics_depth` 读取当前设置。若设备吃紧，可先尝试 30 Hz，再按需要降低链条深度。

## 仅资源使用

无需 OpenGL 即可解析 PSB 或进行 CPU 端模型求值。

```python
from emote import EmoteModel, ReadPsb

model = EmoteModel("examples/chara.psb")
index = model.TimelineIndex("sample_00")
parameters = model.ComputeParameters(index, 24.0)
draws = model.Evaluate(0.0, timeline_index=index, timeline_frame=24.0)
bounds = model.UnscaledBounds(draws)
document = ReadPsb("examples/chara.psb")
```

## 测试与示例

```powershell
python -m unittest tests.asset_test tests.effects_test tests.view_test
python -m unittest tests.compression_test tests.hit_test tests.lip_sync_test tests.material_test
python -m unittest tests.examples_test tests.transparent_test
python -m unittest tests.pyqt5_test -v
python tests\pyqt5_test.py --test
python tests\tkinter_test.py --timeline sample_全自動_test2 --smoke
```

PyQt5 演示：`python examples/pyqt5_operation.py`。物理专用演示：`python examples/pyqt5_physics_example.py`。
`examples` 目录还包含透明窗口、桌宠、命中检测、乘色遮罩、口型同步、物理和 PSB 压缩示例。
测试模型默认读取 `examples/chara.psb`，可使用
`EMOTE_MODELS_DIR` 或 `EMOTE_TEST_MODEL` 覆盖。

## 许可证

完整许可文本见 [LICENSE](LICENSE)。
