"""Trace redaction over synthetic strings. Every credential below is a made-up fixture."""

import time

import pytest
from agentwatch_agent.redaction import (
    LIMITATIONS,
    is_secret_name,
    is_secret_value,
    redact_name,
    redact_reason,
    redact_text,
)

# Built from parts so no complete credential-shaped literal sits in the source.
GITHUB_TOKEN = "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"
ANTHROPIC_KEY = "sk-ant-" + "api03-" + "x" * 40
AWS_KEY = "AKIA" + "ABCDEFGHIJKLMNOP"
SLACK_TOKEN = "xoxb-" + "1234567890-abcdefghij"
# Dummy values for the labeled-secret and URL rules. Neutral names and plain values keep
# secret scanners from reading the fixtures as real credentials.
DUMMY_LONG = "example" + "value123"
DUMMY_QUOTED = "example" + "value"
DUMMY_SHORT = "dummy" + "4242"
DUMMY_KEYLIKE = "abc123" + "xyz"
DUMMY_TOKEN_SHAPED = "examplevalue" + "123456789"
KEY_LABEL = "RSA PRIVATE" + " KEY"
PRIVATE_KEY = f"-----BEGIN {KEY_LABEL}-----\nnot-a-real-key\n-----END {KEY_LABEL}-----"


@pytest.mark.parametrize(
    ("raw", "expected", "kind"),
    [
        (f"push failed: {GITHUB_TOKEN} rejected", "push failed: <credential> rejected", "token"),
        (f"key {ANTHROPIC_KEY}", "key <credential>", "token"),
        (f"aws {AWS_KEY} denied", "aws <credential> denied", "token"),
        (f"slack {SLACK_TOKEN}", "slack <credential>", "token"),
        (f"loaded {PRIVATE_KEY} ok", "loaded <private-key> ok", "private_key"),
        (
            f"GET https://alice:{DUMMY_SHORT}@example.test/v1 failed",
            "GET https://<credentials>@example.test/v1 failed",
            "url_credentials",
        ),
        (
            f"Authorization: Bearer {DUMMY_LONG}",
            "Authorization: Bearer <credential>",
            "bearer",
        ),
        (f"API_KEY={DUMMY_KEYLIKE} rejected", "API_KEY=<credential> rejected", "secret_assignment"),
        (f'password: "{DUMMY_QUOTED}"', 'password: "<credential>"', "secret_assignment"),
        (f"db_password = {DUMMY_SHORT};", "db_password = <credential>;", "secret_assignment"),
        ("contact maintainer@example.test today", "contact <email> today", "email"),
        ("in /Users/alice/project/stats.py", "in <path>", "path"),
        ("in /home/bob/.venv/lib/x.py", "in <path>", "path"),
        ("C:\\Users\\bob\\file.txt failed", "<path> failed", "path"),
        ("tmp /private/var/folders/ab/T/pytest-1/x.py", "tmp <path>", "path"),
        ("cwd /tmp/pytest-of-alice/run", "cwd <path>", "path"),
        ("container /app/src/main.py", "container <path>", "path"),
    ],
)
def test_sensitive_values_are_replaced_and_counted(raw, expected, kind):
    text, counts = redact_text(raw)
    assert text == expected
    assert counts == {kind: 1}


@pytest.mark.parametrize(
    "safe",
    [
        "sha256 9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08",
        "run 97fb140d-be6f-42f9-b31c-0d1ab305aabf",
        "max_tokens: 512, eval_count=20",
        "num_predict=512 tokens=20",
        "http://127.0.0.1:8000/metrics",
        # Regression: API routes recorded in evidence are not host paths.
        "/api/ps",
        "POST /v1/chat/completions returned 200",
        "probe /readyz then /metrics",
        "relative tests/test_stats.py and ratio 3/4",
        "<project>/tests/test_stats.py::test_mean FAILED",
        "def mean(values):\n    return sum(values) / len(values)",
        "a token is a unit of text",
    ],
)
def test_ordinary_text_is_unchanged(safe):
    assert redact_text(safe) == (safe, {})


def test_several_kinds_are_counted_together():
    text, counts = redact_text(f"{GITHUB_TOKEN} by a@example.test in /Users/alice/x/y.py")
    assert text == "<credential> by <email> in <path>"
    assert counts == {"token": 1, "email": 1, "path": 1}


def test_reasons_use_the_same_redaction_and_stay_bounded():
    reason = redact_reason(f"refused {GITHUB_TOKEN}\nfor alice@example.test")
    assert reason == "refused <credential> for <email>"
    assert len(redact_reason("token=" + "x" * 2000)) <= 512


def test_urls_in_reasons_are_kept_rather_than_treated_as_paths():
    # Regression: the path rule used to turn `http://host/x` into `http:/<path>`.
    reason = "connection to http://127.0.0.1:8090/v1/runs refused"
    assert redact_reason(reason) == reason


# --- Review regressions (#95) ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("open C:/Users/alice/AgentWatch/x.py", "open <path>"),
        ("open /c/Users/alice/AgentWatch/x.py", "open <path>"),
        ("see file:///Users/alice/run/agent-evidence.json", "see <path>"),
        ("share \\\\fileserver\\share\\alice", "share <path>"),
    ],
)
def test_windows_msys_file_url_and_unc_paths_are_redacted(raw, expected):
    assert redact_text(raw) == (expected, {"path": 1})


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (f'{{"password": "{DUMMY_LONG}"}}', '{"password": "<credential>"}'),
        (f"{{'api_key': '{DUMMY_KEYLIKE}'}}", "{'api_key': '<credential>'}"),
    ],
)
def test_quoted_names_in_json_text_are_redacted(raw, expected):
    assert redact_text(raw) == (expected, {"secret_assignment": 1})


def test_a_bearer_token_without_a_header_is_redacted_when_token_shaped():
    assert redact_text(f"retry with bearer {DUMMY_TOKEN_SHAPED}") == (
        "retry with bearer <credential>",
        {"bearer": 1},
    )


@pytest.mark.parametrize(
    "prose_or_code",
    [
        "a basic configuration mismatch",
        "Basic authentication failed",
        "Bearer token expired",
        "Auth token: expired",
        "next_token = self.advance()",
        "access_token: Optional[str] = None",
        "password: missing from request",
        "secret=None",
        "secret_key = os.environ[KEY_NAME]",
    ],
)
def test_prose_and_code_near_secret_words_are_kept(prose_or_code):
    assert redact_text(prose_or_code) == (prose_or_code, {})


def test_a_path_with_spaces_is_replaced_up_to_the_first_space_as_documented():
    # The user name is removed; later folder names stay. Stated in LIMITATIONS.
    assert redact_text("/Users/alice/My Project/x.py") == ("<path> Project/x.py", {"path": 1})
    assert any("spaces" in limitation for limitation in LIMITATIONS)


# --- Re-review regressions (#95, round 2) ----------------------------------------------------
# Names and values are built from parts so secret scanners do not read the fixtures as real.
PW = "PASS" + "WORD"
PLAIN = "agent" + "watch"
PLAIN_LONG = "correct" + "horse" + "battery" + "staple"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (f"POSTGRES_{PW}={PLAIN}", f"POSTGRES_{PW}=<credential>"),
        (f"export API_TOKEN=super{PLAIN}", "export API_TOKEN=<credential>"),
        (f"DB_{PW}: change{PLAIN}", f"DB_{PW}: <credential>"),
        (f"{PW.lower()}={PLAIN_LONG}", f"{PW.lower()}=<credential>"),
        (f"POSTGRES_{PW}={PLAIN}_dev", f"POSTGRES_{PW}=<credential>"),
    ],
)
def test_plain_values_of_environment_style_and_compact_assignments_are_redacted(raw, expected):
    assert redact_text(raw) == (expected, {"secret_assignment": 1})


@pytest.mark.parametrize(
    "kept",
    [
        f"POSTGRES_{PW}=",
        f"POSTGRES_{PW}=${{POSTGRES_{PW}}}",
        "API_TOKEN=$API_TOKEN",
        "SECRET=None",
        "API_TOKEN=null",
        "API_KEY = os.environ[KEY_NAME]",
        "API_KEY=load_key()",
        "token = abc123def()",
        "token=<credential>",
    ],
)
def test_empty_null_referenced_and_code_values_are_kept(kept):
    assert redact_text(kept) == (kept, {})


# --- Review regressions (#113) -----------------------------------------------------------------


@pytest.mark.parametrize("placeholder", ["<credential>", "<private-key>", "<path>", "<email>"])
def test_a_quoted_placeholder_is_not_redacted_again(placeholder):
    for text in (f"password='{placeholder}'", f'{{"api_key": "{placeholder}"}}'):
        assert redact_text(text) == (text, {})


@pytest.mark.parametrize(
    ("name", "value", "secret"),
    [
        (f"POSTGRES_{PW}", PLAIN, True),
        ("api_key", PLAIN, True),
        ("access-token", "x", True),
        ("max_tokens", PLAIN, False),
        ("api_key", 12345678, False),
        ("api_key", None, False),
        ("api_key", "", False),
        ("api_key", "  ", False),
        ("api_key", "Null", False),
        ("api_key", "$API_KEY", False),
        ("api_key", "<credential>", False),
        ("eos_token", "<|eot_id|>", False),
        ("pad_token", "<pad>", False),
        ("eos_token", "</s>", False),
        ("api_key", {"value": PLAIN}, False),
        # Angle brackets alone do not make a value a placeholder.
        ("api_key", "<sk_live_" + "51Habc123>", True),
        (PW.lower(), "<hunter" + "2>", True),
        ("api_key", "<a b>", True),
    ],
)
def test_a_secret_field_is_a_secret_name_holding_a_plain_string(name, value, secret):
    assert (is_secret_name(name) and is_secret_value(value)) is secret


@pytest.mark.parametrize(
    "text", ["read /proc/pressure/cpu failed", "limit /sys/fs/cgroup/cpu.max", "/proc/self/status"]
)
def test_kernel_interface_paths_are_kept(text):
    assert redact_text(text) == (text, {})


def test_a_private_key_without_its_end_line_is_redacted_to_the_end():
    assert redact_text(f"out: -----BEGIN {KEY_LABEL}-----\nMIIEpA[truncated]") == (
        "out: <private-key>",
        {"private_key": 1},
    )


@pytest.mark.parametrize("text", ["C:\\/tmp", "/tmp\\\\srv\\s", "x C:\\/Users/a/b"])
def test_redacting_twice_changes_nothing(text):
    once, _ = redact_text(text)
    assert redact_text(once) == (once, {})


def test_an_address_still_matches_with_bounded_parts():
    assert redact_text("to first.last+tag@mail.example.co.uk now") == (
        "to <email> now",
        {"email": 1},
    )


@pytest.mark.parametrize(
    ("name", "value", "secret"),
    [
        ("db.password", PLAIN, True),
        ("DB password", PLAIN, True),
        ("Authorization", "Basic abc", True),
        ("proxy-authorization", "x", True),
        ("Set-Cookie", "a=b", True),
        ("password", "$" + "up3rS3cret", True),
        ("password", "${DB_" + PW + "}", False),
        # A reference must be whole and balanced.
        ("password", "${DB_" + PW, True),
        ("password", "$DB_" + PW + "}", True),
        ("password", "$DB_" + PW + "x", True),
        ("authorization_mode", "strict", False),
        ("passwords_seen", PLAIN, False),
    ],
)
def test_secret_field_names_and_references(name, value, secret):
    assert (is_secret_name(name) and is_secret_value(value)) is secret


# --- Round 4 (#113): long values, glued names -----------------------------------------------------
LONG_TOKEN = "eyJ" + "a1" * 700  # longer than OAuth tokens often are; no length limit applies


@pytest.mark.parametrize(
    "text",
    [
        f"GCP_ACCESS_TOKEN={LONG_TOKEN}",
        f"api_token={LONG_TOKEN}",
        f"token: {LONG_TOKEN}",
        f'password: "{LONG_TOKEN}"',
    ],
)
def test_long_values_are_redacted_whole(text):
    redacted, counts = redact_text(text)
    assert counts == {"secret_assignment": 1}
    assert LONG_TOKEN not in redacted and redacted.endswith(("<credential>", '<credential>"'))


@pytest.mark.parametrize(
    ("text", "expected", "kind"),
    [
        ("a1" * 20 + "https://u:p@h/x", "a1" * 20 + "https://<credentials>@h/x", "url_credentials"),
        (
            "x=" + "A" * 70 + f"_{PW}=hunter2",
            "x=" + "A" * 70 + f"_{PW}=<credential>",
            "secret_assignment",
        ),
        ("x" * 100 + "_token=a1b2c3d4e5", "x" * 100 + "_token=<credential>", "secret_assignment"),
    ],
)
def test_long_or_glued_names_are_still_matched(text, expected, kind):
    assert redact_text(text) == (expected, {kind: 1})


@pytest.mark.parametrize("text", [f"hunter22API_KEY: {PLAIN}", f"secretAPI_KEY: {PLAIN}"])
def test_an_upper_case_word_glued_to_lower_case_is_not_an_environment_name(text):
    # Only whole upper-case names take any value; this one needs a token-shaped value.
    assert redact_text(text) == (text, {})


@pytest.mark.parametrize(
    "text",
    [
        "token:abc" * 22_000,
        f"{PW}=a" * 30_000,
        "token " + "a-" * 100_000,
        "x" * 200_000 + "_token=a1",
    ],
)
def test_repeated_secret_names_are_matched_in_linear_time(text):
    started = time.monotonic()
    redact_text(text)
    # About 0.1 s each on a laptop; these took from seconds to minutes before.
    assert time.monotonic() - started < 10


# --- Round 5 (#113): long addresses, /proc and /sys, empty .env values ---------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("x" * 70 + "@example.com", "<email>"),
        ("to first." + "y" * 70 + "@example.com now", "to <email> now"),
        ("a" * 200 + "@b.example", "<email>"),
    ],
)
def test_an_address_with_a_long_local_part_is_replaced_whole(text, expected):
    assert redact_text(text) == (expected, {"email": 1})


@pytest.mark.parametrize(
    "text",
    [
        "/proc/1/root/home/alice/notes.txt",
        "/proc/self/root/home/alice/notes.txt",
        "/sys/fs/cgroup/user.slice/user-1000.slice/cpu.stat",
        "/proc/stat:/home/alice/x",
        "/proc/selfish",
    ],
)
def test_paths_reached_through_proc_or_sys_are_redacted(text):
    assert redact_text(text) == ("<path>", {"path": 1})


@pytest.mark.parametrize(
    "text",
    [
        "No such file or directory: '/proc/pressure/cpu'",
        "read /proc/pressure/cpu.",
        "/sys/fs/cgroup",
        "/sys/fs/cgroup/memory.events, then /proc/meminfo",
    ],
)
def test_kernel_interfaces_followed_by_punctuation_are_kept(text):
    assert redact_text(text) == (text, {})


def test_an_empty_environment_value_does_not_take_the_next_line():
    text = "API_KEY=\nOTHER=1\n"
    assert redact_text(text) == (text, {})
    assert redact_text("API_KEY =\t" + DUMMY_SHORT) == (
        "API_KEY =\t<credential>",
        {"secret_assignment": 1},
    )


@pytest.mark.parametrize(
    "text",
    ["x" * 200_000 + "@", "a." * 100_000 + "@", ("a" * 60 + "@") * 3_000, "x@" + "a." * 100_000],
)
def test_address_like_text_is_matched_in_linear_time(text):
    started = time.monotonic()
    redact_text(text)
    assert time.monotonic() - started < 10


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ('{"password": "O\'Brien-2024!"}', '{"password": "<credential>"}'),
        ("{'password': \"O'Brien-2024!\"}", "{'password': \"<credential>\"}"),
        ('{"db_password": "pa\\"ss-word-x"}', '{"db_password": "<credential>"}'),
    ],
)
def test_a_quoted_value_runs_to_its_own_closing_quote(text, expected):
    assert redact_text(text) == (expected, {"secret_assignment": 1})


# --- Round 6 (#113): kernel interfaces in Markdown and before punctuation ----------------------


@pytest.mark.parametrize(
    "text",
    [
        "read `/proc/pressure/cpu` failed",
        "/proc/pressure/cpu! then /proc/stat? and {/sys/fs/cgroup/cpu.max}",
        "path=/proc/pressure/cpu&x",
        "x (/proc/stat), y /proc/stat: and /proc/meminfo).",
    ],
)
def test_kernel_interfaces_in_markdown_and_before_punctuation_are_kept(text):
    assert redact_text(text) == (text, {})


@pytest.mark.parametrize(
    "text",
    [
        "/proc/stat:/home/alice/x",
        "/proc/stat>/home/alice/x",
        "/proc/stat.:/home/alice",
        "/proc/stat`/home/alice/x",
        "/proc/stat&/home/alice/x",
        "/proc/stat,C:\\Users\\alice",
        # The path rule skips a path glued to a word, so the whole word must be replaced.
        "/sys/fs/cgroup`_/Users/alice/x",
        "/proc/stat,x/home/alice",
        "/proc/stat,(//proc/1/root",
        # Nor may an assignment or an address follow in the same word.
        "/proc/stat|api_key:abc123",
        "/proc/self/environghp_abcdefghijklmnopqrstuvwx",
    ],
)
def test_a_word_holding_a_path_after_a_kernel_interface_is_replaced_whole(text):
    # Kept only when nothing after the kernel path in the same word could hold a path.
    assert redact_text(text) == ("<path>", {"path": 1})


def test_a_run_of_dots_after_a_kernel_interface_is_matched_in_linear_time():
    started = time.monotonic()
    redact_text("limit /sys/fs/cgroup/cpu." + "." * 200_000 + "/")
    # About 0.03 s on a laptop; it took minutes when the file name gave its dots back.
    assert time.monotonic() - started < 10


# --- Round 7 (#113): placeholders in text, `=` after a kernel path --------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (f"{PW}=<hunter2>", f"{PW}=<credential>"),
        (f"{PW}=$up3rS3cret", f"{PW}=<credential>"),
        (f"{PW}=$DB_{PW}x", f"{PW}=<credential>"),
    ],
)
def test_a_text_value_that_only_looks_like_a_placeholder_is_redacted(text, expected):
    assert redact_text(text) == (expected, {"secret_assignment": 1})


@pytest.mark.parametrize("text", [f"{PW}=<credential>", f"{PW}=${{DB_{PW}}}", f"{PW}=$DB_{PW}"])
def test_a_text_value_that_names_a_secret_is_kept(text):
    assert redact_text(text) == (text, {})


@pytest.mark.parametrize("text", ["/proc/stat=hunter2", "/proc/pressure/cpu=value"])
def test_an_assignment_after_a_kernel_interface_is_replaced_whole(text):
    assert redact_text(text) == ("<path>", {"path": 1})


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (f"{PW.lower()}=${{DB_{PW}}}hunter2", f"{PW.lower()}=<credential>"),
        (f"DB_{PW}=${{PREFIX}}s3cr3tvalue", f"DB_{PW}=<credential>"),
        (f'{PW.lower()}="$db_{PW.lower()}"', f'{PW.lower()}="<credential>"'),
        (f'{PW.lower()}="<HUNTER>"', f'{PW.lower()}="<credential>"'),
    ],
)
def test_text_after_or_around_a_reference_is_a_value(text, expected):
    assert redact_text(text) == (expected, {"secret_assignment": 1})


@pytest.mark.parametrize(
    "text",
    [
        f'{PW.lower()}="$DB_{PW}"',
        f'{PW.lower()}="${{DB_{PW}}}"',
        f'{PW.lower()}="</s>"',
        f"{PW.lower()}='<|eot_id|>'",
    ],
)
def test_a_quoted_reference_or_marker_is_kept_as_in_json(text):
    assert redact_text(text) == (text, {})


@pytest.mark.parametrize(
    "text",
    ["api_key: ${S3_KEY}", "api_key=${S3_KEY}", "API_KEY=${OPENAI_KEY_2}", "api_key=$OPENAI_KEY_2"],
)
def test_a_whole_reference_with_a_digit_is_kept_in_text_as_in_json(text):
    assert redact_text(text) == (text, {})


# --- Round 8 (#113): names part by part, `=` values on their own line ---------------------------


@pytest.mark.parametrize(
    "text",
    [
        "DB_PASSWORD=\nDB_HOST=db1.example",
        "NAME_TOKEN=\nOTHER_PORT=8000",
        "HF_TOKEN:\nVLLM_PORT=8000",
    ],
)
def test_an_empty_value_does_not_take_the_next_line_however_it_looks(text):
    assert redact_text(text) == (text, {})


def test_a_value_after_a_colon_may_still_be_on_the_next_line():
    assert redact_text(f"{PW.lower()}:\n  abc12345xyz") == (
        f"{PW.lower()}:\n  <credential>",
        {"secret_assignment": 1},
    )


@pytest.mark.parametrize(
    "name", ["baseline (clean)/data/trace.json", "run [a]/tmp/x.json", "a-/var/b.json", "x /run/y"]
)
def test_harmless_folder_names_do_not_join_into_a_host_path(name):
    assert redact_name(name) == (name, {})


@pytest.mark.parametrize(
    ("name", "expected", "kinds"),
    [
        ("/Users/alice/x.json", "<path>", {"path": 1}),
        ("alice@example.com/run.json", "<email>/run.json", {"email": 1}),
        (
            "notes/https://bob:pw1234@host/x",
            "notes/https://<credentials>@host/x",
            {"url_credentials": 1},
        ),
    ],
)
def test_a_name_still_finds_absolute_paths_and_values_across_parts(name, expected, kinds):
    assert redact_name(name) == (expected, kinds)


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("run/C:/Users/alice/x.json", "run/<path>"),
        ("run/c:/Users/alice/x.json", "run/<path>"),
        ("x/file:///Users/alice/s.json", "x/<path>"),
    ],
)
def test_a_drive_path_or_file_url_after_a_part_of_a_name_is_found(name, expected):
    assert redact_name(name) == (expected, {"path": 1})


@pytest.mark.parametrize(
    "text",
    [
        "TOTP_SECRET:\n  JBSWY3DPEHPK3PXP3Q==",
        "api_key:\n  ABCDEFGH12345678=",
        f"{PW}:\nAB12CD34EF56=",
        "api_key:\n  dGhpc2lzYXNlY3JldA==",
        "token:\n  abc123def:ghi456",
        f'{PW.lower()} =\n  "hunter22"',
        f'{PW.lower()}\n= "hunter22"',
        "api_key\n: a1b2c3d4e5",
    ],
)
def test_a_value_on_the_next_line_that_is_not_an_assignment_is_redacted(text):
    assert redact_text(text)[1] == {"secret_assignment": 1}


# --- Round 9 (#113): shell expansions ------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (f"DB_{PW}=${{DB_{PW}:-changeme}}", f"DB_{PW}=<credential>"),
        (f"POSTGRES_{PW}: ${{POSTGRES_{PW}:-agentwatch}}", f"POSTGRES_{PW}: <credential>"),
        (f"DB_{PW}=$1", f"DB_{PW}=<credential>"),
        (f"{PW.lower()}=$var", f"{PW.lower()}=<credential>"),
        (f'{PW.lower()}: "${{DB_{PW}:-x}}"', f'{PW.lower()}: "<credential>"'),
    ],
)
def test_a_shell_expansion_with_a_default_is_replaced_whole(text, expected):
    # Never only the `$`: the whole expansion, which may carry a real default, is the value.
    assert redact_text(text) == (expected, {"secret_assignment": 1})


@pytest.mark.parametrize(
    "text",
    [
        f"POSTGRES_{PW}: ${{POSTGRES_{PW}:?set it}}",
        f"DB_{PW}=${{DB_{PW}?required}}",
        f'{PW.lower()}: "${{DB_{PW}:?x}}"',
        f"{PW.lower()}=$ x",
    ],
)
def test_a_required_variable_or_a_lone_dollar_is_kept(text):
    assert redact_text(text) == (text, {})


def test_a_required_variable_is_kept_in_json_and_a_default_is_not():
    assert is_secret_value(f"${{POSTGRES_{PW}:?set it}}") is False
    assert is_secret_value(f"${{POSTGRES_{PW}:-x}}") is True


def test_runs_of_unclosed_expansions_are_matched_in_linear_time():
    started = time.monotonic()
    redact_text(f"{PW.lower()}=${{" * 60_000)
    redact_text(f"{PW.lower()}=${{A:-b c}}x " * 20_000)
    # About 0.8 s on a laptop.
    assert time.monotonic() - started < 10


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (f"DB_{PW}=${{DB_HOST}}${{DB_{PW}:-hunter2}}", f"DB_{PW}=<credential>"),
        (f"{PW.lower()}=${{PREFIX}}${{SUFFIX:-s3cret}}", f"{PW.lower()}=<credential>"),
        (f"DB_{PW}=${{DB_{PW}:-${{FALLBACK:-hunter2}}}}", f"DB_{PW}=<credential>"),
        (f"{PW.lower()}=${{X:? unclosed rest\nnext", f"{PW.lower()}=<credential>\nnext"),
    ],
)
def test_adjacent_nested_and_unclosed_expansions_are_replaced_whole(text, expected):
    assert redact_text(text) == (expected, {"secret_assignment": 1})


def test_a_lone_dollar_is_not_a_secret_in_json_either():
    assert is_secret_value("$") is False


@pytest.mark.parametrize(
    "text",
    [
        f"x{PW}=${{A}}" * 20_000,
        f"{PW.lower()}=${{A}}" * 20_000 + "(",
        f"x{PW}=${{A}}yyyy" * 20_000,
        "token: ${" * 200_000,
        "api_key: ${A}${" * 200_000,
    ],
)
def test_chains_of_expansions_are_matched_in_linear_time(text):
    # A value runs through a chain of expansions; where it ends is found once, not again for
    # every later prefix. About 0.2 s on a laptop; walking each chain again took minutes.
    started = time.monotonic()
    redact_text(text)
    assert time.monotonic() - started < 10
