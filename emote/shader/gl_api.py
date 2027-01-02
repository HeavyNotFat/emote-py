from __future__ import annotations

import ctypes

import numpy as np
from OpenGL import GL

from .material import Material

_UNLOADED_SENTINEL = object()
DEFAULT_BACKGROUND = (24, 28, 38, 255)


class GLBase:
    """OpenGL 3.3 Core 资源和绘制流程的基类。

    子类提供两个着色器源码、``_rebuild_geometry()``、``_texture_token()`` 和 ``_texture_sources()``，
    即可复用上下文管理、纹理上传、VAO/VBO 与批次绘制逻辑。不依赖任何 UI 框架。
    """
    VERTEX_SHADER = ""
    FRAGMENT_SHADER = ""

    def __init__(self, *, background: tuple[int, ...] | None = DEFAULT_BACKGROUND) -> None:
        """创建待初始化的渲染后端，不访问 OpenGL 上下文。

        :param background: 0 至 255 的 RGB 或 RGBA；None 表示透明背景
        :raises ValueError: 背景颜色分量数量或范围无效
        """
        # GL 对象；0 表示尚未创建。
        self._background = background
        self._gl_ready = False
        self._program = 0
        self._vao = 0
        self._vbo = 0
        self._opacity_location = -1
        self._size_location = -1
        self._sampler_location = -1

        # CPU 侧顶点缓冲及版本号，用于跳过未变化的 GPU 上传。
        self._vertex_data = np.empty((0, 4), dtype=np.float32)
        self._batches: list[tuple[int, int, int, float]] = []
        self._geometry_version = 0
        self._uploaded_version = -1
        self._pose_dirty = True

        # 图集纹理，以及决定何时需要重新上传的子类令牌。
        self._texture_ids: list[int] = []
        self._texture_token_value: object = _UNLOADED_SENTINEL

        # 逻辑视口和清屏颜色。
        self._width = 640
        self._height = 480
        self._dpr = 1.0
        self._material = Material()
        self.SetBackground(background)

    @property
    def is_initialized(self) -> bool:
        """着色器程序和缓冲区是否已经创建。"""
        return self._gl_ready

    @property
    def vertex_count(self) -> int:
        """暂存顶点数组中等待下一帧绘制的顶点数量。"""
        return len(self._vertex_data)

    @property
    def draw_calls(self) -> int:
        """下一帧要提交的绘制批次数。"""
        return len(self._batches)

    @property
    def background(self) -> tuple[int, ...]:
        """当前背景 RGBA 颜色。"""
        return self._background

    @property
    def vertex_data(self) -> np.ndarray:
        """当前缓存的顶点数组。"""
        return self._vertex_data

    def Resize(self, width: int, height: int, device_pixel_ratio: float = 1.0) -> None:
        """设置逻辑尺寸和高 DPI 比例。

        下一帧 Draw() 时会重建顶点与视口。

        :param width: 用于顶点坐标和 NDC 投影的逻辑宽度
        :param height: 逻辑高度
        :param device_pixel_ratio: 帧缓冲相对逻辑尺寸的缩放倍率
        """
        size = (max(1, int(width)), max(1, int(height)))
        if size != (self._width, self._height):
            self._width, self._height = size
            self._pose_dirty = True
        self._dpr = max(0.1, float(device_pixel_ratio))

    def SetBackground(self, color: tuple[int, ...] | None = None) -> None:
        """设置背景 RGBA 颜色。

        传入 None 请求透明清屏；顶层窗口必须提供 alpha 通道和透明合成。

        :param color: 由 0..255 分量组成的 RGB 或 RGBA 元组，或 None
        :raises ValueError: 分量数量或范围无效时抛出
        """
        if color is None:
            self._background = (0, 0, 0, 0)
            return

        values = tuple(int(component) for component in color)
        if len(values) == 3:
            values += (255,)

        if len(values) != 4 or any(not 0 <= component <= 255 for component in values):
            raise ValueError("color must be 3 or 4 integers in 0..255")

        self._background = values

    def Initialize(self) -> None:
        """在当前 OpenGL 3.3 Core 上下文中创建渲染资源；可重复调用。

        :raises RuntimeError: 着色器编译或程序链接失败
        """
        if self._gl_ready:
            return

        self._program = self._link_program(self.VERTEX_SHADER, self.FRAGMENT_SHADER)
        self._size_location = GL.glGetUniformLocation(self._program, "u_size")
        self._opacity_location = GL.glGetUniformLocation(self._program, "u_opacity")
        self._sampler_location = GL.glGetUniformLocation(self._program, "u_texture")
        self._material.Initialize(self._program)

        # 四个 float32 交错存放。两个属性读同一 VBO，步长 16 字节，UV 偏移 8 字节。
        self._vao = int(GL.glGenVertexArrays(1))
        self._vbo = int(GL.glGenBuffers(1))
        GL.glBindVertexArray(self._vao)
        GL.glBindBuffer(GL.GL_ARRAY_BUFFER, self._vbo)
        GL.glEnableVertexAttribArray(0)
        GL.glVertexAttribPointer(0, 2, GL.GL_FLOAT, GL.GL_FALSE, 16, ctypes.c_void_p(0))
        GL.glEnableVertexAttribArray(1)
        GL.glVertexAttribPointer(1, 2, GL.GL_FLOAT, GL.GL_FALSE, 16, ctypes.c_void_p(8))
        GL.glBindVertexArray(0)

        # 精灵按 CPU 排序提交，关闭深度测试和背面剔除，翻转后的双面网格仍会绘制。
        # 片元给出直通 RGB：RGB 用 SRC_ALPHA 作源系数，alpha 用 ONE，避免 alpha 平方。
        # 这样叠加后的帧缓冲存的是预乘 RGB，可直接交给要求预乘的宿主窗口合成。
        GL.glDisable(GL.GL_DEPTH_TEST)
        GL.glDisable(GL.GL_CULL_FACE)
        GL.glEnable(GL.GL_BLEND)
        GL.glBlendFuncSeparate(
            GL.GL_SRC_ALPHA, GL.GL_ONE_MINUS_SRC_ALPHA, GL.GL_ONE, GL.GL_ONE_MINUS_SRC_ALPHA
        )
        self._gl_ready = True
        self._uploaded_version = -1
        self._ensure_textures_current()

    def Release(self) -> None:
        """释放当前上下文拥有的 OpenGL 资源。"""
        if not self._gl_ready:
            self._on_release()
            return

        self._delete_textures()
        self._material.Release()

        if self._vbo:
            GL.glDeleteBuffers(1, [self._vbo])
            self._vbo = 0
        if self._vao:
            GL.glDeleteVertexArrays(1, [self._vao])
            self._vao = 0
        if self._program:
            GL.glDeleteProgram(self._program)
            self._program = 0

        # 重置就绪状态，让 Initialize() 能在新上下文中重新创建对象。
        self._gl_ready = False
        self._uploaded_version = -1
        self._texture_token_value = _UNLOADED_SENTINEL
        self._on_release()

    def _on_release(self) -> None:
        pass

    def Draw(self) -> None:
        """清除并向当前 OpenGL 帧缓冲绘制一帧，不推进时间轴。

        :raises RuntimeError: 首次绘制初始化时，着色器编译或程序链接失败
        """
        if not self._gl_ready:
            self.Initialize()

        if self._pose_dirty:
            self._rebuild_geometry()

        # 顶点和 u_size 始终用逻辑像素，只在这里把视口换成实际帧缓冲像素。
        GL.glViewport(
            0,
            0,
            max(1, int(self._width * self._dpr)),
            max(1, int(self._height * self._dpr)),
        )
        r, g, b, a = self._background
        alpha = a / 255.0
        # 混合后的帧缓冲使用预乘 alpha；清屏色必须遵循同一约定。
        rgb_factor = alpha / 255.0
        GL.glClearColor(r * rgb_factor, g * rgb_factor, b * rgb_factor, alpha)
        GL.glClear(GL.GL_COLOR_BUFFER_BIT)

        # 模型切换后延迟上传纹理；首次 Initialize() 后的 Draw() 也会走这里。
        self._ensure_textures_current()

        if not self.vertex_count or not self._texture_ids:
            return

        # 公共 uniform 每帧设置一次；每批只切换图集页和图层透明度。
        GL.glUseProgram(self._program)
        GL.glUniform2f(self._size_location, float(self._width), float(self._height))
        GL.glUniform1i(self._sampler_location, 0)
        GL.glActiveTexture(GL.GL_TEXTURE0)
        self._material.Bind(self._width, self._height)
        GL.glBindVertexArray(self._vao)
        GL.glBindBuffer(GL.GL_ARRAY_BUFFER, self._vbo)

        # 只有 CPU 几何版本变化时才重新上传交错顶点数据。
        if self._uploaded_version != self._geometry_version:
            GL.glBufferData(
                GL.GL_ARRAY_BUFFER,
                self._vertex_data.nbytes,
                self._vertex_data,
                GL.GL_DYNAMIC_DRAW,
            )
            self._uploaded_version = self._geometry_version

        # 每个批次使用一页图集和独立透明度，但共享同一个 VAO 缓冲。
        for atlas_index, start, count, opacity in self._batches:
            GL.glBindTexture(GL.GL_TEXTURE_2D, self._texture_ids[atlas_index])
            GL.glUniform1f(self._opacity_location, opacity)
            GL.glDrawArrays(GL.GL_TRIANGLES, start, count)

        # 把绑定恢复为空，方便共享当前上下文的其他渲染器。
        GL.glBindVertexArray(0)
        GL.glBindTexture(GL.GL_TEXTURE_2D, 0)
        self._material.Unbind()
        GL.glUseProgram(0)

    def _rebuild_geometry(self) -> None:
        """为下一次绘制构建顶点和批次，由子类实现。"""
        raise NotImplementedError

    def _texture_token(self) -> object:
        """返回标识当前图集集合的令牌。"""
        return None

    def _texture_sources(self) -> list:
        """返回提供 width、height 和 pixels 的图集对象列表。"""
        return []

    @staticmethod
    def _compile_shader(kind: int, source: str) -> int:
        """编译一个 GLSL 阶段。

        :param kind: OpenGL 着色器阶段常量
        :param source: GLSL 源码
        :returns: 着色器对象 id
        :raises RuntimeError: 编译失败时抛出，并包含驱动日志
        """
        shader = int(GL.glCreateShader(kind))
        GL.glShaderSource(shader, source)
        GL.glCompileShader(shader)

        if not GL.glGetShaderiv(shader, GL.GL_COMPILE_STATUS):
            log = GL.glGetShaderInfoLog(shader)
            GL.glDeleteShader(shader)
            raise RuntimeError(f"OpenGL shader compile failed: {log}")
        return shader

    @classmethod
    def _link_program(cls, vertex_source: str, fragment_source: str) -> int:
        """编译并链接顶点/片元着色器程序。

        :param vertex_source: 顶点着色器源码
        :param fragment_source: 片元着色器源码
        :returns: 已链接的程序 id
        :raises RuntimeError: 编译或链接失败时抛出
        """
        vertex = cls._compile_shader(GL.GL_VERTEX_SHADER, vertex_source)
        fragment = cls._compile_shader(GL.GL_FRAGMENT_SHADER, fragment_source)

        program = int(GL.glCreateProgram())
        GL.glAttachShader(program, vertex)
        GL.glAttachShader(program, fragment)
        GL.glLinkProgram(program)
        GL.glDeleteShader(vertex)
        GL.glDeleteShader(fragment)

        if not GL.glGetProgramiv(program, GL.GL_LINK_STATUS):
            log = GL.glGetProgramInfoLog(program)
            GL.glDeleteProgram(program)
            raise RuntimeError(f"OpenGL shader link failed: {log}")
        return program

    def _ensure_textures_current(self) -> None:
        """当子类的纹理令牌变化时上传图集纹理。"""
        token = self._texture_token()
        if token is self._texture_token_value:
            return

        # 图集只会随模型变化，因此整组替换而不是逐个比较。
        self._delete_textures()
        self._texture_token_value = token

        for atlas in self._texture_sources():
            texture = int(GL.glGenTextures(1))
            GL.glBindTexture(GL.GL_TEXTURE_2D, texture)

            # 缩小时结合相邻 mipmap，暴露到图集页边缘的坐标不回绕。
            GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MIN_FILTER, GL.GL_LINEAR_MIPMAP_LINEAR)
            GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MAG_FILTER, GL.GL_LINEAR)
            GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_S, GL.GL_CLAMP_TO_EDGE)
            GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_T, GL.GL_CLAMP_TO_EDGE)

            # 图集的 CPU 行序为从上到下。翻转上传后，网格用 1 - y / height 得到 GL 的 v；
            # 命中检测使用未翻转的数据，需要把 v 换回 1 - v。遮罩采用自己的行序约定。
            pixels = np.ascontiguousarray(np.flipud(atlas.pixels))
            GL.glTexImage2D(
                GL.GL_TEXTURE_2D, 0, GL.GL_RGBA8, atlas.width, atlas.height, 0,
                GL.GL_RGBA, GL.GL_UNSIGNED_BYTE, pixels,
            )
            GL.glGenerateMipmap(GL.GL_TEXTURE_2D)
            self._texture_ids.append(texture)

        GL.glBindTexture(GL.GL_TEXTURE_2D, 0)

    def _delete_textures(self) -> None:
        """删除该后端拥有的全部纹理。"""
        if self._texture_ids:
            GL.glDeleteTextures(self._texture_ids)
            self._texture_ids = []
