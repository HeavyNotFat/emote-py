from __future__ import annotations

import ctypes

import numpy as np
from OpenGL import GL

_UNLOADED_SENTINEL = object()


class GLBase:
    """Base OpenGL 3.3 Core backend for resources and the draw flow.

    Subclasses provide two shader sources, ``_rebuild_geometry()``, ``_texture_token()``
    and ``_texture_sources()``. Context setup, texture upload, VAO/VBO handling and
    batched drawing are shared here. No UI framework is imported.
    """

    VERTEX_SHADER = ""
    FRAGMENT_SHADER = ""

    def __init__(self) -> None:
        """Create empty OpenGL resource and view state."""
        # GL objects; zero means not created yet.
        self._gl_ready = False
        self._program = 0
        self._vao = 0
        self._vbo = 0
        self._opacity_location = -1
        self._size_location = -1
        self._sampler_location = -1

        # CPU-side vertex buffer and version numbers used to skip unchanged uploads.
        self._vertex_data = np.empty((0, 4), dtype=np.float32)
        self._batches: list[tuple[int, int, int, float]] = []
        self._geometry_version = 0
        self._uploaded_version = -1
        self._pose_dirty = True

        # Atlas textures and the subclass token that says when they must be uploaded again.
        self._texture_ids: list[int] = []
        self._texture_token_value: object = _UNLOADED_SENTINEL

        # Logical viewport and clear color.
        self._width = 640
        self._height = 480
        self._dpr = 1.0
        self._background = (24, 28, 38, 255)

    @property
    def is_initialized(self) -> bool:
        """Return whether the shader program and buffers are ready."""
        return self._gl_ready

    @property
    def vertex_count(self) -> int:
        """Return the number of vertices staged for the next draw."""
        return len(self._vertex_data)

    @property
    def draw_calls(self) -> int:
        """Return the number of draw batches staged for the next draw."""
        return len(self._batches)

    def resize(self, width: int, height: int, device_pixel_ratio: float = 1.0) -> None:
        """Set the logical size and high-DPI ratio.

        Vertices and the viewport are rebuilt on the next draw.

        :param width: logical width used by vertices and NDC projection
        :param height: logical height
        :param device_pixel_ratio: framebuffer scale relative to logical size
        """
        self._width = max(1, int(width))
        self._height = max(1, int(height))
        self._dpr = max(0.1, float(device_pixel_ratio))
        self._pose_dirty = True

    def set_background(self, color: tuple[int, ...]) -> None:
        """Set the background RGBA color.

        :param color: RGB or RGBA tuple with components in 0..255
        :raises ValueError: when the component count or range is invalid
        """
        values = tuple(int(component) for component in color)
        if len(values) == 3:
            values += (255,)

        if len(values) != 4 or any(component < 0 or component > 255 for component in values):
            raise ValueError("color must be 3 or 4 integers in 0..255")

        self._background = values

    def initialize(self) -> None:
        """Create the shader program, VAO, VBO and textures in the current OpenGL 3.3 Core context."""
        if self._gl_ready:
            return

        # Compile and link the subclass shader pair, then cache uniform locations.
        self._program = self._link_program(self.VERTEX_SHADER, self.FRAGMENT_SHADER)
        self._size_location = GL.glGetUniformLocation(self._program, "u_size")
        self._opacity_location = GL.glGetUniformLocation(self._program, "u_opacity")
        self._sampler_location = GL.glGetUniformLocation(self._program, "u_texture")

        # Interleaved layout: xy position, uv texcoord; each vertex is 16 bytes.
        self._vao = int(GL.glGenVertexArrays(1))
        self._vbo = int(GL.glGenBuffers(1))
        GL.glBindVertexArray(self._vao)
        GL.glBindBuffer(GL.GL_ARRAY_BUFFER, self._vbo)
        GL.glEnableVertexAttribArray(0)
        GL.glVertexAttribPointer(0, 2, GL.GL_FLOAT, GL.GL_FALSE, 16, ctypes.c_void_p(0))
        GL.glEnableVertexAttribArray(1)
        GL.glVertexAttribPointer(1, 2, GL.GL_FLOAT, GL.GL_FALSE, 16, ctypes.c_void_p(8))
        GL.glBindVertexArray(0)

        # Sprites are flat and always face the camera; use straight-alpha blending.
        GL.glDisable(GL.GL_DEPTH_TEST)
        GL.glDisable(GL.GL_CULL_FACE)
        GL.glEnable(GL.GL_BLEND)
        GL.glBlendFuncSeparate(
            GL.GL_SRC_ALPHA, GL.GL_ONE_MINUS_SRC_ALPHA, GL.GL_ONE, GL.GL_ONE_MINUS_SRC_ALPHA
        )
        self._gl_ready = True
        self._uploaded_version = -1
        self._ensure_textures_current()

    def release(self) -> None:
        """Release the OpenGL resources owned by this context."""
        if not self._gl_ready:
            return

        # Textures first, then the buffer, vertex layout and program.
        self._delete_textures()

        if self._vbo:
            GL.glDeleteBuffers(1, [self._vbo])
            self._vbo = 0
        if self._vao:
            GL.glDeleteVertexArrays(1, [self._vao])
            self._vao = 0
        if self._program:
            GL.glDeleteProgram(self._program)
            self._program = 0

        # Reset readiness so initialize() can recreate the objects in a new context.
        self._gl_ready = False
        self._uploaded_version = -1
        self._texture_token_value = _UNLOADED_SENTINEL

    def draw(self) -> None:
        """Draw one frame into the current OpenGL framebuffer."""
        if not self._gl_ready:
            self.initialize()

        if self._pose_dirty:
            self._rebuild_geometry()

        # Match the framebuffer viewport to the logical size and DPR, then clear it.
        GL.glViewport(
            0,
            0,
            max(1, int(self._width * self._dpr)),
            max(1, int(self._height * self._dpr)),
        )
        r, g, b, a = self._background
        GL.glClearColor(r / 255.0, g / 255.0, b / 255.0, a / 255.0)
        GL.glClear(GL.GL_COLOR_BUFFER_BIT)

        # Upload lazily after a model switch; this also covers the first draw after initialize().
        self._ensure_textures_current()

        if self.vertex_count == 0 or not self._texture_ids:
            return

        # Bind the shared program and uniform values once for every batch.
        GL.glUseProgram(self._program)
        GL.glUniform2f(self._size_location, float(self._width), float(self._height))
        GL.glUniform1i(self._sampler_location, 0)
        GL.glActiveTexture(GL.GL_TEXTURE0)
        GL.glBindVertexArray(self._vao)
        GL.glBindBuffer(GL.GL_ARRAY_BUFFER, self._vbo)

        # Re-upload the interleaved vertex array only when CPU geometry changed.
        if self._uploaded_version != self._geometry_version:
            GL.glBufferData(
                GL.GL_ARRAY_BUFFER,
                self._vertex_data.nbytes,
                self._vertex_data,
                GL.GL_DYNAMIC_DRAW,
            )
            self._uploaded_version = self._geometry_version

        # Each batch is one atlas page with its own opacity; all batches share the VAO buffer.
        for atlas_index, start, count, opacity in self._batches:
            GL.glBindTexture(GL.GL_TEXTURE_2D, self._texture_ids[atlas_index])
            GL.glUniform1f(self._opacity_location, opacity)
            GL.glDrawArrays(GL.GL_TRIANGLES, start, count)

        # Leave bindings neutral for hosts that share this context with other renderers.
        GL.glBindVertexArray(0)
        GL.glBindTexture(GL.GL_TEXTURE_2D, 0)
        GL.glUseProgram(0)

    def _rebuild_geometry(self) -> None:
        """Build vertices and batches for the next draw; subclasses implement this."""
        raise NotImplementedError

    def _texture_token(self) -> object:
        """Return a token identifying the current atlas set."""
        return None

    def _texture_sources(self) -> list:
        """Return atlas objects exposing width, height and pixels."""
        return []

    @staticmethod
    def _compile_shader(kind: int, source: str) -> int:
        """Compile one GLSL stage.

        :param kind: OpenGL shader stage constant
        :param source: GLSL source text
        :returns: shader object id
        :raises RuntimeError: when compilation fails, includes the driver log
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
        """Compile and link a vertex/fragment pair into a program.

        :param vertex_source: vertex shader source
        :param fragment_source: fragment shader source
        :returns: linked program id
        :raises RuntimeError: when compilation or linking fails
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
        """Upload atlas textures after the subclass texture token changes."""
        token = self._texture_token()
        if token is self._texture_token_value:
            return

        # Atlases only change with the model, so replace the whole set instead of diffing.
        self._delete_textures()
        self._texture_token_value = token

        for atlas in self._texture_sources():
            texture = int(GL.glGenTextures(1))
            GL.glBindTexture(GL.GL_TEXTURE_2D, texture)

            # Trilinear filtering keeps scaled sprites smooth; clamp to avoid wrapping edge texels.
            GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MIN_FILTER, GL.GL_LINEAR_MIPMAP_LINEAR)
            GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MAG_FILTER, GL.GL_LINEAR)
            GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_S, GL.GL_CLAMP_TO_EDGE)
            GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_T, GL.GL_CLAMP_TO_EDGE)

            # PSB rows are top-down; OpenGL expects the first row at the bottom.
            pixels = np.ascontiguousarray(np.flipud(atlas.pixels))
            GL.glTexImage2D(
                GL.GL_TEXTURE_2D, 0, GL.GL_RGBA8, atlas.width, atlas.height, 0,
                GL.GL_RGBA, GL.GL_UNSIGNED_BYTE, pixels,
            )
            GL.glGenerateMipmap(GL.GL_TEXTURE_2D)
            self._texture_ids.append(texture)

        GL.glBindTexture(GL.GL_TEXTURE_2D, 0)

    def _delete_textures(self) -> None:
        """Delete all textures owned by this backend."""
        if self._texture_ids:
            GL.glDeleteTextures(self._texture_ids)
            self._texture_ids = []
