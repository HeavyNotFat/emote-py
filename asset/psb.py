from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass
from enum import IntEnum
from pathlib import Path
from typing import Any


class PsbError(ValueError):
    """Raised when a PSB stream or header is invalid."""


class PsbResourceRef:
    """Reference to a PSB resource chunk."""
    __slots__ = ("index", "is_extra")

    def __init__(self, index: int, is_extra: bool = False) -> None:
        """Store a referenced chunk index.

        :param index: chunk index
        :param is_extra: whether the chunk lives in the extra chunk table
        """
        self.index = index
        self.is_extra = is_extra

    def __repr__(self) -> str:
        """Return a debug representation of the resource reference."""
        return f"PsbResourceRef(index={self.index}, is_extra={self.is_extra})"


class PsbObjType(IntEnum):
    """Compact PSB object type tags."""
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
    """Canonical PSB header offsets and checksum."""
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
        """Return the serialized header length for this PSB version."""
        return 40 if self.version == 2 else 44 if self.version == 3 else 56


@dataclass(frozen=True)
class PsbDocument:
    """Parsed PSB document with root object, tables and chunk data."""
    root: dict[str, Any]
    chunks: tuple[bytes, ...]
    extra_chunks: tuple[bytes, ...]
    strings: tuple[str, ...]
    header: PsbHeader
    spec: str | None
    type: str | None


def _expected_header_length(version: int) -> int:
    """Return the fixed header length for a PSB version.

    :param version: PSB version
    :returns: header length in bytes
    :raises PsbError: when the version is not 2, 3 or 4
    """
    if version not in (2, 3, 4):
        raise PsbError(f"unsupported PSB version {version}")
    return 40 if version == 2 else 44 if version == 3 else 56


def _header_checksum(data: bytes | bytearray, version: int) -> int:
    """Compute the Adler-32 checksum of the fixed header fields.

    :param data: canonical PSB bytes
    :param version: PSB version
    :returns: unsigned 32-bit checksum
    """
    checksum = zlib.adler32(data[8:40])

    # Version 4 also protects the three extra-chunk offsets at bytes 44..56.
    if version >= 4:
        checksum = zlib.adler32(data[44:56], checksum)

    return checksum & 0xFFFFFFFF


class _StreamCipher:
    """XorShift128 stream cipher used by PSB encryption."""
    _KEY1 = 123456789
    _KEY2 = 362436069
    _KEY3 = 521288629
    _MASK = 0xFFFFFFFF

    def __init__(self, key: int) -> None:
        """Seed the XorShift128 stream cipher.

        :param key: 32-bit PSB encryption key
        """
        self.key1 = self._KEY1
        self.key2 = self._KEY2
        self.key3 = self._KEY3
        self.key4 = key & self._MASK
        self.current_key = 0

    def encode(self, data: bytes) -> bytes:
        """Encrypt or decrypt one buffer with the current stream state.

        :param data: input bytes
        :returns: XOR-ed bytes
        """
        output = bytearray(data)
        for index in range(len(output)):
            if self.current_key == 0:
                # Refill the four-word XorShift128 state when the keystream word is exhausted.
                a = (self.key1 ^ (self.key1 << 11)) & self._MASK
                b = self.key4
                c = (a ^ b ^ ((a ^ (b >> 11)) >> 8)) & self._MASK
                self.key1, self.key2, self.key3, self.key4 = self.key2, self.key3, b, c
                self.current_key = c

            # Use one byte of the current little-endian keystream word per input byte.
            output[index] ^= self.current_key & 0xFF
            self.current_key >>= 8
        return bytes(output)


def _recover_header_key(data: bytes) -> int:
    """Recover the header key from a v3/v4 encrypted header with known plaintext.

    :param data: raw encrypted PSB bytes
    :returns: recovered 32-bit key
    :raises PsbError: when automatic key recovery is not supported
    """
    version, encrypted = struct.unpack_from("<HH", data, 4)
    if version not in (3, 4) or encrypted == 0:
        raise PsbError("encrypted PSB v3/v4 header required for automatic key recovery")

    # The first dword after the fixed fields is the known header length.
    known_plaintext = _expected_header_length(version)
    encrypted_word = struct.unpack_from("<I", data, 8)[0]
    first_stream_word = encrypted_word ^ known_plaintext

    # Invert the first XorShift128 output to recover key4.
    a = (_StreamCipher._KEY1 ^ (_StreamCipher._KEY1 << 11)) & 0xFFFFFFFF
    transformed = first_stream_word ^ a ^ (a >> 8)
    return (transformed ^ (transformed >> 19)) & 0xFFFFFFFF


def _validate_header(data: bytes, version: int) -> None:
    """Validate fixed offsets, ordering and checksum of a canonical PSB header.

    :param data: canonical PSB bytes
    :param version: PSB version
    :raises PsbError: when the header is invalid
    """
    length = _expected_header_length(version)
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
    """Heuristically decide whether the PSB body still looks encrypted.

    :param data: canonical PSB bytes
    :param version: PSB version
    :returns: True when the body appears encrypted
    """
    position = _expected_header_length(version)
    if position >= len(data):
        return True

    # An uncompressed body starts with a compact array tag, immediately followed by another.
    array_type = data[position]
    if 0x0C < array_type <= 0x10:
        entry_pos = position + 1 + (array_type - 0x0C)
        if entry_pos < len(data) and 0x0C < data[entry_pos] <= 0x10:
            return False
    return True


def decrypt_psb(data: bytes, key: int | None = None) -> bytes:
    """Decrypt a PSB header and body into canonical PSB bytes.

    :param data: unwrapped PSB bytes
    :param key: optional key; a v3/v4 header key is recovered when omitted
    :returns: decrypted PSB bytes
    :raises PsbError: when the stream is invalid or an explicit key is missing
    """
    if len(data) < 16 or data[:4] != b"PSB\0":
        raise PsbError("expected an unwrapped PSB stream")

    version, encrypted = struct.unpack_from("<HH", data, 4)
    length = _expected_header_length(version)
    canonical = bytearray(data)
    cipher: _StreamCipher | None = None

    # Header encryption covers bytes 8..header_length and leaves the field at 6..8 zeroed.
    if encrypted:
        if key is None:
            key = _recover_header_key(data)
        cipher = _StreamCipher(key)
        canonical[8:length] = cipher.encode(bytes(canonical[8:length]))
        canonical[6:8] = b"\0\0"

    # Validate before trusting the header offsets for the body pass.
    _validate_header(bytes(canonical), version)

    # The body shares the stream state after the header; tables sit before offset_chunk_offsets.
    if _body_is_encrypted(bytes(canonical), version):
        if key is None:
            raise PsbError("encrypted PSB body requires an explicit key")
        cipher = cipher or _StreamCipher(key)
        offset_chunk_offsets = struct.unpack_from("<I", canonical, 24)[0]
        canonical[length:offset_chunk_offsets] = cipher.encode(bytes(canonical[length:offset_chunk_offsets]))
        if _body_is_encrypted(bytes(canonical), version):
            raise PsbError("PSB body remained encrypted after decryption")

    # Normalise the encryption flag and refresh the checksum for the canonical form.
    canonical[6:8] = b"\0\0"
    if version >= 3:
        struct.pack_into("<I", canonical, 40, _header_checksum(canonical, version))

    _validate_header(bytes(canonical), version)
    return bytes(canonical)


def unwrap_psb(data: bytes) -> bytes:
    """Remove an LZ4, PSZ or MDF wrapper and return raw PSB bytes.

    :param data: wrapped PSB bytes
    :returns: PSB bytes starting with the PSB signature
    :raises PsbError: when the wrapper is unsupported or corrupt
    """
    if data.startswith(b"PSB\0"):
        return data

    # Standard LZ4 frame magic.
    if data.startswith(b"\x04\x22\x4D\x18"):
        try:
            import lz4.frame
        except ImportError as exc:
            raise PsbError("LZ4-compressed PSB requires: pip install lz4") from exc
        try:
            pure = lz4.frame.decompress(data)
        except RuntimeError as exc:
            raise PsbError(f"invalid LZ4 frame: {exc}") from exc

    # PSZ: 16-byte shell header followed by a zlib stream.
    elif data.startswith(b"PSZ\0"):
        if len(data) < 16:
            raise PsbError("truncated PSZ shell")
        zipped_len, original_len, _ = struct.unpack_from("<III", data, 4)
        if len(data) != 16 + zipped_len:
            raise PsbError("PSZ size mismatch")
        try:
            pure = zlib.decompress(data[16:16 + zipped_len])
        except zlib.error as exc:
            raise PsbError(f"invalid PSZ zlib stream: {exc}") from exc
        if len(pure) != original_len:
            raise PsbError("PSZ decompressed size mismatch")

    # MDF: try a wrapped zlib stream at byte 8, then raw deflate at byte 10.
    elif data[:3].lower() == b"mdf":
        if len(data) < 10:
            raise PsbError("truncated MDF shell")
        try:
            pure = zlib.decompress(data[8:])
        except zlib.error:
            try:
                pure = zlib.decompress(data[10:], -zlib.MAX_WBITS)
            except zlib.error as exc:
                raise PsbError(f"invalid MDF zlib stream: {exc}") from exc
    else:
        raise PsbError(f"unsupported PSB wrapper signature: {data[:8].hex(' ')}")

    if not pure.startswith(b"PSB\0"):
        raise PsbError("decompressed payload is not a PSB stream")
    return pure


class PsbReader:
    """Reader for an unwrapped PSB byte buffer."""
    def __init__(self, data: bytes) -> None:
        """Prepare a reader for an unwrapped PSB byte buffer.

        :param data: PSB bytes
        """
        # Keep a reusable memoryview for slicing and the raw bytes for string searches.
        self.data = memoryview(data)
        self._raw = data
        self.header: PsbHeader | None = None

        # Name trie tables filled by _load_tables().
        self.charset: list[int] = []
        self.names_data: list[int] = []
        self.name_indexes: list[int] = []
        self.names: list[str] = []

        # String table offsets and cache.
        self.string_offsets: list[int] = []
        self._string_cache: dict[int, str] = {}

        # Chunk index arrays; _chunks() turns them into byte buffers.
        self.chunk_offsets: list[int] = []
        self.chunk_lengths: list[int] = []
        self.extra_chunk_offsets: list[int] = []
        self.extra_chunk_lengths: list[int] = []

    def parse(self) -> PsbDocument:
        """Parse the header, tables, root object and chunks.

        :returns: parsed PSB document
        :raises PsbError: when the stream is malformed
        """
        self.header = self._read_header()
        self._load_tables()

        # The root object lives at offset_entries; it must resolve to a dictionary.
        root, _ = self._unpack(self.header.offset_entries)
        if not isinstance(root, dict):
            raise PsbError("PSB root is not an object")

        # Chunks are addressed relative to their table bases; strings use their own offsets.
        header = self.header
        chunks = self._chunks(
            header.offset_chunk_data, self.chunk_offsets, self.chunk_lengths
        )
        extra_chunks = self._chunks(
            header.offset_extra_chunk_data, self.extra_chunk_offsets, self.extra_chunk_lengths
        )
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
        """Read and validate the canonical PSB header."""
        data = self.data
        if len(data) < 40 or bytes(data[:4]) != b"PSB\0":
            raise PsbError("expected an unwrapped PSB stream")

        # Layout: 4-byte magic, two uint16 fields, then eight uint32 offsets from byte 8.
        version, encrypted = struct.unpack_from("<HH", data, 4)
        if version not in (2, 3, 4):
            raise PsbError(f"unsupported PSB version {version}")

        if encrypted:
            raise PsbError("PSB header is still encrypted")

        length = _expected_header_length(version)
        if len(data) < length:
            raise PsbError("truncated PSB header")
        values = struct.unpack_from("<8I", data, 8)

        # v3 adds the checksum word at 40; v4 adds three extra-chunk fields at 44.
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
        """Read the name, string and chunk index tables from header offsets."""
        assert self.header is not None
        pos = self.header.offset_names

        # Charset and name-trie nodes are contiguous compact arrays.
        self.charset, pos = self._read_array(pos)
        self.names_data, pos = self._read_array(pos)
        self.name_indexes, _ = self._read_array(pos)
        self.names = self._decode_names()

        # String and chunk tables are referenced by their own header offsets.
        self.string_offsets, _ = self._read_array(self.header.offset_strings)
        self.chunk_offsets, _ = self._read_array(self.header.offset_chunk_offsets)
        self.chunk_lengths, _ = self._read_array(self.header.offset_chunk_lengths)

        # v4 adds a parallel table for extra chunks.
        if self.header.version >= 4:
            self.extra_chunk_offsets, _ = self._read_array(self.header.offset_extra_chunk_offsets)
            self.extra_chunk_lengths, _ = self._read_array(self.header.offset_extra_chunk_lengths)

    def _read_array(self, pos: int) -> tuple[list[int], int]:
        """Read a compact integer array.

        :param pos: stream offset of the array type byte
        :returns: (values, next position)
        :raises PsbError: when the array encoding is invalid
        """
        type_byte = self._byte(pos)
        if not PsbObjType.ARRAY_N1 <= type_byte <= PsbObjType.ARRAY_N8:
            raise PsbError(f"expected PSB array at 0x{pos:X}, got 0x{type_byte:02X}")

        # The count width is encoded by the array tag; entries are usually signed ints.
        count_width = type_byte - PsbObjType.ARRAY_N1 + 1
        pos += 1
        count = self._uint(pos, count_width)
        pos += count_width
        entry_tag = self._byte(pos)
        pos += 1
        entry_width = entry_tag - PsbObjType.NUMBER_N8

        if not 0 <= entry_width <= 8:
            raise PsbError(f"invalid PSB array entry width 0x{entry_tag:02X}")

        end = pos + count * entry_width
        if end > len(self.data):
            raise PsbError("truncated PSB array")

        values = [self._uint(pos + i * entry_width, entry_width) for i in range(count)]
        return values, end

    def _decode_names(self) -> list[str]:
        """Decode the name trie into readable strings."""
        result: list[str] = []
        for start in self.name_indexes:
            encoded = bytearray()
            node = self.names_data[start]

            # Follow parent-link nodes until sentinel 0, then reverse the collected bytes.
            while node != 0:
                if node >= len(self.names_data):
                    raise PsbError("PSB name trie node is out of range")
                code = self.names_data[node]
                if code >= len(self.charset):
                    raise PsbError("PSB name trie charset index is out of range")
                encoded.append((node - self.charset[code]) & 0xFF)
                node = code

            encoded.reverse()
            result.append(encoded.decode("utf-8"))
        return result

    def _read_string(self, index: int) -> str:
        """Read and cache a UTF-8 string table entry.

        :param index: string index
        :returns: decoded string
        :raises PsbError: when the index or string terminator is invalid
        """
        if index in self._string_cache:
            return self._string_cache[index]

        assert self.header is not None
        if index >= len(self.string_offsets):
            raise PsbError(f"PSB string index {index} is out of range")

        # String offsets are relative to the start of the string data block.
        pos = self.header.offset_strings_data + self.string_offsets[index]
        end = self._raw.find(b"\0", pos)
        if end < 0:
            raise PsbError(f"unterminated PSB string #{index}")

        value = bytes(self.data[pos:end]).decode("utf-8")
        self._string_cache[index] = value
        return value

    def _unpack(self, pos: int) -> tuple[Any, int]:
        """Decode one PSB object at a stream position.

        :param pos: stream offset
        :returns: (value, next position)
        :raises PsbError: for unknown or truncated objects
        """
        type_byte = self._byte(pos)
        payload = pos + 1

        if type_byte in (PsbObjType.NONE, PsbObjType.NULL):
            return None, payload
        if type_byte == PsbObjType.FALSE:
            return False, payload
        if type_byte == PsbObjType.TRUE:
            return True, payload

        # Compact integers use a signed little-endian payload width from the tag.
        if PsbObjType.NUMBER_N0 <= type_byte <= PsbObjType.NUMBER_N8:
            width = type_byte - PsbObjType.NUMBER_N0
            if width == 0:
                return 0, payload
            if payload + width > len(self.data):
                raise PsbError("truncated PSB compact integer")
            return int.from_bytes(self.data[payload:payload + width], "little", signed=True), payload + width

        # Arrays and strings/resources carry their own length encoding.
        if PsbObjType.ARRAY_N1 <= type_byte <= PsbObjType.ARRAY_N8:
            return self._read_array(pos)
        if PsbObjType.STRING_N1 <= type_byte <= PsbObjType.STRING_N4:
            width = type_byte - PsbObjType.STRING_N1 + 1
            return self._read_string(self._uint(payload, width)), payload + width
        if PsbObjType.RESOURCE_N1 <= type_byte <= PsbObjType.RESOURCE_N4:
            width = type_byte - PsbObjType.RESOURCE_N1 + 1
            return PsbResourceRef(self._uint(payload, width)), payload + width

        # Inline floats are little-endian IEEE values.
        if type_byte == PsbObjType.FLOAT0:
            return 0.0, payload
        if type_byte == PsbObjType.FLOAT:
            return struct.unpack_from("<f", self.data, payload)[0], payload + 4
        if type_byte == PsbObjType.DOUBLE:
            return struct.unpack_from("<d", self.data, payload)[0], payload + 8

        # Containers and extra-chunk references.
        if type_byte == PsbObjType.LIST:
            return self._read_list(payload)
        if type_byte == PsbObjType.OBJECTS:
            return self._read_objects(payload)
        if PsbObjType.EXTRA_CHUNK_N1 <= type_byte <= PsbObjType.EXTRA_CHUNK_N4:
            width = type_byte - PsbObjType.EXTRA_CHUNK_N1 + 1
            return PsbResourceRef(self._uint(payload, width), True), payload + width

        raise PsbError(f"unknown PSB object type 0x{type_byte:02X} at 0x{pos:X}")

    def _read_list(self, pos: int) -> tuple[list[Any], int]:
        """Read a list of offset-addressed PSB objects."""
        offsets, base = self._read_array(pos)
        values: list[Any] = []
        end = base

        # Offsets are relative to the end of the offset array.
        for offset in offsets:
            value, item_end = self._unpack(base + offset)
            values.append(value)
            end = max(end, item_end)

        return values, end

    def _read_objects(self, pos: int) -> tuple[dict[str, Any], int]:
        """Read a dictionary of name-indexed PSB objects."""
        name_indexes, pos = self._read_array(pos)
        offsets, base = self._read_array(pos)

        if len(name_indexes) != len(offsets):
            raise PsbError("PSB dictionary name and value counts differ")

        result: dict[str, Any] = {}
        end = base

        # Name indexes and value offsets are parallel arrays.
        for name_index, offset in zip(name_indexes, offsets):
            if name_index >= len(self.names):
                raise PsbError("PSB dictionary name index is out of range")
            value, item_end = self._unpack(base + offset)
            result[self.names[name_index]] = value
            end = max(end, item_end)

        return result, end

    def _chunks(self, base: int, offsets: list[int], lengths: list[int]) -> tuple[bytes, ...]:
        """Slice the chunk table into bytes and validate its bounds."""
        if len(offsets) != len(lengths):
            raise PsbError("PSB chunk offset and length counts differ")

        result = []
        for offset, length in zip(offsets, lengths):
            start, end = base + offset, base + offset + length
            if end > len(self.data):
                raise PsbError("PSB chunk exceeds file size")
            result.append(bytes(self.data[start:end]))

        return tuple(result)

    def _byte(self, pos: int) -> int:
        """Return one unsigned byte at a validated stream position."""
        if not 0 <= pos < len(self.data):
            raise PsbError(f"PSB offset 0x{pos:X} is out of range")

        return self.data[pos]

    def _uint(self, pos: int, width: int) -> int:
        """Read a little-endian unsigned integer of the given width."""
        if width == 0:
            return 0

        end = pos + width
        if pos < 0 or end > len(self.data):
            raise PsbError("truncated PSB compact integer")

        return int.from_bytes(self.data[pos:end], "little")


def read_psb(path: str | Path, *, key: int | None = None) -> PsbDocument:
    """Read, unwrap, decrypt and parse a PSB file.

    :param path: path to the model file
    :param key: optional explicit decryption key
    :returns: parsed PSB document
    :raises OSError: when the file cannot be read
    :raises PsbError: when decryption or parsing fails
    """
    data = Path(path).read_bytes()
    return PsbReader(decrypt_psb(unwrap_psb(data), key)).parse()
