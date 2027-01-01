from __future__ import annotations

import struct
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

from .psb import PsbError, PsbObjType, PsbReader, _header_checksum


_ARRAY_BASE = 0x0C
_COMPRESS = "compress"
_Buffer = bytes | bytearray | memoryview


@dataclass(slots=True)
class _Parts:
    size: int
    parts: list[_Part]

    def __len__(self) -> int:
        return self.size

    def __iter__(self) -> Iterator[_Buffer]:
        for part in self.parts:
            if isinstance(part, _Parts):
                yield from part
            else:
                yield part


_Part = _Buffer | _Parts


def _check_size(size: int, limit: int) -> int:
    if size > limit:
        raise PsbError(f"rewritten PSB exceeds size limit of {limit} bytes")
    return size


def _uint_width(value: int) -> int:
    return max(1, (value.bit_length() + 7) // 8)


def _emit_index(values: list[int], limit: int) -> bytearray:
    count_width = _uint_width(len(values))
    width = _uint_width(max(values, default=0))
    _check_size(2 + count_width + len(values) * width, limit)
    result = bytearray((_ARRAY_BASE + count_width,))
    result.extend(len(values).to_bytes(count_width, "little"))
    result.append(_ARRAY_BASE + width)
    if width == 1:
        result.extend(values)
    else:
        for value in values:
            result.extend(value.to_bytes(width, "little"))
    return result


def _array_end(data: memoryview, pos: int, count: int) -> int:
    width_pos = pos + 1 + data[pos] - _ARRAY_BASE
    return width_pos + 1 + count * (data[width_pos] - _ARRAY_BASE)


def _name_trie(names: list[str], limit: int) -> _Parts:
    children: list[dict[int, int]] = [{}]
    for name_id, name in enumerate(names):
        node = 0
        for code in name.encode("utf-8"):
            if not code:
                raise PsbError("PSB name contains a zero byte")
            child = children[node].get(code)
            if child is None:
                child = children[node][code] = len(children)
                _check_size(2 * (child + 1) + len(names), limit)
                children.append({})
            node = child
        if 0 in children[node]:
            raise PsbError("duplicate PSB name")
        children[node][0] = name_id

    bases = [0]
    parents = [0]
    terminals = [0] * len(names)
    pending = [(0, 0)]
    while pending:
        node, slot = pending.pop()
        codes = sorted(children[node])
        if not codes:
            continue

        # 每组子节点使用未占用的区间；零字节的叶子直接保存名称 ID。
        base = bases[slot] = max(1, len(parents) - codes[0])
        end = base + codes[-1] + 1
        _check_size(2 * end + len(names), limit)
        growth = end - len(parents)
        bases.extend([0] * growth)
        parents.extend([0] * growth)
        for code in codes:
            child_slot = base + code
            parents[child_slot] = slot
            child = children[node][code]
            if code:
                pending.append((child, child_slot))
            else:
                bases[child_slot] = child
                terminals[child] = child_slot

    parts: list[_Part] = [_emit_index(values, limit) for values in (bases, parents, terminals)]
    return _Parts(_check_size(sum(map(len, parts)), limit), parts)


class PsbRewrite:
    def __init__(self, data: bytes) -> None:
        """读取调用方已校验的明文 PSB。

        :param data: 裸 PSB 字节
        """
        reader = self._reader = PsbReader(data)
        header = self._header = reader.header = reader._read_header()
        reader._load_tables()
        root, self._root_end = reader._unpack(header.offset_entries)
        if not isinstance(root, dict):
            raise PsbError("PSB root is not an object")
        self.root: dict[str, Any] = root
        self.chunks = self._chunk_views(header.offset_chunk_data, reader.chunk_offsets, reader.chunk_lengths)
        self.extra_chunks = self._chunk_views(
            header.offset_extra_chunk_data, reader.extra_chunk_offsets, reader.extra_chunk_lengths,
        )

    def _chunk_views(self, base: int, offsets: list[int], lengths: list[int]) -> tuple[memoryview, ...]:
        if len(offsets) != len(lengths):
            raise PsbError("PSB chunk offset and length counts differ")
        result = []
        data = self._reader.data
        for offset, length in zip(offsets, lengths):
            start = base + offset
            end = start + length
            if end > len(data):
                raise PsbError("PSB chunk exceeds file size")
            result.append(data[start:end])
        return tuple(result)

    def _strings(self, wanted: set[str], limit: int) -> tuple[_Buffer, _Parts, dict[str, bytes]]:
        reader = self._reader
        start = self._header.offset_strings_data
        offsets = reader.string_offsets.copy()
        end = start
        if offsets:
            terminator = reader._raw.find(b"\0", start + max(offsets))
            if terminator < 0:
                raise PsbError("unterminated PSB string table")
            end = terminator + 1

        size = end - start
        parts: list[_Part] = [reader.data[start:end]]
        pending = wanted.copy()
        indexes: dict[str, int] = {}
        for index in range(len(offsets)):
            if not pending:
                break
            value = reader._read_string(index)
            if value in pending:
                indexes[value] = index
                pending.remove(value)
        for value in sorted(pending):
            if "\0" in value:
                raise PsbError("PSB string contains a zero byte")
            payload = value.encode("utf-8") + b"\0"
            indexes[value] = len(offsets)
            offsets.append(size)
            size = _check_size(size + len(payload), limit)
            parts.append(payload)

        def reference(index: int) -> bytes:
            width = _uint_width(index)
            if width > 4:
                raise PsbError("PSB string index exceeds four bytes")
            return bytes((PsbObjType.STRING_N1 + width - 1,)) + index.to_bytes(width, "little")

        return _emit_index(offsets, limit), _Parts(size, parts), {
            value: reference(index) for value, index in indexes.items()
        }

    def _entries(
        self, flags: dict[int, str | None], compress_id: int, refs: dict[str, bytes], limit: int,
    ) -> _Part:
        reader = self._reader
        data = reader.data
        missing = set(flags)

        def visit(pos: int, value: Any) -> tuple[_Part | None, int]:
            tag = data[pos]
            names = None
            index_pos = pos + 1
            if tag == PsbObjType.OBJECTS:
                names, index_pos = reader._read_array(index_pos)
            elif tag != PsbObjType.LIST:
                if PsbObjType.ARRAY_N1 <= tag <= PsbObjType.ARRAY_N8:
                    return None, _array_end(data, pos, len(value))
                return None, reader._unpack(pos)[1]

            offsets, base = reader._read_array(index_pos)
            end = base
            editing = names is not None and id(value) in flags
            flag = flags.get(id(value)) if editing else None
            if editing:
                missing.discard(id(value))
            visible = {} if names is None or len(value) == len(names) else {
                reader.names[name]: i for i, name in enumerate(names)
            }
            entries: list[tuple[int, _Part | None, int, int]] = []
            changed = found = False
            for i, offset in enumerate(offsets):
                child_pos = base + offset
                name = names[i] if names is not None else -1
                key = reader.names[name] if names is not None else ""
                if visible.get(key, i) == i:
                    child_value = value[key] if names is not None else value[i]
                    replacement, child_end = visit(child_pos, child_value)
                else:
                    child_value, child_end = reader._unpack(child_pos)
                    replacement = None
                end = max(end, child_end)
                if editing and key == _COMPRESS:
                    found = True
                    if flag is None:
                        changed = True
                        continue
                    if flag != child_value:
                        replacement = refs[flag]
                changed |= replacement is not None
                entries.append((name, replacement, child_pos, child_end))

            if editing and not found and flag is not None:
                entries.append((compress_id, refs[flag], 0, 0))
                changed = True
            if not changed and (names is None or names == sorted(names)):
                return None, end
            if names is not None:
                entries.sort(key=lambda entry: entry[0])

            # 只移动原始值的字节范围；共享的未修改条目保留相同偏移。
            parts: list[_Part] = []
            offsets = []
            shared: dict[int, int] = {}
            size = 0
            for _, part, start, stop in entries:
                if part is None:
                    if start in shared:
                        offsets.append(shared[start])
                        continue
                    shared[start] = size
                    part = data[start:stop]
                offsets.append(size)
                size = _check_size(size + len(part), limit)
                parts.append(part)

            prefix: list[_Part] = [bytes((tag,))]
            if names is not None:
                prefix.append(_emit_index([name for name, _, _, _ in entries], limit))
            prefix.append(_emit_index(offsets, limit))
            size = _check_size(size + sum(map(len, prefix)), limit)
            return _Parts(size, prefix + parts), end

        start = self._header.offset_entries
        if not flags:
            return data[start:self._root_end]
        result, end = visit(start, self.root)
        if missing:
            raise PsbError("PSB compression flag target is not an object in the original tree")
        return data[start:end] if result is None else result

    def _resources(
        self, is_extra: bool, replacements: dict[tuple[bool, int], bytes], limit: int,
    ) -> tuple[_Buffer, _Buffer, _Parts]:
        chunks = self.extra_chunks if is_extra else self.chunks
        original = self._reader.extra_chunk_offsets if is_extra else self._reader.chunk_offsets
        shared: dict[tuple[int, int], int] = {}
        offsets: list[int] = []
        lengths: list[int] = []
        parts: list[_Part] = []
        size = 0
        for index, chunk in enumerate(chunks):
            replacement = replacements.get((is_extra, index))
            payload = chunk if replacement is None else replacement
            length = len(payload)
            lengths.append(length)
            if replacement is None:
                key = original[index], length
                if key in shared:
                    offsets.append(shared[key])
                    continue
                shared[key] = size
            offsets.append(size)
            size = _check_size(size + length, limit)
            if length:
                parts.append(payload)
        return _emit_index(offsets, limit), _emit_index(lengths, limit), _Parts(size, parts)

    def build(
        self, flags: dict[int, str | None], replacements: dict[tuple[bool, int], bytes], *, max_size: int,
    ) -> bytes:
        """写出带有新纹理标志和资源字节的标准 PSB。

        :param flags: 原纹理字典的 ID 到 compress 字符串的映射，None 表示移除
        :param replacements: (是否额外资源, 索引) 到资源字节的映射
        :param max_size: 输出字节上限
        :returns: 保留原资源索引的明文 PSB
        """
        limit = min(max_size, 0xFFFFFFFF)
        reader = self._reader
        header = self._header
        if not flags and not replacements:
            _check_size(len(reader.data), limit)
            return reader._raw
        for is_extra, index in replacements:
            if not 0 <= index < len(self.extra_chunks if is_extra else self.chunks):
                raise PsbError(f"PSB resource replacement index out of range: {index}")

        position = _check_size(header.length, limit)
        sections: list[_Part] = []

        def append(part: _Part) -> int:
            nonlocal position
            start = position
            position = _check_size(position + len(part), limit)
            sections.append(part)
            return start

        wanted = {value for value in flags.values() if value is not None}
        if _COMPRESS in reader.names:
            compress_id = reader.names.index(_COMPRESS)
        else:
            compress_id = len(reader.names)
        if wanted and compress_id == len(reader.names):
            names = append(_name_trie([*reader.names, _COMPRESS], limit))
        else:
            end = header.offset_names
            for table in (reader.charset, reader.names_data, reader.name_indexes):
                end = _array_end(reader.data, end, len(table))
            names = append(reader.data[header.offset_names:end])

        string_index, string_pool, refs = self._strings(wanted, limit)
        entries = append(self._entries(flags, compress_id, refs, limit))
        strings = append(string_index)
        string_data = append(string_pool)
        extra = tuple(map(append, self._resources(True, replacements, limit))) if header.version == 4 else ()
        chunks = tuple(map(append, self._resources(False, replacements, limit)))

        encoded = bytearray(header.length)
        struct.pack_into(
            "<4sHH8I", encoded, 0, b"PSB\0", header.version, 0,
            header.length, names, strings, string_data, *chunks, entries,
        )
        if extra:
            struct.pack_into("<3I", encoded, 44, *extra)
        if header.version >= 3:
            struct.pack_into("<I", encoded, 40, _header_checksum(encoded, header.version))
        return b"".join(_Parts(position, [encoded, *sections]))
