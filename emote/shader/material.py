from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from OpenGL import GL

from ..asset._sampling import _sample_alpha

_RECT = tuple[float, float, float, float]
_WHITE = (1.0, 1.0, 1.0, 1.0)


@dataclass(frozen=True, eq=False)
class _AlphaMask:
    pixels: np.ndarray
    rect: _RECT | None

    def _bounds(self, width: int, height: int) -> _RECT:
        return self.rect or (0.0, 0.0, float(width), float(height))


class _Material:
    def __init__(self) -> None:
        self._color = _WHITE
        self._mask: _AlphaMask | None = None
        self._uploaded_mask: _AlphaMask | None = None
        self._texture = 0
        self._color_location = self._sampler_location = self._rect_location = -1

    def _set_color(self, color: tuple[float, ...] | None) -> None:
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

    def _set_mask(self, image: np.ndarray | None, rect: _RECT | None) -> None:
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

        pixels = alpha.astype(np.uint8, order="C", copy=True)
        if alpha.dtype == np.bool_:
            pixels *= 255
        self._mask = _AlphaMask(pixels, rect)

    def _alpha_at(self, x: float, y: float, width: int, height: int) -> float:
        alpha = self._color[3]
        if self._mask is None or alpha == 0.0:
            return alpha

        left, top, mask_width, mask_height = self._mask._bounds(width, height)
        u, v = (x - left) / mask_width, (y - top) / mask_height
        if not (0.0 <= u < 1.0 and 0.0 <= v < 1.0):
            return 0.0
        return alpha * float(_sample_alpha(self._mask.pixels, u, v))

    def _initialize(self, program: int) -> None:
        self._color_location = GL.glGetUniformLocation(program, "u_color")
        self._sampler_location = GL.glGetUniformLocation(program, "u_mask")
        self._rect_location = GL.glGetUniformLocation(program, "u_mask_rect")

    def _bind(self, width: int, height: int) -> None:
        if self._color_location >= 0:
            GL.glUniform4f(self._color_location, *self._color)
        if self._rect_location < 0:
            return

        if self._mask is None:
            GL.glUniform4f(self._rect_location, 0.0, 0.0, 0.0, 0.0)
            self._release()
            return

        GL.glUniform4f(self._rect_location, *self._mask._bounds(width, height))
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
    def _upload_mask(mask: _AlphaMask) -> None:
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

    def _unbind(self) -> None:
        if self._texture:
            GL.glActiveTexture(GL.GL_TEXTURE1)
            GL.glBindTexture(GL.GL_TEXTURE_2D, 0)
            GL.glActiveTexture(GL.GL_TEXTURE0)

    def _release(self) -> None:
        if self._texture:
            GL.glDeleteTextures([self._texture])
            self._texture = 0
        self._uploaded_mask = None
