"""Minimal, defensive reader/writer for retail PC Chameleon BND2 v5 bundles.

This implementation is deliberately resource-preserving: conversion changes only
selected resource IDs, import IDs, and explicitly-described Genesys fields. It does
not add or remove bundle entries.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import os
import re
import struct
import tempfile
import zlib
from pathlib import Path
from typing import Iterable

MAGIC = b"bnd2"
VERSION = 5
PLATFORM_PC = 1
PLATFORM_PS3 = 2
ENTRY_SIZE = 0x48
HEADER_MIN = 0x30
SIZE_MASK = 0x0FFFFFFF
F_COMPRESSED = 0x01


class BundleError(ValueError):
    """Invalid or unsupported BND2 bundle."""


def _align(value: int, alignment: int) -> int:
    if alignment <= 1:
        return value
    return (value + alignment - 1) & ~(alignment - 1)


def _infer_alignment(previous: int, start: int) -> int | None:
    if start == previous:
        return 1
    for power in range(1, 13):
        candidate = 1 << power
        if _align(previous, candidate) == start:
            return candidate
    return None


@dataclass(slots=True)
class ImportRef:
    resource_id: int
    raw_offset: int
    padding: int = 0

    @property
    def offset(self) -> int:
        return self.raw_offset & 0x7FFFFFFF


@dataclass(slots=True)
class Resource:
    resource_id: int
    type_id: int
    stream: int
    flags: int
    padding: int
    import_offset: int
    import_count: int
    uncompressed_alignment: list[int]
    stored_alignment: list[int]
    chunks: list[bytes]
    stored_chunks: list[bytes | None]
    modified: bool = False
    debug_type: str = ""
    debug_name: str = ""

    def imports(self, endian: str = "<") -> list[ImportRef]:
        if not self.import_count:
            return []
        chunk0 = self.chunks[0]
        start = self.import_offset
        size = self.import_count * 16
        if start < 0 or start + size > len(chunk0):
            raise BundleError(
                f"resource {self.resource_id:#018x}: import table at {start:#x} "
                f"({size:#x} bytes) lies outside chunk 0 ({len(chunk0):#x} bytes)"
            )
        out: list[ImportRef] = []
        for index in range(self.import_count):
            offset = start + index * 16
            rid, raw_offset, pad = struct.unpack_from(endian + "QII", chunk0, offset)
            out.append(ImportRef(rid, raw_offset, pad))
        return out

    def imports_by_offset(self, endian: str = "<") -> dict[int, ImportRef]:
        # Prefer the first mapping at an offset; duplicate offsets are invalid for
        # schemas/objects and will be detected by the validator where relevant.
        return {item.offset: item for item in self.imports(endian)}

    def set_chunk(self, index: int, data: bytes) -> None:
        if index < 0 or index > 3:
            raise IndexError(index)
        data = bytes(data)
        if self.chunks[index] != data:
            self.chunks[index] = data
            self.stored_chunks[index] = None
            self.modified = True

    def rewrite_import_ids(self, id_map: dict[int, int], endian: str = "<") -> int:
        if not self.import_count:
            return 0
        chunk0 = bytearray(self.chunks[0])
        updates = 0
        for index, imp in enumerate(self.imports(endian)):
            new_id = id_map.get(imp.resource_id)
            if new_id is not None and new_id != imp.resource_id:
                struct.pack_into(endian + "Q", chunk0, self.import_offset + index * 16, new_id)
                updates += 1
        if updates:
            self.set_chunk(0, bytes(chunk0))
        return updates

    def rewrite_debug_ids(self, id_map: dict[int, int]) -> None:
        # No operation here; debug XML belongs to the bundle, not an individual resource.
        return


@dataclass
class Bundle:
    version: int
    platform: int
    debug_offset: int
    entry_offset: int
    chunk_offsets: list[int]
    flags: int
    root_id: int
    header_extra: bytes
    resources: list[Resource]
    chunk_alignments: list[int] = field(default_factory=lambda: [1, 1, 1, 1])
    chunk_gaps: list[bytes | None] = field(default_factory=lambda: [None, None, None, None])
    debug_data: bytes | None = None
    trailer: bytes = b""
    original_path: str | None = None
    original_bytes: bytes | None = None

    @property
    def endian(self) -> str:
        return "<" if self.platform == PLATFORM_PC else ">"

    @property
    def compressed(self) -> bool:
        return bool(self.flags & F_COMPRESSED)

    @classmethod
    def open(cls, path: str | os.PathLike[str], *, require_pc: bool = True) -> "Bundle":
        p = Path(path)
        try:
            data = p.read_bytes()
        except OSError as exc:
            raise BundleError(f"cannot read {p}: {exc}") from exc
        bundle = cls.from_bytes(data, require_pc=require_pc)
        bundle.original_path = str(p)
        return bundle

    @classmethod
    def from_bytes(cls, data: bytes, *, require_pc: bool = True) -> "Bundle":
        if len(data) < HEADER_MIN or data[:4] != MAGIC:
            raise BundleError("not a Chameleon BND2 bundle (missing 'bnd2' signature)")

        candidates = []
        for endian in ("<", ">"):
            version, platform = struct.unpack_from(endian + "HH", data, 4)
            if version == VERSION and platform in (PLATFORM_PC, PLATFORM_PS3):
                candidates.append((endian, version, platform))
        if len(candidates) != 1:
            raise BundleError("cannot determine BND2 byte order/platform from the header")
        endian, version, platform = candidates[0]
        if require_pc and platform != PLATFORM_PC:
            raise BundleError("this Addon Maker build currently supports PC bundles only; PS3 input is refused")

        debug_offset, count, entry_offset = struct.unpack_from(endian + "III", data, 8)
        chunk_offsets = list(struct.unpack_from(endian + "4I", data, 0x14))
        flags = struct.unpack_from(endian + "I", data, 0x24)[0]
        root_id = struct.unpack_from(endian + "Q", data, 0x28)[0]
        if entry_offset < HEADER_MIN or entry_offset > len(data):
            raise BundleError(f"invalid entry table offset {entry_offset:#x}")
        if count > 100_000:
            raise BundleError(f"resource count {count} is unreasonably large")
        table_end = entry_offset + count * ENTRY_SIZE
        if table_end > len(data):
            raise BundleError("truncated BND2 resource entry table")

        compressed = bool(flags & F_COMPRESSED)
        resources: list[Resource] = []
        chunk_ends = [0, 0, 0, 0]

        for index in range(count):
            offset = entry_offset + index * ENTRY_SIZE
            resource_id = struct.unpack_from(endian + "Q", data, offset)[0]
            us_words = struct.unpack_from(endian + "4I", data, offset + 0x08)
            cs_words = struct.unpack_from(endian + "4I", data, offset + 0x18)
            data_offsets = struct.unpack_from(endian + "4I", data, offset + 0x28)
            import_offset, type_id = struct.unpack_from(endian + "2I", data, offset + 0x38)
            import_count, resource_flags, stream = struct.unpack_from(endian + "HBB", data, offset + 0x40)
            padding = struct.unpack_from(endian + "I", data, offset + 0x44)[0]

            chunks: list[bytes] = []
            stored_chunks: list[bytes | None] = []
            us_align = [word >> 28 for word in us_words]
            cs_align = [word >> 28 for word in cs_words]
            for chunk_index in range(4):
                uncompressed_size = us_words[chunk_index] & SIZE_MASK
                stored_size = cs_words[chunk_index] & SIZE_MASK
                stored = b""
                if stored_size:
                    start = chunk_offsets[chunk_index] + data_offsets[chunk_index]
                    end = start + stored_size
                    if start < 0 or end > len(data):
                        raise BundleError(
                            f"resource {resource_id:#018x} chunk {chunk_index}: "
                            f"data range {start:#x}..{end:#x} is outside the file"
                        )
                    stored = data[start:end]
                    chunk_ends[chunk_index] = max(chunk_ends[chunk_index], data_offsets[chunk_index] + stored_size)
                if compressed:
                    try:
                        chunk = zlib.decompress(stored) if stored else b""
                    except zlib.error as exc:
                        raise BundleError(
                            f"resource {resource_id:#018x} chunk {chunk_index}: invalid zlib stream ({exc})"
                        ) from exc
                else:
                    chunk = stored
                if len(chunk) != uncompressed_size:
                    raise BundleError(
                        f"resource {resource_id:#018x} chunk {chunk_index}: "
                        f"expected {uncompressed_size} decompressed bytes, got {len(chunk)}"
                    )
                chunks.append(chunk)
                stored_chunks.append(stored)

            resources.append(Resource(
                resource_id=resource_id,
                type_id=type_id,
                stream=stream,
                flags=resource_flags,
                padding=padding,
                import_offset=import_offset,
                import_count=import_count,
                uncompressed_alignment=us_align,
                stored_alignment=cs_align,
                chunks=chunks,
                stored_chunks=stored_chunks,
            ))

        # Preserve the bundle's original inter-chunk layout as much as possible.
        previous = table_end
        chunk_alignments: list[int] = []
        chunk_gaps: list[bytes | None] = []
        for chunk_index, start in enumerate(chunk_offsets):
            if start == 0 and chunk_ends[chunk_index] == 0:
                # Retail BND2 files may leave an unused stream at offset zero.
                chunk_alignments.append(0)
                chunk_gaps.append(None)
                continue
            alignment = _infer_alignment(previous, start)
            if alignment is None:
                if start < previous:
                    raise BundleError(f"chunk {chunk_index} starts before the previous chunk ends")
                chunk_alignments.append(1)
                chunk_gaps.append(data[previous:start])
            else:
                chunk_alignments.append(alignment)
                chunk_gaps.append(None)
            previous = start + chunk_ends[chunk_index]
        end_of_chunks = previous

        debug_data = None
        trailer = b""
        if debug_offset == end_of_chunks and debug_offset < len(data) and data[debug_offset:debug_offset + 1] == b"<":
            debug_data = data[debug_offset:]
        elif end_of_chunks < len(data):
            # Preserve the entire post-chunk tail if the debug offset is unusual;
            # do not drop padding that may precede a non-standard debug section.
            trailer = data[end_of_chunks:]

        bundle = cls(
            version=version,
            platform=platform,
            debug_offset=debug_offset,
            entry_offset=entry_offset,
            chunk_offsets=chunk_offsets,
            flags=flags,
            root_id=root_id,
            header_extra=data[0x30:entry_offset],
            resources=resources,
            chunk_alignments=chunk_alignments,
            chunk_gaps=chunk_gaps,
            debug_data=debug_data,
            trailer=trailer,
            original_bytes=data,
        )
        bundle.validate_import_tables()
        return bundle

    def validate_import_tables(self) -> None:
        for resource in self.resources:
            resource.imports(self.endian)

    def index(self) -> dict[tuple[int, int], Resource]:
        return {(r.resource_id, r.stream): r for r in self.resources}

    def by_id(self, resource_id: int) -> list[Resource]:
        return [r for r in self.resources if r.resource_id == resource_id]

    def find(self, resource_id: int, *, type_id: int | None = None, stream: int | None = None) -> Resource | None:
        matches = [r for r in self.resources if r.resource_id == resource_id]
        if type_id is not None:
            matches = [r for r in matches if r.type_id == type_id]
        if stream is not None:
            matches = [r for r in matches if r.stream == stream]
        if not matches:
            return None
        # Data resources are normally stream 0; schemas can be duplicated across streams.
        matches.sort(key=lambda r: (r.stream != 0, r.stream))
        return matches[0]

    def type_counts(self) -> dict[int, int]:
        counts: dict[int, int] = {}
        for resource in self.resources:
            counts[resource.type_id] = counts.get(resource.type_id, 0) + 1
        return dict(sorted(counts.items()))

    def _stored_chunk(self, resource: Resource, chunk_index: int) -> bytes:
        cached = resource.stored_chunks[chunk_index]
        if cached is not None:
            return cached
        data = resource.chunks[chunk_index]
        stored = zlib.compress(data, 9) if self.compressed and data else data
        resource.stored_chunks[chunk_index] = stored
        return stored

    def to_bytes(self) -> bytes:
        endian = self.endian
        compressed = self.compressed
        count = len(self.resources)
        table_end = self.entry_offset + count * ENTRY_SIZE
        stored = [[self._stored_chunk(r, k) for k in range(4)] for r in self.resources]
        chunk_offsets = [0, 0, 0, 0]
        resource_offsets = [[0, 0, 0, 0] for _ in self.resources]
        parts: list[bytes] = []
        cursor = table_end

        for chunk_index in range(4):
            if self.chunk_alignments[chunk_index] == 0:
                chunk_offsets[chunk_index] = 0
                continue
            gap = self.chunk_gaps[chunk_index]
            if gap is not None:
                parts.append(gap)
                cursor += len(gap)
                start = cursor
            else:
                alignment = self.chunk_alignments[chunk_index]
                start = _align(cursor, alignment)
                if start > cursor:
                    parts.append(b"\0" * (start - cursor))
            chunk_offsets[chunk_index] = start
            position = 0
            for resource_index, resource in enumerate(self.resources):
                blob = stored[resource_index][chunk_index]
                if not blob:
                    continue
                if not compressed:
                    alignment = 1 << resource.stored_alignment[chunk_index]
                    aligned = _align(position, alignment)
                    if aligned > position:
                        parts.append(b"\0" * (aligned - position))
                        position = aligned
                resource_offsets[resource_index][chunk_index] = position
                parts.append(blob)
                position += len(blob)
            cursor = start + position

        debug_offset = cursor
        tail = self.debug_data if self.debug_data is not None else self.trailer
        if tail:
            parts.append(tail)
        else:
            # BND2 writers commonly point the debug offset at EOF for bundles
            # without a ResourceStringTable.
            debug_offset = cursor

        header = bytearray()
        header.extend(MAGIC)
        header.extend(struct.pack(endian + "HHIII", self.version, self.platform, debug_offset, count, self.entry_offset))
        header.extend(struct.pack(endian + "4I", *chunk_offsets))
        header.extend(struct.pack(endian + "IQ", self.flags, self.root_id))
        header.extend(self.header_extra)
        if len(header) != self.entry_offset:
            raise BundleError(f"internal header size error: {len(header):#x} != {self.entry_offset:#x}")

        entries = bytearray()
        for i, resource in enumerate(self.resources):
            us_words = []
            cs_words = []
            for k in range(4):
                uncompressed_size = len(resource.chunks[k])
                stored_size = len(stored[i][k])
                if compressed:
                    us = ((resource.uncompressed_alignment[k] << 28) | uncompressed_size) if uncompressed_size else 0
                    cs = stored_size
                else:
                    us = ((resource.uncompressed_alignment[k] << 28) | uncompressed_size) if (uncompressed_size or stored_size == 0) else 0
                    cs = ((resource.stored_alignment[k] << 28) | stored_size) if (stored_size or uncompressed_size == 0) else 0
                us_words.append(us)
                cs_words.append(cs)
            entries.extend(struct.pack(
                endian + "Q4I4I4I2IHBBI",
                resource.resource_id,
                *us_words,
                *cs_words,
                *resource_offsets[i],
                resource.import_offset,
                resource.type_id,
                resource.import_count,
                resource.flags,
                resource.stream,
                resource.padding,
            ))
        result = bytes(header) + bytes(entries) + b"".join(parts)
        return result

    def remap_resource_ids(self, id_map: dict[int, int]) -> tuple[int, int]:
        changed_entries = 0
        rewritten_imports = 0
        for resource in self.resources:
            new_id = id_map.get(resource.resource_id)
            if new_id is not None and new_id != resource.resource_id:
                resource.resource_id = new_id
                changed_entries += 1
                resource.modified = True
            rewritten_imports += resource.rewrite_import_ids(id_map, self.endian)
        if self.debug_data is not None and id_map:
            self.debug_data = _rewrite_debug_xml_ids(self.debug_data, id_map)
        return changed_entries, rewritten_imports

    def save(self, path: str | os.PathLike[str], *, verify: bool = True) -> Path:
        output = Path(path)
        output.parent.mkdir(parents=True, exist_ok=True)
        data = self.to_bytes()
        temp_name: str | None = None
        try:
            with tempfile.NamedTemporaryFile(prefix=output.name + ".", suffix=".tmp", dir=output.parent, delete=False) as handle:
                handle.write(data)
                temp_name = handle.name
            if verify:
                readback = Bundle.from_bytes(data, require_pc=(self.platform == PLATFORM_PC))
                if len(readback.resources) != len(self.resources):
                    raise BundleError("read-back verification failed: resource count changed")
                for old, new in zip(self.resources, readback.resources):
                    if (old.resource_id, old.type_id, old.stream) != (new.resource_id, new.type_id, new.stream):
                        raise BundleError(f"read-back verification failed at resource {old.resource_id:#018x}: table mismatch")
                    if old.chunks != new.chunks:
                        raise BundleError(f"read-back verification failed for resource {old.resource_id:#018x}: data mismatch")
                    if old.imports(self.endian) != new.imports(readback.endian):
                        raise BundleError(f"read-back verification failed for resource {old.resource_id:#018x}: imports mismatch")
            os.replace(temp_name, output)
            temp_name = None
        finally:
            if temp_name and os.path.exists(temp_name):
                os.remove(temp_name)
        return output


def _rewrite_debug_xml_ids(data: bytes, id_map: dict[int, int]) -> bytes:
    if not data or not id_map:
        return data
    try:
        text = data.decode("latin1")
    except UnicodeDecodeError:
        return data
    pattern = re.compile(r'(<Resource\s+id=")([0-9a-fA-F]+)(")')
    def replace(match: re.Match[str]) -> str:
        old_text = match.group(2)
        try:
            old = int(old_text, 16)
        except ValueError:
            return match.group(0)
        new = id_map.get(old)
        if new is None:
            return match.group(0)
        return match.group(1) + format(new, f"0{len(old_text)}x") + match.group(3)
    return pattern.sub(replace, text).encode("latin1")


def bundle_summary(bundle: Bundle) -> dict:
    prefixes: dict[int, int] = {}
    streams: dict[int, int] = {}
    for resource in bundle.resources:
        prefix = resource.resource_id >> 32
        prefixes[prefix] = prefixes.get(prefix, 0) + 1
        streams[resource.stream] = streams.get(resource.stream, 0) + 1
    duplicate_ids: dict[int, list[int]] = {}
    for resource in bundle.resources:
        duplicate_ids.setdefault(resource.resource_id, []).append(resource.stream)
    duplicates = [
        {"resource_id": f"0x{rid:016X}", "streams": sorted(streams_for_id)}
        for rid, streams_for_id in duplicate_ids.items()
        if len(streams_for_id) > 1
    ]
    return {
        "version": bundle.version,
        "platform": "PC" if bundle.platform == PLATFORM_PC else "PS3",
        "compressed": bundle.compressed,
        "flags": f"0x{bundle.flags:08X}",
        "resource_count": len(bundle.resources),
        "type_counts": {f"0x{k:03X}": v for k, v in bundle.type_counts().items()},
        "stream_counts": {str(k): v for k, v in sorted(streams.items())},
        "high_word_counts": {f"0x{k:08X}": v for k, v in sorted(prefixes.items())},
        "duplicate_resource_ids_across_streams": duplicates,
    }
