一个用于通过 OpenGL 渲染 E-mote 模型的 Python 库，内置 PSB 解析、纹理预处理、动画播放与模型求值功能。

**文档：** [英文](README.md) | 简体中文

## 功能特性

- **OpenGL 渲染** —— 基于 OpenGL 3.3 Core 的硬件加速渲染。
- **PSB 支持** —— 内置 PSB 解析、解密与容器解包。
- **动画播放** —— 时间轴选择、播放、定位、速度控制与插值。
- **操作功能** —— 可选的物理、指针跟随与自动眨眼。
- **参数覆写** —— 在运行时手动覆写动画参数。
- **模型求值** —— 无需 OpenGL 即可求值模型几何与动画状态。
- **纹理处理** —— 内置图集处理、纹理预处理与上传。
- **GUI 集成** —— 可与 PyQt5、Tkinter 及其他支持 OpenGL 的应用程序配合使用。

## 环境要求

| 要求项    | 版本 / 规格                  |
|--------|--------------------------|
| Python | 3.10 或更高版本               |
| GPU    | 支持 OpenGL 3.3 Core       |
| 显卡驱动   | 支持 OpenGL 3.3 Core 的驱动程序 |
| 操作系统   | Windows（主要开发平台）          |

## 安装

克隆仓库或进入项目目录：

```powershell
cd /path/to/home
```

安装所需依赖：

```powershell
python -m pip install -r requirements.txt
```

将 Emote-Py 作为可编辑的 Python 包安装：

```powershell
python -m pip install -e .
```

如需同时安装开发与测试依赖：

```powershell
python -m pip install -e ".[test]"
```

## 快速上手

```python
import emote

gl = emote.EmoteGL()
model = emote.EmoteModel(r"path/to/home")
```

`emote` 包导出以下公开 API：

| 类别     | 公开名称                               |
|--------|------------------------------------|
| OpenGL | `EmoteGL`、`GLBase`                 |
| 模型     | `EmoteModel`、`EmoteModelError`     |
| 动画     | `Timeline`                         |
| 渲染     | `DrawItem`                         |
| 纹理     | `Atlas`、`AtlasCollection`          |
| PSB 工具 | `ReadPsb`、`DecryptPsb`、`UnwrapPsb` |
| PSB 解析 | `PsbReader`                        |

# OpenGL 渲染

## EmoteGL 概述

`EmoteGL` 提供渲染 E-mote 模型的主要接口。

它假定调用线程已经拥有当前可用的 OpenGL 3.3 Core 上下文（或支持 GLSL 3.3 Core 的兼容上下文）。

所有 OpenGL 操作，包括 `Initialize()`、`Draw()` 和 `Release()`，都必须在关联的 OpenGL 上下文的生命周期内执行。

### 推荐执行顺序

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

### 最小渲染示例

```python
import time
from emote import EmoteGL

gl = EmoteGL()

gl.Initialize()
gl.Resize(width, height, dpr)
gl.SetBackground((24, 28, 38, 255))

gl.LoadModel(r"/path/to/home")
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

如果 OpenGL 资源尚未初始化，`Draw()` 会自动完成初始化。

几何数据通过脏标记与版本跟踪按需重建。在没有改变求值后姿态、也没有启用自动效果的情况下调用 `Advance()`，不会触发不必要的几何重建。

## 生命周期与基础渲染

`GLBase` 提供以下公开方法，`EmoteGL` 继承其中的全部方法。

| 方法                                              | 说明                                          |
|-------------------------------------------------|---------------------------------------------|
| `Initialize()`                                  | 创建着色器程序、VAO、VBO 和纹理资源。需要存在当前可用的 OpenGL 上下文。 |
| `Resize(width, height, device_pixel_ratio=1.0)` | 更新逻辑视口尺寸与设备像素比。视口与投影会在下一次 `Draw()` 时更新。     |
| `SetBackground(color)`                          | 设置背景颜色。接受分量取值范围为 `0..255` 的 RGB 或 RGBA 元组。  |
| `Draw()`                                        | 向当前绑定的帧缓冲渲染一帧。                              |
| `Release()`                                     | 释放纹理、缓冲区、VAO 和着色器程序。                        |

## 模型管理

| 方法                | 说明                                                                                  |
|-------------------|-------------------------------------------------------------------------------------|
| `LoadModel(path)` | 加载 `.psb` 模型，切换到其默认姿态，并重置时间轴、参数、缩放与平移。返回一个 `EmoteModel` 实例。                         |
| `ClearModel()`    | 卸载当前模型，同时保留 OpenGL 资源。其后的绘制调用仅清空帧缓冲。                                                |
| `Stats()`         | 返回 `(atlas_count, layer_count, vertex_count, last_evaluation_ms)`；若未加载模型则返回 `None`。 |

`LoadModel()` 只重建 CPU 端的几何数据，纹理会在下一次 `Draw()` 调用时上传。

因此，模型既可以在 `Initialize()` 之前加载，也可以在其之后加载，并且可以在运行时切换。

## 动画与时间轴

`EmoteGL` 支持时间轴选择、播放、定位、暂停以及播放速度控制。

### 时间轴方法

| 方法                                                | 说明                                                |
|---------------------------------------------------|---------------------------------------------------|
| `SetTimeline(index_or_label)`                     | 按索引或标签选择时间轴，并将其位置重置到第 0 帧。传入 `None` 可恢复默认姿态。      |
| `SeekTimeline(frame)`                             | 跳转到指定帧。负值会被钳制为 0。循环时间轴在其循环范围内回绕。                  |
| `PlayTimeline(index_or_label=None, restart=True)` | 选择并开始播放某个时间轴。若传入 `None`，则使用当前选中的时间轴。              |
| `SetPlaying(playing)`                             | 暂停或恢复播放。对已播放到结尾的非循环时间轴恢复播放时，会从头重新开始。              |
| `SetSpeed(speed)`                                 | 设置播放速度倍率。负值会被钳制为 0。                               |
| `Advance(seconds)`                                | 按经过的真实时间推进时间轴与已启用的自动效果，内部以 60 FPS 将秒数换算为帧数。返回是否需要重绘。 |

### 时间轴求值

时间轴关键帧表示从当前值过渡到该关键帧指定的目标值。

该过渡会持续到下一个关键帧的前一帧为止。

插值系统还通过 `easing` 指数支持缓动效果。

`Advance()` 不会等待真实时间的 60 FPS 计时器，而是由应用程序提供相邻帧之间实际经过的时间。

示例：

```python
gl.PlayTimeline("待機ループ00", restart=True)
gl.Advance(1.0 / 60.0)
```

上述代码将动画推进约一帧。

## 手动参数覆写

可使用 `SetParameter()` 手动覆写动画变量。

这些参数对应 E-mote 变量，可在不修改原始模型文件的情况下改变求值后的姿态。

```python
gl.SetParameter("head_UD", 30.0)
gl.SetParameter("face_eye_open", 20.0)

gl.Draw()
```

如需清除全部手动覆写：

```python
gl.ClearParameter()
```

**重要：**

- 手动覆写不会修改原始模型文件。
- 覆写内容不会被持久化保存。
- 调用 `LoadModel()` 会清除所有手动覆写。

## 视图控制

| 方法               | 说明                                         |
|------------------|--------------------------------------------|
| `FitView()`      | 依据模型的角色包围范围将其适配到视口，并重置缩放与平移。               |
| `PanBy(dx, dy)`  | 按指定的视口像素偏移量平移视图。                           |
| `ZoomBy(factor)` | 以视口中心为基准缩放视图。倍率必须大于 0，支持的缩放范围为 `0.1..8.0`。 |

## 物理、指针跟随与自动眨眼

三个操作功能位于 `emote.operation`，默认全部关闭，可分别开关：`emote.operation.physics`（`PhysicsSystem`）、`emote.operation.sensor`（`MouseFollowSystem`）和 `emote.operation.automation`（`BlinkSystem`）。

| 方法 | 说明 |
| --- | --- |
| `SetPhysicsSystemEnable(enabled)` | 启用胸部、头发与配件的弹簧及两段摆锤物理模拟。 |
| `SetMouseFollowEnable(enabled)` | 启用指针跟随映射。 |
| `SetMousePosition(x, y)` | 设置指针在视口中的逻辑像素坐标，与鼠标事件坐标一致。 |
| `SetBlinkEyeEnable(enabled)` | 根据模型的 `eyeControl` 元数据启用自动眨眼。 |

只读状态：`PhysicsSystemEnabled`、`MouseFollowEnabled`、`BlinkEyeEnabled`。

```python
gl.SetMousePosition(event.x(), event.y())
gl.SetMouseFollowEnable(True)
gl.SetBlinkEyeEnable(True)
gl.SetPhysicsSystemEnable(True)

gl.Advance(seconds)
gl.Draw()
```

指针跟随以视口中心（加平移）为原点，映射到模型的 `face_eye_*`、`head_*` 和 `body_*` 参数；偏移先按视口半宽、半高归一化，使用更小的幅度，并在 `Advance()` 中以指数平滑逐渐接近目标。自动眨眼依据 `eyeControl`（`blinkIntervalMin/Max`、`blinkFrameCount`、`beginFrame`、`endFrame`）调整 `face_eye_open`。物理系统读取 `bustControl`、`hairControl`、`partsControl`，并从当前姿态采样 `baseLayer` 锚点。即使时间轴暂停，`Advance()` 仍会推进物理、指针缓动和眨眼；它们遵循 `SetSpeed()` 的倍率。`SetParameter()` 的手工覆盖最后生效；`LoadModel()` 会重置模拟状态但保留各开关的启用值。

操作示例见 [examples/pyqt5_operation.py](examples/pyqt5_operation.py)，按 `P`、`M`、`B` 可分别切换物理、指针跟随和自动眨眼。透明无边框窗口单独放在 [examples/pyqt5_translucent_background.py](examples/pyqt5_translucent_background.py)，两者互不混用。

## 公开属性

### 模型与动画状态

| 属性                 | 类型                   | 说明                        |
|--------------------|----------------------|---------------------------|
| `model`            | `EmoteModel \| None` | 当前加载的模型。                  |
| `timelines`        | `list[Timeline]`     | 当前模型中可用的全部时间轴。            |
| `timeline`         | `Timeline \| None`   | 当前选中的时间轴。                 |
| `TimelineIndex`    | `int \| None`        | 所选时间轴的索引。为 `None` 表示默认姿态。 |
| `TimelinePosition` | `float`              | 当前时间轴位置（以帧为单位）。           |
| `IsPlaying`        | `bool`               | 时间轴播放是否处于活动状态。            |
| `speed`            | `float`              | 播放速度倍率，可读可写。              |

### 渲染状态

| 属性                 | 类型      | 说明                       |
|--------------------|---------|--------------------------|
| `LastEvaluationMS` | `float` | 最近一次几何重建所消耗的 CPU 时间（毫秒）。 |
| `IsInitialized`    | `bool`  | OpenGL 资源是否已初始化。         |
| `VertexCount`      | `int`   | 当前缓冲区中的顶点数量。             |
| `DrawCalls`        | `int`   | 当前缓冲区中的渲染批次数量。           |

**命名约定：**

公开方法与多单词属性采用 PascalCase 命名，单个单词的属性保持小写。

请注意，`TimelineIndex` 是一个表示当前所选时间轴索引的属性。

如需按标签查找时间轴索引，可使用：

```python
model.TimelineIndex("sample_00")
```

# GUI 集成

## PyQt5 集成

`EmoteGL` 可以直接集成到 `QOpenGLWidget` 中。

宿主应用程序只需转发相应的 OpenGL 生命周期回调即可。

以下示例演示了一个不含鼠标交互与错误处理的基础集成：

```python
from PyQt5.QtWidgets import QOpenGLWidget
from emote import EmoteGL


class EmoteView(QOpenGLWidget):

    def __init__(self, parent=None):
        super().__init__(parent)
        self.gl = EmoteGL()

    def initializeGL(self):
        self.gl.Initialize()
        self.gl.LoadModel(r"/path/to/home")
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

完整的 PyQt5 集成、演示窗口以及 13 项自动化测试位于：

- [`tests/pyqt5_test.py`](tests/pyqt5_test.py)
- [`tests/tkinter_test.py`](tests/tkinter_test.py)

两种集成方式都只使用公开的 `EmoteGL` API，均不直接操作着色器或 VAO。

### 透明窗口与桌宠

库本身不依赖任何 UI 框架，因此只负责 OpenGL 这一侧的透明：调用 `SetBackground((0, 0, 0, 0))` 把清屏 alpha 设为 0。宿主窗口还需要自行申请 alpha surface，并设置透明、无边框属性。

```python
from PyQt5.Qt import Qt
from PyQt5.QtGui import QSurfaceFormat

fmt = QSurfaceFormat()
fmt.setVersion(3, 3)
fmt.setProfile(QSurfaceFormat.CoreProfile)
fmt.setAlphaBufferSize(8)
fmt.setSwapBehavior(QSurfaceFormat.DoubleBuffer)

self.setFormat(fmt)                              # 8 位 alpha 的表面格式
self.setWindowFlags(Qt.FramelessWindowHint)
self.setAttribute(Qt.WA_TranslucentBackground, True)
self.setAttribute(Qt.WA_NoSystemBackground, True)
self.setAutoFillBackground(False)
self.gl.SetBackground((0, 0, 0, 0))              # EmoteGL 负责清屏 alpha
```

这些调用需要在窗口第一次显示前完成。包含定时器、鼠标拖动和动画的完整 PyQt5 示例见 [examples/pyqt5_translucent_background.py](examples/pyqt5_translucent_background.py)。

## Tkinter 集成

同时也提供了 Tkinter 集成方式：

```powershell
python tests\tkinter_test.py
```

完整实现参见 `tests/tkinter_test.py`。

# 仅使用资源文件

如果你只需要加载、检查或求值模型资源，则无需使用 OpenGL。

`EmoteModel` 提供了 CPU 端接口，用于时间轴求值、参数计算与几何生成。

## 加载并求值模型

```python
from emote import EmoteModel

model = EmoteModel(
    r"/path/to/home",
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

    print(item.vertices.shape)  # (N, 4)：x、y、u、v

bounds = model.UnscaledBounds(draws)
```

### 网格细分

`mesh_segments` 参数用于控制网格细分。

| 取值     | 行为                         |
|--------|----------------------------|
| `None` | 根据图标尺寸自动确定细分程度。            |
| 整数     | 使用固定的细分数量，钳制在 `1..32` 范围内。 |

### 递归深度

图层和子运动树的遍历有安全上限，默认是 `256`。部分复杂模型的合法图层链会超过 48 层，可通过 `max_depth` 调整：

```python
model = EmoteModel("chocola-lolita.pure.psb", max_depth=512)
gl = EmoteGL(max_depth=512)
```

`max_depth` 必须不小于 1。超过上限时，`EmoteModelError` 会同时给出当前深度和配置的上限。`gl.MaxDepth` 返回传给 `EmoteGL` 的上限。

### DrawItem 数据

`Evaluate()` 返回一个按深度和优先级排序的 `DrawItem` 实例列表。

每个条目的 `vertices` 数组结构如下：

| 列   | 说明        |
|-----|-----------|
| `0` | 模型空间 X 坐标 |
| `1` | 模型空间 Y 坐标 |
| `2` | 纹理 U 坐标   |
| `3` | 纹理 V 坐标   |

所得数组的形状为 `(N, 4)`。

`UnscaledBounds(draws)` 返回模型空间的包围盒：

```text
(left, top, right, bottom)
```

若无法计算出有效包围范围，则返回 `None`。

## EmoteModel API

| 方法                                                                                  | 说明                               |
|-------------------------------------------------------------------------------------|----------------------------------|
| `TimelineIndex(label=None)`                                                         | 返回与指定标签匹配的时间轴索引。未提供标签时返回 `None`。 |
| `ComputeParameters(timeline_index, timeline_frame, parameters=None)`                | 在应用时间轴求值与手动覆写之后，计算生效的参数字典。       |
| `Evaluate(base_frame, *, timeline_index=None, timeline_frame=0.0, parameters=None)` | 求值模型的层级结构，返回有序的 `DrawItem` 实例列表。 |
| `UnscaledBounds(draws)`                                                             | 计算已求值绘制条目在模型空间中的包围盒。             |

## Timeline API

`Timeline` 同样提供了用于直接进行时间轴求值的方法：

| 方法 / 属性                  | 说明              |
|--------------------------|-----------------|
| `SampleTime(frame)`      | 在指定帧对时间轴进行采样。   |
| `ParametersAt(frame)`    | 返回指定帧处求值得到的参数。  |
| `ApplyTo(target, frame)` | 将时间轴状态应用到指定目标。  |
| `loops`                  | 表示该时间轴是否循环。     |
| `duration`               | 时间轴的总时长（以帧为单位）。 |

# PSB 工具

以下 PSB 工具直接从 `emote` 包导出。

| 函数                           | 说明               |
|------------------------------|------------------|
| `ReadPsb(path, key=None)`    | 读取并解析 PSB 文件。    |
| `UnwrapPsb(data)`            | 解包受支持的 PSB 容器格式。 |
| `DecryptPsb(data, key=None)` | 解密 PSB 数据。       |

如需更底层的解析操作，请使用 `PsbReader`：

```python
from emote import PsbReader

reader = PsbReader(data)
result = reader.Parse()
```

# 测试与示例

## 运行自动化测试

请先安装测试依赖：

```powershell
python -m pip install -e ".[test]"
```

运行测试套件：

```powershell
python -m unittest tests.pyqt5_test -v
python -m unittest tests.effects_test -v
```

`tests.effects_test` 覆盖物理、指针跟随、自动眨眼及开关状态，不需要 OpenGL 上下文。两个物理积分单测不依赖示例模型，其余用例在模型缺失时跳过。

也可以单独运行各个测试脚本：

```powershell
python tests\pyqt5_test.py --test
```

```powershell
python tests\tkinter_test.py --timeline sample_全自動_test2 --smoke
```

## 运行 PyQt5 演示

启动默认演示窗口：

```powershell
python tests\pyqt5_test.py
```

以指定时间轴启动：

```powershell
python tests\pyqt5_test.py --timeline 待機ループ00
```

## 运行 Tkinter 演示

启动默认演示窗口：

```powershell
python tests\tkinter_test.py
```

以指定时间轴启动：

```powershell
python tests\tkinter_test.py --timeline 待機ループ00
```

### 测试资源

测试需要本地的 E-mote 模型。

测试脚本默认查找：

```text
examples/chara.psb
```

你可以通过以下环境变量指定其他模型目录或文件：

| 环境变量               | 说明           |
|--------------------|--------------|
| `EMOTE_MODELS_DIR` | 覆盖模型资源目录。    |
| `EMOTE_TEST_MODEL` | 指定替代的测试模型文件。 |

**模型资源不包含在 Git 仓库中。**

# 支持的功能与局限

Emote-Py 实现了 E-mote 运行时功能的一个子集，它并不是官方 E-mote 引擎的完整替代品。

## 支持的功能

| 类别     | 已支持的功能                                        |
|--------|-----------------------------------------------|
| PSB 格式 | 原始 `PSB\0`、LZ4 帧、PSZ 以及 MDF 容器。               |
| 纹理格式   | RGBA8 图集、`ems` 的 RGBA 字节序以及 `win` 的 BGRA 字节序。 |
| 层级结构   | 递归子动作（`type 3`）与带参数的 `frameList` 求值。          |
| 关键帧    | 类型 3 的插值关键帧与类型 2 的离散关键帧。                      |
| 变换     | 平移、旋转、缩放与斜切。                                  |
| 继承     | 继承遮罩与 `meshCombine` 父网格链。                     |
| 网格变形   | 使用 16 个控制点的双三次贝塞尔变形。                          |
| 渲染顺序   | 按深度与优先级排序。                                    |
| 动画     | 时间轴缓动、差分时间轴，以及非循环时间轴播放到末尾时自动停止。               |
| 操作功能   | 可选的胸部、头发、配件物理，指针跟随与自动眨眼。                    |
| 纹理渲染   | 标准 alpha 混合、线性过滤与 mipmap。                     |
| 显示     | 高 DPI 支持与自动视口适配。                              |
| 交互     | 模型拖放、平移与缩放。                                   |

## 不支持的功能

以下功能目前尚未实现：

| 类别   | 未支持的功能                         |
|------|--------------------------------|
| 唇形同步 | 自动口型同步。                          |
| 过渡   | `transitionControl`。           |
| 表达式  | 选择器表达式。                        |
| 遮罩   | 模板与裁切遮罩。                       |
| 混合   | 非标准混合模式。                       |
| 颜色处理 | 顶点着色、灰度效果与色调染色。                |
| 渲染模式 | 全景渲染。                          |
| 网格同步 | `meshSyncChildMask` 中子节点变换的同步。 |
| 坐标系  | XZ 坐标模式。                       |
| 纹理压缩 | DXT5/BC3、PNG 等压缩纹理格式。          |

### 操作功能

可选的 `emote.operation` 系统覆盖模型的 `bustControl`、`hairControl`、`partsControl`、`eyeControl` 元数据以及宿主提供的指针输入。物理使用与 E-mote 相同的 60 Hz 固定子步进；自动眨眼遵循 `eyeControl` 的间隔和帧数字段。风、外力、自动口型同步和 `transitionControl` 尚未实现。物理输出参数仍可以通过 `SetParameter()` 手动赋值。

对于不支持的模型功能与数据类型，程序会抛出明确的错误，而不会被静默忽略。

# 许可证

Emote-Py 源代码以 **MIT 许可证**授权。

完整许可文本见 [`LICENSE`](LICENSE)。

模型资源不受本项目的 MIT 许可证约束，其版权与使用权仍归各自的作者及原始项目所有。

在使用或分发模型资源时，请务必遵守相应的许可条款。
