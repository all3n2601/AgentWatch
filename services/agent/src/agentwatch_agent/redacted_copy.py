"""Write a redacted copy of an evidence folder for sharing (A07).

Local evidence stays complete: replays resend the recorded conversation exactly, so it is never
redacted in place. Sharing uses a copy instead. Every string value in each `.json` and `.jsonl`
file is passed through `redact_text`, and so is every object key (a map keyed by a path or email
would otherwise pass unchanged); numbers, booleans and nulls are kept, so the copy keeps its
structure. Keys of one object that redact to the same text are kept apart with a numeric suffix
(`<path>`, `<path>#2`) rather than merged, and counted in `keys_redacted`. A string held under a
secret name (`"api_key": "..."`) is replaced whole, since no text rule sees the name and the
value together. A file with no replacements, no changed keys and no duplicate keys is copied
byte for byte, so its hash is unchanged; any other file is re-serialized. A duplicate key
matters because the parser keeps only the last value, so an earlier one is never scanned and
must not be copied through. Files that cannot be scanned are not copied and are listed, and
hidden files (tool state such as `.DS_Store`) are skipped. Symbolic links and Windows junctions
are refused, never followed. `redaction.json` in the copy records
the method, each file's source SHA-256 and replacements by kind, without host paths.

The copy is built in a hidden staging folder beside the output and renamed into place, so a
failure leaves no partial output. An existing output is never overwritten.
"""

import hashlib
import json
import os
import shutil
import stat
import tempfile
from collections import Counter
from pathlib import Path

from agentwatch_agent.redaction import (
    LIMITATIONS,
    REDACTION_METHOD,
    SECRET_PLACEHOLDER,
    is_secret_name,
    is_secret_value,
    redact_name,
    redact_text,
)

MANIFEST_FILE = "redaction.json"
SCANNED_SUFFIXES = (".json", ".jsonl")


class RedactionError(ValueError):
    """The folder cannot be copied safely."""


def _redact_string(text: str, counts: Counter[str]) -> str:
    redacted, replaced = redact_text(text)
    counts.update(replaced)
    return redacted


def _unique_key(key: str, taken: dict) -> str:
    """Return key, or key with the first free `#n` suffix (n >= 2) when it is already taken."""
    if key not in taken:
        return key
    suffix = 2
    while f"{key}#{suffix}" in taken:
        suffix += 1
    return f"{key}#{suffix}"


def _redact_value(value: object, counts: Counter[str], keys: Counter[str]) -> object:
    """Redact strings and object keys; `keys` counts the keys that changed."""
    if isinstance(value, str):
        return _redact_string(value, counts)
    if isinstance(value, list):
        return [_redact_value(item, counts, keys) for item in value]
    if isinstance(value, dict):
        result = {}
        for key, item in value.items():
            redacted_key = _unique_key(_redact_string(key, counts), result)
            if redacted_key != key:
                keys["redacted"] += 1
            if is_secret_name(key):
                result[redacted_key] = _redact_secret_field(item, counts, keys)
            else:
                result[redacted_key] = _redact_value(item, counts, keys)
        return result
    return value


def _redact_secret_field(value: object, counts: Counter[str], keys: Counter[str]) -> object:
    """A value under a secret name: a plain string, alone or in a list, is replaced whole.

    No text rule sees the name and the value together (`"api_key": "..."`).
    """
    if is_secret_value(value):
        counts["secret_assignment"] += 1
        return SECRET_PLACEHOLDER
    if isinstance(value, list):
        return [_redact_secret_field(item, counts, keys) for item in value]
    return _redact_value(value, counts, keys)


def _load(text: str, keys: Counter[str]):
    """Parse JSON, counting objects that repeat a key (the parser drops the earlier value)."""

    def pairs(items: list[tuple[str, object]]) -> dict:
        result = dict(items)
        if len(result) != len(items):
            keys["duplicate"] += 1
        return result

    return json.loads(text, object_pairs_hook=pairs)


def _redact_file(data: bytes, relative: str, counts: Counter[str], keys: Counter[str]) -> bytes:
    """Return the bytes to write: the original when nothing changed, else the redacted text."""
    try:
        redacted = _redact_document(data, relative, counts, keys)
    except RecursionError as error:
        raise RedactionError(f"{relative} is nested too deeply to scan") from error
    except RedactionError as error:
        if str(error).startswith(relative):
            raise
        raise RedactionError(f"{relative}: {error}") from error
    if not counts and not keys["redacted"] and not keys["duplicate"]:
        return data
    try:
        return redacted.encode("utf-8")
    except UnicodeEncodeError as error:
        # A `\ud800`-style escape in the JSON decodes to a lone surrogate, which UTF-8 cannot
        # store, so no faithful copy can be written.
        raise RedactionError(
            f"{relative} holds a lone UTF-16 surrogate escape, which cannot be written as UTF-8"
        ) from error


def _redact_document(data: bytes, relative: str, counts: Counter[str], keys: Counter[str]) -> str:
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as error:
        raise RedactionError(f"{relative} is not UTF-8 text") from error
    if relative.endswith(".json"):
        try:
            value = _load(text, keys)
        except json.JSONDecodeError as error:
            raise RedactionError(f"{relative} is not valid JSON: {error.msg}") from error
        except ValueError as error:  # an integer longer than Python's conversion limit
            raise RedactionError(f"{relative} is not valid JSON: {error}") from error
        return json.dumps(_redact_value(value, counts, keys), indent=2, ensure_ascii=False) + "\n"
    lines = []
    # Split on `\n` only, as `check-redaction` does: JSON text may hold a raw U+2028 or U+0085
    # inside a string, which `splitlines` would treat as a line break.
    for number, line in enumerate(text.split("\n"), start=1):
        line = line.removesuffix("\r")
        if not line.strip():
            continue
        try:
            value = _load(line, keys)
        except ValueError as error:  # JSONDecodeError, or an integer over Python's limit
            raise RedactionError(f"{relative} line {number} is not valid JSON") from error
        lines.append(json.dumps(_redact_value(value, counts, keys), ensure_ascii=False) + "\n")
    return "".join(lines)


def is_link(path: Path) -> bool:
    """A symbolic link, or on Windows a junction, which `is_symlink` does not report.

    Either points outside the folder, and a copy or archive may keep the link (and its host
    target) instead of the files, so neither is followed.
    """
    return path.is_symlink() or path.is_junction()


def _source_files(source: Path) -> list[Path]:
    """Every file under source in a stable order, skipping hidden names; links are refused.

    A name that itself holds a sensitive value is refused rather than copied, since the copy
    keeps every name. Links are refused before the walk could enter them. A folder that cannot
    be listed is refused too: skipping it would leave its files out of a copy that looks
    complete. So is an entry that cannot be inspected (a folder that can be listed but not
    entered), and one that is neither a regular file nor a folder the walk enters, such as a
    FIFO or socket, which `check-redaction` refuses as well.
    """

    def unlistable(error: OSError) -> None:
        location = Path(error.filename) if error.filename else source
        try:
            relative = location.relative_to(source).as_posix()
        except ValueError:
            relative = location.name
        shown = redact_name(relative if relative != "." else source.name)[0]
        raise RedactionError(
            f"{shown}: the folder could not be listed ({type(error).__name__}); "
            "fix its permissions or move it out of the source"
        ) from error

    files = []
    for root, directories, names in os.walk(source, onerror=unlistable, followlinks=False):
        here = Path(root)
        # Hidden folders are skipped whole; nothing below them is copied or entered.
        directories[:] = sorted(name for name in directories if not name.startswith("."))
        entered = set(directories)
        for name in [*directories, *sorted(names)]:
            if name.startswith("."):
                continue
            path = here / name
            relative = path.relative_to(source).as_posix()
            shown, kinds = redact_name(relative)
            if kinds:
                raise RedactionError(f"{shown}: the name holds a sensitive value; rename it first")
            # Inspected before any other check: pathlib's is_file and is_symlink hide a stat
            # error as False on some Python versions, which would drop the entry silently.
            try:
                mode = path.lstat().st_mode
            except OSError as error:
                raise RedactionError(
                    f"{shown}: it could not be inspected ({type(error).__name__}); "
                    "fix the permissions of its folder or move it out of the source"
                ) from error
            if is_link(path):
                raise RedactionError(f"{relative} is a symbolic link or junction; copy its target")
            if stat.S_ISREG(mode):
                files.append(path)
            elif not (stat.S_ISDIR(mode) and name in entered):
                raise RedactionError(
                    f"{shown} is not a regular file (such as a FIFO or socket); "
                    "move it out of the source"
                )
    return sorted(files)


def _check_locations(source: Path, output: Path) -> None:
    if not source.is_dir():
        raise RedactionError(f"{source.name} is not a folder")
    if output.exists() or output.is_symlink():
        raise RedactionError(f"{output.name} already exists; choose a new output folder")
    if output.resolve().is_relative_to(source.resolve()):
        raise RedactionError("The output folder cannot be inside the source folder")
    if (source / MANIFEST_FILE).exists():
        raise RedactionError(f"{source.name} is already a redacted copy ({MANIFEST_FILE})")


def write_redacted_copy(source: Path, output: Path) -> dict:
    """Copy source to output with sensitive values redacted; return the manifest."""
    _check_locations(source, output)
    output.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=f".{output.name}.", dir=output.parent))
    try:
        entries, not_copied = [], []
        totals: Counter[str] = Counter()
        for path in _source_files(source):
            relative = path.relative_to(source).as_posix()
            if not relative.endswith(SCANNED_SUFFIXES):
                not_copied.append(relative)
                continue
            data = path.read_bytes()
            counts: Counter[str] = Counter()
            keys: Counter[str] = Counter()
            redacted = _redact_file(data, relative, counts, keys)
            target = staging / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(redacted)
            totals.update(counts)
            entries.append(
                {
                    "path": relative,
                    "source_sha256": hashlib.sha256(data).hexdigest(),
                    "replacements": dict(sorted(counts.items())),
                    "keys_redacted": keys["redacted"],
                }
            )
        manifest = {
            "method": REDACTION_METHOD,
            # The folder's name can hold a user or address; the copy's own name is the sharer's.
            "source": redact_text(source.name)[0],
            "files": entries,
            "not_copied": not_copied,
            "totals": dict(sorted(totals.items())),
            "limitations": [
                *LIMITATIONS,
                "Files other than .json and .jsonl are not copied",
                "Review the copy before sharing",
            ],
        }
        (staging / MANIFEST_FILE).write_text(
            json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
        )
        staging.rename(output)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    return manifest
