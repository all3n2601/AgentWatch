"""Check an evidence bundle before sharing it, and refuse it if anything sensitive is left (A07).

`check_bundle` reads a folder or a `.zip` file and never changes it. Every file is scanned,
hidden files included, and every file and folder name is checked, empty folders and the
bundle's own name included, because everything in a bundle is shared. Findings use the same
rules as `redact` (`trace-redaction-v2`), so a copy written by `redact` passes unless it was
edited afterwards.

`.json` files are parsed and every string value and object key is checked, so an escaped Windows
path (`C:\\\\Users`) is read as the path it is, and a repeated key, whose earlier value a normal
parser drops, is still checked. A string held under a secret name (`"api_key": "..."`,
`"db.password"`, an `Authorization` or `Cookie` header), alone or in a list, is a finding, as
`redact` replaces it. `.jsonl` files are parsed line by line. A `.json` or `.jsonl` file that does
not parse is refused, as `redact` refuses to copy it. Other files are checked as UTF-8 text, line
by line (lines split on `\\n` only, as an editor counts them) and then as a whole, so a secret
split across lines (`password:` then the value on the next line) is found too. A text line that
is a JSON object or array is also checked field by field, and a line with escaped backslashes is
also checked unescaped.

In a `.zip`, every member is read, including members that repeat a name; the archive's and each
member's comments and the text in Unicode comment fields are checked as text, the stored name
where it differs from the one `zipfile` shows and the name in a Unicode path field are checked
as names; and every other byte must belong to a known record (`zip_layout.check_layout`): bytes
before, between or after the records (zero padding after the end record aside), in place of a
data descriptor, in an unknown or oversized extra field, or in a member's data beyond what its
stream decodes to are refused, since a copy carries them though `zipfile` never reads them. A
local header that disagrees with its central record (name, flags, method, CRC or sizes) is
refused, since a streaming reader trusts it instead.

The bundle is refused when any file has a finding or cannot be checked: not UTF-8 text (such as
images, nested archives or `.DS_Store`), larger than `MAX_FILE_BYTES`, JSON that does not parse
or is nested too deeply, an encrypted, damaged or unsupported zip member, a zip folder entry
that holds data, a zip name holding a NUL character, a symbolic link or junction (never
entered), a file that is not a regular file, or a folder that cannot be listed. Something that
could not be read is never reported as clean. Findings give the file, the line or JSON location
and the kinds found, never the value, and file names and JSON keys in the report are themselves
redacted, with control characters escaped so a name cannot start or hide an output line. A
bundle with no files is an error (exit 2) unless a folder name, comment or record in it is
already refused. Extended file attributes (macOS xattrs) are not part of the check; share a zip
made without them.

A `redact` copy made before this check existed is refused: two of the limitations its
`redaction.json` records gave examples that the rules match. Make the copy again.
"""

import json
import lzma
import os
import re
import zipfile
import zlib
from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Literal, TypedDict

from agentwatch_agent.redacted_copy import MANIFEST_FILE as REDACTION_MANIFEST
from agentwatch_agent.redacted_copy import is_link
from agentwatch_agent.redaction import (
    LIMITATIONS,
    REDACTION_METHOD,
    is_secret_name,
    is_secret_value,
    redact_name,
    redact_text,
)
from agentwatch_agent.zip_layout import check_layout

CHECK_METHOD = "evidence-redaction-check-v1"
CLEAN, REFUSED = "clean", "refused"
# Evidence files are at most tens of MB; a larger file is not read rather than read slowly.
MAX_FILE_BYTES = 256 * 1024 * 1024
_ZIP_ENCRYPTED_FLAG = 0x1
# Where a `redact` manifest (`redaction.json`) holds file names: each copied file's `path` and
# each file left out.
_MANIFEST_NAMES = re.compile(r"/files/\d+/path|/not_copied/\d+")
_NUL_IN_NAME = "name holds a NUL character, so tools show it differently"
# A backslash as JSON and Python `repr` write it.
_ESCAPED_BACKSLASH = "\\\\"
# Shown escaped so a crafted name cannot start a new output line or send terminal codes.
# Lone surrogates (from a `\ud800` escape in JSON) are escaped too: UTF-8 cannot print them.
_UNPRINTABLE = re.compile(
    r"[\x00-\x1f\x7f-\x9f\u2028\u2029\u202a-\u202e\u2066-\u2069\ud800-\udfff]"
)
# A character that makes a line more than blank (`\r` ends a line split on `\n` only).
_NOT_BLANK = re.compile(r"[^\n \t\f\v\r]")
# What reading one file or zip member can raise when it is unreadable, damaged, encrypted or
# compressed with an unsupported method (RuntimeError covers a password-protected member).
_READ_ERRORS = (
    OSError,
    EOFError,
    RuntimeError,
    NotImplementedError,
    zipfile.BadZipFile,
    zlib.error,
    lzma.LZMAError,
    ValueError,  # includes UnicodeDecodeError, for a member whose stored name is not UTF-8
)


class _PairList(list[tuple[str, "JsonValue"]]):
    """A JSON object as its key-value pairs, so a repeated key keeps every value."""


type JsonValue = str | int | float | bool | None | list[JsonValue] | _PairList
type Kinds = dict[str, int]


class Finding(TypedDict):
    file: str
    location: str
    kinds: Kinds


class Unscanned(TypedDict):
    file: str
    reason: str


class CheckReport(TypedDict):
    method: str
    redaction_method: str
    bundle: str
    files_scanned: int
    findings: list[Finding]
    unscanned: list[Unscanned]
    totals: Kinds
    verdict: Literal["clean", "refused"]
    limitations: list[str]


class BundleError(ValueError):
    """The bundle cannot be checked at all: missing, not a folder or zip, or empty."""


class _Unscannable(Exception):
    """One file cannot be checked; the reason is safe to report."""


@dataclass(frozen=True)
class _Entry:
    """One file in the bundle, by its path inside the bundle, or why it cannot be read."""

    name: str
    size_bytes: int = 0
    unreadable: str | None = None


def sensitive_kinds(text: str) -> Kinds:
    """Sensitive values in text, counted by kind; the values themselves are not returned."""
    _, counts = redact_text(text)
    return counts


def _escape(text: str) -> str:
    """Control codes shown escaped, so a crafted name cannot start a new output line."""
    return _UNPRINTABLE.sub(lambda match: f"\\u{ord(match.group()):04x}", text)


def _safe(text: str) -> str:
    """Text fit for the report: keys and comments can hold a path or address, or control codes."""
    return _escape(redact_text(text)[0])


def _safe_name(name: str) -> str:
    """A file or folder name fit for the report, redacted part by part like `_name_kinds`."""
    return _escape(redact_name(name)[0])


def _name_kinds(name: str) -> Kinds:
    """Sensitive values in a relative name, judged part by part (`redact_name`)."""
    return redact_name(name)[1]


def _pointer_segment(key: str) -> str:
    return _safe(key).replace("~", "~0").replace("/", "~1")


def _check_json_value(
    value: JsonValue,
    pointer: str,
    findings: list[tuple[str, Kinds]],
    names: re.Pattern[str] | None = None,
) -> None:
    """Check a parsed value; strings at a pointer that `names` matches are file names."""
    if isinstance(value, str):
        is_name = names is not None and names.fullmatch(pointer) is not None
        if kinds := (_name_kinds(value) if is_name else sensitive_kinds(value)):
            findings.append((pointer or "/", kinds))
    elif isinstance(value, _PairList):
        for key, item in value:
            child = f"{pointer}/{_pointer_segment(key)}"
            if kinds := sensitive_kinds(key):
                findings.append((f"{child} (key)", kinds))
            if is_secret_name(key):
                _check_secret_field(item, child, findings)
            else:
                _check_json_value(item, child, findings, names)
    elif isinstance(value, list):
        for index, item in enumerate(value):
            _check_json_value(item, f"{pointer}/{index}", findings, names)


def _check_secret_field(value: JsonValue, pointer: str, findings: list[tuple[str, Kinds]]) -> None:
    """A value under a secret name: a plain string, alone or in a list, is a secret whole.

    `redact` replaces exactly these, with the same count, so the two commands agree.
    """
    if is_secret_value(value):
        findings.append((pointer, {"secret_assignment": 1}))
    elif isinstance(value, list) and not isinstance(value, _PairList):
        for index, item in enumerate(value):
            _check_secret_field(item, f"{pointer}/{index}", findings)
    else:
        _check_json_value(value, pointer, findings)


def _parse_json(text: str) -> JsonValue:
    """Parse JSON keeping repeated keys; ValueError covers integers over Python's limit."""
    return json.loads(text, object_pairs_hook=_PairList)


def _check_parsed(
    text: str, prefix: str, names: re.Pattern[str] | None = None
) -> list[tuple[str, Kinds]] | None:
    """Findings in one JSON document, or None when it does not parse."""
    try:
        value = _parse_json(text)
    except ValueError:
        return None
    findings: list[tuple[str, Kinds]] = []
    _check_json_value(value, "", findings, names)
    return [(f"{prefix}{where}", kinds) for where, kinds in findings]


def _positive_difference(found: Kinds, *already: Kinds) -> Kinds:
    remaining = Counter(found)
    for counted in already:
        remaining.subtract(counted)
    return {kind: count for kind, count in remaining.items() if count > 0}


def _content_lines(text: str) -> Iterator[tuple[int, str]]:
    """Each line holding more than blanks, with its number; lines split on `\\n` only.

    Lines are numbered as an editor numbers them. Blank lines hold nothing to find, so they are
    skipped without being built: a regular-expression search passes over a run of them and
    `str.count` keeps the numbering, which keeps a file of blank lines cheap in time and memory.
    """
    position = 0
    counted_to = 0
    number = 1
    while (content := _NOT_BLANK.search(text, position)) is not None:
        start = text.rfind("\n", 0, content.start()) + 1
        end = text.find("\n", content.start())
        end = len(text) if end < 0 else end
        number += text.count("\n", counted_to, start)
        counted_to = start
        yield number, text[start:end].removesuffix("\r")
        position = end + 1


def _line_kinds(line: str, plain: Kinds) -> Kinds:
    """A text line's findings by kind, also reading it the way a tool that unescapes it would.

    A line that is a JSON object or array (a JSON log record) is also checked field by field,
    so the JSON-only rules apply, and a line holding escaped backslashes (`C:\\\\Users`, as
    JSON and Python `repr` write them) is also checked with them unescaped. `plain` is the
    line's findings under the rules alone; the largest count of each kind is kept.
    """
    found = Counter(plain)
    if _ESCAPED_BACKSLASH in line:
        found |= Counter(sensitive_kinds(line.replace(_ESCAPED_BACKSLASH, "\\")))
    if line.lstrip().startswith(("{", "[")):
        as_json: Counter[str] = Counter()
        try:
            parsed = _check_parsed(line, "")
        except RecursionError as error:
            raise _Unscannable("JSON nested too deeply to check") from error
        for _, kinds in parsed or []:
            as_json.update(kinds)
        found |= as_json
    return dict(found)


def _check_text(text: str) -> list[tuple[str, Kinds]]:
    """Line-by-line findings, plus any the rules only find across a line break."""
    findings: list[tuple[str, Kinds]] = []
    # Plain findings by line number, kept only for lines that have any.
    plain: dict[int, Kinds] = {}
    for number, line in _content_lines(text):
        if kinds := sensitive_kinds(line):
            plain[number] = kinds
        if line_kinds := _line_kinds(line, kinds):
            findings.append((f"line {number}", line_kinds))
    # The whole text is read with the plain rules, so it is compared with plain per-line
    # counts: a finding only JSON parsing or unescaping adds must not cancel one across lines.
    return findings + _spanning_findings(text, plain)


def _spanning_findings(text: str, plain: dict[int, Kinds]) -> list[tuple[str, Kinds]]:
    """Findings that only appear when lines are read together.

    `plain` holds each line's findings under the rules alone, by line number.
    """
    findings: list[tuple[str, Kinds]] = []
    # As the lines join: each line's one trailing `\r` removed.
    whole = sensitive_kinds(text.replace("\r\n", "\n").removesuffix("\r"))
    if not _positive_difference(whole, *plain.values()):
        return findings
    # Rare, so only then locate the matches that span two adjacent lines. Pairs with a blank
    # line are not tried; whatever the pairs do not account for is still reported below.
    spanning: list[Kinds] = []
    previous: tuple[int, str] | None = None
    for number, line in _content_lines(text):
        if previous is not None and previous[0] == number - 1:
            joined = sensitive_kinds(f"{previous[1]}\n{line}")
            already = (plain.get(number - 1, {}), plain.get(number, {}))
            if extra := _positive_difference(joined, *already):
                findings.append((f"lines {number - 1}-{number}", extra))
                spanning.append(extra)
        previous = (number, line)
    if rest := _positive_difference(whole, *plain.values(), *spanning):
        findings.append(("across several lines", rest))
    return findings


def _is_redact_manifest(name: str, text: str) -> bool:
    """Whether a file is a manifest written by this version of `redact`.

    Only `redaction.json` recording `REDACTION_METHOD` qualifies, wherever it sits (a zipped
    copy often keeps its folder), so another file of that name gets no exemption.
    """
    if PurePosixPath(name).name != REDACTION_MANIFEST:
        return False
    try:
        value = _parse_json(text)
    except (ValueError, RecursionError):
        return False
    return isinstance(value, _PairList) and ("method", REDACTION_METHOD) in value


def _check_content(name: str, data: bytes) -> list[tuple[str, Kinds]]:
    """Findings in one file as (location, kinds).

    A `.json` or `.jsonl` file that does not parse cannot be checked field by field, so it is
    refused rather than read as text, as `redact` refuses to copy it: as text, a secret field
    whose value holds a quote or is short would pass.
    """
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as error:
        raise _Unscannable("not UTF-8 text") from error
    lowered = name.lower()
    try:
        if lowered.endswith(".json"):
            # A manifest `redact` wrote lists the copied and left-out files by relative name;
            # those are judged as names, part by part, as the files' own names are.
            names = _MANIFEST_NAMES if _is_redact_manifest(name, text) else None
            parsed = _check_parsed(text, "", names)
            if parsed is None:
                raise _Unscannable("not valid JSON, so its fields cannot be checked")
            return parsed
        if lowered.endswith(".jsonl"):
            findings: list[tuple[str, Kinds]] = []
            for number, line in enumerate(text.split("\n"), start=1):
                line = line.removesuffix("\r")
                if not line.strip():
                    continue
                parsed = _check_parsed(line, f"line {number} ")
                if parsed is None:
                    raise _Unscannable(f"line {number} is not valid JSON, so it cannot be checked")
                findings.extend(parsed)
            return findings
        return _check_text(text)
    except RecursionError as error:
        raise _Unscannable("JSON nested too deeply to check") from error


def _folder_entries(folder: Path) -> tuple[list[tuple[_Entry, Path]], list[str]]:
    """Every file and every folder under folder, in a stable order.

    Files come with their paths; anything that cannot be read is listed as an entry. Folders
    are returned by relative path, since a folder's name is shared even when it is empty.
    """
    entries: list[tuple[_Entry, Path]] = []
    folders: list[str] = []

    def unlistable(error: OSError) -> None:
        location = Path(error.filename or folder)
        relative = location.relative_to(folder).as_posix() if location != folder else "."
        entries.append((_Entry(relative, unreadable="folder could not be listed"), location))

    for root, directories, files in os.walk(folder, onerror=unlistable, followlinks=False):
        here = Path(root)
        names = sorted([*directories, *files])
        # A linked folder (a symbolic link or a Windows junction) is refused, not entered.
        directories[:] = sorted(name for name in directories if not is_link(here / name))
        # A set: membership is tested once per entry, so a folder of many folders stays linear.
        subfolders = set(directories)
        for name in names:
            path = here / name
            relative = path.relative_to(folder).as_posix()
            if is_link(path):
                reason = "symbolic link or junction; include the files it points to instead"
                entries.append((_Entry(relative, unreadable=reason), path))
            elif name in subfolders:
                folders.append(relative)
            elif path.is_file():
                entries.append((_Entry(relative, path.stat().st_size), path))
            else:
                # A FIFO or socket: opening it could block, and it is not evidence.
                entries.append((_Entry(relative, unreadable="not a regular file"), path))
    return entries, folders


def _zip_entry(info: zipfile.ZipInfo) -> _Entry:
    if info.flag_bits & _ZIP_ENCRYPTED_FLAG:
        return _Entry(info.filename, info.file_size, unreadable="encrypted zip member")
    if info.is_dir():
        # A folder entry normally holds nothing; one that holds data is not read as a file.
        return _Entry(info.filename, info.file_size, unreadable="folder entry that holds data")
    return _Entry(info.filename, info.file_size)


def _comment_findings(
    label: str, comment: bytes, report: CheckReport, totals: Counter[str]
) -> None:
    """A zip comment is shared with the archive, so it is checked like a file's text."""
    if not comment:
        return
    try:
        text = comment.decode("utf-8")
    except UnicodeDecodeError:
        report["unscanned"].append({"file": label, "reason": "comment is not UTF-8 text"})
        return
    try:
        findings = _check_text(text)
    except _Unscannable as reason:
        report["unscanned"].append({"file": label, "reason": f"comment: {reason}"})
        return
    for location, kinds in findings:
        report["findings"].append(
            {"file": label, "location": f"comment {location}", "kinds": kinds}
        )
        totals.update(kinds)


def _read_folder_file(path: Path) -> bytes:
    with path.open("rb") as handle:
        return handle.read(MAX_FILE_BYTES + 1)


def _read_zip_member(archive: zipfile.ZipFile, info: zipfile.ZipInfo) -> bytes:
    # Opened by its entry, not its name: with repeated names, a name opens only the last.
    # A member's declared size can be wrong, so the read itself is bounded.
    with archive.open(info) as handle:
        return handle.read(MAX_FILE_BYTES + 1)


def _too_large() -> _Unscannable:
    return _Unscannable(f"larger than the {MAX_FILE_BYTES // (1024 * 1024)} MiB limit")


def _scan(
    entry: _Entry, read: Callable[[], bytes], report: CheckReport, totals: Counter[str]
) -> None:
    shown = _safe_name(entry.name)
    if name_kinds := _name_kinds(entry.name):
        report["findings"].append({"file": shown, "location": "file name", "kinds": name_kinds})
        totals.update(name_kinds)
    try:
        if entry.unreadable is not None:
            raise _Unscannable(entry.unreadable)
        if entry.size_bytes > MAX_FILE_BYTES:
            raise _too_large()
        try:
            data = read()
        except _READ_ERRORS as error:
            raise _Unscannable(f"could not be read ({type(error).__name__})") from error
        if len(data) > MAX_FILE_BYTES:
            raise _too_large()
        findings = _check_content(entry.name, data)
    except _Unscannable as reason:
        report["unscanned"].append({"file": shown, "reason": str(reason)})
        return
    report["files_scanned"] += 1
    for location, kinds in findings:
        report["findings"].append({"file": shown, "location": location, "kinds": kinds})
        totals.update(kinds)


def _empty_folder_entry(info: zipfile.ZipInfo) -> bool:
    # Its stored bytes need no check here: `check_layout` requires every member's data to
    # decode to exactly its declared size, here 0, whatever the compression method.
    return info.is_dir() and not info.file_size


def _check_name(name: str, report: CheckReport, totals: Counter[str]) -> None:
    """A name is shared even where there is no content to scan: an empty folder, a raw name."""
    if kinds := _name_kinds(name):
        report["findings"].append(
            {"file": _safe_name(name), "location": "file name", "kinds": kinds}
        )
        totals.update(kinds)


def _record_text(label: str, text: str, report: CheckReport, totals: Counter[str]) -> None:
    """Text carried in a zip's records rather than its members: names, comments, extras."""
    try:
        findings = _check_text(text)
    except _Unscannable as reason:
        report["unscanned"].append({"file": label, "reason": str(reason)})
        return
    for location, kinds in findings:
        report["findings"].append({"file": label, "location": location, "kinds": kinds})
        totals.update(kinds)


def _open_zip(bundle: Path, shown: str) -> zipfile.ZipFile:
    """Open a zip's directory; one `zipfile` cannot open is not a readable bundle (exit 2)."""
    try:
        return zipfile.ZipFile(bundle)
    except (zipfile.BadZipFile, NotImplementedError, ValueError) as error:
        # ValueError includes UnicodeDecodeError, for a name that is not UTF-8.
        raise BundleError(f"{shown} is not a readable zip file: {error}") from error


def _scan_zip(bundle: Path, shown: str, report: CheckReport, totals: Counter[str]) -> int:
    """Check every member, name, comment and record of a zip; return its number of files.

    Once the directory is open, every problem is a finding or an unchecked part of the report,
    so the bundle is refused with the report rather than dropped as unreadable.
    """
    with _open_zip(bundle, shown) as archive, bundle.open("rb") as raw:
        infos = archive.infolist()
        members = [info for info in infos if not _empty_folder_entry(info)]
        for info in infos:
            if _empty_folder_entry(info):
                _check_name(info.filename, report, totals)
            if info.orig_filename != info.filename:
                # `zipfile` shows a Unicode path field's name, or the name up to a NUL; other
                # tools show the stored name, so it is checked as well.
                _check_name(info.orig_filename, report, totals)
            if "\x00" in info.orig_filename:
                report["unscanned"].append(
                    {"file": _safe_name(info.orig_filename), "reason": _NUL_IN_NAME}
                )
        # Sorted by name, keeping archive order among repeated names.
        for info in sorted(members, key=lambda member: member.filename):
            _scan(
                _zip_entry(info),
                lambda info=info: _read_zip_member(archive, info),
                report,
                totals,
            )
        for info in infos:
            _comment_findings(
                f"{_safe_name(info.filename)} (zip member)", info.comment, report, totals
            )
        _comment_findings("(zip archive)", archive.comment, report, totals)
        layout = check_layout(raw, bundle.stat().st_size, archive, MAX_FILE_BYTES)
        for label, name in layout.extra_names:
            if kinds := _name_kinds(name):
                report["findings"].append(
                    {"file": _safe_name(label), "location": "file name", "kinds": kinds}
                )
                totals.update(kinds)
        for label, text in layout.extra_texts:
            _record_text(_safe_name(label), text, report, totals)
        for problem in layout.problems:
            report["unscanned"].append(
                {"file": "(zip archive)", "reason": f"zip layout: {_safe(problem)}"}
            )
    return len(members)


def check_bundle(bundle: Path) -> CheckReport:
    """Check a folder or `.zip` bundle; the report's verdict is `clean` or `refused`."""
    shown = _safe_name(bundle.name)
    report: CheckReport = {
        "method": CHECK_METHOD,
        "redaction_method": REDACTION_METHOD,
        "bundle": shown,
        "files_scanned": 0,
        "findings": [],
        "unscanned": [],
        "totals": {},
        "verdict": REFUSED,
        "limitations": [
            *LIMITATIONS,
            "A clean result means no rule matched, not that the bundle holds no secret",
            "Extended file attributes are not checked; share a zip made without them",
            "A manifest recording the redact method is trusted to list names; do not edit one",
        ],
    }
    totals: Counter[str] = Counter()
    if is_link(bundle):
        raise BundleError(f"{shown} is a symbolic link or junction; check its target")
    if kinds := _name_kinds(bundle.name):
        # The bundle's own name travels with it, as `redact` redacts its source folder's name.
        report["findings"].append({"file": shown, "location": "bundle name", "kinds": kinds})
        totals.update(kinds)
    if bundle.is_dir():
        entries, folders = _folder_entries(bundle)
        for name in folders:
            _check_name(name, report, totals)
        for entry, path in entries:
            _scan(entry, lambda path=path: _read_folder_file(path), report, totals)
        count = len(entries)
    elif bundle.is_file() and zipfile.is_zipfile(bundle):
        count = _scan_zip(bundle, shown, report, totals)
    elif bundle.exists():
        raise BundleError(f"{shown} is neither a folder nor a zip file")
    else:
        raise BundleError(f"{shown} does not exist")
    if count == 0 and not report["findings"] and not report["unscanned"]:
        # Nothing to share, so probably the wrong bundle. Without files, a folder name or a
        # zip's comment or layout can still be refused, and that report is kept.
        raise BundleError(f"{shown} contains no files")
    report["totals"] = dict(sorted(totals.items()))
    report["verdict"] = REFUSED if report["findings"] or report["unscanned"] else CLEAN
    return report
