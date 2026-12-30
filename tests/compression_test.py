from __future__ import annotations

import os
import random
import struct
import unittest
import zlib
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from emote import Compress, PsbError, ReadPsb, Uncompress
from emote.asset.compression import _DIRECTORY, _RESOURCE


def _index(values: tuple[int, ...] = ()) -> bytes:
    count_width = max(1, (len(values).bit_length() + 7) // 8)
    value_width = (max(values, default=0).bit_length() + 7) // 8
    return b"".join([
        bytes((0x0C + count_width,)), len(values).to_bytes(count_width, "little"),
        bytes((0x0C + value_width,)), *(value.to_bytes(value_width, "little") for value in values),
    ])


def _fixture(
    chunks: tuple[bytes, ...], *, version: int = 2, extra: tuple[bytes, ...] = (),
    extra_first: bool = False, alias: bool = False, root_last: bool = False,
) -> bytes:
    head_len = {2: 40, 3: 44, 4: 56}[version]
    data = bytearray(head_len)

    def append(payload: bytes | bytearray) -> int:
        pos = len(data)
        data.extend(payload)
        return pos

    names = append(_index() * 3)
    root = b"\x21" + _index() * 2
    if not root_last:
        entries = append(root)
    strings = append(_index((0,)))
    string_data = append(b"fixture\0")
    if root_last:
        entries = append(root)

    def append_group(payloads: tuple[bytes, ...], *, share: bool = False) -> tuple[int, int, int]:
        pool = bytearray(b"\xFFpadding\0") if payloads else bytearray()
        offsets = []
        lengths = []
        for payload in payloads:
            offsets.append(len(pool))
            lengths.append(len(payload))
            pool.extend(payload)
            pool.extend(b"\0gap")
        if share:
            offsets.append(offsets[0] + lengths[0] // 2)
            lengths.append(lengths[0] // 2)
        return append(_index(tuple(offsets))), append(_index(tuple(lengths))), append(pool)

    if version == 4 and extra_first:
        extra_offsets = append_group(extra)
    chunk_offsets = append_group(chunks, share=alias)
    if version == 4 and not extra_first:
        extra_offsets = append_group(extra)
    append(b"fixture-tail\0\xFF")

    struct.pack_into("<4sHH8I", data, 0, b"PSB\0", version, 0, head_len, names, strings,
                     string_data, *chunk_offsets, entries)
    if version == 4:
        struct.pack_into("<3I", data, 44, *extra_offsets)
    if version >= 3:
        checksum = zlib.adler32(data[8:40])
        if version == 4:
            checksum = zlib.adler32(data[44:56], checksum)
        struct.pack_into("<I", data, 40, checksum)
    return bytes(data)


class ResourceCompressionTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.source = self.directory / "source.psb"
        self.packed = self.directory / "packed.psb"
        self.restored = self.directory / "restored.psb"
        self.pixel_data = b"\x11\x22\x33\xFF" * 8192

    def test_plain_psb_versions_shrink_and_restore_exact_bytes(self) -> None:
        noise = random.Random(612).randbytes(4096)
        for version, extra_first, root_last in (
            (2, False, False), (3, False, True), (4, False, False), (4, True, True),
        ):
            with self.subTest(version=version, extra_first=extra_first, root_last=root_last):
                extra = (b"extra resource\x00" * 1056,) if version == 4 else ()
                data = _fixture((self.pixel_data, noise, b""), version=version,
                                extra=extra, extra_first=extra_first, root_last=root_last)
                self.source.write_bytes(data)
                self.assertEqual(Compress(self.source, self.packed), self.packed)
                encoded = self.packed.read_bytes()
                head_len = {2: 40, 3: 44, 4: 56}[version]
                self.assertLess(len(encoded), len(data))
                self.assertEqual(encoded[:head_len], data[:head_len])
                self.assertIn(noise, encoded)
                self.assertEqual(Uncompress(self.packed, self.restored), self.restored)
                self.assertEqual(self.restored.read_bytes(), data)
                self.assertEqual(self.source.read_bytes(), data)

    def test_project_reader_sees_the_same_resources(self) -> None:
        extra = (b"\x00\x01" * 4096,)
        self.source.write_bytes(_fixture((self.pixel_data,), version=4, extra=extra, alias=True))
        Compress(self.source, self.packed)
        document = ReadPsb(self.packed)
        self.assertEqual(document.root, {})
        self.assertEqual(document.strings, ("fixture",))
        self.assertEqual(document.chunks, (self.pixel_data, self.pixel_data[len(self.pixel_data) // 2:]))
        self.assertEqual(document.extra_chunks, extra)

    def test_no_savings_and_plain_uncompress_copy_exactly(self) -> None:
        data = _fixture((random.Random(516).randbytes(1024),))
        self.source.write_bytes(data)
        Compress(self.source, self.packed)
        self.assertEqual(self.packed.read_bytes(), data)
        Uncompress(self.source, self.restored)
        self.assertEqual(self.restored.read_bytes(), data)

    def test_no_larger_output_on_repeated_compression(self) -> None:
        data = _fixture((self.pixel_data,), version=4, extra_first=True)
        self.source.write_bytes(data)
        Compress(self.source, self.packed)
        packed = self.packed.read_bytes()
        self.assertLess(len(packed), len(data))
        Compress(self.packed, self.restored, level=1)
        self.assertEqual(self.restored.read_bytes(), packed)
        Compress(self.source, self.restored, level=0)
        self.assertEqual(self.restored.read_bytes(), data)

    def test_rejects_wrapped_flagged_unsupported_and_truncated_input(self) -> None:
        data = _fixture((self.pixel_data,))
        damaged = (b"not a bare PSB\0", data[:6] + b"\x01\0" + data[8:],
                   data[:4] + b"\x05\0" + data[6:], data[:-32])
        for case, payload in enumerate(damaged):
            for operation in (Compress, Uncompress):
                with self.subTest(case=case, operation=operation.__name__):
                    self.source.write_bytes(payload)
                    with self.assertRaises(PsbError):
                        operation(self.source, self.restored)
                    self.assertFalse(self.restored.exists())

    def test_rejects_damaged_resource_directory_and_storage(self) -> None:
        self.source.write_bytes(_fixture((self.pixel_data,)))
        Compress(self.source, self.packed)
        data = self.packed.read_bytes()
        header_end = 40
        directory_end = header_end + _DIRECTORY.size
        _, _, _, _, count = _DIRECTORY.unpack_from(data, header_end)
        first_start, _, _ = _RESOURCE.unpack_from(data, directory_end)
        first_stream = directory_end + count * _RESOURCE.size + first_start - header_end
        broken_stream = bytearray(data)
        broken_stream[first_stream] ^= 0x80
        corrupted_tail = data[:-1] + bytes((data[-1] ^ 0x80,))
        bad_size = bytearray(data)
        struct.pack_into("<I", bad_size, header_end + 12, 0xFFFFFFFF)
        for case, payload in enumerate((data[:directory_end - 1], broken_stream, data[:-1], corrupted_tail, bad_size)):
            with self.subTest(case=case):
                self.packed.write_bytes(payload)
                self.restored.write_bytes(b"existing output")
                with self.assertRaises(PsbError):
                    Uncompress(self.packed, self.restored)
                self.assertEqual(self.restored.read_bytes(), b"existing output")

    def test_invalid_levels_and_same_path_leave_source_unchanged(self) -> None:
        data = _fixture((self.pixel_data,))
        self.source.write_bytes(data)
        for level in (-1, 10, 2.5, True):
            with self.subTest(level=level), self.assertRaises(ValueError):
                Compress(self.source, self.packed, level=level)
        self.assertFalse(self.packed.exists())
        for operation in (Compress, Uncompress):
            with self.assertRaisesRegex(PsbError, "different files"):
                operation(self.source, self.source)
        self.assertEqual(self.source.read_bytes(), data)

    def test_rejects_a_hard_link_to_the_source(self) -> None:
        self.source.write_bytes(_fixture((self.pixel_data,)))
        try:
            os.link(self.source, self.packed)
        except OSError as exc:
            self.skipTest(f"hard links unavailable: {exc}")
        for operation in (Compress, Uncompress):
            with self.assertRaisesRegex(PsbError, "different files"):
                operation(self.source, self.packed)

    def test_write_failure_leaves_no_temporary_output(self) -> None:
        self.source.write_bytes(_fixture((self.pixel_data,)))
        self.packed.write_bytes(b"existing output")
        with patch.object(Path, "replace", side_effect=OSError("replacement failed")):
            with self.assertRaisesRegex(OSError, "replacement failed"):
                Compress(self.source, self.packed)
        self.assertEqual(self.packed.read_bytes(), b"existing output")
        self.assertEqual(set(self.directory.iterdir()), {self.source, self.packed})
