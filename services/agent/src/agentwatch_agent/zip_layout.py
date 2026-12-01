"""Account for every byte of a zip archive, so nothing is shared that no reader shows (A07).

`zipfile` reads members through the central directory and ignores everything else, so bytes
before the first member, between members, after the end record, in a data descriptor's place
or in an unknown extra field travel with the archive unread. It also stops reading a member at
its declared size, so stored bytes past that size, or bytes after the end of a member's
compressed stream, are never read either, though other tools may extract them.

`check_layout` walks the archive in order (local headers, member data, data descriptors, the
central directory, the ZIP64 end records and the end record with its comment) and reports
anything that is not one of them; zero bytes after the end record are padding and allowed.
Each member's data must decode to exactly its declared size and end exactly where its record
does; stored, deflate and bzip2 members are decoded, and other compression methods are refused.
Each local header must agree with its central record on the name, flags, compression method,
CRC and sizes, since `zipfile` reads the central record and a streaming reader the local
header. Extra fields must be of a known kind with a valid structure; the name in a Unicode
path field is returned to be checked as a name, and the text in a Unicode comment field and the
bytes of every numeric field, read as text, to be checked as text. Records are read with
bounded seeks, and a member's data is read only up to a size limit.
"""

import bz2
import struct
import zipfile
import zlib
from dataclasses import dataclass, field
from typing import BinaryIO

_LOCAL_SIGNATURE = b"PK\x03\x04"
_CENTRAL_SIGNATURE = b"PK\x01\x02"
_END_SIGNATURE = b"PK\x05\x06"
_ZIP64_END_SIGNATURE = b"PK\x06\x06"
_ZIP64_LOCATOR_SIGNATURE = b"PK\x06\x07"
_DESCRIPTOR_SIGNATURE = b"PK\x07\x08"
_SIGNATURE_BYTES = 4
# Record sizes and the offsets of the fields read from them (APPNOTE 4.3.7, 4.3.12, 4.3.14-16).
_LOCAL_HEADER_BYTES = 30
_LOCAL_FLAGS_AT = 6
_LOCAL_CRC_AT = 14
_LOCAL_NAME_LENGTH_AT = 26
_CENTRAL_HEADER_BYTES = 46
_CENTRAL_NAME_LENGTH_AT = 28
_END_RECORD_BYTES = 22
_END_RECORD_ENTRIES_AT = 10
_NO_COMMENT = b"\x00\x00"
_ZIP64_LOCATOR_BYTES = 20
_ZIP64_LOCATOR_RECORD_OFFSET_AT = 8
# A ZIP64 end record is its signature and an 8-byte size field, then the size field's count of
# bytes: 44 without an extensible data sector.
_ZIP64_END_RECORD_HEADER_BYTES = _SIGNATURE_BYTES + 8
_ZIP64_END_RECORD_SIZE_AT = _SIGNATURE_BYTES
_ZIP64_END_RECORD_SIZE_FIELD = 44
_ZIP64_END_RECORD_BYTES = _ZIP64_END_RECORD_HEADER_BYTES + _ZIP64_END_RECORD_SIZE_FIELD
_ZIP64_DIRECTORY_SIZE_AT = 40
_EXTRA_HEADER_BYTES = 4
_ZIP64_EXTRA = 0x0001
# A local ZIP64 field holds both sizes, 8 bytes each (APPNOTE 4.5.3).
_ZIP64_LOCAL_SIZES_BYTES = 16
_CRC_BYTES = 4
_MAX_COMMENT_BYTES = 0xFFFF
_ENCRYPTED_FLAG = 0x1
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
    _ZIP64_EXTRA: _zip64_valid,
    0x000A: _ntfs_valid,
    0x5455: _timestamp_valid,
    0x5855: lambda body: len(body) in (8, 12),  # Info-ZIP Unix, old form (macOS `ditto`)
    0x7855: lambda body: len(body) in (0, 4),  # Info-ZIP Unix
    0x7875: _unix_ids_valid,
    0xCAFE: lambda body: not body,  # JAR marker
}
# Extra fields that hold text: version (1 byte) and CRC-32 (4 bytes), then UTF-8.
_UNICODE_PATH_EXTRA = 0x7075
_TEXT_EXTRAS = {_UNICODE_PATH_EXTRA: "Unicode path", 0x6375: "Unicode comment"}
_TEXT_EXTRA_HEADER_BYTES = 5


@dataclass
class ZipLayout:
    """What the walk found: unaccounted bytes or unknown fields, and text held in extras.

    `extra_names` holds the names in Unicode path fields, to be judged as file names;
    `extra_texts` holds comments and the bytes of numeric fields, to be judged as text.
    """

    problems: list[str] = field(default_factory=list)
    extra_names: list[tuple[str, str]] = field(default_factory=list)
    extra_texts: list[tuple[str, str]] = field(default_factory=list)


def _read_exact(raw: BinaryIO, offset: int, size: int) -> bytes:
    if offset < 0:
        # A record that would start before the file, such as a ZIP64 locator in a tiny file.
        raise _Truncated(offset)
    try:
        raw.seek(offset)
    except (ValueError, OverflowError):
        # An offset too large to seek to (a ZIP64 field of 2**63 or more): past any file.
        raise _Truncated(offset) from None
    data = raw.read(size)
    if len(data) != size:
        raise _Truncated(offset)
    return data


class _Truncated(Exception):
    """A record runs past the end of the archive."""


def _check_extras(label: str, extra: bytes, layout: ZipLayout) -> None:
    position = 0
    while position < len(extra):
        if position + _EXTRA_HEADER_BYTES > len(extra):
            layout.problems.append(f"{label}: extra field cut short")
            return
        kind, size = struct.unpack_from("<HH", extra, position)
        body_start = position + _EXTRA_HEADER_BYTES
        body = extra[body_start : body_start + size]
        if len(body) != size:
            layout.problems.append(f"{label}: extra field 0x{kind:04x} runs past its header")
            return
        if kind in _TEXT_EXTRAS:
            text = body[_TEXT_EXTRA_HEADER_BYTES:]
            try:
                decoded = text.decode("utf-8")
            except UnicodeDecodeError:
                layout.problems.append(f"{label}: {_TEXT_EXTRAS[kind]} field is not UTF-8")
            else:
                # A Unicode path field holds the member's name, as readers show it.
                texts = layout.extra_names if kind == _UNICODE_PATH_EXTRA else layout.extra_texts
                texts.append((f"{label} ({_TEXT_EXTRAS[kind]})", decoded))
        elif kind not in _NUMERIC_EXTRAS:
            layout.problems.append(f"{label}: unknown extra field 0x{kind:04x} ({size} bytes)")
        elif not _NUMERIC_EXTRAS[kind](body):
            layout.problems.append(f"{label}: extra field 0x{kind:04x} is malformed ({size} bytes)")
        elif body:
            # Numbers read as text find nothing, but text placed in them would be found.
            layout.extra_texts.append((f"{label} (extra 0x{kind:04x})", body.decode("latin-1")))
        position = body_start + size


def _descriptor_end(raw: BinaryIO, info: zipfile.ZipInfo, start: int, boundary: int) -> int | None:
    """Where a valid data descriptor at `start` ends, if one ends exactly at `boundary`.

    A descriptor holds the member's CRC-32 and sizes, with or without its signature, and with
    32-bit or (ZIP64) 64-bit sizes; any other bytes there are not a descriptor.
    """
    for signed in (True, False):
        for wide in (False, True):
            size_format = "<QQ" if wide else "<II"
            signature_bytes = _SIGNATURE_BYTES if signed else 0
            length = signature_bytes + _CRC_BYTES + struct.calcsize(size_format)
            if start + length != boundary:
                continue
            data = _read_exact(raw, start, length)
            if signed and not data.startswith(_DESCRIPTOR_SIGNATURE):
                continue
            body = data[signature_bytes:]
            (crc,) = struct.unpack_from("<I", body)
            compressed, uncompressed = struct.unpack_from(size_format, body, _CRC_BYTES)
            if (crc, compressed, uncompressed) == (info.CRC, info.compress_size, info.file_size):
                return boundary
    return None


def _local_zip64_sizes(extra: bytes) -> tuple[int, int] | None:
    """The uncompressed and compressed sizes a local ZIP64 extra field holds, if it has one."""
    position = 0
    while position + _EXTRA_HEADER_BYTES <= len(extra):
        kind, size = struct.unpack_from("<HH", extra, position)
        body_start = position + _EXTRA_HEADER_BYTES
        fits = body_start + _ZIP64_LOCAL_SIZES_BYTES <= len(extra)
        if kind == _ZIP64_EXTRA and size >= _ZIP64_LOCAL_SIZES_BYTES and fits:
            usize, csize = struct.unpack_from("<QQ", extra, body_start)
            return usize, csize
        position = body_start + size
    return None


def _local_header_problem(header: bytes, extra: bytes, info: zipfile.ZipInfo) -> str | None:
    """How a local header disagrees with its central record, or None when it agrees.

    `zipfile` reads a member as its central record describes it, but a streaming reader (Java's
    `ZipInputStream`, `bsdtar` reading a stream) trusts the local header. Different flags, a
    different compression method, CRC or sizes would let such a reader decode content this
    check never saw. With a data descriptor each of the local CRC and sizes may be zero, as the
    descriptor follows the data; ZIP64 sizes are read from the local ZIP64 extra field.
    """
    flags, method = struct.unpack_from("<HH", header, _LOCAL_FLAGS_AT)
    crc, csize, usize = struct.unpack_from("<III", header, _LOCAL_CRC_AT)
    if method != info.compress_type:
        return (
            f"local header gives compression method {method}, central record {info.compress_type}"
        )
    if flags != info.flag_bits:
        return f"local header flags 0x{flags:04x} differ from central 0x{info.flag_bits:04x}"
    if _ZIP64_MARKER_32 in (csize, usize):
        sizes = _local_zip64_sizes(extra)
        if sizes is None:
            return "local header gives ZIP64 sizes without a ZIP64 field"
        usize, csize = sizes
    actual = (info.CRC, info.compress_size, info.file_size)
    if flags & _DATA_DESCRIPTOR_FLAG:
        # Each field may be left zero for the descriptor: Info-ZIP writing to a pipe gives the
        # real uncompressed size but a zero CRC and compressed size.
        agrees = all(local in (0, value) for local, value in zip((crc, csize, usize), actual))
    else:
        agrees = (crc, csize, usize) == actual
    if not agrees:
        return "local header CRC or sizes differ from the central record"
    return None


def _stream_problem(
    raw: BinaryIO, info: zipfile.ZipInfo, data_start: int, max_member_bytes: int
) -> str | None:
    """Why a member's data holds bytes its reader never returns, or None when it holds none.

    `zipfile` stops reading at the declared size, so stored bytes past it, compressed data
    that decodes to more, and bytes after the end of the compressed stream are never shown,
    though other tools may extract them. A member's data must decode to exactly its declared
    size and end exactly at its compressed size.
    """
    if info.flag_bits & _ENCRYPTED_FLAG:
        return None  # Its content cannot be read at all, and the member is refused for that.
    if info.compress_type == zipfile.ZIP_STORED:
        if info.compress_size != info.file_size:
            return f"stored data is {info.compress_size} bytes for a {info.file_size}-byte file"
        return None
    if info.file_size > max_member_bytes:
        return None  # The member itself is refused as too large to check.
    if info.compress_size > max_member_bytes:
        # A small file in a large stream: not read into memory, and refused.
        return f"compressed data is larger than the {max_member_bytes}-byte limit to check"
    if info.compress_type == zipfile.ZIP_DEFLATED:
        stream = _deflate_stream(_read_exact(raw, data_start, info.compress_size), info.file_size)
    elif info.compress_type == zipfile.ZIP_BZIP2:
        stream = _bzip2_stream(_read_exact(raw, data_start, info.compress_size), info.file_size)
    else:
        return f"compression method {info.compress_type} cannot be checked byte for byte"
    decoded, ended, unused = stream
    if decoded > info.file_size:
        return f"data decodes to more than its {info.file_size} bytes"
    if not ended or decoded != info.file_size:
        return "compressed data ends before its declared size"
    if unused:
        return f"{unused} bytes after the end of its compressed data"
    return None


def _deflate_stream(data: bytes, file_size: int) -> tuple[int, bool, int]:
    """Bytes decoded (at most one past `file_size`), whether the stream ended, bytes after it."""
    decompressor = zlib.decompressobj(-zlib.MAX_WBITS)
    try:
        decoded = len(decompressor.decompress(data, file_size + 1))
    except zlib.error:
        return 0, False, 0
    return decoded, decompressor.eof, len(decompressor.unused_data)


def _bzip2_stream(data: bytes, file_size: int) -> tuple[int, bool, int]:
    """As `_deflate_stream`, for a bzip2 member."""
    decompressor = bz2.BZ2Decompressor()
    try:
        decoded = len(decompressor.decompress(data, file_size + 1))
    except (OSError, EOFError):
        return 0, False, 0
    return decoded, decompressor.eof, len(decompressor.unused_data)


def _end_record_in(tail: bytes) -> int | None:
    """Where in the archive's tail the end record starts, chosen as `zipfile` chooses it.

    The record's own fields can hold its signature's bytes, so the last signature is not
    necessarily the record: like `zipfile`, the last 22 bytes are taken first when they are an
    end record without a comment, and only then the last signature in the tail.
    """
    last = len(tail) - _END_RECORD_BYTES
    if last >= 0 and tail.startswith(_END_SIGNATURE, last) and tail.endswith(_NO_COMMENT):
        return last
    found = tail.rfind(_END_SIGNATURE)
    return found if found >= 0 else None


def _end_records(raw: BinaryIO, size: int, layout: ZipLayout) -> tuple[int, int] | None:
    """The central directory's recorded size and where it must end.

    The end record must close the file, apart from zero padding, and the directory must end
    where the ZIP64 end record, or else the end record, begins.
    """
    tail_start = max(0, size - _END_RECORD_BYTES - _MAX_COMMENT_BYTES)
    tail = _read_exact(raw, tail_start, size - tail_start)
    found = _end_record_in(tail)
    if found is None:
        layout.problems.append("no end record")
        return None
    end_offset = tail_start + found
    record = tail[found : found + _END_RECORD_BYTES]
    if len(record) != _END_RECORD_BYTES:
        layout.problems.append("end record cut short")
        return None
    # Total entries, directory size and offset, comment length (APPNOTE 4.3.16).
    entries, directory_size, directory_offset, comment_length = struct.unpack_from(
        "<HIIH", record, _END_RECORD_ENTRIES_AT
    )
    closes_at = end_offset + _END_RECORD_BYTES + comment_length
    after = tail[closes_at - tail_start :]
    if closes_at > size:
        layout.problems.append("the end record's comment runs past the end of the file")
    elif after.strip(b"\x00"):
        # Zero bytes alone are padding (`bsdtar` writing to a pipe fills its last block with
        # them) and carry nothing; anything else after the record is shared unread.
        layout.problems.append(f"{len(after)} bytes after the end record")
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
        (record_offset,) = struct.unpack_from("<Q", locator, _ZIP64_LOCATOR_RECORD_OFFSET_AT)
        header = _read_exact(raw, record_offset, _ZIP64_END_RECORD_HEADER_BYTES)
        (record_size,) = struct.unpack_from("<Q", header, _ZIP64_END_RECORD_SIZE_AT)
        if not header.startswith(_ZIP64_END_SIGNATURE):
            layout.problems.append("ZIP64 end record missing")
            return None
        if record_size != _ZIP64_END_RECORD_SIZE_FIELD:
            extra_bytes = record_size - _ZIP64_END_RECORD_SIZE_FIELD
            layout.problems.append(f"ZIP64 end record holds {extra_bytes} extra bytes")
        if record_offset + _ZIP64_END_RECORD_HEADER_BYTES + record_size != locator_offset:
            layout.problems.append("bytes between the ZIP64 end records")
        body = _read_exact(raw, record_offset, _ZIP64_END_RECORD_BYTES)
        (directory_size,) = struct.unpack_from("<Q", body, _ZIP64_DIRECTORY_SIZE_AT)
        directory_end = record_offset
    return directory_size, directory_end


def check_layout(
    raw: BinaryIO, size: int, archive: zipfile.ZipFile, max_member_bytes: int
) -> ZipLayout:
    """Walk the archive and report every byte that is not part of a known record.

    A member's data is decoded to check that its stream ends exactly where its record does;
    one whose data is larger than `max_member_bytes` is not read.
    """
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
            name_length, extra_length = struct.unpack_from("<HH", header, _LOCAL_NAME_LENGTH_AT)
            local_names[id(info)] = _read_exact(
                raw, info.header_offset + _LOCAL_HEADER_BYTES, name_length
            )
            extra_start = info.header_offset + _LOCAL_HEADER_BYTES + name_length
            local_extra = _read_exact(raw, extra_start, extra_length)
            _check_extras(f"{label} (local)", local_extra, layout)
            if problem := _local_header_problem(header, local_extra, info):
                layout.problems.append(f"{label!r}: {problem}")
            data_start = extra_start + extra_length
            if problem := _stream_problem(raw, info, data_start, max_member_bytes):
                layout.problems.append(f"{label!r}: {problem}")
            data_end = data_start + info.compress_size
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
            name_length, extra_length, comment_length = struct.unpack_from(
                "<HHH", header, _CENTRAL_NAME_LENGTH_AT
            )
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
        offset = truncated.args[0]
        layout.problems.append(
            f"record at offset {offset} runs past the end"
            if offset >= 0
            else "a record would start before the file"
        )
    except struct.error:
        # Every read above is sized to its record first; this keeps a malformed archive that
        # still gets past those checks a layout problem rather than a crash.
        layout.problems.append("a record is malformed")
    return layout
