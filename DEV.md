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
│  │  ├─ atlas.py          RGBA8 图集、图标切片
│  │  ├─ motion.py         Timeline、关键帧采样、局部帧映射
│  │  ├─ geometry.py       变换、网格拓扑、贝塞尔变形链
│  │  └─ mesh.py           EmoteModel、图层遍历、DrawItem
│  └─ shader/
│     ├─ __init__.py
│     ├─ shaders.py        GLSL 330 core 源码
│     ├─ gl_api.py         GLBase：OpenGL 资源与批次绘制
│     └─ emote_gl.py       EmoteGL：E-mote 状态与调用接口
├─ tests/
│  ├─ pyqt5_test.py        PyQt5 适配、演示窗口、12 项测试
│  └─ tkinter_test.py      Tkinter OpenGL 适配与 smoke 测试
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
  -> EmoteModel.Evaluate（DrawItem 列表）
  -> EmoteGL._rebuild_geometry（视口投影后的顶点批次）
  -> GLBase.Draw（OpenGL 资源、纹理、VBO、绘制）
```

- `emote/asset/` 不依赖 OpenGL、Qt 或 Tk；可以脱离窗口单独使用。
- `emote/shader/gl_api.py` 不依赖任何 UI 框架，也不依赖 `EmoteGL`。
- `emote/shader/emote_gl.py` 是两者之间的胶水层，只保存 E-mote 的模型、时间轴、参数和视图状态；OpenGL 生命周期、纹理上传、VBO 更新和批次绘制全部来自 `GLBase`。
- `tests/` 是 UI 适配层，只负责事件循环、键盘鼠标和把帧间隔传给 `Advance()`。
- 核心模块（`emote/`、`main.py`）不得导入 PyQt/PySide，也不得出现 `QWidget`、`QApplication`、`QOpenGLWidget` 等 UI 符号。`ArchitectureTests` 会检查这一点。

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

`.venv/`、`.idea/`、缓存和 `Resources/` 都被根目录 [.gitignore](.gitignore) 忽略。`Resources/models/` 不存在时，不同模型测试会失败；可用以下环境变量指向本地模型：

```powershell
$env:EMOTE_MODELS_DIR = "D:\models"              # 测试模型目录
$env:EMOTE_TEST_MODEL = "D:\models\chara.psb"    # 单个模型测试覆盖
```

## 运行测试

```powershell
python -m unittest tests.pyqt5_test -v
python tests\pyqt5_test.py --test
python tests\tkinter_test.py --timeline sample_全自動_test2 --smoke
```

- `tests.pyqt5_test` 是主要回归套件，共 12 项，包含资产、几何、Qt 适配、离屏无控件渲染、架构检查和继承关系检查。
- `tests\pyqt5_test.py --test` 是同一套测试的脚本入口，成功退出码为 0；不带 `--test` 时启动 PyQt5 演示窗口。
- Tkinter smoke 测试需要真实创建 Tk 窗口与 WGL 上下文，渲染约 1.5 秒后打印 `tkinter smoke OK ...` 并退出。它依赖桌面会话，不适合无显示器的纯 headless CI。
- 测试模型不在 Git 仓库里；CI 上需要先准备模型并通过 `EMOTE_MODELS_DIR` 指定位置。

可选的静态检查（本机已安装时）：

```powershell
ruff check emote tests main.py setup.py --ignore I001
python -m pyflakes emote tests main.py setup.py
python -m mypy --ignore-missing-imports emote
```

## 编码约定

### 命名

- 对外调用的方法和函数使用大驼峰：`LoadModel`、`SetTimeline`、`Advance`、`ComputeParameters`。
- 属性：单个单词保持小写（`model`、`speed`、`duration`、`loops`）；多个单词使用大驼峰（`TimelineIndex`、`TimelinePosition`、`IsPlaying`、`LastEvaluationMS`、`VertexCount`）。
- 私有方法和内部状态使用 `_snake_case`：`_rebuild_geometry`、`_resolve_timeline`、`_texture_token`。
- 模块名、函数参数名和局部变量使用 `snake_case`；常量使用 `UPPER_SNAKE_CASE`。
- 不要混用旧的下划线公开 API（例如 `load_model`、`timeline_pos`）；测试和 README 都应调用新名称。

## EmoteGL 与 GLBase 的继承边界

`EmoteGL` 继承 `GLBase`，自己不实现 `Initialize`、`Release`、`Resize`、`SetBackground`、`Draw`。这些方法及其属性由 `GLBase` 统一处理。

`EmoteGL` 需要提供的三个钩子：

- `_rebuild_geometry()`：只在 `_pose_dirty` 为真时由 `Draw()` 调用。它负责求值模型并写入 `_vertex_data`、`_batches`、`_geometry_version`、`_last_evaluation`、`_last_pose_parameters`，并把 `_pose_dirty` 清掉。
- `_texture_token()`：返回判断图集是否变化的令牌。当前实现返回模型对象本身。
- `_texture_sources()`：返回带有 `width`、`height`、`pixels` 的对象列表（当前是 `EmoteModel.atlases`）。

`GLBase` 的绘制流程：

1. 如果尚未初始化则调用 `Initialize()`。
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

## 图像与渲染约定

- GLSL 版本为 `#version 330 core`。顶点属性位置 0 是 `vec2` 位置，位置 1 是 `vec2` 纹理坐标。
- uniform 名称固定：`u_size`（逻辑视口尺寸）、`u_texture`、`u_opacity`。
- 顶点坐标单位是逻辑像素；`Resize(w, h, dpr)` 只影响实际 viewport 像素尺寸和 DPR 记录，几何投影仍按逻辑尺寸计算。
- 图集使用直通 alpha（straight alpha），片元着色器丢弃 alpha <= 0.001 的纹素；混合为 `SRC_ALPHA, ONE_MINUS_SRC_ALPHA`，alpha 通道为 `ONE, ONE_MINUS_SRC_ALPHA`。
- 视图适配在 `_view_parameters()` 中完成：按适配边界缩放并保留 6% 边距，然后叠加 `zoom` 和 `pan`。`FitView()` 会清除缩放与平移。
- 如果需要透明窗口：调用方设置 `SetBackground((0, 0, 0, 0))`，并让宿主窗口使用透明背景的 surface format。`Draw()` 不会修改窗口标志。

## 新增功能时的落点

### 新的 UI 适配层

1. 创建宿主的 OpenGL 上下文，在上下文 current 时调用 `EmoteGL.Initialize()`。
2. 在 resize 回调中调用 `Resize(width, height, dpr)`。
3. 在 `LoadModel()` 之后通过 `PlayTimeline()` / `SetTimeline()` 启动时间轴。
4. 每帧根据真实经过时间调用 `Advance(dt)`，有变化时重绘；重绘中调用 `Draw()`。
5. 关闭前在 current 上下文中调用 `Release()`，并停止自己的定时器。

不要在 UI 适配层里直接调用 `glBegin`、着色器或派生网格缓存；如发现需求缺失，先扩展 `EmoteGL`/`GLBase` 的公开接口。

### 新的渲染后端

继承 `GLBase`，提供 `VERTEX_SHADER`、`FRAGMENT_SHADER`，并实现 `_rebuild_geometry()`、`_texture_token()`、`_texture_sources()`。`_vertex_data` 必须是 `float32` 的 `(N, 4)` 数组，布局为 `x, y, u, v`；`_batches` 每项为 `(atlas_index, start, count, opacity)`。更新几何后递增 `_geometry_version` 并把 `_pose_dirty` 设为 `False`。如果不需要继承 EmoteGL 的状态管理，可直接继承 GLBase。

### 新的时间轴/参数特性

- 修改 `emote/asset/motion.py` 的采样函数，并补相应测试。
- 时间轴结构变化要同步 `EmoteModel` 的解析与 `EmoteGL.Advance()` 的变化检测。
- 手工参数只改变 `_parameters`，不写入模型；`LoadModel` 会清空。
- 任何新的高层技巧（例如物理自动参数）都必须保持与现有 12 项测试以及连续帧对拍数据兼容。

## 性能注意事项

已经做过的优化包括：恒等网格跳过变形链、自适应细分数、网格拓扑与纹理坐标缓存、父网格合并后的父级移除、矩阵/标量快速路径和变形器逆矩阵预计算。修改这些路径时注意：

- `_collect_sprite`、`_visit_layer`、`_deform_points` 是每帧热点；新增 Python 循环或数组分配前先评测。
- `Stats()` 的第四项与 `LastEvaluationMS` 可用来观察单帧 CPU 求值成本；`LastEvaluationMS` 不含 GPU 绘制时间。
- 只有 `Advance()` 检测到生效参数变化时才会标记几何重建；非循环时间轴结束后 `IsPlaying` 会变成 `False`。
- 不要回退到“所有层固定大网格”或“每层单独上传 VBO”的实现。

## 发布与检查清单

1. 同步版本号：`setup.py` 的 `version` 与 `emote/__init__.py` 的 `__version__`。
2. 确认 `setup.py` 的 `packages` 仍只包含 `emote` 与 `emote.*`，不要把 `tests`、`Resources` 或旧归档打进 wheel。
3. 运行完整测试和 Tk smoke；Windows 下检查 Qt 的退出码。
4. 确认没有新增对 UI 库的核心依赖；核心只依赖 `numpy`、`PyOpenGL`、`lz4`。
5. 确认 `README.md` 与 `DEV.md` 中的命令、方法名、属性名和实际代码一致。
6. 确认 `.gitignore` 没有把需要提交的源码或文档忽略掉；`Resources/` 必须以本地模型方式提供。
7. 提交前用 `git status`、`git diff` 检查改动，避免把 `.venv/`、缓存、构建目录或模型文件加入提交。

构建 wheel 的示例：

```powershell
python -m pip wheel . --no-deps --no-build-isolation -w dist
```

检查 wheel 内容时应只看到 `emote/`、`emote/asset/`、`emote/shader/`、许可证文件与 `emote_py-*.dist-info`；构建后可清理 `dist/`、`build/` 和 `*.egg-info/`（它们已被 `.gitignore` 忽略）。

## 常见问题

- `OpenGL shader compile failed`：确认上下文是 3.3 Core 或兼容模式；把驱动日志一起查看。`Initialize()` 只有在 current 上下文里才有效。
- `AttributeError: ... has no attribute 'load_model'`：代码仍用旧的下划线 API；当前公开名称是 `LoadModel`、`SetTimeline` 等大驼峰方法。
- 时间轴没有动画、参数全为 0：检查 PSB 元数据的 `variableList` / `parameterList` 兼容分支是否被破坏，以及模型是否正确加载。
- 测试找不到模型：设置 `EMOTE_TEST_MODEL`（单个文件）或 `EMOTE_MODELS_DIR`（目录）。
- 透明窗口区域变黑：宿主需使用带 alpha 的 surface format 和透明窗口属性；库本身只负责输出 alpha。
- 画面与 WebEngine 有细微差异：当前实现不含物理参数（头发、胸部、颤动）、自动表情图和 `transitionControl` 等高级特性，默认姿态与时间轴数值可对齐的部分以测试对拍为准。
