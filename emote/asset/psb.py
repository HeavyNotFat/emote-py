from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass
from enum import IntEnum
from pathlib import Path
from typing import Any


class PsbError(ValueError):
    """PSB 数据流或文件头无效时抛出。"""
    pass


class PsbResourceRef:
    """对 PSB 资源块的引用。"""
    __slots__ = ("index", "is_extra")

    def __init__(self, index: int, is_extra: bool = False) -> None:
        """保存资源块索引。

        :param index: 块索引
        :param is_extra: 是否属于额外块表
        """
        self.index = index
        self.is_extra = is_extra

    def __repr__(self) -> str:
        """返回资源引用的调试表示。"""
        return f"PsbResourceRef(index={self.index}, is_extra={self.is_extra})"


class PsbObjType(IntEnum):
    """PSB 紧凑对象格式的类型标签。"""
    NONE = 0x00
    NULL = 0x01
    FALSE = 0x02
    TRUE = 0x03
    NUMBER_N0 = 0x04
    NUMBER_N1 = 0x05
    NUMBER_N8 = 0x0C
    ARRAY_N1 = 0x0D
    ARRAY_N8 = 0x14
    STRING_N1 = 0x15
    STRING_N4 = 0x18
    RESOURCE_N1 = 0x19
    RESOURCE_N4 = 0x1C
    FLOAT0 = 0x1D
    FLOAT = 0x1E
    DOUBLE = 0x1F
    LIST = 0x20
    OBJECTS = 0x21
    EXTRA_CHUNK_N1 = 0x22
    EXTRA_CHUNK_N4 = 0x25


@dataclass(frozen=True)
class PsbHeader:
    """规范化后的 PSB 文件头偏移与校验和。"""
    version: int
    header_encrypt: int
    header_length: int
    offset_names: int
    offset_strings: int
    offset_strings_data: int
    offset_chunk_offsets: int
    offset_chunk_lengths: int
    offset_chunk_data: int
    offset_entries: int
    checksum: int = 0
    offset_extra_chunk_offsets: int = 0
    offset_extra_chunk_lengths: int = 0
    offset_extra_chunk_data: int = 0

    @property
    def length(self) -> int:
        """返回当前 PSB 版本序列化后的文件头长度。"""
        return 40 if self.version == 2 else 44 if self.version == 3 else 56


@dataclass(frozen=True)
class PsbDocument:
    """已解析的 PSB 文档，包含根对象、表和块数据。"""
    root: dict[str, Any]
    chunks: tuple[bytes, ...]
    extra_chunks: tuple[bytes, ...]
    strings: tuple[str, ...]
    header: PsbHeader
    spec: str | None
    type: str | None


def ExpectedHeaderLength(version: int) -> int:
    """返回指定 PSB 版本的固定文件头长度。

    :param version: PSB 版本
    :returns: 文件头字节数
    :raises PsbError: 版本不是 2、3、4 时抛出
    """
    if version not in (2, 3, 4): raise PsbError(f"unsupported PSB version {version}")
    return 40 if version == 2 else 44 if version == 3 else 56


def _header_checksum(data: bytes | bytearray, version: int) -> int:
    """计算文件头固定字段的 Adler-32 校验和。

    :param data: 规范化 PSB 字节
    :param version: PSB 版本
    :returns: 32 位无符号校验和
    """
    checksum = zlib.adler32(data[8:40])

    # 版本 4 还会校验第 44..56 字节的三个额外块偏移。
    if version >= 4: checksum = zlib.adler32(data[44:56], checksum)
    return checksum & 0xFFFFFFFF


class StreamCipher:
    """PSB 加密使用的 XorShift128 流密码。"""
    KEY1 = 123456789
    KEY2 = 362436069
    KEY3 = 521288629
    MASK = 0xFFFFFFFF

    def __init__(self, key: int) -> None:
        """用 32 位密钥初始化 XorShift128 流密码。

        :param key: PSB 加密密钥
        """
        self.key1 = self.KEY1
        self.key2 = self.KEY2
        self.key3 = self.KEY3
        self.key4 = key & self.MASK
        self.current_key = 0

    def encode(self, data: bytes) -> bytes:
        """使用当前流状态加密或解密一段字节。

        :param data: 输入字节
        :returns: 异或后的字节
        """
        output = bytearray(data)
        for index in range(len(output)):
            if self.current_key == 0:
                # 当前密钥字用完时重新填充四字 XorShift128 状态。
                a = (self.key1 ^ (self.key1 << 11)) & self.MASK
                b = self.key4
                c = (a ^ b ^ ((a ^ (b >> 11)) >> 8)) & self.MASK
                self.key1, self.key2, self.key3, self.key4 = self.key2, self.key3, b, c
                self.current_key = c

            # 每个输入字节使用当前小端密钥字的一个字节。
            output[index] ^= self.current_key & 0xFF
            self.current_key >>= 8
        return bytes(output)


def _recover_header_key(data: bytes) -> int:
    """根据已知明文从 v3/v4 加密文件头恢复密钥。

    :param data: 原始加密 PSB 字节
    :returns: 恢复出的 32 位密钥
    :raises PsbError: 不支持自动恢复时抛出
    """
    version, encrypted = struct.unpack_from("<HH", data, 4)
    if version not in (3, 4) or encrypted == 0:
        raise PsbError("encrypted PSB v3/v4 header required for automatic key recovery")

    # 固定字段后的第一个双字是已知的文件头长度。
    known_plaintext = ExpectedHeaderLength(version)
    encrypted_word = struct.unpack_from("<I", data, 8)[0]
    first_stream_word = encrypted_word ^ known_plaintext

    # 反推第一次 XorShift128 输出以恢复 key4。
    a = (StreamCipher.KEY1 ^ (StreamCipher.KEY1 << 11)) & 0xFFFFFFFF
    transformed = first_stream_word ^ a ^ (a >> 8)
    return (transformed ^ (transformed >> 19)) & 0xFFFFFFFF


def _validate_header(data: bytes, version: int) -> None:
    """校验规范化 PSB 文件头的偏移、顺序和校验和。

    :param data: 规范化 PSB 字节
    :param version: PSB 版本
    :raises PsbError: 文件头无效时抛出
    """
    length = ExpectedHeaderLength(version)
    if len(data) < length:
        raise PsbError("truncated PSB header")
    values = struct.unpack_from("<8I", data, 8)
    header_length, names, strings, strings_data, chunk_offsets, chunk_lengths, chunk_data, entries = values
    required = (header_length, names, strings, strings_data, chunk_offsets, chunk_lengths, chunk_data, entries)

    if header_length != length or names != length:
        raise PsbError("PSB header has invalid fixed offsets")

    if any(offset < length or offset > len(data) for offset in required):
        raise PsbError("PSB header contains out-of-range offsets")

    if not entries <= strings <= strings_data <= chunk_offsets <= chunk_lengths <= chunk_data:
        raise PsbError("PSB header offsets are inconsistent")

    if version >= 3 and struct.unpack_from("<I", data, 40)[0] != _header_checksum(data, version):
        raise PsbError("PSB header checksum mismatch")


def _body_is_encrypted(data: bytes, version: int) -> bool:
    """根据起始标签判断 PSB 正文是否仍处于加密状态。

    :param data: 规范化 PSB 字节
    :param version: PSB 版本
    :returns: 正文看起来仍加密时返回 True
    """
    position = ExpectedHeaderLength(version)
    if position >= len(data):
        return True

    # 未压缩正文以一个紧凑数组标签开始，后面紧跟另一个标签。
    array_type = data[position]
    if PsbObjType.ARRAY_N1 <= array_type <= PsbObjType.ARRAY_N8:
        entry_pos = position + 1 + (array_type - 0x0C)
        if entry_pos < len(data) and 0x0C <= data[entry_pos] <= 0x14: return False
    return True


def DecryptPsb(data: bytes, key: int | None = None) -> bytes:
    """解密 PSB 文件头和正文并返回规范化 PSB 字节。

    :param data: 已解包的 PSB 字节
    :param key: 可选密钥；省略时会恢复 v3/v4 文件头密钥
    :returns: 解密后的 PSB 字节
    :raises PsbError: 数据流无效或缺少正文密钥时抛出
    """
    if len(data) < 16 or data[:4] != b"PSB\0": raise PsbError("expected an unwrapped PSB stream")

    version, encrypted = struct.unpack_from("<HH", data, 4)
    length = ExpectedHeaderLength(version)
    canonical = bytearray(data)
    cipher: StreamCipher | None = None

    # 文件头加密覆盖第 8..header_length 字节，并把第 6..8 字节清零。
    if encrypted:
        if key is None: key = _recover_header_key(data)
        cipher = StreamCipher(key)
        canonical[8:length] = cipher.encode(bytes(canonical[8:length]))
        canonical[6:8] = b"\0\0"

    # 使用文件头偏移处理正文前先做校验。
    _validate_header(bytes(canonical), version)

    # 正文沿用文件头之后的流状态；索引表位于 offset_chunk_offsets 之前。
    if _body_is_encrypted(bytes(canonical), version):
        if key is None: raise PsbError("encrypted PSB body requires an explicit key")
        cipher = cipher or StreamCipher(key)
        offset_chunk_offsets = struct.unpack_from("<I", canonical, 24)[0]
        canonical[length:offset_chunk_offsets] = cipher.encode(bytes(canonical[length:offset_chunk_offsets]))
        if _body_is_encrypted(bytes(canonical), version): raise PsbError("PSB body remained encrypted after decryption")

    # 规范化加密标志，并为规范化结果重新计算校验和。
    canonical[6:8] = b"\0\0"
    if version >= 3:
        struct.pack_into("<I", canonical, 40, _header_checksum(canonical, version))

    _validate_header(bytes(canonical), version)
    return bytes(canonical)


def UnwrapPsb(data: bytes) -> bytes:
    """移除外壳及 emote-py 资源压缩，返回原始 PSB 字节。

    :param data: 裸 PSB、emote-py 资源压缩或受支持的容器字节
    :returns: 以 PSB 签名开头的 PSB 字节
    :raises PsbError: 外壳不受支持或损坏时抛出
    """
    from .compression import RestorePsbResources

    if data.startswith(b"PSB\0"):
        return RestorePsbResources(data)

    # 标准 LZ4 帧魔数。
    if data.startswith(b"\x04\x22\x4D\x18"):
        try: import lz4.frame
        except ImportError as exc: raise PsbError("LZ4-compressed PSB requires: pip install lz4") from exc
        try: pure = lz4.frame.decompress(data)
        except RuntimeError as exc: raise PsbError(f"invalid LZ4 frame: {exc}") from exc

    # PSZ：16 字节外壳头后接 zlib 流。
    elif data.startswith(b"PSZ\0"):
        if len(data) < 16: raise PsbError("truncated PSZ shell")
        zipped_len, original_len, _ = struct.unpack_from("<III", data, 4)
        if len(data) != 16 + zipped_len: raise PsbError("PSZ size mismatch")
        try: pure = zlib.decompress(data[16:16 + zipped_len])
        except zlib.error as exc: raise PsbError(f"invalid PSZ zlib stream: {exc}") from exc
        if len(pure) != original_len: raise PsbError("PSZ decompressed size mismatch")

    # MDF：先尝试从第 8 字节读取 zlib 流，失败后从第 10 字节读取原始 deflate。
    elif data[:3].lower() == b"mdf":
        if len(data) < 10: raise PsbError("truncated MDF shell")
        try:
            pure = zlib.decompress(data[8:])
        except zlib.error:
            try:
                pure = zlib.decompress(data[10:], -zlib.MAX_WBITS)
            except zlib.error as exc: raise PsbError(f"invalid MDF zlib stream: {exc}") from exc
    else:
        raise PsbError(f"unsupported PSB wrapper signature: {data[:8].hex(' ')}")

    if not pure.startswith(b"PSB\0"):
        raise PsbError("decompressed payload is not a PSB stream")
    return RestorePsbResources(pure)


class PsbReader:
    """未加密 PSB 字节流的读取器。"""
    def __init__(self, data: bytes) -> None:
        """为未加密的 PSB 字节缓冲创建读取器。

        :param data: PSB 字节
        """
        # 保留可复用的 memoryview 用于切片，并保留原始字节用于字符串搜索。
        self.data = memoryview(data)
        self._raw = data
        self.header: PsbHeader | None = None

        # 由 _load_tables() 填充的名称前缀树表。
        self.charset: list[int] = []
        self.names_data: list[int] = []
        self.name_indexes: list[int] = []
        self.names: list[str] = []

        # 字符串表偏移和缓存。
        self.string_offsets: list[int] = []
        self._string_cache: dict[int, str] = {}

        # 块索引数组；_chunks() 会把它们转换为字节缓冲。
        self.chunk_offsets: list[int] = []
        self.chunk_lengths: list[int] = []
        self.extra_chunk_offsets: list[int] = []
        self.extra_chunk_lengths: list[int] = []

    def Parse(self) -> PsbDocument:
        """解析文件头、索引表、根对象和块数据。

        :returns: 已解析的 PSB 文档
        :raises PsbError: 数据流格式错误时抛出
        """
        self.header = self._read_header()
        self._load_tables()

        # 根对象位于 offset_entries，必须解析为字典。
        root, _ = self._unpack(self.header.offset_entries)
        if not isinstance(root, dict): raise PsbError("PSB root is not an object")

        # 块的偏移相对各自表基址；字符串使用自己的偏移。
        header = self.header
        chunks = self._chunks(header.offset_chunk_data, self.chunk_offsets, self.chunk_lengths)
        extra_chunks = self._chunks(header.offset_extra_chunk_data, self.extra_chunk_offsets, self.extra_chunk_lengths)
        strings = tuple(self._read_string(i) for i in range(len(self.string_offsets)))
        spec = root.get("spec")

        return PsbDocument(
            root=root,
            chunks=chunks,
            extra_chunks=extra_chunks,
            strings=strings,
            header=header,
            spec=spec if isinstance(spec, str) else None,
            type=root.get("id") if isinstance(root.get("id"), str) else None,
        )

    def _read_header(self) -> PsbHeader:
        """读取并校验规范化 PSB 文件头。"""
        data = self.data
        if len(data) < 40 or bytes(data[:4]) != b"PSB\0": raise PsbError("expected an unwrapped PSB stream")

        # 布局：4 字节魔数、两个 uint16 字段，随后从第 8 字节开始是八个 uint32 偏移。
        version, encrypted = struct.unpack_from("<HH", data, 4)
        if version not in (2, 3, 4): raise PsbError(f"unsupported PSB version {version}")

        if encrypted: raise PsbError("PSB header is still encrypted")

        length = ExpectedHeaderLength(version)
        if len(data) < length: raise PsbError("truncated PSB header")
        values = struct.unpack_from("<8I", data, 8)

        # v3 在第 40 字节增加校验和；v4 在第 44 字节增加三个额外块字段。
        checksum = struct.unpack_from("<I", data, 40)[0] if version >= 3 else 0
        extra = struct.unpack_from("<3I", data, 44) if version >= 4 else (0, 0, 0)

        header = PsbHeader(
            version=version,
            header_encrypt=encrypted,
            header_length=values[0],
            offset_names=values[1],
            offset_strings=values[2],
            offset_strings_data=values[3],
            offset_chunk_offsets=values[4],
            offset_chunk_lengths=values[5],
            offset_chunk_data=values[6],
            offset_entries=values[7],
            checksum=checksum,
            offset_extra_chunk_offsets=extra[0],
            offset_extra_chunk_lengths=extra[1],
            offset_extra_chunk_data=extra[2],
        )

        for offset in values:
            if offset < length or offset > len(data):
                raise PsbError("PSB header contains out-of-range offsets")

        return header

    def _load_tables(self) -> None:
        """根据文件头偏移读取名称表、字符串表和块索引。"""
        assert self.header is not None
        pos = self.header.offset_names

        # 字符集和名称前缀树节点是连续的紧凑数组。
        self.charset, pos = self._read_array(pos)
        self.names_data, pos = self._read_array(pos)
        self.name_indexes, _ = self._read_array(pos)
        self.names = self._decode_names()

        # 字符串表和块表由各自的文件头偏移引用。
        self.string_offsets, _ = self._read_array(self.header.offset_strings)
        self.chunk_offsets, _ = self._read_array(self.header.offset_chunk_offsets)
        self.chunk_lengths, _ = self._read_array(self.header.offset_chunk_lengths)

        # v4 增加一份并行的额外块表。
        if self.header.version >= 4:
            self.extra_chunk_offsets, _ = self._read_array(self.header.offset_extra_chunk_offsets)
            self.extra_chunk_lengths, _ = self._read_array(self.header.offset_extra_chunk_lengths)

    def _read_array(self, pos: int) -> tuple[list[int], int]:
        """读取紧凑整数数组。

        :param pos: 数组类型字节的文件偏移
        :returns: (数组值, 下一个位置的偏移)
        :raises PsbError: 数组编码无效时抛出
        """
        type_byte = self._byte(pos)
        if not PsbObjType.ARRAY_N1 <= type_byte <= PsbObjType.ARRAY_N8:
            raise PsbError(f"expected PSB array at 0x{pos:X}, got 0x{type_byte:02X}")

        # 数量宽度由数组标签编码；条目通常是有符号整数。
        count_width = type_byte - PsbObjType.ARRAY_N1 + 1
        pos += 1
        count = self._uint(pos, count_width)
        pos += count_width
        entry_tag = self._byte(pos)
        pos += 1
        entry_width = entry_tag - PsbObjType.NUMBER_N8

        if not 0 <= entry_width <= 8: raise PsbError(f"invalid PSB array entry width 0x{entry_tag:02X}")

        end = pos + count * entry_width
        if end > len(self.data): raise PsbError("truncated PSB array")

        values = [self._uint(pos + i * entry_width, entry_width) for i in range(count)]
        return values, end

    def _decode_names(self) -> list[str]:
        """把名称前缀树解码为字符串列表。"""
        result: list[str] = []
        for start in self.name_indexes:
            encoded = bytearray()
            node = self.names_data[start]

            # 沿父节点链接走到哨兵 0，然后反转收集到的字节。
            while node != 0:
                if node >= len(self.names_data): raise PsbError("PSB name trie node is out of range")
                code = self.names_data[node]
                if code >= len(self.charset): raise PsbError("PSB name trie charset index is out of range")
                encoded.append((node - self.charset[code]) & 0xFF)
                node = code

            encoded.reverse()
            result.append(encoded.decode("utf-8"))
        return result

    def _read_string(self, index: int) -> str:
        """读取并缓存 UTF-8 字符串表条目。

        :param index: 字符串索引
        :returns: 解码后的字符串
        :raises PsbError: 索引或字符串终止符无效时抛出
        """
        if index in self._string_cache:
            return self._string_cache[index]

        assert self.header is not None
        if index >= len(self.string_offsets): raise PsbError(f"PSB string index {index} is out of range")

        # 字符串偏移相对于字符串数据块的起始位置。
        pos = self.header.offset_strings_data + self.string_offsets[index]
        end = self._raw.find(b"\0", pos)
        if end < 0: raise PsbError(f"unterminated PSB string #{index}")

        value = bytes(self.data[pos:end]).decode("utf-8")
        self._string_cache[index] = value
        return value

    def _unpack(self, pos: int) -> tuple[Any, int]:
        """解码指定位置的一个 PSB 对象。

        :param pos: 文件偏移
        :returns: (对象值, 下一个位置的偏移)
        :raises PsbError: 对象类型未知或数据截断时抛出
        """
        type_byte = self._byte(pos)
        payload = pos + 1

        if type_byte in (PsbObjType.NONE, PsbObjType.NULL): return None, payload
        if type_byte == PsbObjType.FALSE: return False, payload
        if type_byte == PsbObjType.TRUE: return True, payload

        # 紧凑整数使用由标签决定宽度的有符号小端载荷。
        if PsbObjType.NUMBER_N0 <= type_byte <= PsbObjType.NUMBER_N8:
            width = type_byte - PsbObjType.NUMBER_N0
            if width == 0:
                return 0, payload
            if payload + width > len(self.data): raise PsbError("truncated PSB compact integer")
            return int.from_bytes(self.data[payload:payload + width], "little", signed=True), payload + width

        # 数组和字符串/资源带有各自的长度编码。
        if PsbObjType.ARRAY_N1 <= type_byte <= PsbObjType.ARRAY_N8:
            return self._read_array(pos)
        if PsbObjType.STRING_N1 <= type_byte <= PsbObjType.STRING_N4:
            width = type_byte - PsbObjType.STRING_N1 + 1
            return self._read_string(self._uint(payload, width)), payload + width
        if PsbObjType.RESOURCE_N1 <= type_byte <= PsbObjType.RESOURCE_N4:
            width = type_byte - PsbObjType.RESOURCE_N1 + 1
            return PsbResourceRef(self._uint(payload, width)), payload + width

        # 内联浮点数是小端 IEEE 值。
        if type_byte == PsbObjType.FLOAT0: return 0.0, payload
        if type_byte == PsbObjType.FLOAT: return struct.unpack_from("<f", self.data, payload)[0], payload + 4
        if type_byte == PsbObjType.DOUBLE: return struct.unpack_from("<d", self.data, payload)[0], payload + 8

        # 容器和额外块引用。
        if type_byte == PsbObjType.LIST: return self._read_list(payload)
        if type_byte == PsbObjType.OBJECTS: return self._read_objects(payload)
        if PsbObjType.EXTRA_CHUNK_N1 <= type_byte <= PsbObjType.EXTRA_CHUNK_N4:
            width = type_byte - PsbObjType.EXTRA_CHUNK_N1 + 1
            return PsbResourceRef(self._uint(payload, width), True), payload + width

        raise PsbError(f"unknown PSB object type 0x{type_byte:02X} at 0x{pos:X}")

    def _read_list(self, pos: int) -> tuple[list[Any], int]:
        """读取由偏移数组寻址的 PSB 对象列表。"""
        offsets, base = self._read_array(pos)
        values: list[Any] = []
        end = base

        # 偏移相对于偏移数组末尾。
        for offset in offsets:
            value, item_end = self._unpack(base + offset)
            values.append(value)
            end = max(end, item_end)

        return values, end

    def _read_objects(self, pos: int) -> tuple[dict[str, Any], int]:
        """读取按名称索引的 PSB 字典对象。"""
        name_indexes, pos = self._read_array(pos)
        offsets, base = self._read_array(pos)

        if len(name_indexes) != len(offsets):
            raise PsbError("PSB dictionary name and value counts differ")

        result: dict[str, Any] = {}
        end = base

        # 名称索引与值偏移是两个平行数组。
        for name_index, offset in zip(name_indexes, offsets):
            if name_index >= len(self.names):
                raise PsbError("PSB dictionary name index is out of range")
            value, item_end = self._unpack(base + offset)
            result[self.names[name_index]] = value
            end = max(end, item_end)

        return result, end

    def _chunks(self, base: int, offsets: list[int], lengths: list[int]) -> tuple[bytes, ...]:
        """按偏移和长度切出块数据并检查边界。"""
        if len(offsets) != len(lengths): raise PsbError("PSB chunk offset and length counts differ")

        result = []
        for offset, length in zip(offsets, lengths):
            start, end = base + offset, base + offset + length
            if end > len(self.data): raise PsbError("PSB chunk exceeds file size")
            result.append(bytes(self.data[start:end]))

        return tuple(result)

    def _byte(self, pos: int) -> int:
        """在已校验的文件位置返回一个无符号字节。"""
        if not 0 <= pos < len(self.data): raise PsbError(f"PSB offset 0x{pos:X} is out of range")

        return self.data[pos]

    def _uint(self, pos: int, width: int) -> int:
        """读取指定宽度的无符号小端整数。"""
        if width == 0: return 0

        end = pos + width
        if pos < 0 or end > len(self.data): raise PsbError("truncated PSB compact integer")

        return int.from_bytes(self.data[pos:end], "little")


def ReadPsb(path: str | Path, *, key: int | None = None) -> PsbDocument:
    """读取、解包、解密并解析 PSB 文件。

    :param path: 模型文件路径
    :param key: 可选解密密钥
    :returns: 已解析的 PSB 文档
    :raises OSError: 文件无法读取时抛出
    :raises PsbError: 解密或解析失败时抛出
    """
    data = Path(path).read_bytes()
    return PsbReader(DecryptPsb(UnwrapPsb(data), key)).Parse()
