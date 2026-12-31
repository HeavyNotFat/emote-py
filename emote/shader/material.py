from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from OpenGL import GL

from ..asset.sampling import SampleAlpha

_RECT = tuple[float, float, float, float]
_WHITE = (1.0, 1.0, 1.0, 1.0)


@dataclass(frozen=True, eq=False)
class AlphaMask:
    """从上到下排列的遮罩像素，附带可选的视口逻辑像素矩形。"""

    pixels: np.ndarray
    rect: _RECT | None

    def Bounds(self, width: int, height: int) -> _RECT:
        return self.rect or (0.0, 0.0, float(width), float(height))


class Material:
    """管理一次绘制共用的乘色、遮罩采样和遮罩纹理生命周期。"""

    def __init__(self) -> None:
        self._color = _WHITE
        self._mask: AlphaMask | None = None
        self._uploaded_mask: AlphaMask | None = None
        self._texture = 0
        self._color_location = self._sampler_location = self._rect_location = -1

    def SetColor(self, color: tuple[float, ...] | None) -> None:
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

    def AlphaAt(self, x: float, y: float, width: int, height: int) -> float:
        """供命中检测使用，复现片元着色器的遮罩坐标与线性采样规则。"""
        alpha = self._color[3]
        if self._mask is None or alpha == 0.0:
            return alpha

        left, top, mask_width, mask_height = self._mask.Bounds(width, height)
        u, v = (x - left) / mask_width, (y - top) / mask_height
        if not (0.0 <= u < 1.0 and 0.0 <= v < 1.0):
            return 0.0
        return alpha * float(SampleAlpha(self._mask.pixels, u, v))

    def Initialize(self, program: int) -> None:
        self._color_location = GL.glGetUniformLocation(program, "u_color")
        self._sampler_location = GL.glGetUniformLocation(program, "u_mask")
        self._rect_location = GL.glGetUniformLocation(program, "u_mask_rect")

    def Bind(self, width: int, height: int) -> None:
        """绑定材质到当前程序，保留图集使用的纹理单元 0。"""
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
        if self._texture:
            GL.glActiveTexture(GL.GL_TEXTURE1)
            GL.glBindTexture(GL.GL_TEXTURE_2D, 0)
            GL.glActiveTexture(GL.GL_TEXTURE0)

    def Release(self) -> None:
        if self._texture:
            GL.glDeleteTextures([self._texture])
            self._texture = 0
        self._uploaded_mask = None
