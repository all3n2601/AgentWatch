"""Redacted copies of evidence folders for sharing. All content is a synthetic fixture."""

import hashlib
import json
import os
from pathlib import Path

import pytest
from agentwatch_agent import redacted_copy
from agentwatch_agent.cli import main
from agentwatch_agent.redacted_copy import (
    MANIFEST_FILE,
    RedactionError,
    write_redacted_copy,
)

EMAIL = "alice@example.test"
HOME_PATH = "/Users/alice/project/stats.py"
# A dummy value in the URL user-info position, built from parts for secret scanners.
DUMMY_URL_VALUE = "dummy" + "1234"


def evidence_folder(root):
    source = root / "run"
    (source / "replays/01").mkdir(parents=True)
    evidence = {
        "run_id": "97fb140d-be6f-42f9-b31c-0d1ab305aabf",
        "content_sha256": "9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08",
        "configuration": {"sampling_interval_seconds": 0.25, "model_url": "http://127.0.0.1:11434"},
        "messages": [
            {"role": "user", "content": f"Fix stats.py; report to {EMAIL}"},
            {"role": "tool", "content": f"Traceback in {HOME_PATH}\nAssertionError"},
        ],
        "delivery": {"last_error": f"401 for https://bob:{DUMMY_URL_VALUE}@api.example.test/v1"},
        "counts": [1, 2.5, None, True],
    }
    (source / "agent-evidence.json").write_text(json.dumps(evidence), encoding="utf-8")
    lines = [
        {"kind": "record", "payload": {"reason": f"GPU read failed at {HOME_PATH}"}},
        {"kind": "record", "payload": {"value": 3, "reason": None}},
    ]
    (source / "live-journal.jsonl").write_text(
        "".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8"
    )
    (source / "replays/01/agent-evidence.json").write_text(
        json.dumps({"final_answer": f"Done; contact {EMAIL}"}), encoding="utf-8"
    )
    (source / "notes.txt").write_text(f"unscanned {EMAIL}", encoding="utf-8")
    (source / ".DS_Store").write_bytes(b"\x00")
    return source


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_json_and_jsonl_strings_are_redacted_and_everything_else_is_kept(tmp_path):
    source = evidence_folder(tmp_path)
    output = tmp_path / "shared"
    manifest = write_redacted_copy(source, output)

    evidence = read(output / "agent-evidence.json")
    assert evidence["messages"][0]["content"] == "Fix stats.py; report to <email>"
    assert evidence["messages"][1]["content"] == "Traceback in <path>\nAssertionError"
    assert evidence["delivery"]["last_error"] == "401 for https://<credentials>@api.example.test/v1"
    # Identifiers, hashes, URLs without credentials, numbers and nulls are untouched.
    original = read(source / "agent-evidence.json")
    for key in ("run_id", "content_sha256", "configuration", "counts"):
        assert evidence[key] == original[key]

    journal = [
        json.loads(line) for line in (output / "live-journal.jsonl").read_text().splitlines()
    ]
    assert journal[0]["payload"]["reason"] == "GPU read failed at <path>"
    assert journal[1] == {"kind": "record", "payload": {"value": 3, "reason": None}}
    assert (
        read(output / "replays/01/agent-evidence.json")["final_answer"] == "Done; contact <email>"
    )

    assert manifest == read(output / MANIFEST_FILE)
    files = {entry["path"]: entry for entry in manifest["files"]}
    assert files["agent-evidence.json"]["replacements"] == {
        "email": 1,
        "path": 1,
        "url_credentials": 1,
    }
    assert files["live-journal.jsonl"]["replacements"] == {"path": 1}
    assert manifest["totals"] == {"email": 2, "path": 2, "url_credentials": 1}
    assert len(files["agent-evidence.json"]["source_sha256"]) == 64


def test_files_that_cannot_be_scanned_are_left_out_and_listed(tmp_path):
    source = evidence_folder(tmp_path)
    manifest = write_redacted_copy(source, tmp_path / "shared")
    assert manifest["not_copied"] == ["notes.txt"]
    assert not (tmp_path / "shared/notes.txt").exists()
    # Hidden tool state is neither copied nor listed.
    assert not (tmp_path / "shared/.DS_Store").exists()


def test_the_manifest_names_no_host_path(tmp_path):
    source = evidence_folder(tmp_path)
    manifest = write_redacted_copy(source, tmp_path / "shared")
    assert manifest["source"] == "run"
    assert str(tmp_path) not in json.dumps(manifest)
    assert manifest["method"] == "trace-redaction-v2"


def test_an_existing_output_is_never_overwritten(tmp_path):
    source = evidence_folder(tmp_path)
    output = tmp_path / "shared"
    output.mkdir()
    (output / "keep.txt").write_text("mine", encoding="utf-8")
    with pytest.raises(RedactionError, match="already exists"):
        write_redacted_copy(source, output)
    assert (output / "keep.txt").read_text(encoding="utf-8") == "mine"


def test_the_output_cannot_be_inside_the_source(tmp_path):
    source = evidence_folder(tmp_path)
    with pytest.raises(RedactionError, match="inside"):
        write_redacted_copy(source, source / "shared")


def test_a_malformed_file_stops_the_copy_and_leaves_no_output(tmp_path):
    source = evidence_folder(tmp_path)
    (source / "live-journal.jsonl").write_text('{"kind": "record"}\n{broken\n', encoding="utf-8")
    output = tmp_path / "shared"
    with pytest.raises(RedactionError, match=r"live-journal.jsonl line 2"):
        write_redacted_copy(source, output)
    assert not output.exists()


def test_symbolic_links_are_refused(tmp_path):
    source = evidence_folder(tmp_path)
    try:
        os.symlink(tmp_path / "elsewhere.json", source / "linked.json")
    except OSError:  # Windows allows symbolic links only with extra privileges
        pytest.skip("this account cannot create symbolic links")
    with pytest.raises(RedactionError, match="symbolic link"):
        write_redacted_copy(source, tmp_path / "shared")


def test_a_missing_source_is_refused(tmp_path):
    with pytest.raises(RedactionError, match="not a folder"):
        write_redacted_copy(tmp_path / "missing", tmp_path / "shared")


def test_redact_command_writes_the_copy_and_reports_replacements(tmp_path, capsys):
    source = evidence_folder(tmp_path)
    output = tmp_path / "shared"
    assert main(["redact", str(source), "--output", str(output)]) == 0
    printed = capsys.readouterr().out
    assert "5 replacements" in printed and "notes.txt" in printed
    assert (output / MANIFEST_FILE).is_file()


def test_redact_command_exits_2_when_the_copy_is_refused(tmp_path, capsys):
    source = evidence_folder(tmp_path)
    assert main(["redact", str(source), "--output", str(source / "inner")]) == 2
    assert "inside" in capsys.readouterr().err


def test_object_keys_are_redacted_and_counted(tmp_path):
    source = tmp_path / "run"
    source.mkdir()
    keyed = {"by_path": {HOME_PATH: 1, "relative/x.py": 2}, f"owner {EMAIL}": True}
    (source / "index.json").write_text(json.dumps(keyed), encoding="utf-8")
    manifest = write_redacted_copy(source, tmp_path / "shared")
    copy = read(tmp_path / "shared/index.json")
    assert copy == {"by_path": {"<path>": 1, "relative/x.py": 2}, "owner <email>": True}
    (entry,) = manifest["files"]
    assert entry["keys_redacted"] == 2
    assert entry["replacements"] == {"email": 1, "path": 1}


def test_keys_that_redact_to_the_same_text_are_kept_apart_and_counted(tmp_path):
    source = tmp_path / "run"
    source.mkdir()
    colliding = {"/Users/alice/a.py": 1, "/Users/bob/b.py": 2, "<path>": 3, "/Users/eve/c.py": 4}
    (source / "index.json").write_text(json.dumps(colliding), encoding="utf-8")
    manifest = write_redacted_copy(source, tmp_path / "shared")
    assert read(tmp_path / "shared/index.json") == {
        "<path>": 1,
        "<path>#2": 2,
        "<path>#3": 3,
        "<path>#4": 4,
    }
    (entry,) = manifest["files"]
    assert entry["keys_redacted"] == 4


def test_a_file_with_nothing_to_redact_is_copied_byte_for_byte(tmp_path):
    source = tmp_path / "run"
    source.mkdir()
    # Formatting the copy would never produce: compact JSON, blank line, trailing spaces.
    original = b'{"run_id":  "abc","n":1}  \n\n{"b": [1,2]}\r\n'
    (source / "agent-evidence.json").write_bytes(b'{"run_id":  "abc","n":1}')
    (source / "live-journal.jsonl").write_bytes(original)
    manifest = write_redacted_copy(source, tmp_path / "shared")
    assert (tmp_path / "shared/live-journal.jsonl").read_bytes() == original
    assert (tmp_path / "shared/agent-evidence.json").read_bytes() == b'{"run_id":  "abc","n":1}'
    files = {entry["path"]: entry for entry in manifest["files"]}
    assert files["live-journal.jsonl"]["source_sha256"] == hashlib.sha256(original).hexdigest()


@pytest.mark.parametrize("name", ["a.json", "a.jsonl"])
def test_a_shadowed_duplicate_key_value_is_not_copied_through(tmp_path, name):
    source = tmp_path / "run"
    source.mkdir()
    # The parser keeps the last value, so the first is never scanned; it must not survive.
    (source / name).write_bytes(f'{{"note": "mail {EMAIL}", "note": "ok"}}\n'.encode())
    write_redacted_copy(source, tmp_path / "shared")
    copy = (tmp_path / "shared" / name).read_text()
    assert EMAIL not in copy
    assert json.loads(copy.splitlines()[0] if name.endswith("l") else copy) == {"note": "ok"}


def test_a_file_with_a_replacement_is_reserialized(tmp_path):
    source = tmp_path / "run"
    source.mkdir()
    (source / "a.json").write_bytes(f'{{"to":"{EMAIL}"}}'.encode())
    write_redacted_copy(source, tmp_path / "shared")
    assert (tmp_path / "shared/a.json").read_text() == '{\n  "to": "<email>"\n}\n'


def test_the_manifest_states_the_redaction_limitations(tmp_path):
    manifest = write_redacted_copy(evidence_folder(tmp_path), tmp_path / "shared")
    assert any("spaces" in limitation for limitation in manifest["limitations"])


# --- Review regressions (#113) -----------------------------------------------------------------
PW = "PASS" + "WORD"
PLAIN = "agent" + "watch"


def test_a_secret_held_as_a_json_field_value_is_replaced_whole(tmp_path):
    source = tmp_path / "run"
    source.mkdir()
    document = {
        "config": {f"POSTGRES_{PW}": PLAIN, "api_key": "$API_KEY", "max_tokens": 512},
        "args": json.dumps({"password": PLAIN}),
    }
    (source / "evidence.json").write_text(json.dumps(document), encoding="utf-8")
    manifest = write_redacted_copy(source, tmp_path / "shared")
    copied = json.loads((tmp_path / "shared/evidence.json").read_text(encoding="utf-8"))
    assert copied["config"] == {
        f"POSTGRES_{PW}": "<credential>",
        "api_key": "$API_KEY",
        "max_tokens": 512,
    }
    assert json.loads(copied["args"]) == {"password": "<credential>"}
    assert manifest["totals"] == {"secret_assignment": 2}
    assert PLAIN not in (tmp_path / "shared/evidence.json").read_text(encoding="utf-8")


def test_redacting_a_copy_again_changes_nothing(tmp_path):
    source = tmp_path / "run"
    source.mkdir()
    arguments = json.dumps({"password": PLAIN, "note": "password='" + PLAIN + "'"})
    (source / "evidence.json").write_text(json.dumps({"args": arguments}), encoding="utf-8")
    write_redacted_copy(source, tmp_path / "once")
    (tmp_path / "once" / MANIFEST_FILE).unlink()
    manifest = write_redacted_copy(tmp_path / "once", tmp_path / "twice")
    assert manifest["totals"] == {}


@pytest.mark.parametrize(
    ("name", "content", "message"),
    [
        ("deep.json", "[" * 100_000 + "]" * 100_000, "nested too deeply"),
        ("big.json", '{"n": ' + "9" * 5000 + "}", "not valid JSON"),
        ("big.jsonl", '{"n": ' + "9" * 5000 + "}\n", "line 1 is not valid JSON"),
    ],
)
def test_json_python_cannot_load_is_refused_rather_than_crashing(tmp_path, name, content, message):
    source = tmp_path / "run"
    source.mkdir()
    (source / name).write_text(content, encoding="utf-8")
    with pytest.raises(RedactionError, match=message):
        write_redacted_copy(source, tmp_path / "shared")
    assert not (tmp_path / "shared").exists()


def test_a_file_name_holding_a_sensitive_value_is_refused(tmp_path):
    source = tmp_path / "run"
    source.mkdir()
    (source / "from-alice@example.test.json").write_text("{}", encoding="utf-8")
    with pytest.raises(RedactionError, match="the name holds a sensitive value") as refused:
        write_redacted_copy(source, tmp_path / "shared")
    assert "alice" not in str(refused.value)
    assert not (tmp_path / "shared").exists()


def test_the_manifest_redacts_the_source_folder_name(tmp_path):
    source = tmp_path / "run-alice@example.test"
    source.mkdir()
    (source / "evidence.json").write_text("{}", encoding="utf-8")
    manifest = write_redacted_copy(source, tmp_path / "shared")
    # The address rule reads `run-alice@...` as one address.
    assert manifest["source"] == "<email>"


def test_a_list_of_secrets_under_a_secret_name_is_replaced_item_by_item(tmp_path):
    source = tmp_path / "run"
    source.mkdir()
    # A plural name is not a secret name: `"tokens": ["Hello", ...]` is tokenizer output.
    document = {
        "api_key": [PLAIN, "$API_KEY", 3],
        "tokens": ["Hello", " world"],
        "headers": {"Authorization": "Bearer x"},
    }
    (source / "evidence.json").write_text(json.dumps(document), encoding="utf-8")
    write_redacted_copy(source, tmp_path / "shared")
    copied = json.loads((tmp_path / "shared/evidence.json").read_text(encoding="utf-8"))
    assert copied == {
        "api_key": ["<credential>", "$API_KEY", 3],
        "tokens": ["Hello", " world"],
        "headers": {"Authorization": "<credential>"},
    }


def test_a_jsonl_string_holding_a_unicode_line_separator_is_copied(tmp_path):
    # `json.dumps(..., ensure_ascii=False)` writes U+2028 and U+0085 raw inside a string; only
    # `\n` ends a JSON line, as `check-redaction` reads it.
    source = tmp_path / "run"
    source.mkdir()
    records = [{"text": "one two\u0085three"}, {"to": EMAIL}]
    (source / "journal.jsonl").write_text(
        "".join(json.dumps(record, ensure_ascii=False) + "\n" for record in records),
        encoding="utf-8",
    )
    write_redacted_copy(source, tmp_path / "copy")
    copied = (tmp_path / "copy" / "journal.jsonl").read_text(encoding="utf-8").split("\n")
    assert [json.loads(line) for line in copied if line] == [records[0], {"to": "<email>"}]


def test_a_lone_surrogate_escape_refuses_the_copy_not_a_crash(tmp_path, capsys):
    # `\ud800` decodes to a lone surrogate, which a UTF-8 copy cannot hold.
    source = tmp_path / "run"
    source.mkdir()
    (source / "a.json").write_text('{"\\ud800": "/Users/a/x"}', encoding="utf-8")
    assert main(["redact", str(source), "--output", str(tmp_path / "copy")]) == 2
    assert "a.json holds a lone UTF-16 surrogate escape" in capsys.readouterr().err
    assert not (tmp_path / "copy").exists()
    assert [path.name for path in tmp_path.iterdir() if path.name.startswith(".copy")] == []


def test_a_junction_is_refused_before_it_is_entered(tmp_path, monkeypatch):
    # Windows junctions are not symbolic links to `is_symlink`; one is simulated here.
    source = evidence_folder(tmp_path)
    (source / "linked").mkdir()
    (source / "linked" / "inner.json").write_text("{}", encoding="utf-8")
    real = Path.is_junction
    monkeypatch.setattr(Path, "is_junction", lambda self: self.name == "linked" or real(self))
    with pytest.raises(RedactionError, match="linked is a symbolic link or junction"):
        write_redacted_copy(source, tmp_path / "shared")


def test_the_first_refused_file_in_name_order_is_reported(tmp_path):
    source = evidence_folder(tmp_path)
    try:
        for name in ("zz_link.json", "mm_link.json", "bb_link.json"):
            os.symlink(tmp_path / "elsewhere.json", source / name)
    except OSError:  # Windows allows symbolic links only with extra privileges
        pytest.skip("this account cannot create symbolic links")
    with pytest.raises(RedactionError, match="bb_link.json is a symbolic link"):
        write_redacted_copy(source, tmp_path / "shared")


# --- Folders that cannot be listed (#118) ----------------------------------------------------------


def test_a_folder_that_cannot_be_listed_refuses_the_copy(tmp_path, monkeypatch):
    # Skipping it would leave its files out of a copy that looks complete.
    source = evidence_folder(tmp_path)
    real_walk = os.walk

    def walk_with_error(top, onerror=None, followlinks=False):
        onerror(PermissionError(13, "Permission denied", str(top / "locked")))
        yield from real_walk(top, onerror=onerror, followlinks=followlinks)

    monkeypatch.setattr(redacted_copy.os, "walk", walk_with_error)
    with pytest.raises(RedactionError, match="locked: the folder could not be listed"):
        write_redacted_copy(source, tmp_path / "shared")
    assert not (tmp_path / "shared").exists()
    assert [path.name for path in tmp_path.iterdir() if path.name.startswith(".shared")] == []


@pytest.mark.skipif(
    not hasattr(os, "geteuid") or os.geteuid() == 0,
    reason="needs POSIX folder permissions, which root (and Windows) do not enforce this way",
)
def test_a_folder_without_read_permission_refuses_the_copy(tmp_path):
    source = evidence_folder(tmp_path)
    locked = source / "locked"
    locked.mkdir()
    (locked / "evidence.json").write_text("{}", encoding="utf-8")
    locked.chmod(0)
    try:
        with pytest.raises(RedactionError, match="locked: the folder could not be listed"):
            write_redacted_copy(source, tmp_path / "shared")
    finally:
        locked.chmod(0o755)


@pytest.mark.skipif(
    not hasattr(os, "geteuid") or os.geteuid() == 0,
    reason="needs POSIX folder permissions, which root (and Windows) do not enforce this way",
)
def test_a_folder_that_can_be_listed_but_not_entered_refuses_the_copy(tmp_path):
    # Read without search permission: listing works, but nothing inside can be inspected.
    # Python 3.14's is_file reports such a file as False, which used to drop it silently, and
    # 3.13's is_symlink raised a bare PermissionError.
    source = evidence_folder(tmp_path)
    locked = source / "locked"
    locked.mkdir()
    (locked / "evidence.json").write_text("{}", encoding="utf-8")
    locked.chmod(0o644)
    try:
        with pytest.raises(RedactionError, match="locked/evidence.json: it could not be inspected"):
            write_redacted_copy(source, tmp_path / "shared")
    finally:
        locked.chmod(0o755)
    assert not (tmp_path / "shared").exists()
    assert [path.name for path in tmp_path.iterdir() if path.name.startswith(".shared")] == []


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="needs POSIX named pipes")
def test_a_fifo_refuses_the_copy_instead_of_being_left_out(tmp_path):
    source = evidence_folder(tmp_path)
    os.mkfifo(source / "pipe.json")
    with pytest.raises(RedactionError, match="pipe.json is not a regular file"):
        write_redacted_copy(source, tmp_path / "shared")
    assert not (tmp_path / "shared").exists()
    assert [path.name for path in tmp_path.iterdir() if path.name.startswith(".shared")] == []
