from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

from .psb import PsbDocument, PsbResourceRef


class AtlasError(ValueError):
    """图集图像或图标条目无效时抛出。"""
    pass


@dataclass(frozen=True)
class Icon:
    """图标切片及其原点。"""
    left: float
    top: float
    width: float
    height: float
    origin_x: float
    origin_y: float


@dataclass
class Atlas:
    """RGBA8 图集及其图标切片。"""
    name: str
    width: int
    height: int
    pixels: np.ndarray
    icons: dict[str, Icon]


def Number(value: Any, default: float = 0.0) -> float:
    """把 PSB 数值字段读取为浮点数，不解析字符串。

    :param value: 待读取的字段值
    :param default: 字段不是整数或浮点数时使用的默认值
    :returns: 转换后的浮点数或默认值
    :raises OverflowError: 整数超出浮点数的表示范围
    """
    if isinstance(value, (int, float)):
        return float(value)
    return default


def Whole(value: Any, default: int = 0) -> int:
    """把 PSB 数值字段读取为整数，浮点数向零截断。

    :param value: 待读取的字段值
    :param default: 字段不是整数或浮点数时使用的默认值
    :returns: 转换后的整数或默认值
    :raises ValueError: 字段值为 NaN
    :raises OverflowError: 字段值为无穷大
    """
    if isinstance(value, (int, float)):
        return int(value)
    return default


class AtlasCollection:
    """按 PSB 的 source/icon 结构保存 RGBA8 图集和图标索引。"""

    def __init__(self, document: PsbDocument) -> None:
        """创建空集合并加载图集数据源。

        :param document: 已解析的 PSB 文档
        :raises AtlasError: 没有可用的 RGBA8 图集，或图集的格式、像素资源无效
        """
        self.atlases: list[Atlas] = []
        self._source_to_atlas: dict[str, int] = {}
        self._icon_index: dict[str, int] = {}
        self._load(document)

    def _load(self, document: PsbDocument) -> None:
        """从文档的 source 中读取 RGBA8 像素和图标切片。

        :param document: 已解析的 PSB 文档
        :raises AtlasError: 没有可用的 RGBA8 图集时抛出
        """
        sources = document.root.get("source")
        if not isinstance(sources, dict) or not sources:
            raise AtlasError("PSB is the lack of image collections")

        for name, source in sources.items():
            if not isinstance(source, dict):
                continue

            texture = source.get("texture")
            if not isinstance(texture, dict):
                continue

            pixel = texture.get("pixel")
            if not isinstance(pixel, PsbResourceRef):
                raise AtlasError(f"Image collections '{name}' is lack of the quotation of pixel resources")

            chunks = document.extra_chunks if pixel.is_extra else document.chunks
            if pixel.index >= len(chunks):
                raise AtlasError(f"Image collection '{name}' pixel resource is out of range")
            chunk = chunks[pixel.index]

            kind = texture.get("type")
            if not isinstance(kind, str) and isinstance(kind, int):
                kind = document.strings[0] if document.strings else str(kind)
            if kind not in ("RGBA8", "RGBA"):
                raise AtlasError(f"The atlas type of image collection '{name}' is not supported (Only RGBA8 is supported)")

            width = Whole(texture.get("width"), 0)
            height = Whole(texture.get("height"), 0)
            expected = width * height * 4
            if width <= 0 or height <= 0 or len(chunk) < expected:
                raise AtlasError(f"Image collection '{name}' pixel length is not same as the size of the atlas")

            pixels = np.frombuffer(chunk, dtype=np.uint8, count=expected)
            pixels = pixels.reshape(height, width, 4).copy()
            if document.spec == "win":
                pixels[..., [0, 2]] = pixels[..., [2, 0]]

            icons: dict[str, Icon] = {}
            for icon_name, data in (source.get("icon") or {}).items():
                if not isinstance(data, dict):
                    continue
                icons[icon_name] = Icon(
                    Number(data.get("left"), 0.0),
                    Number(data.get("top"), 0.0),
                    Number(data.get("width"), 0.0),
                    Number(data.get("height"), 0.0),
                    Number(data.get("originX"), 0.0),
                    Number(data.get("originY"), 0.0),
                )

            atlas_index = len(self.atlases)
            self.atlases.append(Atlas(name, width, height, pixels, icons))
            self._source_to_atlas[name] = atlas_index
            for icon_name in icons:
                self._icon_index.setdefault(icon_name, atlas_index)

        if not self.atlases:
            raise AtlasError("PSB have not decryptable RGBA8 image collections")

    def Find(self, source: str, name: str) -> tuple[int, Icon] | None:
        """查找图标切片。先按 source 匹配，找不到时再按图标名在其他图集中回退查找。

        :param source: PSB 图集源名
        :param name: 图标名
        :returns: (atlas_index, Icon)；找不到时返回 None
        """
        atlas_index = self._source_to_atlas.get(source)
        if atlas_index is not None:
            icon = self.atlases[atlas_index].icons.get(name)
            if icon is not None:
                return atlas_index, icon

        fallback = self._icon_index.get(name)
        if fallback is not None:
            return fallback, self.atlases[fallback].icons[name]

        return None
