"""Account for every byte of a zip archive, so nothing is shared that no reader shows (A07).

`zipfile` reads members through the central directory and ignores everything else, so bytes
before the first member, between members, after the end record, in a data descriptor's
place, or in an unknown extra field travel with the archive unread. `check_layout` walks the
archive in order (local headers, member data, data descriptors, the central directory, the
ZIP64 end records and the end record with its comment) and reports anything that is not one
of them. Each local header must carry the same name as its central record, since readers
open members by the central name. Extra fields must be of a known kind with a valid
structure; the text in Unicode path and comment fields, and the bytes of every numeric field
read as text, are returned so they can be checked like a name. The layout is read with bounded seeks,
never the whole archive.
"""

import struct
import zipfile
from dataclasses import dataclass, field
from typing import BinaryIO

_LOCAL_SIGNATURE = b"PK\x03\x04"
_CENTRAL_SIGNATURE = b"PK\x01\x02"
_END_SIGNATURE = b"PK\x05\x06"
_ZIP64_END_SIGNATURE = b"PK\x06\x06"
_ZIP64_LOCATOR_SIGNATURE = b"PK\x06\x07"
_DESCRIPTOR_SIGNATURE = b"PK\x07\x08"
_LOCAL_HEADER_BYTES = 30
_CENTRAL_HEADER_BYTES = 46
_END_RECORD_BYTES = 22
_ZIP64_LOCATOR_BYTES = 20
# A ZIP64 end record without an extensible data sector: its size field counts 44 bytes.
_ZIP64_END_RECORD_SIZE_FIELD = 44
_MAX_COMMENT_BYTES = 0xFFFF
_DATA_DESCRIPTOR_FLAG = 0x8
_ZIP64_MARKER_32 = 0xFFFFFFFF
_ZIP64_MARKER_16 = 0xFFFF


def _zip64_valid(body: bytes) -> bool:
    # Up to three 8-byte values (sizes, offset) and a 4-byte disk number.
    return len(body) <= 28 and len(body) % 8 in (0, 4)


def _ntfs_valid(body: bytes) -> bool:
    # 4 reserved zero bytes, then tag 1 holding three 8-byte times.
    return (
        len(body) == 32 and body[:4] == bytes(4) and struct.unpack_from("<HH", body, 4) == (1, 24)
    )


def _timestamp_valid(body: bytes) -> bool:
    # A flags byte, then one 4-byte time per flag set (the central copy may hold fewer).
    if not body or body[0] & ~0x7:
        return False
    times = (len(body) - 1) // 4
    return (len(body) - 1) % 4 == 0 and times <= body[0].bit_count()


def _unix_ids_valid(body: bytes) -> bool:
    # Version 1, then a size and value for the uid and for the gid.
    if len(body) < 3 or body[0] != 1 or not 1 <= body[1] <= 8:
        return False
    gid_size_at = 2 + body[1]
    if gid_size_at >= len(body) or not 1 <= body[gid_size_at] <= 8:
        return False
    return len(body) == gid_size_at + 1 + body[gid_size_at]


# Extra fields that hold only numbers (sizes, times, ids), by id, with a check of their
# structure; their bytes are also checked as text, so nothing readable hides in them.
_NUMERIC_EXTRAS = {
    0x0001: _zip64_valid,
    0x000A: _ntfs_valid,
    0x5455: _timestamp_valid,
    0x5855: lambda body: len(body) in (8, 12),  # Info-ZIP Unix, old form (macOS `ditto`)
    0x7855: lambda body: len(body) in (0, 4),  # Info-ZIP Unix
    0x7875: _unix_ids_valid,
    0xCAFE: lambda body: not body,  # JAR marker
}
# Extra fields that hold text: version (1 byte) and CRC-32 (4 bytes), then UTF-8.
_TEXT_EXTRAS = {0x7075: "Unicode path", 0x6375: "Unicode comment"}
_TEXT_EXTRA_HEADER_BYTES = 5


@dataclass
class ZipLayout:
    """What the walk found: unaccounted bytes or unknown fields, and text held in extras."""

    problems: list[str] = field(default_factory=list)
    extra_texts: list[tuple[str, str]] = field(default_factory=list)


def _read_exact(raw: BinaryIO, offset: int, size: int) -> bytes:
    raw.seek(offset)
    data = raw.read(size)
    if len(data) != size:
        raise _Truncated(offset)
    return data


class _Truncated(Exception):
    """A record runs past the end of the archive."""


def _check_extras(label: str, extra: bytes, layout: ZipLayout) -> None:
    position = 0
    while position < len(extra):
        if position + 4 > len(extra):
            layout.problems.append(f"{label}: extra field cut short")
            return
        kind, size = struct.unpack_from("<HH", extra, position)
        body = extra[position + 4 : position + 4 + size]
        if len(body) != size:
            layout.problems.append(f"{label}: extra field 0x{kind:04x} runs past its header")
            return
        if kind in _TEXT_EXTRAS:
            text = body[_TEXT_EXTRA_HEADER_BYTES:]
            try:
                layout.extra_texts.append((f"{label} ({_TEXT_EXTRAS[kind]})", text.decode("utf-8")))
            except UnicodeDecodeError:
                layout.problems.append(f"{label}: {_TEXT_EXTRAS[kind]} field is not UTF-8")
        elif kind not in _NUMERIC_EXTRAS:
            layout.problems.append(f"{label}: unknown extra field 0x{kind:04x} ({size} bytes)")
        elif not _NUMERIC_EXTRAS[kind](body):
            layout.problems.append(f"{label}: extra field 0x{kind:04x} is malformed ({size} bytes)")
        elif body:
            # Numbers read as text find nothing, but text placed in them would be found.
            layout.extra_texts.append((f"{label} (extra 0x{kind:04x})", body.decode("latin-1")))
        position += 4 + size


def _descriptor_end(raw: BinaryIO, info: zipfile.ZipInfo, start: int, boundary: int) -> int | None:
    """Where a valid data descriptor at `start` ends, if one ends exactly at `boundary`.

    A descriptor holds the member's CRC-32 and sizes, with or without its signature, and with
    32-bit or (ZIP64) 64-bit sizes; any other bytes there are not a descriptor.
    """
    for signed in (True, False):
        for wide in (False, True):
            size_format = "<QQ" if wide else "<II"
            length = (4 if signed else 0) + 4 + struct.calcsize(size_format)
            if start + length != boundary:
                continue
            data = _read_exact(raw, start, length)
            if signed and not data.startswith(_DESCRIPTOR_SIGNATURE):
                continue
            body = data[4:] if signed else data
            (crc,) = struct.unpack_from("<I", body)
            compressed, uncompressed = struct.unpack_from(size_format, body, 4)
            if (crc, compressed, uncompressed) == (info.CRC, info.compress_size, info.file_size):
                return boundary
    return None


def _end_records(raw: BinaryIO, size: int, layout: ZipLayout) -> tuple[int, int] | None:
    """The central directory's recorded size and where it must end.

    The end record must close the file exactly, and the directory must end where the ZIP64
    end record, or else the end record, begins.
    """
    tail_start = max(0, size - _END_RECORD_BYTES - _MAX_COMMENT_BYTES)
    tail = _read_exact(raw, tail_start, size - tail_start)
    found = tail.rfind(_END_SIGNATURE)
    if found < 0:
        layout.problems.append("no end record")
        return None
    end_offset = tail_start + found
    record = tail[found : found + _END_RECORD_BYTES]
    # Total entries, directory size and offset, comment length (APPNOTE 4.3.16).
    entries, directory_size, directory_offset, comment_length = struct.unpack_from(
        "<HIIH", record, 10
    )
    closes_at = end_offset + _END_RECORD_BYTES + comment_length
    if closes_at != size:
        layout.problems.append(f"{size - closes_at} bytes after the end record")
    directory_end = end_offset
    zip64 = _ZIP64_MARKER_32 in (directory_size, directory_offset) or entries == _ZIP64_MARKER_16
    locator_offset = end_offset - _ZIP64_LOCATOR_BYTES
    if locator_offset >= 0 and _read_exact(raw, locator_offset, 4) == _ZIP64_LOCATOR_SIGNATURE:
        zip64 = True
    if zip64:
        locator = _read_exact(raw, locator_offset, _ZIP64_LOCATOR_BYTES)
        if not locator.startswith(_ZIP64_LOCATOR_SIGNATURE):
            layout.problems.append("ZIP64 end locator missing")
            return None
        (record_offset,) = struct.unpack_from("<Q", locator, 8)
        header = _read_exact(raw, record_offset, 12)
        (record_size,) = struct.unpack_from("<Q", header, 4)
        if not header.startswith(_ZIP64_END_SIGNATURE):
            layout.problems.append("ZIP64 end record missing")
            return None
        if record_size != _ZIP64_END_RECORD_SIZE_FIELD:
            layout.problems.append(f"ZIP64 end record holds {record_size - 44} extra bytes")
        if record_offset + 12 + record_size != locator_offset:
            layout.problems.append("bytes between the ZIP64 end records")
        body = _read_exact(raw, record_offset, 56)
        directory_size, _ = struct.unpack_from("<QQ", body, 40)
        directory_end = record_offset
    return directory_size, directory_end


def check_layout(raw: BinaryIO, size: int, archive: zipfile.ZipFile) -> ZipLayout:
    """Walk the archive and report every byte that is not part of a known record."""
    layout = ZipLayout()
    try:
        bounds = _end_records(raw, size, layout)
        if bounds is None:
            return layout
        directory_size, directory_end = bounds
        # zipfile adjusts offsets for bytes in front of the archive; `start_dir` is the real
        # directory offset, so all positions below are real file positions.
        directory_offset = archive.start_dir
        if directory_offset + directory_size != directory_end:
            layout.problems.append("bytes between the central directory and the end records")
        members = sorted(archive.infolist(), key=lambda info: info.header_offset)
        local_names: dict[int, bytes] = {}
        # Local records: each starts where the previous one ended, from offset 0.
        position = 0
        for index, info in enumerate(members):
            label = info.filename
            if info.header_offset != position:
                layout.problems.append(
                    f"{info.header_offset - position} bytes before {label!r}"
                    if info.header_offset > position
                    else f"{label!r} overlaps the record before it"
                )
            header = _read_exact(raw, info.header_offset, _LOCAL_HEADER_BYTES)
            if not header.startswith(_LOCAL_SIGNATURE):
                layout.problems.append(f"{label!r}: no local header")
                return layout
            name_length, extra_length = struct.unpack_from("<HH", header, 26)
            local_names[id(info)] = _read_exact(
                raw, info.header_offset + _LOCAL_HEADER_BYTES, name_length
            )
            extra_start = info.header_offset + _LOCAL_HEADER_BYTES + name_length
            _check_extras(f"{label} (local)", _read_exact(raw, extra_start, extra_length), layout)
            data_end = extra_start + extra_length + info.compress_size
            boundary = (
                members[index + 1].header_offset if index + 1 < len(members) else directory_offset
            )
            if info.flag_bits & _DATA_DESCRIPTOR_FLAG and data_end != boundary:
                position = _descriptor_end(raw, info, data_end, boundary) or data_end
            else:
                position = data_end
        if position != directory_offset:
            layout.problems.append(
                f"{directory_offset - position} bytes before the central directory"
                if directory_offset > position
                else "the last member overlaps the central directory"
            )
        # Central records: back to back, filling the directory exactly, in `infolist` order.
        position = directory_offset
        for info in archive.infolist():
            header = _read_exact(raw, position, _CENTRAL_HEADER_BYTES)
            if not header.startswith(_CENTRAL_SIGNATURE):
                layout.problems.append("central directory record missing")
                return layout
            name_length, extra_length, comment_length = struct.unpack_from("<HHH", header, 28)
            name = _read_exact(raw, position + _CENTRAL_HEADER_BYTES, name_length)
            if local_names.get(id(info)) != name:
                # A reader opens members by the central name; a local name that differs is
                # never read (and folder entries are never opened at all).
                layout.problems.append(f"{info.filename!r}: local header name differs")
            extra_start = position + _CENTRAL_HEADER_BYTES + name_length
            label = f"{name.decode('utf-8', errors='replace')} (central)"
            _check_extras(label, _read_exact(raw, extra_start, extra_length), layout)
            position = extra_start + extra_length + comment_length
        if position != directory_end:
            layout.problems.append("central directory holds bytes outside its records")
    except _Truncated as truncated:
        layout.problems.append(f"record at offset {truncated.args[0]} runs past the end")
    return layout
