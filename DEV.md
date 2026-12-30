# emote-py 开发文档

本文面向修改 `emote` 源码、适配层和测试的开发者。使用方的安装与 API 调用说明见 [README.md](README.md)。

## 目录结构

```text
emote-py/
├─ emote/
│  ├─ __init__.py          公共导入入口
│  ├─ asset/
│  │  ├─ __init__.py
│  │  ├─ psb.py            PSB 容器、外壳、解密与对象解析
│  │  ├─ compression.py    明文 PSB 内部资源压缩与还原
│  │  ├─ _sampling.py      CPU Alpha 采样
│  │  ├─ atlas.py          RGBA8 图集、图标切片
│  │  ├─ motion.py         Timeline、关键帧采样、局部帧映射
│  │  ├─ geometry.py       变换、网格拓扑、贝塞尔变形链
│  │  └─ mesh.py           EmoteModel、图层遍历、DrawItem
│  ├─ shader/
│     ├─ __init__.py
│     ├─ shaders.py        GLSL 330 core 源码
│     ├─ material.py       乘色、Alpha 遮罩与纹理生命周期
│     ├─ gl_api.py         GLBase：OpenGL 资源与批次绘制
│     └─ emote_gl.py       EmoteGL：E-mote 状态与调用接口
│  ├─ operation/
│  │  ├─ __init__.py
│  │  ├─ physics.py        物理：胸部弹簧与头发/配件摆锤
│  │  ├─ sensor/           指针跟随与模型命中（pointer.py / hit_test.py）
│  │  ├─ lip_sync.py       异步 PCM 包络与口型推进
│  │  └─ automation.py     自动控制：自动眨眼状态机
├─ examples/
│  ├─ pyqt5_operation.py               操作示例：物理、指针跟随、自动眨眼
│  ├─ pyqt5_translucent_background.py  透明无边框窗口示例，不启用效果
│  ├─ pyqt5_desktop_pet.py              透明桌宠，启用三个效果
│  ├─ pyqt5_model_area.py               全局坐标命中检测
│  ├─ pyqt5_lip_sync.py                 WAV 播放与异步口型
│  ├─ pyqt5_color_mask.py               乘色与视口 Alpha 遮罩
│  └─ psb_compression.py                压缩与还原窗口
├─ tests/
│  ├─ pyqt5_test.py        PyQt5 适配、演示窗口、13 项测试
│  ├─ tkinter_test.py      Tkinter OpenGL 适配与 smoke 测试
│  ├─ asset_test.py        使用合成数据测试图集和图层求值
│  ├─ effects_test.py      操作层的逻辑与模型集成测试
│  ├─ view_test.py         视图变换、渲染计时和指针输入
│  ├─ compression_test.py  PSB 资源体积与逐字节往返
│  ├─ hit_test.py          合成网格与透明纹理命中
│  ├─ lip_sync_test.py     PCM、更新和异步请求替换
│  ├─ material_test.py     遮罩、命中与纹理上传状态
│  ├─ examples_test.py     示例独立性、Qt 交互和压缩往返
│  └─ transparent_test.py  离屏检查全屏覆盖与透明设置
├─ setup.py                发行包 emote-py，只打包 emote 包
├─ requirements.txt
├─ README.zh-CN.md
├─ README.md
├─ DEV.md
└─ LICENSE
```

## 数据流与边界

```text
.psb
  -> ReadPsb / DecryptPsb / UnwrapPsb / PsbReader.Parse
  -> PsbDocument（root、strings、chunks、extra_chunks）
  -> EmoteModel（metadata、atlas、timelines、运动树）
  -> EmoteGL._build_pose_parameters（时间轴与自动效果）
  -> EmoteModel.Evaluate（DrawItem 列表）
  -> EmoteGL._rebuild_geometry（视口顶点批次）
  -> GLBase.Draw（OpenGL 资源、材质、纹理与 VBO）
```

- `emote/asset/` 不依赖 OpenGL、Qt 或 Tk；可以脱离窗口单独使用。
- `emote/shader/gl_api.py` 不依赖任何 UI 框架，也不依赖 `EmoteGL`。
- `emote/operation/` 不依赖 OpenGL 或 Qt/Tk；物理、感知、眨眼和口型各自维护状态，由渲染层组合。CPU 命中复用视口网格与材质 Alpha，无需读取 GPU 帧缓冲。
- `emote/shader/emote_gl.py` 是组合层：保存模型、时间轴、参数和视图状态，并调用 operation 层；OpenGL 生命周期、纹理上传、VBO 更新和批次绘制全部来自 `GLBase`。
- `tests/` 包含核心回归和 Qt/Tk 宿主适配；宿主负责上下文、窗口和重绘调度。
- `examples/` 中每个示例均可独立运行，不导入其他示例文件，也不解析命令行参数。透明背景示例只演示窗口，桌宠同时演示自动效果。
- 核心模块（`emote/__init__.py`、`emote/asset/`、`emote/shader/`、`emote/operation/`、`main.py`）不得导入 PyQt/PySide，也不得出现 `QWidget`、`QApplication`、`QOpenGLWidget` 等 UI 符号。`ArchitectureTests` 会检查这一点。
- `emote` 包内不允许出现 PyQt5/PySide 或其他 UI 框架；窗口透明、surface 格式、事件循环都属于宿主应用或 `examples/`，不能反向依赖进库。

## 开发环境

要求 Python 3.10 及以上（代码使用 PEP 604 联合类型语法）。

```powershell
python -m venv .venv
.venv\Scripts\activate
python -m pip install -r requirements.txt
python -m pip install -e ".[test]"
```

核心依赖：

- `numpy`：顶点、纹理坐标和网格数组。
- `PyOpenGL`：OpenGL 3.3 Core 绑定。
- `lz4`：LZ4 PSB 外壳解包。

测试与演示附加项：

- `PyQt5`：`tests/pyqt5_test.py` 的 `QOpenGLWidget` 适配。
- `pyopengltk`：`tests/tkinter_test.py` 的 Tk 窗口与 WGL 上下文。

`.venv/`、`.idea/`、缓存和 `Resources/` 都被根目录 [.gitignore](.gitignore) 忽略。测试和示例默认读取 `examples/chara.psb`；模型不存在时，不同模型测试会失败，可用以下环境变量指向本地模型：

```powershell
$env:EMOTE_MODELS_DIR = "D:\models"              # 测试模型目录
$env:EMOTE_TEST_MODEL = "D:\models\chara.psb"    # 单个模型测试覆盖
```

## 运行测试

```powershell
python -m unittest tests.pyqt5_test -v
python -m unittest tests.asset_test tests.effects_test tests.view_test -v
python -m unittest -v tests.compression_test tests.hit_test tests.lip_sync_test tests.material_test
python -m unittest -v tests.examples_test
python -m unittest tests.transparent_test -v
python tests\pyqt5_test.py --test
python tests\tkinter_test.py --timeline sample_全自動_test2 --smoke
```

- `tests.pyqt5_test` 是主要回归套件，共 13 项，包含资产、几何、Qt 适配、离屏无控件渲染、架构检查和继承关系检查。
- `tests.asset_test` 使用内存数据检查图集像素、子运动优先级及递归深度，不需要外部模型或 OpenGL 上下文。
- `tests.effects_test` 覆盖物理、指针跟随、自动眨眼和开关状态，不需要 OpenGL 上下文。其中部分集成用例需要示例模型，两个物理积分单测可独立运行。
- `tests.view_test` 用内存模型检查指针输入、变换、计时及背景 alpha。
- `tests.transparent_test` 离屏检查无边框覆盖、窗口恢复和 alpha 配置。Windows 桌面合成需在真实桌面运行 `python examples/pyqt5_desktop_pet.py` 检查。
- `tests\pyqt5_test.py --test` 是同一套测试的脚本入口，成功退出码为 0；不带 `--test` 时启动 PyQt5 演示窗口。
- Tkinter smoke 测试需要真实创建 Tk 窗口与 WGL 上下文，渲染约 1.5 秒后打印 `tkinter smoke OK ...` 并退出。它依赖桌面会话，不适合无显示器的纯 headless CI。
- 测试与示例默认使用 `examples/chara.psb`；CI 上需要准备模型，并通过 `EMOTE_MODELS_DIR` 或 `EMOTE_TEST_MODEL` 指定位置。

可选的静态检查（本机已安装时）：

```powershell
ruff check emote tests main.py setup.py --ignore I001
python -m pyflakes emote tests main.py setup.py
python -m mypy --ignore-missing-imports emote
```

## 编码约定

### 命名

- 只有公开调用入口使用大驼峰：`LoadModel()`、`Render()`、`SetScale()`。
- 属性、模块、参数和变量用 `snake_case`，如 `is_playing`、`vertex_count`。内部直接调用带前导下划线的实现，例如 `Render()` 调用 `_advance()` 和 `_draw()`。
- 类型名、常量及 Qt/OpenGL 约定的回调名保留各自惯例。

## EmoteGL 与 GLBase 的继承边界

`EmoteGL` 继承 `GLBase` 的 `Initialize()`、`Release()`、`Resize()`、`SetBackground()`、`Draw()`。`Render()` 先推进模型，再调用 `_draw()`；`_release()` 重置帧计时。

`EmoteGL` 需要提供的三个钩子：

- `_rebuild_geometry()`：只在 `_pose_dirty` 为真时由 `Draw()` 调用。它负责求值模型并写入 `_vertex_data`、`_batches`、`_geometry_version`、`_last_evaluation`、`_last_pose_parameters`，并把 `_pose_dirty` 清掉。
- `_texture_token()`：返回判断图集是否变化的令牌。当前实现返回模型对象本身。
- `_texture_sources()`：返回带有 `width`、`height`、`pixels` 的对象列表（当前是 `EmoteModel.atlases`）。

`GLBase` 的绘制流程：

1. 如果尚未初始化则调用 `_initialize()`。
2. 如果 `_pose_dirty` 则调用 `_rebuild_geometry()`。
3. 设置 viewport、清屏。
4. 用 `_texture_token()` 比较纹理缓存；令牌不同则重新创建全部纹理。
5. 仅在 `_geometry_version` 变化时上传顶点数据到 VBO。
6. 按 `_batches` 的顺序绑定对应纹理并执行 `glDrawArrays`。

`GLBase.Initialize()` 只应在当前线程已有 current OpenGL 上下文时调用；`Release()` 也需要 current 上下文（Qt 的 `aboutToBeDestroyed`/`closeEvent` 是合适位置）。纹理是延迟上传的，所以 `LoadModel()` 可以在 `Initialize()` 前调用。

顶点布局由 `GLBase` 与 `shaders.py` 共同约定：每点 4 个 `float32`（`x, y, u, v`），位置在 shader 中按 `u_size` 从像素坐标转换为 NDC，纹理 V 坐标在渲染时按图集页从上到下的像素布局换算。

## 资产层

### PSB 解析

- 入口：`ReadPsb(path, key=None)`，等价于 `UnwrapPsb -> DecryptPsb -> PsbReader.Parse`。
- 支持 v2/v3/v4；v3/v4 头部可以自动恢复密钥，正文加密需要显式 `key`。
- `PsbObjType` 的数值和 `NUMBER_N1..N8` 必须按存储宽度做符号扩展；负数如果按无符号读取会变成 65536 附近的大数。
- 时间轴元数据的键名实际是 `variableList`。`EmoteModel` 同时兼容 `parameterList`（优先 `parameterList`，缺失时用 `variableList`），修改解析时不要只认其中一种。
- 字符串表使用名称前缀树；块通过偏移和长度数组索引；额外块是 v4 独立表。

### 资源压缩

`Compress()` 只接收未加密的裸 PSB。资源目录记录原始区间与压缩长度，只替换算上目录后确实缩小的资源块。`UnwrapPsb()` 识别 GeMote 扩展并校验还原结果，再交给原有读取流程。`PsbReader` 直接使用时应传入已还原的裸字节；第三方工具使用 `Uncompress()` 的输出。

### 时间轴与参数

- `Timeline.tracks` 的每个元素是 `(time, value, type, easing)`。
- E-mote 的时间轴关键帧是命令式语义：关键帧到达时启动一段从当前值到该关键帧值的变化，持续到下一个关键帧前一帧。`next_time - key_time - 1` 是过渡帧数，不是普通的“在相邻关键帧之间插值”。
- 第一段从第 0 帧开始；`easing > 0` 使用指数 `1 + easing`，`easing < 0` 使用指数 `1 / (1 - easing)`。
- `Timeline.loops` 为真时 `SampleTime()` 会在 `[loop_begin, loop_end)` 回绕；非循环时间轴在 `duration` 处截断。
- 差分时间轴（`diff=True`）在手工参数之上叠加；非差分时间轴会覆盖同名参数。
- 公开接口统一使用“参数 / parameters”称呼 E-mote 的 variable；底层格式仍会读到 `variableList`，这是数据格式限制。

`EmoteModel.ComputeParameters(timeline_index, timeline_frame, parameters)` 只计算数值；`EmoteModel.Evaluate()` 才构建图层树。`Evaluate()` 内部会调用 `ComputeParameters`，如果同时手工传了 `timeline_index` 和参数，以内部时间轴结果为准再次应用。

### 图层求值与网格

- `_visit_motion` / `_visit_layer` 递归遍历图层树；每个运动先计算 `parameterize` 局部帧，然后再选关键帧。
- 同一次求值共享参数、绘制项和锚点输出；各运动独立记录用于重排的图层范围。没有绘制项的图层也保留其优先级位置。
- `EmoteModel` 和 `EmoteGL` 的 `max_depth` 默认 `256`，同名实例属性可读。`chocola-lolita.pure.psb` 的合法图层链超过旧上限 48；超限错误会打印当前深度与配置上限。
- type 3 图层关键帧会把所有通道向下一关键帧插值；其他类型保持当前值。
- 精灵图层的网格变形只有在 `meshTransform == 1`、`meshSyncChildMask` 含位 3 位且透明度 > 0 时才启用。
- `meshCombine` 会把活跃父级曲面片合并进当前曲面片，并把父级从顶点变形链中移除；否则父级形变会叠加两次。
- 恒等曲面片不会创建变形器，避免每帧做无意义的贝塞尔求值；`_Deformer.__post_init__` 缓存静止变换逆矩阵和 4x4 控制点矩阵。
- 网格细分数按自适应策略（<=180px 为 3 段，<=420px 为 4 段，其余 6 段）；`mesh_segments` 显式传值时使用固定值（限制在 `1..32`）。
- `_grid_topology` 的全局缓存只依赖细分数；`_blank_bounds` 是 `functools.cache`；`EmoteModel._texcoord_cache` 的键是 `(atlas_index, icon_name, segments)`。如果未来支持可变图标尺寸或动态图集，记得同步清理对应缓存。
- 绘制排序先在 `Evaluate()` 中按 `(depth, priority)` 排序；`_visit_motion` 的 `priority` 曲线会重排同一运动内各图层的绘制范围，但不改变 `depth` 主排序键。

### 图集

- 图集只支持 RGBA8 / RGBA；`win` 规范会把 pixels 的 BGR 顺序交换成 RGBA。
- `AtlasCollection.Find(source, name)` 先按图集源名精确查图标，找不到时按图标名在已加载图集里回退查找。
- 纹理上传在 `GLBase._ensure_textures_current()`：PSB 图集行是自上而下，进入 OpenGL 前用 `np.flipud` 翻转；过滤为三线性 mipmap，边界使用 `CLAMP_TO_EDGE`。

## 操作层（emote/operation）

三个子系统互相独立，都只接收普通字典/数值，不依赖 OpenGL 或 UI 框架。`emote/operation/__init__.py` 导出 `PhysicsSystem`、`MouseFollowSystem`、`BlinkSystem`；`EmoteGL` 持有实例、保存独立开关并安排调用顺序。

### physics.py

- 读取 `metadata.bustControl`、`hairControl`、`partsControl` 中 `enabled` 的规则；`bustControl` 是弹簧，另外两类是两段摆锤。
- 初始状态来自每条规则的 `param`（`op`、`p`、`pv`、`ofs`、`bendR`、`bendS`）；`PhysicsSystem.Reset(metadata)` 会重建状态并清空输出，但保留开关。
- 积分模仿 E-mote 的 60 Hz tick：`Update(seconds, anchors)` 将秒换算为 tick，按最多 `1.1` tick 的子步进逐步插值锚点；输出通过 `atan` 响应与静默门限写出 `var_lr`、`var_lrm`、`var_ud`。
- 锚点是 `baseLayer` 图层当前累积的 `(x, y, z)`，`anchor_labels` 列出需要的名字。找不到对应图层时物理系统使用原点。
- 启用物理后，先用上一轮输出和当前手工覆盖求值锚点，再调用 `_update()`，用新输出重新求值图层。两次求值复用同一份时间轴和自动效果采样结果，耗时都计入 `last_evaluation_ms`。
- 物理时间由 `Advance()` 累加；即使时间轴暂停也会继续步进。首次启用或加载模型后，第一次 `Update()` 用 dt=0 完成初始状态，再消耗累计时间。
- 当前没有外力、风场、缩放倍率和坐标系变换重映射；与模型参考对不同时先检查这些边界，不要随意改默认的 tick 单位。

### sensor/

- `MouseFollowSystem` 从 `variableList` 收集 `face_eye_LR/UD`、`head_LR/UD/slant`、`body_LR/UD/slant` 的 frame 范围；缺失的参数会被跳过。
- 指针坐标由宿主通过 `SetMousePosition(x, y)` 提供；没有坐标时，跟随系统不覆写模型动画。
- `EmoteGL.SetMousePosition(x, y)` 输入视口逻辑像素坐标；`_sync_mouse_viewport()` 统一以视口中心加平移量为原点。相对原点的偏移除以视口半宽/半高得到 `nx, ny`，再按幅度上限映射：眼睛 `12`，头部 `16`，头部斜切 `5`，身体 `6`，身体斜切 `2.5`；头部在归一化半径 `0.12..0.45`、身体在 `0.38..0.85` 之间用 smoothstep 渐进启用，最后按参数范围裁剪。不要直接使用旧的 `/3` 大振幅映射。
- `SetPointer()` / `SetViewport()` 只更新目标；`Update(seconds)` 用指数平滑把当前值推向目标，眼睛、头部、身体的时间常数分别为 `0.09`、`0.18`、`0.32` 秒，参数稳定后自动吸附到目标；`Apply()` 写入的是平滑后的当前值。`Reset(metadata)` 清空指针和当前值，`SetEnable(True)` 会快照当前目标。不要把平滑后的值再写入 `_parameters`，否则会破坏平滑状态。
- `SetParameter()` 的手工覆盖在自动系统之后应用，因此可以压住指针跟随、自动眨眼和物理输出。
- `IsInModelArea()` 用宿主提供的视口全局原点换算坐标；`hit_test.py` 复用已投影三角形、图集 Alpha、图层不透明度和材质遮罩。坐标单位为逻辑像素，不使用 DPR 乘法。

### lip_sync.py

- WAV 读入和 RMS 分析使用 `asyncio.to_thread()`；帧循环只采样预计算包络，可用宿主播放器时钟。停止、清空或换模型使未提交的旧请求失效，口型只修改本次求值参数，不污染手工覆盖。

### automation.py

- `BlinkSystem` 读取 `metadata.eyeControl` 中启用的条目：`label`、`beginFrame`、`endFrame`、`blinkIntervalMin/Max`、`blinkFrameCount`、`blinkEnabled`。
- 状态机按 `IDLE -> CLOSING -> CLOSED_HOLD -> OPENING` 运行；`Update(seconds)` 把秒换算为 tick，闭眼/睁眼各消耗 `blinkFrameCount / 2.5` tick，保持 `blinkFrameCount / 5` tick。下一次眨眼间隔由 `random.Random` 在最小/最大间隔之间选择；测试可注入固定随机种子。
- `Apply()` 只在 `face_eye_open` 的基础值位于 `[beginFrame, endFrame]` 内时，按 `blink_frame` 向 `endFrame` 插值；外部值（例如特殊的半笑/笑眼）保持不动。
- 关闭开关会把状态复位到 `beginFrame` 并把计时器重置；重新启用则重新随机。`blinkEnabled=0` 或 `enabled=0` 的条目会被忽略。
- `Advance()` 无论时间轴是否在播放都会推进已启用的自动眨眼和物理，且两者使用与时间轴相同的 `SetSpeed()` 倍率；速度为 0 时全部冻结。

### 参数组合顺序

`EmoteGL._build_pose_parameters()` 每次重建时按以下顺序生成最终参数：

```text
_compute_parameters(时间轴 + 当前手工值)
  -> 指针跟随 _apply()
  -> 自动眨眼 _apply()
  -> 物理步进后的 outputs
  -> 口型覆盖
  -> 重新覆盖 _parameters 中的手工值
  -> EmoteModel._evaluate(parameters=最终参数)
```

开关变化时标记 `_pose_dirty`。`LoadModel()` 重新读取 metadata 并清空运行状态，但保留各效果的 `enabled`；接入新的参数覆盖时需补充优先级测试。

## 图像与渲染约定

- GLSL 版本为 `#version 330 core`。顶点属性位置 0 是 `vec2` 位置，位置 1 是 `vec2` 纹理坐标。
- uniform 名称固定：`u_size`（逻辑视口尺寸）、`u_texture`、`u_opacity`。
- 顶点坐标单位是逻辑像素；`Resize(w, h, dpr)` 只影响实际 viewport 像素尺寸和 DPR 记录，几何投影仍按逻辑尺寸计算。
- 图集使用直通 alpha。片元先叠加图集、层透明度、RGBA 乘色及视口遮罩，再丢弃最终 alpha <= 0.001 的片元。混合为 `SRC_ALPHA, ONE_MINUS_SRC_ALPHA`，alpha 通道为 `ONE, ONE_MINUS_SRC_ALPHA`。
- `_view_transform()` 围绕模型中心旋转、缩放，再按视口像素平移。旋转不会改变自动适配倍率；`FitView()` 重置手工视图变换。
- `background=None` 请求透明清屏，帧缓冲采用预乘 alpha。两个透明示例各自配置 RGBA 帧缓冲、无边框和透明背景；Windows 全屏覆盖留出底边一行逻辑像素，避免精确铺满时触发 OpenGL 全屏呈现。

## 新增功能时的落点

### 新的 UI 适配层

1. 创建宿主的 OpenGL 上下文；可以提前用 `EmoteGL(path, timeline=...)` 读取模型。
2. 在 resize 回调中调用 `Resize(width, height, dpr)`。
3. 在绘制回调调用 `Render()`；需要分离更新和渲染时用 `Advance()` 与 `Draw()`。
4. 关闭前在 current 上下文中调用 `Release()`，并停止定时器。

不要在 UI 适配层里直接调用 `glBegin`、着色器或派生网格缓存；如发现需求缺失，先扩展 `EmoteGL`/`GLBase` 的公开接口。

### 新的渲染后端

继承 `GLBase`，提供 `VERTEX_SHADER`、`FRAGMENT_SHADER`，并实现 `_rebuild_geometry()`、`_texture_token()`、`_texture_sources()`。`_vertex_data` 必须是 `float32` 的 `(N, 4)` 数组，布局为 `x, y, u, v`；`_batches` 每项为 `(atlas_index, start, count, opacity)`。更新几何后递增 `_geometry_version` 并把 `_pose_dirty` 设为 `False`。如果不需要继承 EmoteGL 的状态管理，可直接继承 GLBase。

### 新的时间轴/参数特性

- 修改 `emote/asset/motion.py` 的采样函数，并补相应测试。
- 时间轴结构变化要同步 `EmoteModel` 的解析与 `EmoteGL.Advance()` 的变化检测。
- 手工参数只改变 `_parameters`，不写入模型；`LoadModel` 会清空。
- 修改时间轴或参数组合顺序后，运行 Qt 和操作层回归测试，并检查连续帧对拍结果。

## 性能注意事项

已经做过的优化包括：恒等网格跳过变形链、自适应细分数、网格拓扑与纹理坐标缓存、父网格合并后的父级移除、矩阵/标量快速路径和变形器逆矩阵预计算。修改这些路径时注意：

- `_collect_sprite`、`_visit_layer`、`_deform_points` 是每帧热点；新增 Python 循环或数组分配前先评测。
- `Stats()` 的第四项与 `last_evaluation_ms` 可用来观察单帧 CPU 求值成本，不含 GPU 绘制时间。
- 时间轴推进、自动效果变化或物理时间累积会标记几何重建。非循环时间轴结束后 `is_playing` 变为 `False`，自动效果仍继续更新。
- 不要回退到“所有层固定大网格”或“每层单独上传 VBO”的实现。

## 发布与检查清单

1. 同步版本号：`setup.py` 的 `version` 与 `emote/__init__.py` 的 `__version__`。
2. 确认 `setup.py` 的 `packages` 仍只包含 `emote` 与 `emote.*`，不要把 `tests`、`examples` 或旧归档打进 wheel。
3. 运行完整测试和 Tk smoke；Windows 下检查 Qt 的退出码。
4. 确认没有新增对 UI 库的核心依赖；核心只依赖 `numpy`、`PyOpenGL`、`lz4`。
5. 确认 `README.md` 与 `DEV.md` 中的命令、方法名、属性名和实际代码一致。
6. 确认 `.gitignore` 没有把需要提交的源码或文档忽略掉；模型文件按团队的资产约定放置。
7. 提交前用 `git status`、`git diff` 检查改动，避免把 `.venv/`、缓存、构建目录或模型文件加入提交。

构建 wheel 的示例：

```powershell
python -m pip wheel . --no-deps --no-build-isolation -w dist
```

检查 wheel 内容时应只看到 `emote/`、`emote/asset/`、`emote/shader/`、`emote/operation/`、许可证文件与 `emote_py-*.dist-info`；构建后可清理 `dist/`、`build/` 和 `*.egg-info/`（它们已被 `.gitignore` 忽略）。

## 常见问题

- `OpenGL shader compile failed`：确认上下文是 3.3 Core 或兼容模式；把驱动日志一起查看。`Initialize()` 只有在 current 上下文里才有效。
- `AttributeError: ... has no attribute 'load_model'`：代码仍用旧的下划线 API；当前公开名称是 `LoadModel`、`SetTimeline` 等大驼峰方法。
- 时间轴没有动画、参数全为 0：检查 PSB 元数据的 `variableList` / `parameterList` 兼容分支是否被破坏，以及模型是否正确加载。
- 测试找不到模型：设置 `EMOTE_TEST_MODEL`（单个文件）或 `EMOTE_MODELS_DIR`（目录）。
- 透明窗口只在全屏时变黑，开始菜单弹出后又透明：检查 OpenGL 窗口是否正好覆盖屏幕。示例在 Windows 上缩短底边 1 个逻辑像素；离屏测试只验证窗口几何，桌面合成需实机确认。
- 口型只按 WAV 音量驱动，不涉及音素识别。模型内嵌的表情、遮罩模板、外力、风场和 `transitionControl` 仍不支持。
