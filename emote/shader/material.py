from __future__ import annotations

import math
from dataclasses import dataclass
from functools import cached_property

import numpy as np
from OpenGL import GL

from ..asset.sampling import SampleAlpha, _nonzero_bounds

_RECT = tuple[float, float, float, float]
_WHITE = (1.0, 1.0, 1.0, 1.0)


@dataclass(frozen=True, eq=False)
class AlphaMask:
    """从上到下排列的遮罩像素，附带可选的视口逻辑像素矩形。"""

    pixels: np.ndarray
    rect: _RECT | None

    @cached_property
    def _support(self) -> tuple[int, int, int, int] | None:
        return _nonzero_bounds(self.pixels)

    def _visible_rect(self, width: int, height: int) -> _RECT | None:
        if self._support is None:
            return None
        left, top, right, bottom = self._support
        rows, cols = self.pixels.shape
        x, y, w, h = self.Bounds(width, height)
        return (
            x + w * (max(0, left - 0.5) / cols), y + h * (max(0, top - 0.5) / rows),
            x + w * (min(cols, right + 0.5) / cols), y + h * (min(rows, bottom + 0.5) / rows),
        )

    def Bounds(self, width: int, height: int) -> _RECT:
        """解析遮罩在视口中的矩形。

        :param width: 视口逻辑宽度，用于未显式设置遮罩矩形时
        :param height: 视口逻辑高度，用于未显式设置遮罩矩形时
        :returns: 以逻辑像素表示的 (左, 上, 宽, 高)
        """
        return self.rect or (0.0, 0.0, float(width), float(height))


class Material:
    """管理一次绘制共用的乘色、遮罩采样和遮罩纹理生命周期。"""

    def __init__(self) -> None:
        """创建原色、无遮挡的材质，不分配 GPU 资源。"""
        self._color = _WHITE
        self._mask: AlphaMask | None = None
        self._uploaded_mask: AlphaMask | None = None
        self._texture = 0
        self._color_location = self._sampler_location = self._rect_location = -1

    @property
    def _alpha_state(self) -> tuple[float, AlphaMask | None]:
        return self._color[3], self._mask

    def SetColor(self, color: tuple[float, ...] | None) -> None:
        """保存模型图层使用的乘色。

        :param color: 0 至 255 的 RGB 或 RGBA；None 恢复原色
        :raises ValueError: 颜色分量数量或范围无效
        """
        if color is None:
            self._color = _WHITE
            return

        values = tuple(float(component) for component in color)
        if len(values) == 3:
            values += (255.0,)
        if len(values) != 4 or any(not 0 <= component <= 255 for component in values):
            raise ValueError("color must have three or four components in 0..255")
        r, g, b, a = values
        self._color = (r / 255, g / 255, b / 255, a / 255)

    def SetMask(self, image: np.ndarray | None, rect: _RECT | None) -> None:
        """保存遮罩快照；下一次 Draw 时才在当前 GL 上下文上传。

        :param image: 单通道、RGBA 或布尔遮罩；None 关闭遮罩
        :param rect: 逻辑像素矩形 (左, 上, 宽, 高)；None 随视口大小变化
        :raises ValueError: 遮罩形状、类型或矩形无效
        """
        if image is None:
            self._mask = None
            return

        alpha = np.asarray(image)
        if alpha.ndim == 3 and alpha.shape[2] == 4:
            alpha = alpha[..., 3]
        if alpha.ndim != 2 or not alpha.size or alpha.dtype not in (np.uint8, np.bool_):
            raise ValueError("mask must be a nonempty uint8 or bool alpha image (H,W or H,W,4)")
        if rect is not None:
            x, y, width, height = map(float, rect)
            rect = (x, y, width, height)
            if not all(map(math.isfinite, rect)) or width <= 0 or height <= 0:
                raise ValueError("mask rect must have a finite origin and positive size")

        # Bind 用对象身份判断是否重传；复制后调用者更改原数组不会绕过这一机制。
        pixels = alpha.astype(np.uint8, order="C", copy=True)
        if alpha.dtype == np.bool_:
            pixels *= 255
        self._mask = AlphaMask(pixels, rect)

    def AlphaAt(
        self, x: float | np.ndarray, y: float | np.ndarray, width: int, height: int
    ) -> float | np.ndarray:
        """返回整体不透明度与遮罩覆盖度的乘积，遮罩矩形外为 0。

        :param x: 一个或多个视口逻辑横坐标
        :param y: 一个或多个视口逻辑纵坐标
        :param width: 视口逻辑宽度
        :param height: 视口逻辑高度
        :returns: 0 至 1 的覆盖度标量，或与多个采样点对应的数组
        """
        alpha = self._color[3]
        if self._mask is None or alpha == 0.0:
            return alpha

        left, top, mask_width, mask_height = self._mask.Bounds(width, height)
        u, v = (x - left) / mask_width, (y - top) / mask_height
        if isinstance(u, np.ndarray) or isinstance(v, np.ndarray):
            inside = (0.0 <= u) & (u < 1.0) & (0.0 <= v) & (v < 1.0)
            return np.where(inside, alpha * SampleAlpha(self._mask.pixels, u, v), 0.0)
        if not (0.0 <= u < 1.0 and 0.0 <= v < 1.0):
            return 0.0
        return alpha * float(SampleAlpha(self._mask.pixels, u, v))

    def Initialize(self, program: int) -> None:
        """在当前 OpenGL 上下文中查询材质所需的 uniform 位置。

        :param program: 已链接的着色器程序 ID
        """
        self._color_location = GL.glGetUniformLocation(program, "u_color")
        self._sampler_location = GL.glGetUniformLocation(program, "u_mask")
        self._rect_location = GL.glGetUniformLocation(program, "u_mask_rect")

    def Bind(self, width: int, height: int) -> None:
        """绑定材质到当前程序，保留图集使用的纹理单元 0。

        :param width: 视口逻辑宽度
        :param height: 视口逻辑高度
        """
        if self._color_location >= 0:
            GL.glUniform4f(self._color_location, *self._color)
        if self._rect_location < 0:
            return

        if self._mask is None:
            # 关闭遮罩时必须更新 uniform，否则 shader 仍会使用上一帧的矩形。
            GL.glUniform4f(self._rect_location, 0.0, 0.0, 0.0, 0.0)
            self.Release()
            return

        GL.glUniform4f(self._rect_location, *self._mask.Bounds(width, height))
        GL.glUniform1i(self._sampler_location, 1)
        GL.glActiveTexture(GL.GL_TEXTURE1)
        try:
            if not self._texture:
                self._texture = int(GL.glGenTextures(1))
                GL.glBindTexture(GL.GL_TEXTURE_2D, self._texture)
                GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MIN_FILTER, GL.GL_LINEAR)
                GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MAG_FILTER, GL.GL_LINEAR)
                GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_S, GL.GL_CLAMP_TO_EDGE)
                GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_T, GL.GL_CLAMP_TO_EDGE)
            else:
                GL.glBindTexture(GL.GL_TEXTURE_2D, self._texture)
            if self._uploaded_mask is not self._mask:
                self._upload_mask(self._mask)
                self._uploaded_mask = self._mask
        finally:
            GL.glActiveTexture(GL.GL_TEXTURE0)

    @staticmethod
    def _upload_mask(mask: AlphaMask) -> None:
        # R8 每像素仅 1 字节，奇数宽度不能用默认的 4 字节行对齐。
        # 保持首行映射到 v=0，不翻转；上传后把宿主的像素解包状态还原。
        height, width = mask.pixels.shape
        state = (
            (GL.GL_UNPACK_ALIGNMENT, 1),
            (GL.GL_UNPACK_ROW_LENGTH, 0),
            (GL.GL_UNPACK_SKIP_ROWS, 0),
            (GL.GL_UNPACK_SKIP_PIXELS, 0),
        )
        saved = [(parameter, int(GL.glGetIntegerv(parameter))) for parameter, _ in state]
        try:
            for parameter, value in state:
                GL.glPixelStorei(parameter, value)
            GL.glTexImage2D(
                GL.GL_TEXTURE_2D, 0, GL.GL_R8, width, height, 0,
                GL.GL_RED, GL.GL_UNSIGNED_BYTE, mask.pixels,
            )
        finally:
            for parameter, value in saved:
                GL.glPixelStorei(parameter, value)

    def Unbind(self) -> None:
        """解除遮罩纹理绑定，并将活跃纹理单元恢复为 0。"""
        if self._texture:
            GL.glActiveTexture(GL.GL_TEXTURE1)
            GL.glBindTexture(GL.GL_TEXTURE_2D, 0)
            GL.glActiveTexture(GL.GL_TEXTURE0)

    def Release(self) -> None:
        """在当前 OpenGL 上下文释放遮罩纹理，保留 CPU 遮罩数据。"""
        if self._texture:
            GL.glDeleteTextures([self._texture])
            self._texture = 0
        self._uploaded_mask = None
