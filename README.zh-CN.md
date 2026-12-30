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
from emote import EmoteGL

gl = EmoteGL("examples/chara.psb", timeline="sample_00")
gl.Resize(640, 720)
gl.SetRotation(15)
gl.SetScale(1.2)
```

宿主在 OpenGL 绘制回调中每帧调用 `gl.Render()` 即可；它会自动计时并在首帧初始化 OpenGL 资源。

`emote` 包导出以下公开 API：

| 类别     | 公开名称                               |
|--------|------------------------------------|
| OpenGL | `EmoteGL`、`GLBase`                 |
| 模型     | `EmoteModel`、`EmoteModelError`     |
| 动画     | `Timeline`                         |
| 渲染     | `DrawItem`                         |
| 纹理     | `Atlas`、`AtlasCollection`          |
| PSB 工具 | `ReadPsb`、`DecryptPsb`、`UnwrapPsb`、`Compress`、`Uncompress` |
| PSB 解析 | `PsbReader`                        |

# OpenGL 渲染

## EmoteGL 概述

`EmoteGL` 提供渲染 E-mote 模型的主要接口。

它假定调用线程已经拥有当前可用的 OpenGL 3.3 Core 上下文（或支持 GLSL 3.3 Core 的兼容上下文）。

`Render()`、`Draw()`、`Initialize()` 和 `Release()` 必须在关联的 OpenGL 上下文已绑定时调用。
推荐顺序：构造 `EmoteGL(path, timeline=...)` → 在尺寸回调中调用 `Resize()` → 每帧 `Render()` → 关闭前 `Release()`。
如需固定步长，调用 `Render(seconds)`；需要把动画更新和渲染分开时，用 `Advance(seconds)` 与 `Draw()`，不要同一帧再调 `Render()`。

## 生命周期与基础渲染

`GLBase` 提供以下公开方法，`EmoteGL` 继承其中的全部方法。

| 方法                                              | 说明                                          |
|-------------------------------------------------|---------------------------------------------|
| `Initialize()`                                  | 创建着色器程序、VAO、VBO 和纹理资源。需要存在当前可用的 OpenGL 上下文。 |
| `Resize(width, height, device_pixel_ratio=1.0)` | 更新逻辑视口尺寸与设备像素比。视口与投影会在下一次 `Draw()` 时更新。     |
| `SetBackground(color=None)`                     | 接受 `0..255` 的 RGB 或 RGBA 元组；`None` 表示透明。 |
| `Draw()`                                        | 仅绘制当前姿态，不推进动画。 |
| `Release()`                                     | 释放纹理、缓冲区、VAO 和着色器程序。                        |

`EmoteGL.Render(seconds=None)` 将动画更新与绘制合成一次调用。省略秒数时首帧不推进，后续自动计时，单步最多 0.1 秒。

## 模型管理

| 方法                | 说明                                                                                  |
|-------------------|-------------------------------------------------------------------------------------|
| `LoadModel(path, *, timeline=None)` | 加载 `.psb` 模型并重置姿态参数与视图。传入时间轴索引或标签可立即播放。返回 `EmoteModel`。 |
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
| `Advance(seconds=None)`                           | 只推进时间轴和自动效果，返回是否需要重绘；省略秒数时自动计时。 |

### 时间轴求值

时间轴关键帧表示从当前值过渡到该关键帧指定的目标值。

该过渡会持续到下一个关键帧的前一帧为止。

插值系统还通过 `easing` 指数支持缓动效果。

60 FPS 是时间轴的换算单位，不是刷新频率；宿主仍负责安排绘制回调。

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
| `FitView()`      | 把模型适配到视口，重置旋转、缩放与平移。 |
| `SetRotation(degrees)` | 设置绕模型中心的绝对角度；正值顺时针，`0` 恢复朝向。 |
| `SetScale(scale)` | 设置相对于自动适配尺寸的绝对倍率。`1` 为原大小，`0.5` 为一半；需为有限正数。 |
| `PanBy(dx, dy)`  | 按指定的视口像素偏移量平移视图。                           |
| `ZoomBy(factor)` | 在当前倍率上相对缩放，结果限制在 `0.1..8.0`。 |

## 物理、指针跟随与自动眨眼

三个效果默认关闭。可在构造时传入 `mouse_follow=True`、`blink=True` 或 `physics=True`，也可在运行时切换：

| 方法 | 说明 |
| --- | --- |
| `SetPhysics(enabled=True)` | 切换胸部、头发与配件的物理模拟。 |
| `SetMouseFollow(enabled=True)` | 切换指针跟随，坐标由宿主提供。 |
| `SetMousePosition(x, y)` | 传入相对于视口左上角的逻辑像素坐标。 |
| `SetBlink(enabled=True)` | 切换自动眨眼。 |

只读状态：`physics_enabled`、`mouse_follow_enabled`、`blink_enabled`。原有三个长名称开关方法仍可调用。

```python
gl.SetMouseFollow()
gl.SetBlink()
gl.SetPhysics()
```

鼠标移动时由宿主调用 `SetMousePosition(x, y)`。如果拿到的是屏幕坐标，先转换成视口坐标；逻辑坐标不需要乘设备像素比。`Render()` 或 `Advance()` 会平滑跟随最后一次传入的位置，库不主动读取系统光标。
暂停时间轴不会停止效果；将播放速度设为 0 才会冻结更新。`SetParameter()` 的手工覆盖优先于自动效果。

操作示例见 [examples/pyqt5_operation.py](examples/pyqt5_operation.py)，按 `P`、`M`、`B` 可分别切换物理、指针跟随和自动眨眼。透明无边框窗口单独放在 [examples/pyqt5_translucent_background.py](examples/pyqt5_translucent_background.py)，两者互不混用。

## 全局坐标命中、着色与遮罩

```python
import numpy as np

gl.SetViewportOrigin(window_x, window_y)
gl.SetColor((255, 210, 190, 230))
gl.SetMask(np.array([[255, 0]], dtype=np.uint8), rect=(0, 0, 320, 400))
hit = gl.IsInModelArea(screen_x, screen_y)
```

- `IsInModelArea(x, y)` 接收屏幕全局**逻辑像素**。宿主在窗口创建、移动或切换屏幕后，用 `SetViewportOrigin()` 更新绘制区域左上角。Qt 可用 `widget.mapToGlobal(QPoint(0, 0))`；桌宠示例已接入。`SetMousePosition()` 仍接收视口局部坐标。
- 命中检测使用当前姿态与视图变换后的三角网格、纹理 Alpha、图层透明度及遮罩，不需要 OpenGL 上下文，也不检测其他窗口的遮挡。纹理 Alpha 取基础级采样，极小缩放时的边缘可能与 GPU mipmap 略有差异。
- `SetColor()` 对模型做 RGB/RGBA 乘色，分量范围 `0..255`，不影响窗口背景。无参调用恢复原色。
- `SetMask()` 接收灰度/布尔或 RGBA 数组（`uint8` 或 `bool`），RGBA 只使用 Alpha。可选 `rect=(x, y, width, height)` 为视口局部矩形，矩形外隐藏模型；省略时覆盖整个视口。无参调用移除遮罩。这是运行时遮罩，不解析 PSB 内嵌模板或逐图层遮罩。

## 异步口型同步

```python
duration = await gl.LipSyncAsync("speech.wav", clock=player_position_seconds)
# 宿主随后播放同一个 WAV，并继续在绘制回调调用 gl.Render()。
# 需要提前结束时：gl.StopLipSync()
```

`LipSyncAsync()` 在工作线程分析本地 8/16/24/32 位整数 PCM WAV 的短窗音量，只驱动嘴部开合，不播放声音或识别音素。推荐传入返回播放位置（秒）的 `clock`；不传时随帧间隔推进，与模型时间轴速度无关。优先找 `face_mouth_open` 或 `mouth_open`，也可传 `parameter="...", closed=0, opened=20` 指定参数和范围。停止、播放完毕或换模型时自动解除口型覆盖；同名的手工 `SetParameter()` 始终优先。

如果提示 `no usable lip sync parameter`，说明默认参数名或有效开合范围没有匹配到，不是 WAV 播放失败。在[口型示例](examples/pyqt5_lip_sync.py)中选择模型实际的嘴部参数，并检查两个不同的开合值；模型本身没有嘴部控制时请更换模型。

## 公开属性

### 模型与动画状态

| 属性                 | 类型                   | 说明                        |
|--------------------|----------------------|---------------------------|
| `model`            | `EmoteModel \| None` | 当前加载的模型。                  |
| `timelines`        | `list[Timeline]`     | 当前模型中可用的全部时间轴。            |
| `timeline`         | `Timeline \| None`   | 当前选中的时间轴。                 |
| `timeline_index`   | `int \| None`        | 所选时间轴的索引。为 `None` 表示默认姿态。 |
| `timeline_position` | `float`             | 当前时间轴位置（以帧为单位）。 |
| `is_playing`       | `bool`               | 时间轴播放是否处于活动状态。 |
| `speed`            | `float`              | 播放速度倍率，可读可写。              |

### 渲染状态

| 属性                 | 类型      | 说明                       |
|--------------------|---------|--------------------------|
| `last_evaluation_ms` | `float` | 最近一次几何重建所消耗的 CPU 时间（毫秒）。 |
| `is_initialized`   | `bool`  | OpenGL 资源是否已初始化。 |
| `vertex_count`     | `int`   | 当前缓冲区中的顶点数量。 |
| `draw_calls`       | `int`   | 当前缓冲区中的渲染批次数量。 |
| `max_depth`        | `int`   | 图层与运动树允许的最大递归深度。 |
| `scale`、`rotation` | `float` | 当前缩放倍率和旋转角度。 |

**命名约定：**

只有公开调用方法使用 PascalCase。状态属性、参数和内部实现使用 `snake_case`。旧的状态属性需迁移，例如 `gl.IsPlaying` 改为 `gl.is_playing`，`gl.TimelinePosition` 改为 `gl.timeline_position`。

如需按标签查找时间轴索引，可使用：

```python
model.TimelineIndex("sample_00")
```

# GUI 集成

## PyQt5 集成

`EmoteGL` 可以直接集成到 `QOpenGLWidget` 中。

宿主应用程序只需转发相应的 OpenGL 生命周期回调即可。

定时器只请求重绘，动画推进由 `Render()` 处理：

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

完整的 PyQt5 集成、演示窗口以及 13 项自动化测试位于：

- [`tests/pyqt5_test.py`](tests/pyqt5_test.py)
- [`tests/tkinter_test.py`](tests/tkinter_test.py)

两种集成方式都只使用公开的 `EmoteGL` API，均不直接操作着色器或 VAO。

### 透明窗口与桌宠

用 `EmoteGL(..., background=None)` 或 `SetBackground()` 请求透明清屏。Qt 宿主还须在首次显示窗口前设置 8 位 alpha、窗口透明及无边框。示例通过调整窗口大小模拟全屏，不进入原生全屏。Windows 下底部留出 1 个逻辑像素，以避开 OpenGL 窗口恰好铺满屏幕时的[桌面合成限制](https://doc.qt.io/archives/qt-5.15/windows-issues.html#fullscreen-opengl-based-windows)。

```powershell
python examples/pyqt5_desktop_pet.py
```

在 [透明窗口示例](examples/pyqt5_translucent_background.py) 和 [桌宠示例](examples/pyqt5_desktop_pet.py) 中按 `F11` 可切换并恢复原窗口大小和位置。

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

`max_depth` 必须不小于 1。超过上限时，`EmoteModelError` 会同时给出当前深度和配置的上限。`gl.max_depth` 返回传给 `EmoteGL` 的上限。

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
| `Compress(source, destination, *, level=9)` | 无损缩小 PSB 内部资源块，输出 `.psb`。 |
| `Uncompress(source, destination)` | 把压缩资源恢复成原始 PSB 字节。 |

```python
from emote import Compress, EmoteGL, Uncompress

Compress("character.psb", "character-small.psb")
gl = EmoteGL("character-small.psb")
Uncompress("character-small.psb", "character-restored.psb")
```

压缩只替换有净收益的资源块，保留 `PSB\0` 签名及原始模型内容，不套 ZIP、不重采样纹理。支持未加密的裸 PSB v2/v3/v4，最大 512 MiB；无净收益时原样写出，不增大文件。输入与输出必须是不同文件。**输出是 GeMote 的资源压缩扩展**：本库可直接加载，交给第三方工具前应先 `Uncompress()`。

如需更底层的解析操作，请使用 `PsbReader`：

```python
from emote import PsbReader

reader = PsbReader(data)
result = reader.Parse()
```

# 测试与示例

## 新功能示例

每个示例都是独立的窗口脚本，可直接在 IDE 运行，也可在项目根目录运行下列命令。无需命令行参数，四个新功能示例均使用不透明窗口。命中和颜色示例默认加载 `examples/chara.psb`；需要换模型时可改各自脚本中的 `MODEL_PATH`。

- [模型命中](examples/pyqt5_model_area.py)：鼠标移过模型和空白处，状态栏显示屏幕全局坐标和命中结果。
- [异步口型](examples/pyqt5_lip_sync.py)：窗口里可打开模型、选择或填写口型参数、修改闭嘴与张嘴值，再选择 PCM WAV 并点击「播放并同步」。播放需要 QtMultimedia。
- [颜色和遮罩](examples/pyqt5_color_mask.py)：两个开关分别控制暖色乘色和左半边 Alpha 遮罩。
- [PSB 压缩与还原](examples/psb_compression.py)：在窗口选择输入与新的输出路径，点击「压缩」或「还原」，查看处理前后文件大小。

```powershell
python examples/pyqt5_model_area.py
python examples/pyqt5_lip_sync.py
python examples/pyqt5_color_mask.py
python examples/psb_compression.py
```

## 运行自动化测试

请先安装测试依赖：

```powershell
python -m pip install -e ".[test]"
```

运行测试套件：

```powershell
python -m unittest tests.pyqt5_test -v
python -m unittest tests.effects_test -v
python -m unittest -v tests.compression_test tests.hit_test tests.lip_sync_test tests.material_test
python -m unittest -v tests.examples_test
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
| PSB 格式 | 原始 `PSB\0`、LZ4、PSZ、MDF，以及 GeMote 无损资源压缩。 |
| 纹理格式   | RGBA8 图集、`ems` 的 RGBA 字节序以及 `win` 的 BGRA 字节序。 |
| 层级结构   | 递归子动作（`type 3`）与带参数的 `frameList` 求值。          |
| 关键帧    | 类型 3 的插值关键帧与类型 2 的离散关键帧。                      |
| 变换     | 平移、旋转、缩放与斜切。                                  |
| 继承     | 继承遮罩与 `meshCombine` 父网格链。                     |
| 网格变形   | 使用 16 个控制点的双三次贝塞尔变形。                          |
| 渲染顺序   | 按深度与优先级排序。                                    |
| 动画     | 时间轴缓动、差分时间轴，以及非循环时间轴播放到末尾时自动停止。               |
| 操作功能   | 物理、指针跟随、模型命中、自动眨眼与异步音量口型。 |
| 纹理渲染   | 标准 alpha 混合、线性过滤、mipmap、模型乘色与视口 Alpha 遮罩。 |
| 显示     | 高 DPI 支持与自动视口适配。                              |
| 交互     | 模型拖放、平移与缩放。                                   |

## 不支持的功能

以下功能目前尚未实现：

| 类别   | 未支持的功能                         |
|------|--------------------------------|
| 唇形同步 | 音素识别和多口形映射。 |
| 过渡   | `transitionControl`。           |
| 表达式  | 选择器表达式。                        |
| 遮罩   | PSB 内嵌模板与逐图层遮罩。 |
| 混合   | 非标准混合模式。                       |
| 颜色处理 | PSB 内嵌顶点着色及灰度效果。 |
| 渲染模式 | 全景渲染。                          |
| 网格同步 | `meshSyncChildMask` 中子节点变换的同步。 |
| 坐标系  | XZ 坐标模式。                       |
| 纹理压缩 | DXT5/BC3、PNG 等压缩纹理格式。          |

### 操作功能

物理使用 60 Hz 子步进；自动眨眼遵循 `eyeControl`；口型由宿主提供的音频音量驱动。风、外力和 `transitionControl` 尚未实现，仍可用 `SetParameter()` 手动覆盖动画参数。

对于不支持的模型功能与数据类型，程序会抛出明确的错误，而不会被静默忽略。

# 许可证

Emote-Py 源代码以 **MIT 许可证**授权。

完整许可文本见 [`LICENSE`](LICENSE)。

模型资源不受本项目的 MIT 许可证约束，其版权与使用权仍归各自的作者及原始项目所有。

在使用或分发模型资源时，请务必遵守相应的许可条款。
