"""Evidence bundle checks before sharing. Every credential below is a made-up fixture."""

import bz2
import io
import json
import lzma
import os
import struct
import time
import zipfile
import zlib
from pathlib import Path

import pytest
from agentwatch_agent import redaction_check, zip_layout
from agentwatch_agent.cli import main
from agentwatch_agent.redacted_copy import RedactionError, write_redacted_copy
from agentwatch_agent.redaction_check import (
    CHECK_METHOD,
    CLEAN,
    REFUSED,
    BundleError,
    check_bundle,
    sensitive_kinds,
)

# Built from parts so no complete credential-shaped literal sits in the source.
GITHUB_TOKEN = "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"
PW = "PASS" + "WORD"
PLAIN = "agent" + "watch"
EMAIL = "alice@example.test"
HOME_PATH = "/Users/alice/project/stats.py"
KEY_HEADER = "-----BEGIN " + "RSA PRIVATE" + " KEY-----"
SECRETS = (GITHUB_TOKEN, PLAIN, EMAIL, "alice", KEY_HEADER)


def write(folder, relative, content):
    path = folder / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(content, bytes):
        path.write_bytes(content)
    else:
        path.write_text(content, encoding="utf-8")
    return path


def clean_folder(root):
    folder = root / "bundle"
    write(
        folder,
        "attempts/a1/sampling-overhead.json",
        json.dumps({"run_id": "97fb140d-be6f-42f9-b31c-0d1ab305aabf", "median": 0.25}),
    )
    write(folder, "attempts/a1/live-journal.jsonl", '{"kind": "record"}\n\n{"kind": "close"}\n')
    write(folder, "notes.md", "Two attempts on the CPU container, POST /v1/chat/completions.\n")
    return folder


def locations(report):
    return [
        (finding["file"], finding["location"], finding["kinds"]) for finding in report["findings"]
    ]


def test_a_clean_folder_is_clean(tmp_path):
    report = check_bundle(clean_folder(tmp_path))
    assert report["verdict"] == CLEAN
    assert report["method"] == CHECK_METHOD
    assert report["files_scanned"] == 3
    assert report["findings"] == report["unscanned"] == []
    assert report["totals"] == {}


def test_findings_give_the_file_location_and_kind_but_never_the_value(tmp_path):
    folder = clean_folder(tmp_path)
    write(
        folder, "run/evidence.json", json.dumps({"steps": [{"reason": f"failed in {HOME_PATH}"}]})
    )
    write(folder, "run/journal.jsonl", '{"kind": "a"}\n' + json.dumps({"to": EMAIL}) + "\n")
    write(folder, "logs/server.log", f"started\npushing with {GITHUB_TOKEN}\n")
    write(folder, "keys.txt", f"{KEY_HEADER}\nnot-a-real-key\n")
    report = check_bundle(folder)
    assert report["verdict"] == REFUSED
    assert locations(report) == [
        ("keys.txt", "line 1", {"private_key": 1}),
        ("logs/server.log", "line 2", {"token": 1}),
        ("run/evidence.json", "/steps/0/reason", {"path": 1}),
        ("run/journal.jsonl", "line 2 /to", {"email": 1}),
    ]
    assert report["totals"] == {"email": 1, "path": 1, "private_key": 1, "token": 1}
    text = json.dumps(report)
    assert not any(secret in text for secret in SECRETS)


def test_hidden_files_are_checked_because_they_are_shared_too(tmp_path):
    folder = clean_folder(tmp_path)
    write(folder, ".env", f"POSTGRES_{PW}={PLAIN}\n")
    report = check_bundle(folder)
    assert locations(report) == [(".env", "line 1", {"secret_assignment": 1})]


def test_json_is_checked_after_parsing_so_escaped_paths_are_found(tmp_path):
    folder = clean_folder(tmp_path)
    # In the file the separators are escaped (`C:\\Users\\bob`), which a text scan would miss.
    write(folder, "evidence.json", json.dumps({"cwd": "C:\\Users\\bob\\run"}))
    assert locations(check_bundle(folder)) == [("evidence.json", "/cwd", {"path": 1})]


def test_every_value_of_a_repeated_json_key_is_checked(tmp_path):
    folder = clean_folder(tmp_path)
    # A normal parser keeps only the last value, so the earlier email would go unread.
    write(folder, "evidence.json", f'{{"note": "{EMAIL}", "note": "fine"}}')
    assert locations(check_bundle(folder)) == [("evidence.json", "/note", {"email": 1})]


def test_a_sensitive_key_is_reported_by_its_redacted_location(tmp_path):
    folder = clean_folder(tmp_path)
    write(folder, "evidence.json", json.dumps({"by_path": {HOME_PATH: 3}}))
    report = check_bundle(folder)
    assert locations(report) == [("evidence.json", "/by_path/<path> (key)", {"path": 1})]
    assert "alice" not in json.dumps(report)


def test_a_sensitive_file_name_is_a_finding_and_is_redacted_in_the_report(tmp_path):
    folder = clean_folder(tmp_path)
    write(folder, f"from-{EMAIL}.txt", "nothing here\n")
    report = check_bundle(folder)
    # The address rule takes the extension as part of the domain, so the whole name is hidden.
    assert locations(report) == [("<email>", "file name", {"email": 1})]
    assert EMAIL not in json.dumps(report)


def test_json_that_does_not_parse_is_refused_unread(tmp_path):
    # As text, a field whose value holds a quote or is short would pass; `redact` refuses these.
    folder = clean_folder(tmp_path)
    write(folder, "broken.json", f'{{"to": "{EMAIL}"')
    write(folder, "mixed.jsonl", '{"kind": "a"}\nnot json\n')
    report = check_bundle(folder)
    assert report["verdict"] == REFUSED
    assert locations(report) == []
    assert report["unscanned"] == [
        {"file": "broken.json", "reason": "not valid JSON, so its fields cannot be checked"},
        {"file": "mixed.jsonl", "reason": "line 2 is not valid JSON, so it cannot be checked"},
    ]


@pytest.mark.parametrize(
    ("name", "content", "reason"),
    [
        ("plot.png", b"\x89PNG\r\n\x1a\n\xff\xfe", "not UTF-8 text"),
        (".DS_Store", b"\x00\x00\x00\x01Bud1\xff", "not UTF-8 text"),
        ("nested.zip", None, "not UTF-8 text"),
    ],
)
def test_a_file_that_cannot_be_checked_refuses_the_bundle(tmp_path, name, content, reason):
    folder = clean_folder(tmp_path)
    if content is None:
        with zipfile.ZipFile(folder / name, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("inner.json", json.dumps({"to": EMAIL}))
    else:
        write(folder, name, content)
    report = check_bundle(folder)
    assert report["verdict"] == REFUSED
    assert report["findings"] == []
    assert report["unscanned"] == [{"file": name, "reason": reason}]


def test_symbolic_links_are_refused_rather_than_followed(tmp_path):
    folder = clean_folder(tmp_path)
    outside = write(tmp_path, "outside/secret.txt", f"{GITHUB_TOKEN}\n")
    try:
        (folder / "linked.txt").symlink_to(outside)
        (folder / "linked-dir").symlink_to(outside.parent, target_is_directory=True)
    except OSError:  # Windows allows symbolic links only with extra privileges
        pytest.skip("this account cannot create symbolic links")
    report = check_bundle(folder)
    assert report["verdict"] == REFUSED
    assert [item["file"] for item in report["unscanned"]] == ["linked-dir", "linked.txt"]
    assert report["findings"] == []


def test_a_file_over_the_size_limit_is_not_read(tmp_path, monkeypatch):
    monkeypatch.setattr(redaction_check, "MAX_FILE_BYTES", 1024 * 1024)
    folder = clean_folder(tmp_path)
    write(folder, "big.log", "x" * (1024 * 1024 + 1))
    report = check_bundle(folder)
    assert report["unscanned"] == [{"file": "big.log", "reason": "larger than the 1 MiB limit"}]


def make_zip(path, members):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in members.items():
            archive.writestr(name, content)
    return path


def test_a_zip_bundle_is_checked_member_by_member(tmp_path):
    clean = make_zip(tmp_path / "clean.zip", {"a/run.json": '{"median": 0.25}', "a/": ""})
    assert check_bundle(clean)["verdict"] == CLEAN
    dirty = make_zip(
        tmp_path / "dirty.zip",
        {"a/run.json": json.dumps({"cwd": HOME_PATH}), "b/log.txt": f"ok\nby {EMAIL}\n"},
    )
    report = check_bundle(dirty)
    assert report["verdict"] == REFUSED
    assert locations(report) == [
        ("a/run.json", "/cwd", {"path": 1}),
        ("b/log.txt", "line 2", {"email": 1}),
    ]


def test_an_encrypted_zip_member_is_not_checked(tmp_path):
    path = make_zip(tmp_path / "locked.zip", {"secret.json": "{}"})
    # zipfile cannot write encrypted members, so set the encryption flag in both headers.
    data = bytearray(path.read_bytes())
    for signature, flag_offset in ((b"PK\x03\x04", 6), (b"PK\x01\x02", 8)):
        start = data.index(signature)
        data[start + flag_offset] |= 0x1
    path.write_bytes(bytes(data))
    report = check_bundle(path)
    assert report["unscanned"] == [{"file": "secret.json", "reason": "encrypted zip member"}]


def test_a_zip_member_whose_declared_size_is_wrong_is_refused_not_checked(tmp_path):
    path = make_zip(tmp_path / "crafted.zip", {"big.txt": f"{EMAIL}\n" + "y" * 4096})
    # Understate the member's size in the central directory, as a crafted archive could: the
    # read stops at the declared size and fails its CRC, so the member is refused unread, and
    # its data decodes to more than the declared size.
    data = bytearray(path.read_bytes())
    start = data.index(b"PK\x01\x02")
    data[start + 24 : start + 28] = (16).to_bytes(4, "little")
    path.write_bytes(bytes(data))
    report = check_bundle(path)
    assert report["verdict"] == REFUSED
    assert report["unscanned"] == [
        {"file": "big.txt", "reason": "could not be read (BadZipFile)"},
        {
            "file": "(zip archive)",
            "reason": (
                "zip layout: 'big.txt': local header CRC or sizes differ from the central record"
            ),
        },
        {
            "file": "(zip archive)",
            "reason": "zip layout: 'big.txt': data decodes to more than its 16 bytes",
        },
    ]


def test_a_zip_member_over_the_size_limit_is_not_read(tmp_path, monkeypatch):
    monkeypatch.setattr(redaction_check, "MAX_FILE_BYTES", 1024 * 1024)
    path = make_zip(tmp_path / "big.zip", {"big.txt": "y" * (1024 * 1024 + 1)})
    assert check_bundle(path)["unscanned"] == [
        {"file": "big.txt", "reason": "larger than the 1 MiB limit"}
    ]


@pytest.mark.parametrize(
    ("make", "message"),
    [
        (lambda root: root / "missing", "does not exist"),
        (lambda root: (root / "empty").mkdir() or root / "empty", "contains no files"),
        (lambda root: write(root, "notes.txt", "hello"), "neither a folder nor a zip"),
        (lambda root: make_zip(root / "empty.zip", {"a/": ""}), "contains no files"),
    ],
)
def test_a_bundle_that_cannot_be_checked_at_all_is_an_error(tmp_path, make, message):
    with pytest.raises(BundleError, match=message):
        check_bundle(make(tmp_path))


def test_a_copy_made_by_redact_passes_the_check(tmp_path):
    source = tmp_path / "run"
    write(
        source,
        "agent-evidence.json",
        json.dumps(
            {
                "messages": [{"content": f"report to {EMAIL} from {HOME_PATH}"}],
                "by_path": {HOME_PATH: 1, "C:\\Users\\bob\\x.py": 2},
                "auth": f"Authorization: Bearer {GITHUB_TOKEN}",
            }
        ),
    )
    write(source, "live-journal.jsonl", json.dumps({"env": f"POSTGRES_{PW}={PLAIN}"}) + "\n")
    assert check_bundle(source)["verdict"] == REFUSED
    copy = tmp_path / "shared"
    write_redacted_copy(source, copy)
    report = check_bundle(copy)
    assert report["verdict"] == CLEAN, locations(report)
    assert report["files_scanned"] == 3  # the two copies and redaction.json


def test_a_private_key_header_alone_counts_even_without_its_end_line():
    assert sensitive_kinds(f"{KEY_HEADER}\nMIIE") == {"private_key": 1}
    assert sensitive_kinds("no key here") == {}


# --- Command line -----------------------------------------------------------------------------


def test_the_command_exits_0_for_a_clean_bundle_and_writes_the_report(tmp_path, capsys):
    report_path = tmp_path / "check.json"
    assert main(["check-redaction", str(clean_folder(tmp_path)), "--report", str(report_path)]) == 0
    assert "Clean" in capsys.readouterr().out
    assert json.loads(report_path.read_text(encoding="utf-8"))["verdict"] == CLEAN


def test_the_command_exits_1_and_refuses_without_printing_values(tmp_path, capsys):
    folder = clean_folder(tmp_path)
    write(folder, "logs/server.log", f"pushing with {GITHUB_TOKEN}\n")
    write(folder, "plot.png", b"\xff\xfe")
    assert main(["check-redaction", str(folder)]) == 1
    out = capsys.readouterr().out
    assert "FOUND  logs/server.log (line 1): token 1" in out
    assert "NOT CHECKED  plot.png: not UTF-8 text" in out
    assert "Refused" in out
    assert GITHUB_TOKEN not in out


def test_the_command_exits_2_when_the_bundle_or_report_is_unusable(tmp_path, capsys):
    assert main(["check-redaction", str(tmp_path / "missing")]) == 2
    folder = clean_folder(tmp_path)
    existing = write(tmp_path, "check.json", "{}")
    assert main(["check-redaction", str(folder), "--report", str(existing)]) == 2
    assert existing.read_text(encoding="utf-8") == "{}"
    assert "already exists" in capsys.readouterr().err


# --- Review regressions (#113) -----------------------------------------------------------------


def test_every_zip_member_with_a_repeated_name_is_checked(tmp_path):
    path = tmp_path / "repeated.zip"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("n.txt", f"{EMAIL}\n")
        with pytest.warns(UserWarning, match="Duplicate name"):
            archive.writestr("n.txt", "fine\n")
    report = check_bundle(path)
    assert report["verdict"] == REFUSED
    assert locations(report) == [("n.txt", "line 1", {"email": 1})]
    assert report["files_scanned"] == 2


@pytest.mark.skipif(
    not hasattr(os, "geteuid") or os.geteuid() == 0,
    reason="needs POSIX folder permissions, which root (and Windows) do not enforce this way",
)
def test_a_folder_that_cannot_be_listed_refuses_the_bundle(tmp_path):
    folder = clean_folder(tmp_path)
    locked = folder / "locked"
    write(locked, "secret.txt", f"{EMAIL}\n")
    locked.chmod(0)
    try:
        report = check_bundle(folder)
    finally:
        locked.chmod(0o755)
    assert report["verdict"] == REFUSED
    assert report["unscanned"] == [{"file": "locked", "reason": "folder could not be listed"}]


def test_a_listing_error_anywhere_in_the_walk_is_recorded(tmp_path, monkeypatch):
    folder = clean_folder(tmp_path)
    real_walk = os.walk

    def walk_with_error(top, onerror=None, followlinks=False):
        # A subfolder deleted mid-walk: os.walk reports it only through onerror.
        onerror(FileNotFoundError(2, "No such file or directory", str(top / "gone")))
        yield from real_walk(top, onerror=onerror, followlinks=followlinks)

    monkeypatch.setattr(redaction_check.os, "walk", walk_with_error)
    report = check_bundle(folder)
    assert report["verdict"] == REFUSED
    assert report["unscanned"] == [{"file": "gone", "reason": "folder could not be listed"}]


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="needs a FIFO, which Windows lacks")
def test_a_file_that_is_not_a_regular_file_is_listed_not_opened(tmp_path):
    folder = clean_folder(tmp_path)
    os.mkfifo(folder / "pipe")  # opening it would block until a writer appears
    report = check_bundle(folder)
    assert report["unscanned"] == [{"file": "pipe", "reason": "not a regular file"}]


@pytest.mark.parametrize(
    "document",
    [
        {f"POSTGRES_{PW}": PLAIN},
        {"api_key": PLAIN},
        {"nested": [{"access_token": f"{PLAIN}-123"}]},
    ],
)
def test_a_secret_held_as_a_json_field_value_is_a_finding(tmp_path, document):
    folder = clean_folder(tmp_path)
    write(folder, "evidence.json", json.dumps(document))
    write(folder, "journal.jsonl", json.dumps(document) + "\n")
    report = check_bundle(folder)
    assert report["verdict"] == REFUSED
    assert {kind for finding in report["findings"] for kind in finding["kinds"]} == {
        "secret_assignment"
    }
    assert [finding["file"] for finding in report["findings"]] == ["evidence.json", "journal.jsonl"]
    assert PLAIN not in json.dumps(report)


@pytest.mark.parametrize(
    "document",
    [
        {"max_tokens": 512, "eval_token": 7, "token": None, f"DB_{PW}": ""},
        {"api_key": "$API_KEY", "secret": "null", "eos_token": "<|eot_id|>"},
        {"api_key": "<credential>", "password": True},
    ],
)
def test_counts_references_placeholders_and_literals_under_secret_names_are_kept(
    tmp_path, document
):
    folder = clean_folder(tmp_path)
    write(folder, "evidence.json", json.dumps(document))
    assert check_bundle(folder)["verdict"] == CLEAN


def test_a_redact_copy_of_quoted_assignments_and_secret_fields_passes(tmp_path):
    source = tmp_path / "run"
    arguments = json.dumps({"password": "hunter" + "22", "api_key": PLAIN})
    write(
        source,
        "agent-evidence.json",
        json.dumps(
            {"args": arguments, "config": {f"POSTGRES_{PW}": PLAIN}, "line": f"password='{PLAIN}'"}
        ),
    )
    assert check_bundle(source)["verdict"] == REFUSED
    write_redacted_copy(source, tmp_path / "shared")
    report = check_bundle(tmp_path / "shared")
    assert report["verdict"] == CLEAN, locations(report)


@pytest.mark.parametrize(
    ("name", "content", "reason"),
    [
        ("deep.json", "[" * 100_000 + "]" * 100_000, "JSON nested too deeply to check"),
        ("deep.jsonl", "[" * 100_000 + "]" * 100_000 + "\n", "JSON nested too deeply to check"),
    ],
)
def test_deeply_nested_json_is_listed_rather_than_crashing(tmp_path, name, content, reason):
    folder = clean_folder(tmp_path)
    write(folder, name, content)
    assert check_bundle(folder)["unscanned"] == [{"file": name, "reason": reason}]


def test_an_integer_over_pythons_limit_is_refused_rather_than_crashing(tmp_path):
    folder = clean_folder(tmp_path)
    write(folder, "big.json", '{"n": ' + "9" * 5000 + f', "to": "{EMAIL}"}}')
    report = check_bundle(folder)
    assert report["unscanned"] == [
        {"file": "big.json", "reason": "not valid JSON, so its fields cannot be checked"}
    ]


def test_a_zip_member_with_an_unsupported_method_is_listed_not_fatal(tmp_path):
    path = make_zip(tmp_path / "methods.zip", {"a.txt": "fine\n", "b.txt": "ok\n"})
    data = bytearray(path.read_bytes())
    # Give a.txt an unknown compression method in the central directory, which `open` reads.
    start = data.index(b"PK\x01\x02")
    data[start + 10 : start + 12] = (99).to_bytes(2, "little")
    path.write_bytes(bytes(data))
    report = check_bundle(path)
    assert report["unscanned"] == [
        {"file": "a.txt", "reason": "could not be read (NotImplementedError)"},
        {
            "file": "(zip archive)",
            "reason": (
                "zip layout: 'a.txt': local header gives compression method 8, central record 99"
            ),
        },
        {
            "file": "(zip archive)",
            "reason": "zip layout: 'a.txt': compression method 99 cannot be checked byte for byte",
        },
    ]
    assert report["files_scanned"] == 1


@pytest.mark.parametrize(
    "error",
    [
        EOFError("Compressed file ended before the end-of-stream marker was reached"),
        lzma.LZMAError("Corrupt input data"),
        RuntimeError("File is encrypted, password required for extraction"),
        zlib.error("Error -3 while decompressing data"),
        zipfile.BadZipFile("Bad CRC-32"),
        OSError("Invalid data stream"),
    ],
)
def test_every_member_read_error_is_listed_rather_than_crashing(tmp_path, monkeypatch, error):
    def fail(archive, info):
        raise error

    monkeypatch.setattr(redaction_check, "_read_zip_member", fail)
    report = check_bundle(make_zip(tmp_path / "bundle.zip", {"a.txt": "fine\n"}))
    assert report["verdict"] == REFUSED
    assert report["unscanned"] == [
        {"file": "a.txt", "reason": f"could not be read ({type(error).__name__})"}
    ]


@pytest.mark.parametrize(
    ("content", "location", "kinds"),
    [
        (f'password:\n  "{PLAIN}"\n', "lines 1-2", {"secret_assignment": 1}),
        (
            "Authorization: Bearer\n" + "abcdefgh" + "12345678xyz\n",
            "lines 1-2",
            {"bearer": 1},
        ),
        (f'password:\n\n\n  "{PLAIN}"\n', "across several lines", {"secret_assignment": 1}),
    ],
)
def test_a_secret_split_across_lines_is_found(tmp_path, content, location, kinds):
    folder = clean_folder(tmp_path)
    write(folder, "settings.yaml", content)
    assert locations(check_bundle(folder)) == [("settings.yaml", location, kinds)]


def test_line_numbers_count_newlines_only_as_an_editor_does(tmp_path):
    folder = clean_folder(tmp_path)
    write(folder, "log.txt", f"a\x0bb\x0cc d\r\nreport to {EMAIL}\n")
    assert locations(check_bundle(folder)) == [("log.txt", "line 2", {"email": 1})]


# --- Hidden zip data, field shapes, names and timing (#113, round 2) -----------------------------


def zip_with(path, build):
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("ok.txt", "fine\n")
        build(archive)
    return path


def test_a_folder_entry_holding_data_is_not_skipped(tmp_path):
    path = zip_with(
        tmp_path / "folder.zip",
        lambda archive: archive.writestr(zipfile.ZipInfo("notes/"), f"mail {EMAIL}\n"),
    )
    report = check_bundle(path)
    assert report["verdict"] == REFUSED
    assert report["unscanned"] == [{"file": "notes/", "reason": "folder entry that holds data"}]


def test_an_empty_folder_entry_is_skipped_but_its_name_is_checked(tmp_path):
    path = make_zip(tmp_path / "folders.zip", {"a/": "", f"{EMAIL}/": "", "a/run.json": "{}"})
    report = check_bundle(path)
    assert report["unscanned"] == []
    assert locations(report) == [("<email>/", "file name", {"email": 1})]


def test_archive_and_member_comments_are_checked(tmp_path):
    def comments(archive):
        archive.comment = f"from {EMAIL}".encode()
        info = zipfile.ZipInfo("m.txt")
        info.comment = f"by {EMAIL}".encode()
        archive.writestr(info, "fine\n")

    report = check_bundle(zip_with(tmp_path / "comments.zip", comments))
    assert locations(report) == [
        ("m.txt (zip member)", "comment line 1", {"email": 1}),
        ("(zip archive)", "comment line 1", {"email": 1}),
    ]


def test_a_comment_that_is_not_text_is_not_checked(tmp_path):
    def binary_comment(archive):
        archive.comment = b"\xff\xfe"

    report = check_bundle(zip_with(tmp_path / "comment.zip", binary_comment))
    assert report["unscanned"] == [{"file": "(zip archive)", "reason": "comment is not UTF-8 text"}]


def test_data_before_or_between_members_is_not_shared_unread(tmp_path):
    plain = zip_with(tmp_path / "plain.zip", lambda archive: archive.writestr("b.txt", "ok\n"))
    assert check_bundle(plain)["verdict"] == CLEAN
    prefixed = tmp_path / "prefixed.zip"
    prefixed.write_bytes(f"POSTGRES_{PW}={PLAIN} ".encode() + plain.read_bytes())
    report = check_bundle(prefixed)
    assert report["verdict"] == REFUSED
    assert [item["reason"].split(":")[0] for item in report["unscanned"]] == ["zip layout"]


class _Unseekable(io.RawIOBase):
    """A write-only stream, so zipfile streams members with data descriptors, as `zip -` does."""

    def __init__(self):
        self.data = bytearray()

    def writable(self):
        return True

    def write(self, chunk):
        self.data += chunk
        return len(chunk)


def test_zips_with_data_descriptors_are_accepted(tmp_path):
    stream = _Unseekable()
    with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in ("a.json", "b.json"):
            with archive.open(name, "w") as member:
                member.write(b'{"median": 0.25}')
    path = tmp_path / "streamed.zip"
    path.write_bytes(bytes(stream.data))
    assert all(info.flag_bits & 0x8 for info in zipfile.ZipFile(path).infolist())
    assert check_bundle(path)["verdict"] == CLEAN


def test_a_zip_name_that_is_not_utf8_is_refused_without_a_traceback(tmp_path, capsys):
    path = make_zip(tmp_path / "names.zip", {"ok.txt": "x", "BADN": "y"})
    data = bytearray(path.read_bytes())
    start = data.index(b"PK\x03\x04", 1)  # the second member's local header only
    data[start + 6 : start + 8] = (0x800).to_bytes(2, "little")
    name = data.index(b"BADN", start)
    data[name : name + 4] = b"\xff\xfe\xfd\xfc"
    path.write_bytes(bytes(data))
    assert main(["check-redaction", str(path)]) == 1
    assert "NOT CHECKED  BADN: could not be read (UnicodeDecodeError)" in capsys.readouterr().out

    central = bytearray(make_zip(tmp_path / "central.zip", {"BADN": "y"}).read_bytes())
    start = central.index(b"PK\x01\x02")
    central[start + 8 : start + 10] = (0x800).to_bytes(2, "little")
    name = central.index(b"BADN", start)
    central[name : name + 4] = b"\xff\xfe\xfd\xfc"
    (tmp_path / "central.zip").write_bytes(bytes(central))
    assert main(["check-redaction", str(tmp_path / "central.zip")]) == 2
    assert "not a readable zip file" in capsys.readouterr().err


def test_a_secret_split_across_lines_of_a_text_file_is_found(tmp_path):
    folder = clean_folder(tmp_path)
    write(folder, "server.log", "password:\n  abc12345xyz\n")
    report = check_bundle(folder)
    assert report["verdict"] == REFUSED
    assert locations(report) == [("server.log", "lines 1-2", {"secret_assignment": 1})]


@pytest.mark.parametrize(
    "document",
    [
        {"db.password": "hunter" + "2pw"},
        {"DB password": "hunter" + "2pw"},
        {"headers": {"Authorization": "Basic " + "dXNlcjpwYXNz"}},
        {"Proxy-Authorization": "Bearer " + "abcdefghijkl"},
        {"Cookie": "session=" + "abc123"},
        {"api_key": ["hunter" + "2pw", "$API_KEY"]},
        {"password": "$" + "up3rS3cret"},
        {"password": "<" + "p4ss!"},
    ],
)
def test_more_shapes_of_json_secret_fields_are_found_and_redact_replaces_them(tmp_path, document):
    source = tmp_path / "run"
    write(source, "evidence.json", json.dumps(document))
    assert check_bundle(source)["verdict"] == REFUSED
    write_redacted_copy(source, tmp_path / "shared")
    assert check_bundle(tmp_path / "shared")["verdict"] == CLEAN


def test_a_redact_copy_of_a_truncated_private_key_passes(tmp_path):
    source = tmp_path / "run"
    write(source, "evidence.json", json.dumps({"tool_output": f"{KEY_HEADER}\nMIIEpA[truncated]"}))
    write_redacted_copy(source, tmp_path / "shared")
    copied = (tmp_path / "shared/evidence.json").read_text(encoding="utf-8")
    assert "MIIEpA" not in copied
    assert check_bundle(tmp_path / "shared")["verdict"] == CLEAN


def test_a_redact_copy_of_a_folder_named_after_a_person_passes(tmp_path):
    source = tmp_path / f"run-{EMAIL}"
    write(source, "evidence.json", "{}")
    write_redacted_copy(source, tmp_path / "shared")
    assert check_bundle(tmp_path / "shared")["verdict"] == CLEAN


def test_names_cannot_forge_or_hide_output_lines(tmp_path, capsys):
    # A zip member can carry any name on every platform; a folder cannot on Windows.
    bundle = make_zip(tmp_path / "names.zip", {"x\nClean: no rule matched.\n\x1b[8m": b"\xff"})
    assert main(["check-redaction", str(bundle)]) == 1
    out = capsys.readouterr().out
    assert "\x1b" not in out
    assert not any(line.startswith("Clean") for line in out.splitlines())
    assert "NOT CHECKED  x\\u000aClean: no rule matched.\\u000a\\u001b[8m" in out


def test_kernel_interface_paths_in_sampler_reasons_are_not_findings(tmp_path):
    folder = clean_folder(tmp_path)
    reasons = ["No such file or directory: '/proc/pressure/cpu'", "/sys/fs/cgroup/cpu.max"]
    write(folder, "samples.jsonl", json.dumps({"unavailable": reasons}) + "\n")
    assert check_bundle(folder)["verdict"] == CLEAN


def test_long_lines_without_secrets_are_checked_quickly(tmp_path):
    folder = clean_folder(tmp_path)
    # Each used to take tens of seconds: the address and URL rules backtracked quadratically.
    write(folder, "dotted.txt", "a.b-x.y-1.5." * 17_000)
    write(folder, "dots.txt", "a." * 100_000)
    write(folder, "hyphens.txt", "a-" * 100_000)
    started = time.monotonic()
    assert check_bundle(folder)["verdict"] == CLEAN
    # Generous: about 0.3 s on a laptop; quadratic matching took minutes.
    assert time.monotonic() - started < 10


# --- Every byte of a zip accounted for (#113, round 3) -------------------------------------------


def layout_reasons(report):
    return [item["reason"] for item in report["unscanned"] if item["file"] == "(zip archive)"]


def test_a_comment_on_an_empty_folder_entry_is_checked(tmp_path):
    def folder_comment(archive):
        info = zipfile.ZipInfo("notes/")
        info.comment = f"by {EMAIL}".encode()
        archive.writestr(info, "")

    report = check_bundle(zip_with(tmp_path / "folder-comment.zip", folder_comment))
    assert locations(report) == [("notes/ (zip member)", "comment line 1", {"email": 1})]


def test_data_after_the_end_record_is_refused(tmp_path):
    path = zip_with(tmp_path / "trailing.zip", lambda archive: None)
    path.write_bytes(path.read_bytes() + f"\n{EMAIL}\n".encode())
    report = check_bundle(path)
    assert report["verdict"] == REFUSED
    assert layout_reasons(report) == ["zip layout: 20 bytes after the end record"]


def test_an_unknown_extra_field_is_refused(tmp_path):
    def unknown_extra(archive):
        info = zipfile.ZipInfo("m.txt")
        info.extra = struct.pack("<HH", 0xBEEF, len(EMAIL)) + EMAIL.encode()
        archive.writestr(info, "fine\n")

    report = check_bundle(zip_with(tmp_path / "extra.zip", unknown_extra))
    assert report["verdict"] == REFUSED
    assert layout_reasons(report) == [
        f"zip layout: m.txt (local): unknown extra field 0xbeef ({len(EMAIL)} bytes)",
        f"zip layout: m.txt (central): unknown extra field 0xbeef ({len(EMAIL)} bytes)",
    ]


def test_a_known_extra_field_larger_than_its_kind_is_refused(tmp_path):
    def padded_timestamp(archive):
        info = zipfile.ZipInfo("m.txt")
        info.extra = struct.pack("<HH", 0x5455, 40) + EMAIL.encode().ljust(40, b" ")
        archive.writestr(info, "fine\n")

    report = check_bundle(zip_with(tmp_path / "padded.zip", padded_timestamp))
    assert "zip layout: m.txt (local): extra field 0x5455 is malformed (40 bytes)" in (
        layout_reasons(report)
    )


def test_text_in_a_unicode_path_extra_field_is_checked(tmp_path):
    def unicode_path(archive):
        info = zipfile.ZipInfo("m.txt")
        text = f"from-{EMAIL}.txt".encode()
        info.extra = struct.pack("<HHBI", 0x7075, 5 + len(text), 1, 0) + text
        archive.writestr(info, "fine\n")

    report = check_bundle(zip_with(tmp_path / "unicode.zip", unicode_path))
    assert ("m.txt (local) (Unicode path)", "file name", {"email": 1}) in locations(report)


def test_bytes_in_place_of_a_data_descriptor_are_refused(tmp_path):
    stream = _Unseekable()
    with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as archive:
        with archive.open("a.json", "w") as member:
            member.write(b'{"median": 0.25}')
        with archive.open("b.json", "w") as member:
            member.write(b"{}")
    data = bytearray(stream.data)
    # Overwrite the first member's 16-byte descriptor with text of the same length.
    descriptor = data.index(b"PK\x07\x08")
    data[descriptor : descriptor + 16] = b"me a@example.tst"
    path = tmp_path / "descriptor.zip"
    path.write_bytes(bytes(data))
    report = check_bundle(path)
    assert report["verdict"] == REFUSED
    assert layout_reasons(report) == ["zip layout: 16 bytes before 'b.json'"]


def test_zip64_archives_are_accepted(tmp_path):
    path = tmp_path / "zip64.zip"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        with archive.open("a.json", "w", force_zip64=True) as member:
            member.write(b'{"median": 0.25}')
        archive.writestr("b.json", "{}")
    stream = _Unseekable()
    with (
        zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as archive,
        archive.open("a.json", "w", force_zip64=True) as member,
    ):
        member.write(b'{"median": 0.25}')
    (tmp_path / "zip64-streamed.zip").write_bytes(bytes(stream.data))
    for bundle in (path, tmp_path / "zip64-streamed.zip"):
        report = check_bundle(bundle)
        assert report["verdict"] == CLEAN, report["unscanned"]


def test_long_runs_of_secret_names_are_checked_in_linear_time(tmp_path):
    folder = clean_folder(tmp_path)
    # Each used to take minutes: unbounded values were retried at every secret name.
    write(folder, "a.txt", "token:abc" * 11_000)
    write(folder, "b.txt", f"{PW}=a" * 15_000)
    started = time.monotonic()
    check_bundle(folder)
    # Generous: about 0.1 s on a laptop; quadratic matching took minutes.
    assert time.monotonic() - started < 30


# --- Names and extra fields read byte for byte (#113, round 4) ----------------------------------


def test_a_local_name_that_differs_from_the_central_name_is_refused(tmp_path):
    path = make_zip(tmp_path / "names.zip", {"ok.txt": "fine\n", "a" * 18 + "/": ""})
    data = bytearray(path.read_bytes())
    local = data.index(b"a" * 18 + b"/")  # the local header's copy comes first
    data[local : local + 19] = f"{EMAIL}/".encode()
    path.write_bytes(bytes(data))
    report = check_bundle(path)
    assert report["verdict"] == REFUSED
    assert layout_reasons(report) == [f"zip layout: '{'a' * 18}/': local header name differs"]


def ntfs_extra(times: bytes) -> bytes:
    return struct.pack("<HH", 0x000A, 32) + bytes(4) + struct.pack("<HH", 1, 24) + times


def test_text_hidden_in_a_well_formed_numeric_extra_field_is_found(tmp_path):
    def ntfs_with_text(archive):
        info = zipfile.ZipInfo("m.txt")
        info.extra = ntfs_extra(f"{EMAIL}".encode().ljust(24, b" "))
        archive.writestr(info, "fine\n")

    report = check_bundle(zip_with(tmp_path / "ntfs.zip", ntfs_with_text))
    assert report["verdict"] == REFUSED
    assert ("m.txt (local) (extra 0x000a)", "line 1", {"email": 1}) in locations(report)


def test_a_malformed_numeric_extra_field_is_refused(tmp_path):
    def free_text_ntfs(archive):
        info = zipfile.ZipInfo("m.txt")
        info.extra = struct.pack("<HH", 0x000A, 32) + b"PW: some free text in 32 bytes!!"
        archive.writestr(info, "fine\n")

    report = check_bundle(zip_with(tmp_path / "free.zip", free_text_ntfs))
    assert "zip layout: m.txt (local): extra field 0x000a is malformed (32 bytes)" in (
        layout_reasons(report)
    )


def test_well_formed_windows_and_unix_extra_fields_are_accepted(tmp_path):
    def native_extras(archive):
        info = zipfile.ZipInfo("m.txt")
        filetime = struct.pack("<Q", 133_000_000_000_000_000)
        info.extra = (
            ntfs_extra(filetime * 3)
            + struct.pack("<HHBI", 0x5455, 5, 1, 1_700_000_000)
            + struct.pack("<HHBBIBI", 0x7875, 11, 1, 4, 501, 4, 20)
        )
        archive.writestr(info, "fine\n")

    report = check_bundle(zip_with(tmp_path / "native.zip", native_extras))
    assert report["verdict"] == CLEAN, (report["unscanned"], report["findings"])


# --- End record fields, folder names, folder-only zips (#113, round 5) ---------------------------


def test_an_end_record_holding_its_own_signature_is_checked_not_a_crash(tmp_path):
    path = make_zip(tmp_path / "signature.zip", {"run.json": json.dumps({"by": EMAIL})})
    data = bytearray(path.read_bytes())
    # The end record's entry counts (bytes 8-11) hold its signature; zipfile still opens it.
    end = len(data) - 22
    data[end + 8 : end + 12] = b"PK\x05\x06"
    path.write_bytes(bytes(data))
    assert zipfile.ZipFile(path).namelist() == ["run.json"]
    report = check_bundle(path)
    assert report["verdict"] == REFUSED
    assert locations(report) == [("run.json", "/by", {"email": 1})]
    assert layout_reasons(report) == []


def test_an_end_record_cut_short_is_a_layout_problem(tmp_path):
    path = make_zip(tmp_path / "ok.zip", {"run.json": "{}"})
    with zipfile.ZipFile(path) as archive:
        # Bytes after the real record end with a lone signature that the search finds last.
        raw = io.BytesIO(path.read_bytes() + b"PK\x05\x06\x00")
        layout = zip_layout.check_layout(raw, len(raw.getvalue()), archive, 1024 * 1024)
    assert layout.problems == ["end record cut short"]


def test_line_numbers_count_blank_and_crlf_lines(tmp_path):
    folder = clean_folder(tmp_path)
    # Lines 1-3 are blank (an empty CRLF line, an empty line, spaces and a tab).
    write(folder, "notes.txt", f"\r\n\n  \t\nfine\r\n\nmail {EMAIL}\r\n")
    assert locations(check_bundle(folder)) == [("notes.txt", "line 6", {"email": 1})]


def test_blank_lines_are_skipped_rather_than_checked_one_by_one(tmp_path, monkeypatch):
    # A file of blank lines once cost a rules pass and two objects per line, so a zip of a
    # large one could exhaust memory. Count rule passes instead of timing the check.
    folder = clean_folder(tmp_path)
    write(folder, "blank.log", "\n" * 50_000 + f"mail {EMAIL}\n" + " \t\n" * 50_000)
    passes = []
    real = redaction_check.sensitive_kinds

    def counted(text):
        passes.append(len(text))
        return real(text)

    monkeypatch.setattr(redaction_check, "sensitive_kinds", counted)
    report = check_bundle(folder)
    assert ("blank.log", "line 50001", {"email": 1}) in locations(report)
    assert len(passes) < 50


def test_a_lone_surrogate_key_is_reported_not_a_crash(tmp_path, capsys):
    # `\ud800` decodes to a lone surrogate, which UTF-8 output cannot encode.
    folder = clean_folder(tmp_path)
    write(folder, "a.json", '{"\\ud800": "/Users/a/x"}')
    report_path = tmp_path / "check.json"
    assert main(["check-redaction", str(folder), "--report", str(report_path)]) == 1
    output = capsys.readouterr().out
    assert "FOUND  a.json (/\\ud800): path 1" in output
    assert json.loads(report_path.read_text(encoding="utf-8"))["verdict"] == REFUSED


def test_a_zip64_marker_in_a_tiny_archive_is_refused_not_a_crash(tmp_path):
    path = tmp_path / "tiny.zip"
    # An end record alone, its entry count set to the ZIP64 marker: no room for a locator.
    path.write_bytes(b"PK\x05\x06" + struct.pack("<HHHHIIH", 0, 0, 0xFFFF, 0xFFFF, 0, 0, 0))
    if not zipfile.is_zipfile(path):
        # Python 3.14's `is_zipfile` rejects this archive before the layout check reads it.
        # Either way it is refused (here exit 2), never a crash.
        with pytest.raises(BundleError, match="tiny.zip is neither a folder nor a zip file"):
            check_bundle(path)
        return
    report = check_bundle(path)
    assert report["verdict"] == REFUSED
    assert layout_reasons(report) == ["zip layout: a record would start before the file"]


def test_folder_names_in_a_folder_bundle_are_checked(tmp_path):
    folder = tmp_path / "bundle"
    write(folder, "ok.json", '{"median": 0.25}')
    (folder / EMAIL).mkdir()
    write(folder, "alice@example.org/run.json", "{}")
    report = check_bundle(folder)
    assert report["verdict"] == REFUSED
    assert sorted(locations(report)) == [
        ("<email>", "file name", {"email": 1}),
        ("<email>", "file name", {"email": 1}),
        ("<email>/run.json", "file name", {"email": 1}),
    ]


@pytest.mark.parametrize(
    ("members", "comment", "expected"),
    [
        ({f"{EMAIL}/": ""}, b"", [("<email>/", "file name", {"email": 1})]),
        (
            {"notes/": ""},
            f"by {EMAIL}".encode(),
            [("(zip archive)", "comment line 1", {"email": 1})],
        ),
    ],
)
def test_a_zip_of_folders_alone_is_refused_with_its_findings(tmp_path, members, comment, expected):
    path = make_zip(tmp_path / "folders.zip", members)
    with zipfile.ZipFile(path, "a") as archive:
        archive.comment = comment
    report = check_bundle(path)
    assert report["verdict"] == REFUSED
    assert report["files_scanned"] == 0
    assert locations(report) == expected


def test_a_folder_bundle_holding_only_an_empty_sensitive_folder_is_refused(tmp_path):
    folder = tmp_path / "bundle"
    (folder / EMAIL).mkdir(parents=True)
    assert locations(check_bundle(folder)) == [("<email>", "file name", {"email": 1})]


# --- Member data, raw names and JSON in text (#113, independent review) -------------------------


def raw_zip(path, members):
    """A zip written field by field: (stored name, data as stored, method, CRC, size, extra)."""
    out, central = bytearray(), bytearray()
    for name, data, method, crc, size, extra in members:
        sizes = (crc, len(data), size, len(name), len(extra))
        central += struct.pack(
            "<4sHHHHHHIIIHHHHHII",
            b"PK\x01\x02",
            20,
            20,
            0,
            method,
            0,
            0,
            *sizes,
            0,
            0,
            0,
            0,
            len(out),
        )
        central += name + extra
        out += struct.pack("<4sHHHHHIIIHH", b"PK\x03\x04", 20, 0, method, 0, 0, *sizes)
        out += name + extra + data
    directory_at = len(out)
    out += central + struct.pack(
        "<4sHHHHIIH", b"PK\x05\x06", 0, 0, len(members), len(members), len(central), directory_at, 0
    )
    path.write_bytes(bytes(out))
    return path


BODY = b'{"a": 1}'
HIDDEN = f" {EMAIL} {PW.lower()}=hunter22".encode()


def deflated(data):
    compressor = zlib.compressobj(9, zlib.DEFLATED, -zlib.MAX_WBITS)
    return compressor.compress(data) + compressor.flush()


@pytest.mark.parametrize(
    ("data", "method", "size", "reason"),
    [
        (
            BODY + HIDDEN,
            zipfile.ZIP_STORED,
            len(BODY),
            f"stored data is {len(BODY + HIDDEN)} bytes for a 8-byte file",
        ),
        (
            deflated(BODY) + HIDDEN,
            zipfile.ZIP_DEFLATED,
            len(BODY),
            f"{len(HIDDEN)} bytes after the end of its compressed data",
        ),
        (
            deflated(BODY + HIDDEN),
            zipfile.ZIP_DEFLATED,
            len(BODY),
            "data decodes to more than its 8 bytes",
        ),
        (
            bz2.compress(BODY) + HIDDEN,
            zipfile.ZIP_BZIP2,
            len(BODY),
            f"{len(HIDDEN)} bytes after the end of its compressed data",
        ),
    ],
)
def test_member_data_past_what_zipfile_reads_is_refused(tmp_path, data, method, size, reason):
    # zipfile stops at the declared size, and the CRC covers only what it reads, so the member
    # itself reads cleanly; other tools extract the rest.
    path = raw_zip(
        tmp_path / "hidden.zip", [(b"report.json", data, method, zlib.crc32(BODY), size, b"")]
    )
    with zipfile.ZipFile(path) as archive:
        assert archive.read("report.json") == BODY
    report = check_bundle(path)
    assert report["verdict"] == REFUSED
    assert layout_reasons(report) == [f"zip layout: 'report.json': {reason}"]


def test_a_stored_name_hidden_behind_a_unicode_path_field_is_checked(tmp_path):
    stored_name = f"{EMAIL}.json".encode()
    shown = b"\x01" + struct.pack("<I", zlib.crc32(stored_name)) + b"report.json"
    extra = struct.pack("<HH", 0x7075, len(shown)) + shown
    path = raw_zip(
        tmp_path / "names.zip", [(stored_name, BODY, 0, zlib.crc32(BODY), len(BODY), extra)]
    )
    with zipfile.ZipFile(path) as archive:
        assert archive.namelist() == ["report.json"]
    report = check_bundle(path)
    assert locations(report) == [("<email>", "file name", {"email": 1})]


def test_a_name_holding_a_nul_character_is_refused(tmp_path):
    stored_name = f"report.json\x00{EMAIL}".encode()
    path = raw_zip(tmp_path / "nul.zip", [(stored_name, BODY, 0, zlib.crc32(BODY), len(BODY), b"")])
    report = check_bundle(path)
    assert report["verdict"] == REFUSED
    assert ("report.json\\u0000<email>", "file name", {"email": 1}) in locations(report)
    assert {
        "file": "report.json\\u0000<email>",
        "reason": "name holds a NUL character, so tools show it differently",
    } in report["unscanned"]


@pytest.mark.parametrize(
    ("line", "kinds"),
    [
        (json.dumps({PW.lower(): "O'Brien-2024!"}), {"secret_assignment": 1}),
        (json.dumps({"db_" + PW.lower(): 'pa"ss-word-x'}), {"secret_assignment": 1}),
        (json.dumps({"headers": {"Cookie": "session=f3a9c2"}}), {"secret_assignment": 1}),
        (json.dumps({"api_key": "abc"}), {"secret_assignment": 1}),
        (json.dumps({"opened": "\\\\corp-fs01\\home\\alice\\run.log"}), {"path": 1}),
        ("opened C:\\\\Users\\\\alice\\\\run.log", {"path": 1}),
    ],
)
def test_json_records_and_escaped_paths_in_a_text_file_are_found(tmp_path, line, kinds):
    folder = clean_folder(tmp_path)
    write(folder, "server.log", f"started\n{line}\n")
    assert locations(check_bundle(folder)) == [("server.log", "line 2", kinds)]


def test_deeply_nested_json_in_a_zip_comment_is_refused_not_a_crash(tmp_path):
    nested = ("[" * 30_000 + "]" * 30_000).encode()

    def comments(archive):
        info = zipfile.ZipInfo("notes.txt")
        info.comment = nested
        archive.writestr(info, "fine\n")
        archive.comment = nested

    report = check_bundle(zip_with(tmp_path / "nested.zip", comments))
    assert report["verdict"] == REFUSED
    assert report["unscanned"] == [
        {"file": "notes.txt (zip member)", "reason": "comment: JSON nested too deeply to check"},
        {"file": "(zip archive)", "reason": "comment: JSON nested too deeply to check"},
    ]


@pytest.mark.parametrize("method", [zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED, zipfile.ZIP_BZIP2])
def test_an_empty_folder_entry_is_clean_whatever_its_compression(tmp_path, method):
    path = tmp_path / "folders.zip"
    with zipfile.ZipFile(path, "w", method) as archive:
        archive.writestr("run/", "")
        archive.writestr("run/stats.json", '{"median": 0.25}')
    report = check_bundle(path)
    assert report["verdict"] == CLEAN
    assert report["files_scanned"] == 1


# --- Local headers, padding, the bundle's own name (#113, round 6) ------------------------------


def test_kernel_interfaces_in_a_markdown_note_are_not_findings(tmp_path):
    folder = clean_folder(tmp_path)
    write(
        folder, "notes.md", "The sampler reads `/proc/pressure/cpu` and `/sys/fs/cgroup/cpu.max`.\n"
    )
    assert check_bundle(folder)["verdict"] == CLEAN


@pytest.mark.parametrize(
    ("offset", "value", "reason"),
    [
        (8, (0).to_bytes(2, "little"), "local header gives compression method 0, central record 8"),
        (6, (0x0800).to_bytes(2, "little"), "local header flags 0x0800 differ from central 0x0000"),
        (
            22,
            (999).to_bytes(4, "little"),
            "local header CRC or sizes differ from the central record",
        ),
    ],
)
def test_a_local_header_that_disagrees_with_its_central_record_is_refused(
    tmp_path, offset, value, reason
):
    # A streaming reader trusts the local header and would decode what this check never read.
    path = make_zip(tmp_path / "local.zip", {"run.json": '{"median": 0.25}'})
    data = bytearray(path.read_bytes())
    data[offset : offset + len(value)] = value
    path.write_bytes(bytes(data))
    report = check_bundle(path)
    assert report["verdict"] == REFUSED
    assert f"zip layout: 'run.json': {reason}" in layout_reasons(report)


def test_zero_padding_after_the_end_record_is_accepted(tmp_path):
    # `bsdtar` writing a zip to a pipe pads its last block with zeros.
    path = make_zip(tmp_path / "padded.zip", {"run.json": '{"median": 0.25}'})
    path.write_bytes(path.read_bytes() + bytes(223))
    assert check_bundle(path)["verdict"] == CLEAN


@pytest.mark.parametrize("kind", ["zip", "folder"])
def test_the_bundle_s_own_name_is_checked(tmp_path, kind):
    name = f"run-{EMAIL}"
    if kind == "zip":
        bundle = make_zip(tmp_path / f"{name}.zip", {"run.json": "{}"})
    else:
        bundle = write(tmp_path, f"{name}/run.json", "{}").parent
    report = check_bundle(bundle)
    assert report["verdict"] == REFUSED
    assert [(item["location"], item["kinds"]) for item in report["findings"]] == [
        ("bundle name", {"email": 1})
    ]


def test_a_secret_across_lines_is_reported_beside_a_json_line_finding(tmp_path):
    folder = clean_folder(tmp_path)
    write(folder, "server.log", '{"api_key": "abc"}\npassword:\n  s3cretvalue1\n')
    assert locations(check_bundle(folder)) == [
        ("server.log", "line 1", {"secret_assignment": 1}),
        ("server.log", "lines 2-3", {"secret_assignment": 1}),
    ]


@pytest.mark.parametrize(("usize", "verdict"), [(16, CLEAN), (999, REFUSED)])
def test_a_descriptor_member_may_give_some_local_sizes_and_leave_others_zero(
    tmp_path, usize, verdict
):
    # Info-ZIP writing to a pipe (`zip -r - .`) sets the descriptor flag and gives the real
    # uncompressed size in the local header, with a zero CRC and compressed size.
    stream = _Unseekable()
    with (
        zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as archive,
        archive.open("a.json", "w") as member,
    ):
        member.write(b'{"median": 0.25}')
    data = bytearray(stream.data)
    data[22:26] = usize.to_bytes(4, "little")  # the local header's uncompressed size
    path = tmp_path / "piped.zip"
    path.write_bytes(bytes(data))
    assert check_bundle(path)["verdict"] == verdict


# --- Junctions and offsets past any file (#113, round 7) ------------------------------------------


def test_a_junction_is_refused_and_never_entered(tmp_path, monkeypatch):
    # Windows junctions are not symbolic links to `is_symlink`; one is simulated here.
    folder = clean_folder(tmp_path)
    write(folder, "linked/secret.txt", f"{EMAIL}\n")
    real = Path.is_junction
    monkeypatch.setattr(Path, "is_junction", lambda self: self.name == "linked" or real(self))
    report = check_bundle(folder)
    assert report["verdict"] == REFUSED
    assert report["findings"] == []
    assert report["unscanned"] == [
        {
            "file": "linked",
            "reason": "symbolic link or junction; include the files it points to instead",
        }
    ]


def test_a_bundle_that_is_a_junction_is_an_error(tmp_path, monkeypatch):
    folder = clean_folder(tmp_path)
    monkeypatch.setattr(Path, "is_junction", lambda self: self == folder)
    with pytest.raises(BundleError, match="symbolic link or junction"):
        check_bundle(folder)


def test_an_offset_too_large_to_seek_is_refused_with_its_report(tmp_path):
    # A ZIP64 field can give an offset of 2**63 or more, which `seek` cannot take.
    path = make_zip(tmp_path / "huge.zip", {"run.json": '{"median": 0.25}'})
    data = bytearray(path.read_bytes())
    central = data.index(b"PK\x01\x02")
    data[central + 42 : central + 46] = b"\xff\xff\xff\xff"  # the local header offset
    extra = struct.pack("<HHQ", 0x0001, 8, 2**63 + 5)
    name_end = central + 46 + len("run.json")
    data[central + 30 : central + 32] = len(extra).to_bytes(2, "little")
    data[name_end:name_end] = extra
    end = data.rindex(b"PK\x05\x06")
    size = int.from_bytes(data[end + 12 : end + 16], "little") + len(extra)
    data[end + 12 : end + 16] = size.to_bytes(4, "little")
    path.write_bytes(bytes(data))
    report = check_bundle(path)
    assert report["verdict"] == REFUSED
    assert any("runs past the end" in reason for reason in layout_reasons(report))


def test_a_reference_followed_by_a_value_is_found_in_text_and_json_alike(tmp_path):
    folder = clean_folder(tmp_path)
    value = "${DB_" + PW + "}hunter2"
    write(folder, "a.log", f"{PW.lower()}={value}\n")
    write(folder, "b.json", json.dumps({PW.lower(): value}))
    assert locations(check_bundle(folder)) == [
        ("a.log", "line 1", {"secret_assignment": 1}),
        ("b.json", f"/{PW.lower()}", {"secret_assignment": 1}),
    ]


def test_harmless_folder_layouts_are_clean_in_both_commands(tmp_path):
    folder = tmp_path / "bundle"
    write(folder, "baseline (clean)/data/trace.json", '{"median": 0.25}')
    write(folder, "run [a]/tmp/x.json", "{}")
    assert check_bundle(folder)["verdict"] == CLEAN
    write_redacted_copy(folder, tmp_path / "copy")
    assert check_bundle(tmp_path / "copy")["verdict"] == CLEAN


def test_an_empty_token_in_an_environment_dump_is_not_a_finding(tmp_path):
    folder = clean_folder(tmp_path)
    write(folder, "env.log", "HF_TOKEN=\nVLLM_PORT=8000\nDB_PASSWORD=\nDB_HOST=db1.example\n")
    assert check_bundle(folder)["verdict"] == CLEAN


def test_names_in_a_redact_manifest_are_judged_as_names(tmp_path):
    folder = clean_folder(tmp_path)
    manifest = {
        "method": "trace-redaction-v2",
        "files": [{"path": "baseline (clean)/data/trace.json"}, {"path": HOME_PATH}],
        "not_copied": [f"{EMAIL}/notes.txt"],
    }
    write(folder, "redaction.json", json.dumps(manifest))
    assert locations(check_bundle(folder)) == [
        ("redaction.json", "/files/1/path", {"path": 1}),
        ("redaction.json", "/not_copied/0", {"email": 1}),
    ]


def test_a_user_file_named_like_the_manifest_gets_no_name_exemption(tmp_path):
    folder = clean_folder(tmp_path)
    document = {"files": [{"path": "x " + HOME_PATH}], "not_copied": [f"see {EMAIL}"]}
    write(folder, "sub/redaction.json", json.dumps(document))
    assert locations(check_bundle(folder)) == [
        ("sub/redaction.json", "/files/0/path", {"path": 1}),
        ("sub/redaction.json", "/not_copied/0", {"email": 1}),
    ]


def test_a_drive_path_in_a_folder_name_is_found_by_both_commands(tmp_path):
    folder = tmp_path / "bundle"
    try:
        write(folder, "run/C:/Users/alice/x.json", "{}")
    except OSError:  # Windows does not allow `:` in a name; the zip test covers it there
        pytest.skip("this filesystem does not allow ':' in a folder name")
    assert check_bundle(folder)["verdict"] == REFUSED
    with pytest.raises(RedactionError, match="holds a sensitive value"):
        write_redacted_copy(folder, tmp_path / "copy")


# --- Shell expansions and Unicode path names (#113, round 9) ------------------------------------


def test_a_harmless_unicode_path_name_is_clean(tmp_path):
    # The name in a Unicode path field is judged as a name, part by part, like any other.
    def unicode_path(archive):
        name = "résumé (copy)/data/trace.txt"
        info = zipfile.ZipInfo(name)
        stored = name.encode()
        info.extra = struct.pack("<HHBI", 0x7075, 5 + len(stored), 1, zlib.crc32(stored)) + stored
        archive.writestr(info, "fine\n")

    assert check_bundle(zip_with(tmp_path / "unicode.zip", unicode_path))["verdict"] == CLEAN


def test_a_compose_file_with_required_variables_is_clean(tmp_path):
    folder = clean_folder(tmp_path)
    write(
        folder,
        "compose.yaml",
        f"services:\n  db:\n    environment:\n      POSTGRES_{PW}: ${{POSTGRES_{PW}:?set it}}\n",
    )
    assert check_bundle(folder)["verdict"] == CLEAN


def test_a_default_in_a_shell_expansion_is_refused_whole(tmp_path):
    folder = clean_folder(tmp_path)
    write(folder, "compose.yaml", f"      POSTGRES_{PW}: ${{POSTGRES_{PW}:-{PLAIN}}}\n")
    assert locations(check_bundle(folder)) == [("compose.yaml", "line 1", {"secret_assignment": 1})]


def test_a_drive_path_in_a_zip_member_name_is_found(tmp_path):
    path = make_zip(tmp_path / "names.zip", {"run/C:/Users/alice/x.json": "{}"})
    assert locations(check_bundle(path)) == [("run/<path>", "file name", {"path": 1})]
