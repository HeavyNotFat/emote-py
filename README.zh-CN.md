<div align="center">

# emote-py

![TITLE](./docs/title.png)

一个 OpenGL 渲染库，附带桌面 Viewer 和 CPU 端资源处理工具。

![Python](https://img.shields.io/badge/python-3.10%2B-3776AB?logo=python&logoColor=fff)
![License](https://img.shields.io/badge/license-MIT-blue)
![PRs Welcome](https://img.shields.io/badge/PRs-welcome-brightgreen)

[简体中文](README.zh-CN.md)
|
[English](README.md)
</div>

![emote-py 流程示意：PSB 资源、时间轴曲线与 OpenGL 网格](docs/readme-banner.svg)

## 功能特性

| 想做什么 | emote-py 提供什么 |
| - | - |
| **不写代码，直接预览模型** | 用[桌面查看器](#桌面查看器)打开 PSB，播放动画并检查模型状态。 |
| **在自己的应用里渲染** | OpenGL 3.3 Core 渲染与纹理预处理，可接入 PyQt5、Tkinter 或其他 OpenGL 宿主。 |
| **控制姿态和动画** | 播放动作与表情、定位时间轴、调整速度；按权重或偏移量修改参数，也可叠加物理、指针跟随、呼吸与眨眼效果。 |
| **不打开窗口，直接处理资源** | 解析 PSB、压缩和还原内部资源，或[在 CPU 端求值几何与动画](#仅资源使用)。 |

## 环境要求

- **Python 3.10 或更高版本。** 主要开发平台为 Windows。
- **需要渲染时：**显卡与驱动须支持 OpenGL 3.3 Core。仅处理资源时无需 OpenGL 上下文。

## 快速上手

### 桌面查看器

![viewer](./docs/viewer.png)

获取源码后，在仓库根目录运行：

```powershell
python -m pip install -e ".[viewer]"
python -m viewer
```

如果仓库自带的示例文件存在，查看器会默认打开它。也可以传入模型路径，或用 `--empty` 启动空白窗口：

```powershell
python -m viewer examples/chara.psb
python -m viewer --empty
```

安装 `viewer` 扩展依赖后，也可以用 `emote-viewer` 启动，参数相同。

| 查看器标签页 | 可以做什么 |
| - | - |
| **参数** | 调整参数值、权重及叠加偏移，保存或恢复当前模型的参数快照。 |
| **动作** | 选择动作，在时间轴上播放、暂停或拖动定位。 |
| **效果** | 切换自动呼吸、自动眨眼、指针跟随与物理，调整物理精度和链条深度，或查看命中结果。 |
| **外观** | 设置乘色和视口 Alpha 遮罩，或启用透明背景。 |
| **部件** | 检查模型部件，调整部件不透明度。 |
| **口型** | 载入 WAV 文件，预览同步口型。 |

工具栏的 **保存截图** 可导出视口 PNG，在 **外观** 中启用 **透明背景** 后可保留截图透明度。通过 **PSB 工具** 压缩或还原内部资源时，结果会另存为新的 PSB 文件。

### Python 库

如果要在自己的程序中集成 emote-py，只需安装核心库：

```powershell
python -m pip install emote-py
```

下面使用仓库中的示例 PSB，也可以替换成自己的模型路径：

```python
from emote import Model

model = Model()
model.LoadModelJson("examples/chara.psb")
model.Resize(640, 720)
model.SetScale(1.2)
model.Rotate(15)
width, height = model.GetModelSize()

# 在宿主的绘制回调中运行，此时 OpenGL 上下文必须为当前上下文。
model.Update()
model.Draw()
```

在尺寸回调中调用 `Resize()`，每帧调用 `Update()` 与 `Draw()`，并在销毁 OpenGL 上下文前调用 `Release()`。
`Draw()` 首次调用时会按需初始化 GPU 资源；也可以显式调用 `Initialize()`。绘制、初始化和释放时，相应的 OpenGL 上下文都须设为当前上下文。
`Update()` 可接收以秒为单位的固定步长，省略时按实际经过的时间推进。

## 仅资源使用

通过 `EmoteModel` 和 `ReadPsb`，无需 OpenGL 上下文即可解析 PSB 或进行 CPU 端模型求值。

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

| 想试什么 | 示例 |
| - | - |
| **动画与效果** | [PyQt5 效果演示](examples/pyqt5_operation.py) · [物理](examples/pyqt5_physics_example.py) |
| **窗口与材质** | [透明窗口](examples/pyqt5_translucent_background.py) · [桌宠](examples/pyqt5_desktop_pet.py) · [乘色与遮罩](examples/pyqt5_color_mask.py) |
| **交互** | [命中检测](examples/pyqt5_model_area.py) · [WAV 口型同步](examples/pyqt5_lip_sync.py) |
| **导出视频** | [PyQt5 画布录制](examples/pyqt5_canvas_recording.py) |
| **PSB 资源** | [压缩与还原](examples/psb_compression.py) |

从仓库根目录运行示例，例如：

```powershell
python examples/pyqt5_operation.py
python examples/pyqt5_physics_example.py
python examples/pyqt5_lip_sync.py
python examples/pyqt5_canvas_recording.py
```

口型同步示例只有「播放」和「停止」，使用附带模型和测试 WAV，固定驱动 `face_talk`（0–5）。更换素材或参数时，修改脚本顶部的常量。

画布录制需要 PyQt5 和 `PATH` 中带 `libx264` 的 FFmpeg。打开模型后，选择 **30 / 60 fps**，点「录制…」选择保存位置，然后点「停止并导出」。MP4 只包含 OpenGL 画布（含背景），不包含工具栏、桌面和音轨。改变画布尺寸或最小化窗口会结束本次录制并保存已捕获的部分。

[开发文档](DEV.md)列出了示例和测试所需的依赖。测试默认使用 `examples/chara.psb`，可设置 `EMOTE_MODELS_DIR` 或 `EMOTE_TEST_MODEL` 覆盖模型位置。

```powershell
python -m unittest tests.asset_test tests.bounds_test tests.effects_test tests.view_test
python -m unittest tests.compression_test tests.hit_test tests.lip_sync_test tests.material_test
python -m unittest tests.examples_test tests.transparent_test
python -m unittest tests.pyqt5_test -v
python tests\pyqt5_test.py --test
python tests\tkinter_test.py --timeline sample_全自動_test2 --smoke
```

## 公开接口

| 类别 | 名称 |
| - | - |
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
| - | - |
| `LoadModelJson(path)` | 加载 `.psb` 模型并重建几何。 |
| `GetModelHomeDir()` | 返回模型所在目录。 |
| `ClearModel()` | 卸载模型，保留 OpenGL 资源。 |
| `ResetPose()` | 回到默认姿态，不播放时间轴。 |
| `Resize(width, height, device_pixel_ratio=1.0)` | 更新逻辑视口与 DPR。 |
| `SetBackground(color=None)` | 设置 RGBA 背景；`None` 表示透明。 |
| `Initialize()`、`Draw()`、`Release()` | 初始化资源、绘制当前帧、释放资源。 |

### 时间轴与动作

| 方法 | 说明 |
| - | - |
| `Update(deltaSecs=-1.0)` | 推进时间轴与已启用的效果。 |
| `UpdateMotion(deltaSecs)`、`UpdateDrag(deltaSecs)`、`UpdateBreath(deltaSecs)`、`UpdateBlink(deltaSecs)`、`UpdateExpression(deltaSecs)`、`UpdatePhysics(deltaSecs)`、`UpdatePose(deltaSecs)` | 同一帧更新流程的兼容入口，每帧只需调用一次；`UpdateMotion()` 另返回本次更新是否改变了姿态。 |
| `StartMotion(group, no=0, priority=3, onStart=None, onFinish=None)` | 按标签、标签前缀或回退索引播放时间轴。 |
| `StartRandomMotion(group=None, onStart=None, onFinish=None)` | 随机播放一个时间轴。 |
| `IsMotionFinished()`、`StopAllMotions()` | 查询或停止动作。 |
| `GetMotionGroupCount()`、`GetMotionCount(group)`、`GetMotionSound(group, no)`、`GetMotions()`、`GetMotionGroups()` | 动作查询。 |
| `SetExpression(expressionID, fadeoutMs=-1.0)`、`SetRandomExpression(fadeoutMs=-1.0)` | 将时间轴作为表情播放。 |
| `GetExpressions()`、`AddExpression(expressionId)`、`RemoveExpression(expressionId)`、`ResetExpression()`、`ResetExpressions()`、`LoadExtraExpression(id, path)` | 表情辅助接口。 |
| `SeekTimeline(frame)`、`SetPlaying(playing)`、`SetSpeed(speed)` | 定位与播放控制。 |

### 参数

| 方法 | 说明 |
| - | - |
| `SetParameterValue(parameterId, value, weight=1.0)` | 带权重写入；最终值 = 基础值 × (1 − weight) + 传入值 × weight。 |
| `AddParameterValue(parameterId, value)` | 在当前值上累加。 |
| `GetParameterCount()`、`GetParameter(index)` | 返回参数数量或 `Parameter` 描述。 |
| `GetParamCount()`、`GetParamIds()`、`GetParamValueByIndex(index)`、`GetParamMaxByIndex(index)`、`GetParamMinByIndex(index)`、`GetParamDefaultByIndex(index)` | 按索引查询参数。 |
| `GetParamValueById(id)`、`GetParamMaxById(id)`、`GetParamMinById(id)`、`GetParamDefaultById(id)` | 按 ID 查询参数。 |
| `SetParamByIndex(index, value, weight=1.0)`、`SetParamById(id, value, weight=1.0)`、`AddParamByIndex(index, value)`、`AddParamById(id, value)` | 参数设置。 |
| `SetSaveParamByIndex`、`SetSaveParamById`、`AddSaveParamByIndex`、`AddSaveParamById`、`SaveParameters()`、`LoadParameters()`、`ResetAllParameters()` | 参数状态控制。 |
| `ResetParameter(parameter_id)` | 清除单个参数的手工覆盖和偏移，不改变已保存的参数快照。 |

参数直接使用 E-mote 参数名，例如 `head_LR`、`face_eye_open`、`face_mouth_open`，不做参数名转换。

### 部件、命中与视图

| 方法 | 说明 |
| - | - |
| `GetPartCount()`、`GetPartId(index)`、`GetPartIds()`、`SetPartOpacity(index, opacity)` | 部件查询与不透明度。 |
| `GetPartScreenColor(index)`、`SetPartScreenColor(index, r, g, b, a)`、`GetPartMultiplyColor(index)`、`SetPartMultiplyColor(index, r, g, b, a)` | 部件颜色状态。 |
| `GetDrawableIds()`、`GetDrawableVertices(index)`、`GetDrawableVertexCount(index)`、`GetDrawableVertexIndexCount(index)`、`GetDrawableIndices(index)`、`SetDrawableMultiplyColor(...)`、`SetDrawableScreenColor(...)` | drawable 查询与颜色状态。 |
| `HitTest(x, y)`、`HitPart(x, y, topOnly=False)`、`HitDrawable(x, y, topOnly=False)`、`IsAreaHit(area, x, y)`、`IsPartHit(index, x, y)`、`IsDrawableHit(index, x, y)`、`Touch(x, y, onStart=None, onFinish=None)` | 视口局部命中测试。 |
| `IsInModelArea(x, y)` 与 `SetViewportOrigin(x, y)` | 全局坐标命中测试。 |
| `SetOffset(dx, dy)`、`SetOffsetX(x)`、`SetOffsetY(y)`、`SetScale(scale)`、`SetScaleX(scale)`、`SetScaleY(scale)`、`Rotate(degrees)`、`GetMvp()`、`GetCanvasSize()`、`GetCanvasSizePixel()`、`GetPixelsPerUnit()` | 视图控制。 |
| `GetModelSize(*, clip_to_viewport=False)`、`GetModelBounds(*, clip_to_viewport=False)` | 返回当前模型的紧贴 `(宽, 高)` 或 `(左, 上, 右, 下)`，右下边界不含，单位为逻辑像素。无可见像素时分别返回 `(0, 0)` 和 `None`。 |
| `GetModelFixedSize()`、`GetModelFixedBounds()` | 返回同一模型恒定的 `(宽, 高)` 或 `(左, 上, 右, 下)`，单位为模型原始像素；没有边界时分别返回 `(0, 0)` 和 `None`。 |
| `FitView()`、`PanBy(dx, dy)`、`ZoomBy(factor)` | 相对视图控制。 |
| `SetPhysics(enabled=True)`、`SetMouseFollow(enabled=True)`、`Drag(x, y)`、`SetAutoBreathEnable(enable)`、`SetAutoBlinkEnable(enable)` | 效果控制。 |
| `SetColor(color=None)`、`SetMask(image=None, *, rect=None)` | 运行时乘色与视口 Alpha 遮罩。 |
| `LipSyncAsync(path, *, parameter=None, closed=None, opened=None, clock=None)`、`StopLipSync()` | 异步 WAV 驱动口型。 |

两种测量都不需要 OpenGL 上下文。动态宽高按当前姿态和视图变换测量可见像素，考虑部件不透明度、整体 Alpha 和遮罩，不计背景或透明留白。同一姿态与材质状态的查询复用结果。默认包含画布外的部分；传入 `clip_to_viewport=True` 只测量画布内的部分。

固定接口适合给布局预留空间。首次查询会合并 PSB 角色标记与默认姿态、时间轴采样及单参数样本的网格外框，可能包含纹理留白；之后直接读取缓存。结果不随动画、缩放、旋转、平移、视口或遮罩变化。这是对模型自带姿态范围的估计，不是每个子帧或运行时效果任意组合的数学上限。建议在开始逐帧渲染前先查询一次。

自动呼吸默认关闭。用 `model.SetAutoBreathEnable(True)` 开启、`model.SetAutoBreathEnable(False)` 关闭，通过 `model.auto_breath_enabled` 读取当前状态。优先使用模型的专用呼吸参数，也可用 `body_UD` 做小幅起伏；两种参数都没有时，开启呼吸不会改变姿态。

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

## 许可证

emote-py 使用 [MIT 许可证](LICENSE)。

---

<div align="center">

<a href="https://www.star-history.com/?type=date&repos=HeavyNotFat%2Femote-py">
 <picture>
   <source media="(prefers-color-scheme: dark)" srcset="https://api.star-history.com/chart?repos=HeavyNotFat/emote-py&type=date&theme=dark&legend=top-left" />
   <source media="(prefers-color-scheme: light)" srcset="https://api.star-history.com/chart?repos=HeavyNotFat/emote-py&type=date&legend=top-left" />
   <img alt="Star History Chart" src="https://api.star-history.com/chart?repos=HeavyNotFat/emote-py&type=date&legend=top-left" />
 </picture>
</a>

<sub>如果这个项目对你有帮助，点个 ⭐ 就是最大的支持。</sub>

</div>
