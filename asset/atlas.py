from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

from .psb import PsbDocument, PsbResourceRef


class AtlasError(ValueError):
    """Raised when an atlas image or icon entry is invalid."""


@dataclass(frozen=True)
class Icon:
    """Icon attribute proctol"""
    left: float
    top: float
    width: float
    height: float
    origin_x: float
    origin_y: float


@dataclass
class Atlas:
    """Atlas attribute proctol"""
    name: str
    width: int
    height: int
    pixels: np.ndarray
    icons: dict[str, Icon]


def _number(value: Any, default: float = 0.0) -> float:
    """Read a PSB numeric field as float."""
    if isinstance(value, (int, float)):
        return float(value)
    return default


def _whole(value: Any, default: int = 0) -> int:
    """Read a PSB numeric field as int."""
    if isinstance(value, (int, float)):
        return int(value)
    return default


class AtlasCollection:
    """Save the RGBA8 atlas and slice indices according to the PSB source/icon structure."""

    def __init__(self, document: PsbDocument) -> None:
        """Create an empty collection and load the atlas sources.

        :param document: parsed PSB document
        """
        self.atlases: list[Atlas] = []
        self._source_to_atlas: dict[str, int] = {}
        self._icon_index: dict[str, int] = {}
        self._load(document)

    def _load(self, document: PsbDocument) -> None:
        """Load RGBA8 pixels and icon slices from the document sources.

        :param document: parsed PSB document
        :raises AtlasError: when no supported RGBA8 image collection exists
        """
        sources = document.root.get("source")
        if not isinstance(sources, dict) or not sources:
            raise AtlasError("PSB is the lack of image collections")

        for name, source in sources.items():
            # Check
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

            kind = texture.get("type")
            if not isinstance(kind, str) and isinstance(kind, int):
                kind = document.strings[0] if document.strings else str(kind)
            if kind not in ("RGBA8", "RGBA"):
                raise AtlasError(f"The atlas type of image collection '{name}' is not supported (Only RGBA8 is supported)")

            width = _whole(texture.get("width"), 0)
            height = _whole(texture.get("height"), 0)
            expected = width * height * 4
            if width <= 0 or height <= 0 or len(chunks[pixel.index]) < expected:
                raise AtlasError(f"Image collection '{name}' pixel length is not same as the size of the atlas")

            # Preprocess?
            pixels = (
                np.frombuffer(chunks[pixel.index][:expected], dtype=np.uint8)
                  .reshape(height, width, 4)
                  .copy()
            )
            if document.spec == "win":
                pixels = pixels[..., [2, 1, 0, 3]].copy()

            icons: dict[str, Icon] = {}
            for icon_name, data in (source.get("icon") or {}).items():
                if not isinstance(data, dict):
                    continue
                icons[icon_name] = Icon(
                    _number(data.get("left"), 0.0),
                    _number(data.get("top"), 0.0),
                    _number(data.get("width"), 0.0),
                    _number(data.get("height"), 0.0),
                    _number(data.get("originX"), 0.0),
                    _number(data.get("originY"), 0.0),
                )  # Perhaps exist problems here...

            atlas_index = len(self.atlases)
            self.atlases.append(Atlas(name, width, height, pixels, icons))
            self._source_to_atlas[name] = atlas_index
            for icon_name in icons:
                self._icon_index.setdefault(icon_name, atlas_index)

        if not self.atlases:
            raise AtlasError("PSB have not decryptable RGBA8 image collections")

    def find(self, source: str, name: str) -> tuple[int, Icon] | None:
        """
        Find the icon slice. First attempt to match the source, then fall back to other atlases by name.
        :param source: PSB source name
        :param name: Icon name
        :returns: (atlas index, Icon), or None if not found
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
