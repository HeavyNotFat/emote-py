# emote-py 开发文档

本文面向修改 `emote` 源码、适配层和测试的开发者。使用说明见 [README.zh-CN.md](README.zh-CN.md)。

## 目录结构

```text
emote-py/
├─ emote/
│  ├─ __init__.py          公共导出入口
│  ├─ model/
│  │  ├─ core.py           Model 状态、加载、生命周期与重置
│  │  ├─ geometry.py       姿态参数组合、顶点批次与纹理令牌
│  │  ├─ playback.py       更新、动作、表情与回调
│  │  ├─ parameters.py     参数表、权重覆盖、参数查询
│  │  ├─ parts.py          部件、drawable 与颜色状态
│  │  ├─ view.py           偏移、缩放、旋转与画布信息
│  │  ├─ hit.py            局部/全局命中测试
│  │  ├─ appearance.py     乘色与 Alpha 遮罩
│  │  └─ effects.py        物理、指针、口型与视口原点
│  ├─ asset/
│  │  ├─ psb.py            PSB 容器、外壳、解密与对象解析
│  │  ├─ compression.py    明文 PSB 内部资源压缩与还原
│  │  ├─ sampling.py       CPU Alpha 采样
│  │  ├─ atlas.py          RGBA8 图集、图标切片
│  │  ├─ motion.py         Timeline、关键帧采样、局部帧映射
│  │  ├─ geometry.py       变换、网格拓扑、贝塞尔变形链
│  │  └─ mesh.py           EmoteModel、图层遍历、DrawItem
│  ├─ shader/
│  │  ├─ shaders.py        GLSL 330 core 源码
│  │  ├─ material.py       乘色、Alpha 遮罩与纹理生命周期
│  │  └─ gl_api.py         GLBase：OpenGL 资源与批次绘制
│  └─ operation/
│     ├─ physics/
│     │  ├─ types.py       物理参数、状态与控制规则
│     │  ├─ rules.py       PSB 物理元数据解析
│     │  ├─ solver.py      固定子步、积分与响应曲线
│     │  ├─ bust.py        胸部弹簧
│     │  ├─ chain.py       头发/配件链条约束求解
│     │  └─ system.py      PhysicsSystem 调度与输出
│     ├─ sensor/           指针跟随、模型命中与可见边界测量
│     ├─ lip_sync.py       异步 PCM 包络与口型推进
│     └─ automation.py     自动呼吸与眨眼状态
├─ examples/               各独立 GUI 示例
├─ viewer/                 独立 PyQt5 模型工作台
├─ tests/                  回归与架构测试
├─ setup.py                发行包 emote-py
├─ README.md / README.zh-CN.md
├─ DEV.md
└─ LICENSE
```

## 数据流

```text
.psb
  -> ReadPsb / DecryptPsb / UnwrapPsb / PsbReader.Parse
  -> PsbDocument
  -> EmoteModel（metadata、atlas、timelines、运动树）
  -> Model._build_pose_parameters（时间轴与自动效果）
  -> EmoteModel.Evaluate（DrawItem 列表）
  -> Model._rebuild_geometry（视口顶点批次）
  -> GLBase.Draw（OpenGL 资源、材质、纹理与 VBO）
```

- `asset/` 不依赖 OpenGL、Qt 或 Tk，可脱离窗口单独使用。
- `operation/` 不依赖 OpenGL 或 UI 框架；物理、感知、呼吸、眨眼与口型由模型层组合。
- `model/` 是组合层，拆分为多个 mixin；OpenGL 生命周期、纹理上传和批次绘制来自 `GLBase`。
- 核心模块不导入 PyQt/PySide；窗口、事件循环和当前 OpenGL 上下文由 `viewer/`、`examples/` 或其他宿主管理。

## 命名与接口约定

- 公开函数、方法和类采用目标接口的 PascalCase 命名，例如 `LoadModelJson`、`Update`、`SetParameterValue`、`StartMotion`。
- 不保留命名兼容别名，不模拟目标库的包路径；模块按本项目的职责组织。
- snake_case 仅用于内部实现、私有方法和局部变量。
- API 名称兼容不代表功能等价：时间轴承担动作/表情，绘制图层承担部件；没有对应概念时返回空列表或中性值。
- 公开函数和方法使用中文 reStructuredText docstring，在 `:param name:`、`:returns:` 和 `:raises Error:` 中说明适用的参数、返回和异常。
- 修改公开方法时同步更新 `__init__.py` 导出、README 和测试。

## 开发环境与测试

要求 Python 3.10 及以上。

```powershell
python -m venv .venv
.venv\Scripts\activate
python -m pip install -r requirements.txt
python -m pip install -e ".[test]"
```

核心依赖：`numpy`、`PyOpenGL`、`lz4`。测试与演示附加项：`PyQt5`、`pyopengltk`。

```powershell
python -m unittest tests.asset_test tests.bounds_test tests.effects_test tests.view_test -v
python -m unittest -v tests.compression_test tests.hit_test tests.lip_sync_test tests.material_test
python -m unittest -v tests.examples_test tests.transparent_test
python -m unittest tests.pyqt5_test -v
python tests\pyqt5_test.py --test
python tests\tkinter_test.py --timeline sample_全自動_test2 --smoke
```

测试与示例默认读取 `examples/chara.psb`，可用环境变量覆盖：

```powershell
$env:EMOTE_MODELS_DIR = "D:\models"
$env:EMOTE_TEST_MODEL = "D:\models\chara.psb"
```

## 关键实现说明

### 时间轴

- `Timeline.tracks` 每项为 `(time, value, type, easing)`。
- 关键帧是命令式语义：到达关键帧时启动一段从当前值到该关键帧值的过渡，持续到下一个关键帧前一帧。
- `easing > 0` 使用指数 `1 + easing`，`easing < 0` 使用指数 `1 / (1 - easing)`。
- `Timeline.SampleTime()` 在循环区间 `[loop_begin, loop_end)` 回绕；非循环时间轴在 `duration` 处截断。
- 差分时间轴叠加在手工参数之上；非差分时间轴覆盖同名参数。

### 参数

- 参数覆盖分为权重值和偏移量：权重值按 `base * (1 - weight) + value * weight` 应用，偏移量在最后累加。
- 参数直接使用 E-mote 参数名，不做参数名转换或别名映射。
- `SaveParameters()` 保存覆盖与偏移，`LoadParameters()` 恢复，`ResetAllParameters()` 清空。
- 参数求值顺序：时间轴 → 指针、眨眼、呼吸 → 物理 → 口型 → 手工权重值、偏移量。

### 图集与网格

- 图集只支持 RGBA8 / RGBA；`win` 规范会交换 BGR 为 RGBA。
- 网格细分数按自适应策略（<=180px 为 3 段，<=420px 为 4 段，其余 6 段），显式 `mesh_segments` 限制在 `1..32`。
- `meshCombine` 会把活跃父级曲面片合并进当前曲面片；恒等网格不创建变形器。
- 绘制排序按 `(depth, priority)`；同一运动中的优先级曲线可重排图层范围。

### 操作层

- `PhysicsSystem` 读取 `bustControl`、`hairControl`、`partsControl` 和同结构的扩展规则。
  默认目标频率为 60 Hz、使用完整链条。降低 `physics_precision` 会减少锚点采样；积分仍以一个 60 Hz tick 为子步上限。
  限制 `physics_depth` 会减少每条链实际创建和求解的节点，未模拟的末端复用最深已模拟节点的位置。
- `SampleSurfaceAnchors` 只访问能到达 `baseLayer` 的图层路径和需要采样的子树，不生成 UV、绘制批次或排序。
  有绘制内容时，按与正常求值相同的三角顶点计权求中心；空锚点层则沿父级贝塞尔变形链采样原点。
  锚点采样用当前姿态、上一物理输出和手工覆盖，不包含视图缩放、平移或 DPR。
- 胸部质点先更新速度再更新位置。头发和配饰先预测位置，再沿固定根做双向长度投影，最后用修正后的位置重建速度。
  非根段的两端等质量，因此各承担一半距离误差。插值使锚点在多个子步内逐渐移动，指数阻尼负责衰减摆动。
- 自动眨眼读取 `eyeControl`；关闭开关会复位到 `beginFrame`。
- 自动呼吸默认关闭，优先使用模型的呼吸参数，缺少时回退到可用的 `body_UD`。呼吸在时间轴暂停时仍持续，播放速度设为 0 时冻结相位。
- 指针跟随以视口中心加平移为原点，指数平滑后写入参数；手工覆盖优先。
- 口型在帧循环采样预计算包络，停止、清空或换模型使旧请求失效。

### 着色器

- CPU 产出交错的 `xyuv` 顶点和排好序的图层批次。顶点着色器将左上原点的逻辑像素映射到裁剪空间；
  DPR 只改变 OpenGL 视口。原始逻辑坐标同时传入片元着色器，用于与视口遮罩对齐。
- 图集和遮罩分别绑定到纹理单元 0、1。遮罩以 `R8` 保存覆盖度，使用逻辑像素矩形映射到 UV；
  矩形外显式丢弃，不能依赖纹理边缘钳制。着色器和 CPU 命中检测共享 alpha 截断阈值。
- 片元输出未预乘的 RGB。混合时用源 alpha 乘 RGB，而 alpha 通道本身使用源系数 1；得到的帧缓冲为预乘格式，
  因此半透明清屏背景也要先预乘。该约定避免透明窗口叠加时重复乘 alpha。

### EmoteViewer

- 从源码根目录运行 `python -m viewer`，可传本地 PSB 路径或 `--empty`。`viewer` 是可选安装项，核心库无需 Qt。
- 文件任务在后台准备 CPU 模型或处理 PSB；预览窗口只在自己的 OpenGL 上下文绘制和释放资源。加载失败时保留当前模型。
- 检查器通过公开的 `Model` 接口编辑参数、视图和效果，实时值读取最近一次已求值的姿态，不为表格刷新重复求值。

## 发布检查

1. 同步 `setup.py` 与 `emote/__init__.py` 的版本号。
2. 确认 `setup.py` 打包 `emote` 和 `viewer` 的 Python 模块，不打包示例模型或测试。
3. 运行完整测试；Windows 下检查 Qt/Tk 宿主。
4. 确认核心不依赖 UI 库，只依赖 `numpy`、`PyOpenGL`、`lz4`。
5. 更新 README/DEV 与实际源码保持一致。
6. 提交前检查 `git status` 与 `git diff`，不要提交缓存、虚拟环境或模型资产。

```powershell
python -m pip wheel . --no-deps --no-build-isolation -w dist
```
