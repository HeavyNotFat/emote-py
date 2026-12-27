# GeMote

不依赖 UI 框架的 E-mote PSB 解析与 OpenGL 3.3 Core 最小渲染实现。

核心库只包含资产解析、网格/时间轴求值、着色器和 OpenGL 图形 API。`EmoteGL` 继承 `GLBase`，只保留 E-mote 相关的模型、时间轴和视图逻辑；PyQt5、Tkinter 都只是测试目录里的薄适配层。

![默认姿态预览](Resources/old/docs/preview.png)

## 目录

- [`asset/psb.py`](asset/psb.py)：PSB v2/v3/v4 容器、LZ4/PSZ/MDF 外壳、XorShift128 头/体解密、v3/v4 头密钥恢复。
- [`asset/atlas.py`](asset/atlas.py)：RGBA8 图集、图标切片、`ems`/`win` 通道顺序。
- [`asset/motion.py`](asset/motion.py)：`Timeline` 数据结构、缓动关键帧采样、参数到局部帧映射、图层关键帧选择。
- [`asset/geometry.py`](asset/geometry.py)：变换通道、2D 仿射、贝塞尔网格缓存与变形链、父网格合并、顶点变形。
- [`asset/mesh.py`](asset/mesh.py)：`EmoteModel` 模型加载、运动树遍历、精灵收集、深度/优先级排序与公共几何求值接口。
- [`shader/shaders.py`](shader/shaders.py)：顶点/片元着色器源码（`VERTEX_SHADER`、`FRAGMENT_SHADER`）。
- [`shader/gl_api.py`](shader/gl_api.py)：`GLBase`，封装 OpenGL 3.3 的着色器编译、VAO/VBO、纹理上传、混合状态、viewport/clear 和批次绘制。不依赖任何 UI 框架。
- [`shader/emote_gl.py`](shader/emote_gl.py)：`EmoteGL(GLBase)`，只负责 E-mote 的模型切换、时间轴、参数、视图适配和几何重建；渲染全部走基类。
- [`main.py`](main.py)：统一导出 `EmoteGL`、`GLBase`、着色器常量和 `MODELS_DIR`，自身不再包含 OpenGL 调用。
- [`setup.py`](setup.py)：包元数据、核心依赖以及 `qt`、`tk`、`test` 安装附加项。
- [`LICENSE`](LICENSE)：MIT License；[`.gitignore`](.gitignore) 忽略虚拟环境、缓存与构建产物。
- [`tests/pyqt5.py`](tests/pyqt5.py)：PyQt5 适配控件 `PyQt5EmoteView`、`DemoWindow` 和 12 项自动化测试。
- [`tests/tkinter_test.py`](tests/tkinter_test.py)：基于 `pyopengltk` 的 Tkinter OpenGL 适配控件、演示窗口和 `--smoke` 冒烟测试。
- [`Resources/old`](Resources/old)：上一版完整包，保留作为对照。
- [`Resources/models`](Resources/models)：项目自带的 3 个 `.psb` 模型。

## 安装与运行

```powershell
cd D:\Desktop\PyCharmProjects\Projects\GeMote
python -m pip install -r requirements.txt
```

也可以把项目作为包安装：

```powershell
python -m pip install -e .
python -m pip install -e ".[test]"
```

`setup.py` 只打包 `asset`、`shader` 和 `main` 模块；`tests`、`Resources` 与旧版归档不进入安装包。核心依赖是 `numpy`、`PyOpenGL`、`lz4`；PyQt5 和 Tkinter 依赖分别通过 `qt`、`tk` 额外项安装。

PyQt5 示例（默认加载 `Resources\models\chara.psb`）：

```powershell
python tests\pyqt5.py
python tests\pyqt5.py --timeline 待機ループ00
```

Tkinter 示例（同一套 `EmoteGL` 后端，Qt 代码零参与）：

```powershell
python tests\tkinter_test.py
python tests\tkinter_test.py --timeline 待機ループ00
python tests\tkinter_test.py --timeline sample_全自動_test2 --smoke
```

`--smoke` 会真实创建 Tk 窗口和 WGL 上下文，渲染约 1.5 秒后打印 `tkinter smoke OK ...` 并退出。两个示例都支持顶部下拉框选择时间轴、播放复选框、打开模型、滚轮缩放、左键拖动平移、双击复位。

单独运行 `python main.py` 只打印接入提示，不会启动任何 UI 框架。

## 直接使用 EmoteGL

`EmoteGL` 假定调用方在当前线程拥有一个已 current 的 OpenGL 3.3 Core（或兼容 3.3 Core 着色器的 4.x 兼容）上下文。`initialize()`、`draw()`、`release()` 会访问 OpenGL；其余方法只更新 CPU 状态，不要求上下文保持 current。

```python
from main import EmoteGL

# 以下调用放在已有 OpenGL 上下文的生命周期回调里
gl = EmoteGL()
gl.initialize()                  # 当前上下文必须 current
gl.resize(width, height, dpr)
gl.load_model("Resources/models/chara.psb")
gl.set_background((24, 28, 38, 255))

gl.set_timeline("sample_00")     # 也接受时间轴下标，None 回到默认姿态
gl.play_timeline("sample_00")    # 选择并从头播放
gl.seek_timeline(24.0)           # 跳到指定帧
gl.set_variable("head_UD", 30.0) # 手工参数覆盖

# 宿主每帧渲染回调
gl.advance(dt_seconds)           # 连续插值推进时间轴；返回变量是否变化
gl.draw()                        # 设置 viewport、清屏、重建并提交本帧网格

# 上下文销毁前
gl.release()
```

`EmoteGL` 的公开接口来自自身与 `GLBase` 两层：

- `GLBase`：`initialize()`、`release()`、`resize(width, height, dpr=1.0)`、`draw()`、`set_background((r, g, b[, a]))`、`is_initialized`、`vertex_count`、`draw_calls`。
- `EmoteGL`：`load_model(path)`、`clear_model()`、`set_timeline(index_or_label)`、`seek_timeline(frame)`、`set_playing(bool)`、`set_speed(float)`、`play_timeline(index_or_label=None, restart=True)`、`advance(seconds) -> bool`、`set_variable(name, value)`、`clear_variables()`、`fit_view()`、`pan_by(dx, dy)`、`zoom_by(factor)`。
- 只读属性：`model`、`timelines`、`timeline`、`timeline_index`、`timeline_pos`、`is_playing`、`speed`、`last_evaluation_ms`；`stats_text()` 返回状态栏文本。
- 可覆盖类属性：`VERTEX_SHADER`、`FRAGMENT_SHADER`（在 `shader/emote_gl.py` 里指向 `shader/shaders.py`）。`MODELS_DIR` 指向 `Resources/models`。

扩展图形能力时继承 [`GLBase`](shader/gl_api.py)，实现 `_rebuild_geometry()`、`_texture_token()`、`_texture_sources()` 即可复用整套着色器/纹理/缓冲绘制管线；`EmoteGL` 正是这么做的，自身没有 `initialize`、`draw`、`release` 等 OpenGL 细节。

不启动窗口也可以拿资产求值结果：

```python
from asset import EmoteModel

model = EmoteModel(r"Resources\models\chara.psb")
timeline = model.timeline_index("sample_00")
draws = model.evaluate(
    0.0,
    timeline_index=timeline,
    timeline_frame=24.0,
    variables={"head_UD": 30.0},
)
for item in draws:
    # item.vertices: (N, 4) float，列依次为模型坐标 x、y 与纹理坐标 u、v
    print(item.label, item.icon_name, item.atlas_index, item.depth, item.opacity)
```

## 时间轴与性能

时间轴关键帧的语义是“从当前值过渡到本帧目标值”，持续到下一关键帧前一帧，而不是在关键帧处直接跳变。本实现现在按 WebEngine 的连续播放行为处理：

- 每帧关键帧在 `next_time - key_time - 1` 帧内插值，首段从 0 帧开始，`easing` 正负值分别映射为幂大于 1 或小于 1 的缓动。
- 图层关键帧的 type 3 线性插值、type 2 离散跳转仍然保留。
- 差分时间轴继续在手工参数之上叠加。

性能方面做了这些调整，避免动画抖动、跳帧：

- 恒等网格变形器不再进入变形链，也不再为它做 Bezier 求值。
- 网格细分数按图标尺寸自适应（小图 3 段、中图 4 段、大图 6 段），并缓存网格拓扑与纹理坐标。
- 父网格合并、矩阵快速路径、标量解析与变形器求逆做了向量化/预计算。
- `PyQt5EmoteView` 使用 `Qt.PreciseTimer`，状态文本最多每 0.25 秒刷新一次；Tkinter 帧使用 `pyopengltk` 的最小调度延迟。
- 在测试机、760×860、`chara.psb` 的 `sample_全自動_test2` 循环播放中，预热后实测约 59 fps；`sample_00` 这类非循环时间轴播放完会自动停在末帧。

没有实现的物理变量（头发、胸部、颤动等）仍不会自动摆动；它们只作为静态参数或手工 `set_variable` 生效。

## 支持范围

- 原始 `PSB\0`，以及 LZ4、PSZ、MDF 包装模型；RGBA8 图集，`ems` 的 RGBA 字节序和 `win` 的 BGRA 字节序。
- 递归子运动（type 3）；参数化变形的 `frameList`，type 3 关键帧插值，type 2 离散关键帧。
- 平移/旋转/缩放/错切、继承掩码、子运动递归、`meshCombine` 父网格链、16 控制点双三次贝塞尔变形、按深度 Z 再按 `priority` 排序。
- 时间轴的缓动连续插值、差分叠加、非循环末尾停止。
- 普通 alpha 混合、线性过滤与 mipmap、高 DPI、自动适配、拖放模型、平移缩放。

刻意不包含完整 E-mote 引擎：

- 物理演算（头发、胸部、颤动等自动变量），自动眨眼/眉毛曲线、口型同步、`transitionControl` 过渡、选择器表达式。
- 模板/裁剪遮罩（type 12 的实际遮罩合成）、非普通混合模式、顶点调色、灰度/染色、全景等。
- `meshSyncChildMask` 中的同步子变换、XZ 坐标模式、压缩纹理格式（DXT5/BC3、PNG 等）。

默认姿态可以和原 WebEngine 运行时高精度对齐；部分时间轴动画因为缺少物理输出，头发、胸部等细节会略有差异。不支持的类型会显式报错。

## 验证

```powershell
python -m unittest tests.pyqt5 -v
python tests\tkinter_test.py --timeline sample_全自動_test2 --smoke
```

PyQt5 测试共 12 项，覆盖资产解析与全部时间轴几何、3 个模型加载、`PyQt5EmoteView` 的 OpenGL 渲染、时间轴定位/播放/结束、参数覆盖/清除、只用离屏 `QOpenGLContext` 直接调用 `EmoteGL` 的无控件渲染，以及架构检查：`main.py`、`asset/`、`shader/` 不得导入 PyQt/PySide，不得出现 Qt 控件符号，并确认 `EmoteGL` 继承 `GLBase` 且没有重新实现 `initialize`/`draw`/`release`/`resize`/`set_background`。

对拍数据：`chara.psb`、760×860 默认姿态与原 WebEngine 运行时 RGB 平均绝对差约 `0.74 / 255`，`98.6%` 像素最大通道差不超过 20。连续播放的时间轴变量已按逐帧实测的 WebEngine 数值对齐（如 `sample_00` 第 24 帧 `head_UD=8.5714`、第 48 帧 `9.4737`，`move_UD` 的缓动曲线也一致）。

## 实现要点

PSB 的 `NUMBER_N1..N8` 必须按存储宽度做符号扩展，否则负坐标和角度范围会变成 65536 附近的大数。绘制顺序不是图层树顺序：先累加子变换的 `coord[2]` 得到深度 Z，同深度再按 `priority` 排序。`meshCombine` 合并父网格的 patch 后，要把被合并的父级从顶点变形链中移除，否则父级形变会被重复叠加。

模型资产使用时请遵守原模型与上游项目的许可。实现参考了 FreeMote 的数据结构、FreeMote-SDK 的 WebGL 运行时行为，以及 Serica 的 PSB/网格求值语义。

## 许可

本项目代码采用 MIT License，详见 [LICENSE](LICENSE)。模型资产仍归其原作者所有。
