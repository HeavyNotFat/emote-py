from __future__ import annotations

import struct
import zlib
from bisect import bisect_right
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from itertools import repeat
from pathlib import Path
from tempfile import NamedTemporaryFile

from .psb import ExpectedHeaderLength, PsbError


__all__ = ["Compress", "Uncompress"]

# 在原名称表前插入目录；其首字节不可能是合法的 PSB 数组标签。
_MAGIC = b"\xFEemotePyPSB"
DIRECTORY = struct.Struct("<11sBIII")  # 标志、版本、原文件长度、CRC-32、记录数
RESOURCE = struct.Struct("<III")  # 原文件偏移、原长度、压缩长度
_MAX_PSB_SIZE = 512 * 1024 * 1024
_MAX_INDEX_COUNT = 1_000_000


@dataclass(frozen=True, slots=True)
class _Index:
    count: int
    width: int
    data: memoryview
    end: int

    def values(self) -> Iterator[int]:
        if self.width == 0:
            return repeat(0, self.count)
        return (
            int.from_bytes(self.data[pos:pos + self.width], "little")
            for pos in range(0, len(self.data), self.width)
        )


def _read_index(read: Callable[[int, int], memoryview], pos: int, limit: int) -> _Index:
    if pos >= limit:
        raise PsbError("missing PSB index")
    count_width = read(pos, pos + 1)[0] - 0x0C
    head_end = pos + 2 + count_width
    if not 1 <= count_width <= 8 or head_end > limit:
        raise PsbError("invalid or truncated PSB index header")
    head = read(pos + 1, head_end)
    count = int.from_bytes(head[:-1], "little")
    width = head[-1] - 0x0C
    end = head_end + count * width
    if not 0 <= width <= 8 or end > limit or count > _MAX_INDEX_COUNT:
        raise PsbError("invalid or truncated PSB index entries")
    return _Index(count, width, read(head_end, end), end)


def _resource_ranges(
    data: bytes,
    size: int,
    read: Callable[[int, int], memoryview],
) -> list[tuple[int, int]]:
    """验证基础明文布局，返回可替换的非重叠资源区间。"""
    if not data.startswith(b"PSB\0") or len(data) < 8:
        raise PsbError("expected a bare, unencrypted PSB stream")
    version, flags = struct.unpack_from("<HH", data, 4)
    if flags:
        raise PsbError("PSB resource compression only supports unencrypted files")
    head_len = ExpectedHeaderLength(version)
    if len(data) < head_len or size < head_len:
        raise PsbError("truncated PSB header")

    declared_len, names, strings, string_data, offsets, lengths, base, entries = struct.unpack_from("<8I", data, 8)
    if not declared_len == head_len == names < size:
        raise PsbError("unsupported or truncated PSB section layout")
    groups = [(offsets, lengths, base)]
    if version == 4:
        groups.append(struct.unpack_from("<3I", data, 44))

    # 用段边界约束每个索引，不假定对象表必须在字符串表前面。
    table_starts = {names, entries, strings, *(pos for group in groups for pos in group[:2])}
    if (len(table_starts) != 3 + 2 * len(groups)
            or not all(head_len <= pos < size for pos in table_starts)
            or not head_len <= string_data <= size
            or not all(head_len <= group[2] <= size for group in groups)):
        raise PsbError("invalid PSB section offsets")
    boundaries = sorted({*table_starts, string_data, size, *(group[2] for group in groups)})
    next_boundary = dict(zip(boundaries, boundaries[1:]))

    pos = names
    names_limit = next_boundary[names]
    for _ in range(3):
        name_index = _read_index(read, pos, names_limit)
        pos = name_index.end
    if read(entries, entries + 1)[0] != 0x21:
        raise PsbError("expected an unencrypted PSB root object")
    entries_limit = next_boundary[entries]
    root_names = _read_index(read, entries + 1, entries_limit)
    root_values = _read_index(read, root_names.end, entries_limit)
    if (root_names.count != root_values.count
            or max(root_names.values(), default=-1) >= name_index.count
            or root_values.count and root_values.end + max(root_values.values()) >= entries_limit):
        raise PsbError("invalid PSB root indexes")

    string_index = _read_index(read, strings, next_boundary[strings])
    if string_index.count:
        last_string = string_data + max(string_index.values())
        string_limit = string_data if string_data in table_starts else next_boundary.get(string_data, size)
        if last_string >= string_limit or 0 not in read(last_string, string_limit):
            raise PsbError("invalid or truncated PSB strings")

    ranges: list[tuple[int, int]] = []
    for offsets, lengths, base in groups:
        index = _read_index(read, offsets, next_boundary[offsets])
        sizes = _read_index(read, lengths, next_boundary[lengths])
        if index.count != sizes.count:
            raise PsbError("PSB chunk offset and length counts differ")
        limit = base if base in table_starts else next_boundary.get(base, size)
        for offset, length in zip(index.values(), sizes.values()):
            start = base + offset
            end = start + length
            if end > limit:
                raise PsbError("PSB resource exceeds its declared data section")
            if length:
                ranges.append((start, end))

    merged: list[tuple[int, int]] = []
    for start, end in sorted(ranges):
        # 共享底层字节的引用只压缩一次，避免改变索引和原文件布局。
        if merged and start < merged[-1][1]:
            merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
        else:
            merged.append((start, end))
    return merged


def _pack_resources(data: bytes, level: int) -> bytes:
    view = memoryview(data)
    ranges = _resource_ranges(data, len(data), lambda start, end: view[start:end])
    records: list[bytes] = []
    body: list[bytes | memoryview] = []
    head_len = struct.unpack_from("<I", data, 8)[0]
    cursor = head_len
    saving = 0
    for start, end in ranges:
        if level == 0 or end - start <= RESOURCE.size:
            continue
        packed = zlib.compress(view[start:end], level)
        gain = end - start - len(packed) - RESOURCE.size
        if gain > 0:
            records.append(RESOURCE.pack(start, end - start, len(packed)))
            body.extend((view[cursor:start], packed))
            cursor = end
            saving += gain
    if saving <= DIRECTORY.size:
        return data
    directory = DIRECTORY.pack(_MAGIC, 1, len(data), zlib.crc32(data), len(records))
    return b"".join([view[:head_len], directory, *records, *body, view[cursor:]])


def RestorePsbResources(data: bytes) -> bytes:
    """恢复本项目的资源压缩扩展；其他字节流原样返回。

    :param data: 待检查的字节流
    :returns: 恢复后的明文 PSB 字节；未识别到该扩展时返回原始字节
    :raises PsbError: 扩展版本不受支持，或资源目录、内容或校验和无效
    """
    if len(data) < 8 or not data.startswith(b"PSB\0"):
        return data
    version, flags = struct.unpack_from("<HH", data, 4)
    if flags or version not in (2, 3, 4):
        return data
    head_len = ExpectedHeaderLength(version)
    if not data.startswith(_MAGIC, head_len):
        return data

    directory_end = head_len + DIRECTORY.size
    if directory_end > len(data):
        raise PsbError("truncated emote-py PSB resource directory")
    _, format_version, size, checksum, count = DIRECTORY.unpack_from(data, head_len)
    if format_version != 1:
        raise PsbError(f"unsupported emote-py PSB resource format version {format_version}")
    if not len(data) < size <= _MAX_PSB_SIZE:
        raise PsbError("invalid emote-py PSB original size (maximum 512 MiB)")
    body_start = directory_end + count * RESOURCE.size
    if not 0 < count <= 2 * _MAX_INDEX_COUNT or body_start > len(data):
        raise PsbError("invalid or truncated emote-py PSB resource entries")

    view = memoryview(data)
    original, physical = head_len, body_start
    plain = [(0, head_len, 0)]
    packed: list[tuple[int, int, int, int]] = []
    for start, raw_len, packed_len in RESOURCE.iter_unpack(view[directory_end:body_start]):
        end = start + raw_len
        if not original <= start < end <= size or not 0 < packed_len < raw_len:
            raise PsbError("invalid emote-py PSB resource interval or length")
        packed_start = physical + start - original
        packed_end = packed_start + packed_len
        if packed_end > len(data):
            raise PsbError("truncated emote-py PSB resource data")
        if original < start:
            plain.append((original, start, physical))
        packed.append((start, end, packed_start, packed_end))
        original, physical = end, packed_end
    if len(data) - physical != size - original:
        raise PsbError("emote-py PSB length does not match its resource directory")
    if original < size:
        plain.append((original, size, physical))

    starts = [start for start, _, _ in plain]

    def read(start: int, end: int) -> memoryview:
        if start == end:
            return view[:0]
        base, limit, physical = plain[bisect_right(starts, start) - 1]
        if end > limit:
            raise PsbError("emote-py PSB resource data overlaps PSB metadata")
        return view[physical + start - base:physical + end - base]

    allowed = set(_resource_ranges(data, size, read))
    if any((start, end) not in allowed for start, end, _, _ in packed):
        raise PsbError("emote-py PSB directory references bytes outside a declared resource")

    parts: list[bytes | memoryview] = [view[:head_len]]
    physical = body_start
    for start, end, packed_start, packed_end in packed:
        parts.append(view[physical:packed_start])
        decoder = zlib.decompressobj()
        try:
            chunk = decoder.decompress(view[packed_start:packed_end], end - start + 1)
        except zlib.error as exc:
            raise PsbError("invalid emote-py PSB compressed resource") from exc
        if len(chunk) != end - start or not decoder.eof or decoder.unused_data or decoder.unconsumed_tail:
            raise PsbError("emote-py PSB resource length or stream boundary mismatch")
        parts.append(chunk)
        physical = packed_end
    parts.append(view[physical:])
    restored = b"".join(parts)
    if zlib.crc32(restored) != checksum:
        raise PsbError("emote-py PSB checksum mismatch")
    return restored


def _source_and_target(source: str | Path, destination: str | Path) -> tuple[bytes, Path]:
    path, target = Path(source), Path(destination)
    same = path.resolve() == target.resolve()
    if not same:
        try:
            same = path.samefile(target)
        except FileNotFoundError:
            pass
    if same:
        raise PsbError("source and destination must be different files")
    if path.stat().st_size > _MAX_PSB_SIZE:
        raise PsbError("PSB resource tools support files up to 512 MiB")
    data = path.read_bytes()
    if len(data) > _MAX_PSB_SIZE:
        raise PsbError("PSB resource tools support files up to 512 MiB")
    return data, target


def _write_psb(target: Path, data: bytes) -> Path:
    temporary = None
    try:
        with NamedTemporaryFile(dir=target.parent, prefix=".emote-py-", suffix=".tmp", delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(data)
        temporary.replace(target)
        temporary = None
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return target


def Compress(source: str | Path, destination: str | Path, *, level: int = 9) -> Path:
    """无损压缩明文 PSB v2/v3/v4 的资源块，不创建外层归档。

    新格式保留 PSB 签名，仅由支持该扩展的读取器直接打开。已压缩文件或无
    净收益的文件按原字节写出。最大文件体积为 512 MiB。

    :param source: 输入 PSB 文件路径
    :param destination: 与输入不同的输出文件路径
    :param level: zlib 压缩级别，取值为 0 至 9
    :returns: 输出文件路径
    :raises ValueError: 压缩级别无效
    :raises PsbError: 文件不受支持、损坏或与输出为同一文件
    :raises OSError: 文件操作失败
    """
    if type(level) is not int or not 0 <= level <= 9:
        raise ValueError("compression level must be an integer from 0 to 9")
    data, target = _source_and_target(source, destination)
    packed = _pack_resources(data, level) if RestorePsbResources(data) is data else data
    return _write_psb(target, packed)


def Uncompress(source: str | Path, destination: str | Path) -> Path:
    """逐字节恢复资源压缩前的 PSB；普通明文 PSB 按原字节写出。

    :param source: 输入 PSB 文件路径
    :param destination: 与输入不同的输出文件路径
    :returns: 输出文件路径
    :raises PsbError: 文件不受支持、损坏或与输出为同一文件
    :raises OSError: 文件操作失败
    """
    data, target = _source_and_target(source, destination)
    restored = RestorePsbResources(data)
    if restored is data:
        view = memoryview(data)
        _resource_ranges(data, len(data), lambda start, end: view[start:end])
    return _write_psb(target, restored)
