"""Make text safe to share: no credentials, email addresses, host paths or control characters.

`redact_text` (method `trace-redaction-v2`) replaces each sensitive value with a placeholder
and counts replacements by kind. `redact_reason` applies it to live reasons, which every
viewer of a run sees, and also removes control characters and bounds the length.

The rules are deliberately specific (known token shapes, `name=value` where the name ends in
a secret word, URL user info, email addresses, absolute paths) so identifiers, hashes, code
and relative paths survive. They cannot find every secret: an unlabeled random string is
indistinguishable from data, so shared evidence still needs review.
"""

import re
from collections import Counter
from dataclasses import dataclass

# v2 (#113) changed the output of v1 (#95): see the agent README's "Sharing evidence". A copy
# made under v1 records `trace-redaction-v1` and should be made again.
REDACTION_METHOD = "trace-redaction-v2"
_MAX_PASSES = 4
MAX_REASON_CHARS = 512
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
_WHITESPACE = re.compile(r"\s+")
_SECRET_WORD = r"(?:password|passwd|secret|token|api[_-]?key|access[_-]?key|private[_-]?key)"
# A secret name is any name ending in a secret word (`db_password`, `X-API-KEY`). The rules
# match only the word: the rest of the name is kept as it is, so it need not be matched, and
# matching a name prefix at every position of a long word made matching slow.
_SECRET_NAME = _SECRET_WORD
# Top-level folders of macOS, Linux and container filesystems that hold host-specific paths,
# plus the MSYS/Git Bash drive form (`/c/Users/...`).
_HOST_ROOTS = (
    "Users|home|root|private|var|tmp|opt|mnt|media|Volumes|srv|etc|usr|run|proc|sys|data|app"
    "|workspaces?|Library|Applications|System|nix|snap|[A-Za-z]/Users|[A-Za-z]/home"
)
# Fixed kernel interfaces, the same on every host, which the samplers name in their own reasons
# (`/proc/pressure/cpu`, `/sys/fs/cgroup/cpu.max`), are kept. Only these exact forms count, and
# only where the path ends; a deeper path (`/proc/1/root/home/...`,
# `/sys/fs/cgroup/user.slice/...`) is still replaced. A kernel path is kept when whitespace, a
# quote or the end of the text follows, after any `.`, `:` or `>`; or when one of
# `_KERNEL_INTERFACE_END` follows (a backtick in Markdown, `&` in a query, `!`) and the rest of
# that word holds no `/`, `\`, `@`, `:` or `=` (so no path, address or assignment can follow).
# Otherwise the whole word is replaced, as before: the path rule
# matches no path after `:`, `>` or a word character, so a host path glued to a kept kernel path
# (`/proc/stat:/home/...`, `/sys/fs/cgroup`_/Users/...`) would otherwise stay.
_KERNEL_INTERFACE_END = r"[`,;)\]}!?&<|(*]"
_KERNEL_INTERFACE = (
    r"(?:proc/(?:pressure/(?:cpu|io|memory|irq)|self/(?:cgroup|mountinfo|stat|status)"
    r"|stat|meminfo|loadavg|cpuinfo|uptime|version)"
    # Possessive: a file name never gives its dots back to the lookahead, so a long run of dots
    # is matched in linear time.
    r"|sys/fs/cgroup(?:/(?:cgroup|cpu|cpuset|io|memory|pids|hugetlb|misc|rdma)\.[a-z_.]++)?)"
    r"(?=[.:>]*(?:[\s'\"]|$)"
    rf"|[.:>]*{_KERNEL_INTERFACE_END}[^\s'\"/\\@:=]*(?:[\s'\"]|$))"
)
# Characters that end an unquoted value: whitespace, quotes, separators and call/index syntax.
_VALUE_END = r"\s\"',;()\[\]{}"
# A value runs to a value-ending character that is not a call or index, so a match never
# stops partway through a value (`abc123def()` is code, not `<credential>f()`).
_CALL_OR_INDEX = "(["
_DIGIT = re.compile(r"\d")
_LINE_END = re.compile(r"\n")
_LETTER = re.compile(r"[A-Za-z]")
SECRET_PLACEHOLDER = "<credential>"
# A JSON field name whose value is a secret: one ending in a secret word after any separator
# (`api_key`, `db.password`, `DB password`), or an HTTP credential header.
_SECRET_FIELD_NAME = re.compile(
    rf"(?i)(?:{_SECRET_WORD}|^(?:proxy-)?authorization|^(?:set-)?cookie)$"
)
_NOT_A_SECRET = frozenset({"none", "null", "nil", "true", "false"})
_LONGEST_NOT_A_SECRET = max(map(len, _NOT_A_SECRET))
# Values that name a secret rather than hold one: a `$VAR`, `${VAR}` or `${VAR:?message}`
# reference to an environment-style (upper-case) name (the message only says the variable is
# required), a placeholder the rules write (`<credential>`), or a tokenizer marker (`<pad>`,
# `</s>`, `<|eot_id|>`). An expansion with a default (`${VAR:-changeme}`) may carry a real
# value, and anything else in angle brackets (`<hunter2>`, `<sk_live_...>`) is a value.
_NAMED_VALUE = (
    r"\$(?:\{[A-Z_][A-Z0-9_]*(?::?\?[^}\n${]*)?\}|[A-Z_][A-Z0-9_]*)"
    r"|</?[a-z][a-z-]*>|<\|[a-z0-9_]+\|>"
)
_REFERENCE_OR_PLACEHOLDER = re.compile(_NAMED_VALUE)
# The separator between a secret name and its value. After `=` the value is on the same line
# (`KEY=` with nothing after it is empty, and the next line is not its value); after `:` it may
# be on the next line, as in YAML (`password:` then the value). Space before either, newlines
# included, is allowed as before.
_SEPARATOR = r"(\s*(?:=[ \t]*|:\s*))"
# A value taken from the next line is not one when that line is itself an unindented
# environment-style assignment with a value (`HF_TOKEN:` then `VLLM_PORT=8000`). A URL
# (`https://...`), an indented value, and base32 or base64 ending in `=` padding are values.
_ASSIGNMENT = re.compile(r"[A-Z_][A-Z0-9_]*[ \t]*(?:=(?=[^\s=])|:(?:[ \t]|$))", re.MULTILINE)
# Upper case only, as in `.env` files; like `_SECRET_NAME`, only the final word is matched.
_ENV_SECRET_NAME = r"(?:PASSWORD|PASSWD|SECRET|TOKEN|API_?KEY|ACCESS_?KEY|PRIVATE_?KEY)"


@dataclass(frozen=True)
class _ValueRule:
    """A secret name and separator, then an unquoted value to the next value-ending character.

    `prefix` matches the name and separator; the value is everything after it up to whitespace,
    a quote or a separator, and must not be followed by a call or index (`abc123def()` is
    code). For a plain rule any value is a secret except a null or boolean literal, a `$VAR` or
    `${VAR}` reference, or a placeholder or tokenizer marker, which must be the whole value;
    for a token-shaped rule the value needs 8+ characters with a digit and a letter, whatever it
    starts with. Matching the value in Python rather than in the pattern keeps it linear: the
    end of a run is found once and reused by every name inside it, so values need no length
    limit.
    """

    kind: str
    prefix: re.Pattern[str]
    template: str
    token_shaped: bool
    # When set, the whole name must consist of these characters (`.env` names are upper case);
    # `prefix` matches only the name's final word, so the rest is checked backwards from it.
    name_characters: re.Pattern[str] | None = None


@dataclass(frozen=True)
class _BackwardRule:
    """A pattern whose match also takes the run of `extend_over` characters just before it.

    The pattern bounds how far back it reaches, which keeps matching linear in text without a
    match; the run before the match is then replaced too, so a longer value is not left
    partly in place. A run never reaches into the previous replacement.
    """

    kind: str
    pattern: re.Pattern[str]
    placeholder: str
    extend_over: re.Pattern[str]


# A name is checked backwards for at most this many characters; a longer one is accepted.
_MAX_NAME_CHARS = 64
_WORD_CHARACTER = re.compile(r"\w")


def _whole_name_allowed(rule: _ValueRule, text: str, word_start: int) -> bool:
    if rule.name_characters is None:
        return True
    start = word_start
    limit = max(0, word_start - _MAX_NAME_CHARS)
    while start > limit and rule.name_characters.fullmatch(text[start - 1]):
        start -= 1
    # The name must begin at a word boundary: `fooTOKEN` is not an upper-case name.
    return start == limit or not _WORD_CHARACTER.fullmatch(text[start - 1])


class _Lookahead:
    """The first match of a pattern at or after a position, for positions that only increase."""

    def __init__(self, pattern: re.Pattern[str], text: str) -> None:
        self._pattern, self._text = pattern, text
        self._from, self._found = -1, -1

    def at_or_after(self, position: int) -> int:
        if not (self._from <= position <= self._found):
            match = self._pattern.search(self._text, position)
            self._from, self._found = position, (match.start() if match else len(self._text))
        return self._found


def _is_secret_value(
    text: str, start: int, end: int, rule: _ValueRule, digits: _Lookahead, letters: _Lookahead
) -> bool:
    if end == start or (end < len(text) and text[end] in _CALL_OR_INDEX):
        return False
    if end - start == 1 and text[start] == "$":  # no slice: a value can be a whole line
        # A lone `$` (before a space or a bracket) holds nothing; an expansion starting with it
        # is already one value (`_value_end`).
        return False
    # A reference or placeholder names a secret, for every rule, when it is the whole value:
    # `$VARabc`, `${VAR}abc` and `<hunter2>` are values (`_value_end` extends a value past the
    # braces of `${VAR}`), and `${S3_KEY}` is a reference however token-like its name.
    named = _REFERENCE_OR_PLACEHOLDER.match(text, start)
    if named and named.end() == end:
        return False
    if rule.token_shaped:
        # Otherwise the shape alone decides: `$` or `<` may start a token.
        return (
            end - start >= 8
            and digits.at_or_after(start) < end
            and letters.at_or_after(start) < end
        )
    return not (end - start <= _LONGEST_NOT_A_SECRET and text[start:end].lower() in _NOT_A_SECRET)


def _brace_closes(text: str) -> dict[int, int]:
    """For each `${` in text, where its matching `}` on the same line is, in one pass.

    Braces nest (`${A:-${B:-x}}`); an expansion left unclosed when its line ends has no entry.
    """
    closes: dict[int, int] = {}
    stack: list[int] = []  # opening positions; -1 for a `{` that does not start an expansion
    for index, character in enumerate(text):
        if character == "{":
            stack.append(index - 1 if index and text[index - 1] == "$" else -1)
        elif character == "}" and stack:
            if (opening := stack.pop()) >= 0:
                closes[opening] = index
        elif character == "\n":
            stack.clear()
    return closes


def _value_end(
    text: str,
    start: int,
    runs: _Lookahead,
    closes: dict[int, int],
    lines: _Lookahead,
    chain_ends: dict[int, int],
) -> int:
    """Where an unquoted value starting at `start` ends.

    A value ends at a value-ending character, except that a shell expansion in braces is part of
    it, spaces and all: one alone (`${VAR:-default}`), several in a row (`${A}${B:-x}`), nested
    (`${A:-${B:-x}}`) or followed by text (`${VAR}hunter2`). An expansion left unclosed on its
    line runs to the end of the line, so its default is never left behind. Where a chain of
    expansions ends is remembered (`chain_ends`, by each `${` it passed), so a later value that
    starts inside an already walked chain does not walk it again: the work stays linear.
    """
    position = start
    walked: list[int] = []
    while True:
        end = runs.at_or_after(position)
        opening = end - 1 if end < len(text) and text[end] == "{" else start - 1
        if opening < start or not text.startswith("${", opening):
            break
        if opening in chain_ends:
            end = chain_ends[opening]
            break
        walked.append(opening)
        if opening not in closes:
            end = lines.at_or_after(opening)
            break
        position = closes[opening] + 1
    for passed in walked:
        chain_ends[passed] = end
    return end


def _apply_value_rule(rule: _ValueRule, text: str) -> tuple[str, int]:
    """Replace each secret value, scanning left to right like `re.subn`."""
    runs = _Lookahead(re.compile(rf"[{_VALUE_END}]"), text)
    closes = _brace_closes(text) if "${" in text else {}
    lines = _Lookahead(_LINE_END, text)
    chain_ends: dict[int, int] = {}
    digits, letters = _Lookahead(_DIGIT, text), _Lookahead(_LETTER, text)
    pieces: list[str] = []
    copied = search_from = replaced = 0
    while (match := rule.prefix.search(text, search_from)) is not None:
        start = match.end()
        end = _value_end(text, start, runs, closes, lines, chain_ends)
        # Only a value reached across a newline, at the start of an unindented line as in an
        # environment dump, can be the next line's assignment.
        next_line_assignment = (
            "\n" in match.group(match.lastindex or 0)
            and text[start - 1] == "\n"
            and _ASSIGNMENT.match(text, start)
        )
        if (
            not next_line_assignment
            and _whole_name_allowed(rule, text, match.start())
            and _is_secret_value(text, start, end, rule, digits, letters)
        ):
            pieces += [text[copied : match.start()], match.expand(rule.template)]
            copied = search_from = end
            replaced += 1
        else:
            search_from = match.start() + 1
    if not replaced:
        return text, 0
    pieces.append(text[copied:])
    return "".join(pieces), replaced


def _apply_backward_rule(rule: _BackwardRule, text: str) -> tuple[str, int]:
    """Replace each match together with the run of `extend_over` characters before it."""
    pieces: list[str] = []
    copied = replaced = 0
    for match in rule.pattern.finditer(text):
        start = match.start()
        while start > copied and rule.extend_over.fullmatch(text[start - 1]):
            start -= 1
        pieces += [text[copied:start], rule.placeholder]
        copied = match.end()
        replaced += 1
    if not replaced:
        return text, 0
    pieces.append(text[copied:])
    return "".join(pieces), replaced


type _Rule = tuple[str, re.Pattern[str], str] | _ValueRule | _BackwardRule

# Applied in order; earlier rules replace text that later, broader rules would split.
_RULES: tuple[_Rule, ...] = (
    (
        "private_key",
        re.compile(
            # Without an END line (truncated output) the key runs to the end of the text.
            r"-----BEGIN [A-Z ]*PRIVATE KEY-----(?:.*?-----END [A-Z ]*PRIVATE KEY-----|.*)",
            re.DOTALL,
        ),
        "<private-key>",
    ),
    # scheme://user:password@host keeps the scheme and host.
    (
        "url_credentials",
        re.compile(r"([a-zA-Z][\w+.-]{0,30}://)[^/\s:@]+:[^/\s@]+@"),
        r"\1<credentials>@",
    ),
    # In an Authorization header any scheme value is a credential.
    (
        "bearer",
        re.compile(r"(?i)\b(authorization\s*[:=]\s*[\"']?)(bearer|basic)\s+[\w.~+/=-]{8,}"),
        r"\1\2 <credential>",
    ),
    # Elsewhere only a token-shaped value (16+ characters with a digit) counts, so prose such as
    # "basic configuration mismatch" or "Basic authentication failed" is kept.
    (
        "bearer",
        re.compile(r"(?i)\b(bearer|basic)\s+(?=[\w.~+/=-]*\d)[\w.~+/=-]{16,}"),
        r"\1 <credential>",
    ),
    (
        "token",
        re.compile(
            r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_\w{20,}|sk-[\w-]{20,}"
            r"|AKIA[0-9A-Z]{16}|xox[abposr]-[\w-]{10,}|hf_[A-Za-z0-9]{30,}|AIza[\w-]{35})"
        ),
        "<credential>",
    ),
    # `name = value` where the name ends in a secret word (so `max_tokens: 512` is not one),
    # including a quoted JSON name (`"password": "..."`). A quoted value is always redacted,
    # unless it is a whole reference, placeholder or tokenizer marker (`_NAMED_VALUE`), so
    # redacting twice changes nothing and quoted and unquoted values agree. The value runs to
    # its closing quote: it may hold the other quote character (`"O'Brien"`, as in a Python
    # `repr`) and backslash escapes (`"a\"b"`, as in JSON). With no closing quote after an
    # escape, it ends at the first quote, so nothing is redacted less than before.
    (
        "secret_assignment",
        re.compile(
            # A quoted value may also follow `=` on the next line: a line that starts with a quote
            # is never an assignment.
            rf"(?i)({_SECRET_NAME})([\"']?)(\s*[=:]\s*)"
            # Case-sensitive, though the rule is not: `$var` and `<HUNTER>` are values.
            rf"([\"'])(?!(?-i:{_NAMED_VALUE})\4)"
            # Escape-aware first; else, as before, up to the first quote of either kind.
            rf"(?:(?:\\.|(?!\4)[^\\\n]){{4,}}|[^\"'\n]{{4,}})\4"
        ),
        r"\1\2\3\4<credential>\4",
    ),
    # Environment-style names (upper case, as in `.env` files, `docker compose config` or `env`
    # output) followed by `=` or `: `, and compact `name=value` in any case: any value is a
    # secret, however plain (`POSTGRES_PASSWORD=agentwatch`).
    _ValueRule(
        "secret_assignment",
        # Space before `=` may hold a newline, as on `main`; after it the value stays on the line.
        re.compile(rf"({_ENV_SECRET_NAME})(\s*=[ \t]*|:[ \t]+)"),
        r"\1\2<credential>",
        token_shaped=False,
        name_characters=re.compile(r"[A-Z0-9_]"),
    ),
    _ValueRule(
        "secret_assignment",
        re.compile(rf"(?i)({_SECRET_NAME})(=)"),
        r"\1\2<credential>",
        token_shaped=False,
    ),
    # Elsewhere an unquoted value must look like a token: 8+ characters with a letter and a
    # digit. Prose and code (`token: expired`, `next_token = self.advance()`) are kept.
    _ValueRule(
        "secret_assignment",
        re.compile(rf"(?i)({_SECRET_NAME})([\"']?){_SEPARATOR}"),
        r"\1\2\3<credential>",
        token_shaped=True,
    ),
    # The pattern reaches back at most 64 characters (the standard's limit for a local part) so
    # that long dotted text without an address is matched in linear time; a longer local part
    # is still replaced whole, by extending the match back over it.
    _BackwardRule(
        "email",
        re.compile(r"[\w.%+-]{1,64}@[A-Za-z0-9.-]{1,253}\.[A-Za-z]{2,63}\b"),
        "<email>",
        extend_over=re.compile(r"[\w.%+-]"),
    ),
    # A file URL names a host path, unlike other URLs.
    ("path", re.compile(r"(?i)\bfile://[^\s'\"]*"), "<path>"),
    # UNC paths: \\server\share\...
    ("path", re.compile(r"(?<![\w\\])\\\\[^\s\\'\"]+\\[^\s'\"]*"), "<path>"),
    # Absolute paths under filesystem roots, and Windows drive paths with either separator,
    # reveal host layout and user names. Only known roots count, so API routes such as
    # `/api/ps` are kept. A slash after `:` or `/` belongs to a URL, and a path after a
    # placeholder (`<project>/tests/x.py`) is already relative; both are kept. A path containing
    # spaces is replaced only up to the first space (see the limitations).
    (
        "path",
        re.compile(
            rf"(?:(?<![\w.>:/])/(?!{_KERNEL_INTERFACE})(?:{_HOST_ROOTS})(?:/[^\s'\"]*)?(?![\w-])"
            r"|(?<![\w])[A-Za-z]:[\\/](?![\\/])[^\s'\"]+)"
        ),
        "<path>",
    ),
)
# The path rules, for `_name_path_count`.
_PATH_PATTERNS = tuple(rule[1] for rule in _RULES if isinstance(rule, tuple) and rule[0] == "path")
# Text a rule cannot match without. A rule whose trigger is absent is skipped, so a long
# line holding no secret word, `@`, `://` or key header is scanned in a few passes.
_TRIGGERS: dict[str, re.Pattern[str]] = {
    "private_key": re.compile("PRIVATE KEY"),
    "url_credentials": re.compile("://"),
    "secret_assignment": re.compile(rf"(?i){_SECRET_WORD}"),
    "email": re.compile("@"),
}
# Written into every redacted copy, so the wording gives no example that a rule would match.
LIMITATIONS = (
    "Pattern-based: an unlabeled random secret is indistinguishable from data",
    "A number held under a secret name in JSON is kept, since counts share those names",
    "A plural JSON name such as api_keys is not read as a secret name",
    "A string under a name ending in token, such as a tokenizer's pad_token, is replaced",
    "A path containing spaces is replaced only up to the first space; later folder names stay",
    "Host names inside URLs are kept",
    "An upper-case secret name followed by a colon and prose is redacted, as in .env output",
    "A route whose first folder is one letter, then home or Users, is read as an MSYS drive path",
)


def is_secret_name(name: str) -> bool:
    """Whether a JSON field of this name holds a secret as its value (`"api_key": "..."`).

    The assignment rules need the name and the value in one string, so a field read from
    parsed JSON is judged by its name: one ending in a secret word after any separator
    (`api_key`, `db.password`, `DB password`), or `Authorization`, `Proxy-Authorization`,
    `Cookie` or `Set-Cookie`.
    """
    return _SECRET_FIELD_NAME.search(name) is not None


def is_secret_value(value: object) -> bool:
    """Whether a value under a secret name is itself a secret.

    Only a string counts, and not one that is blank, a null or boolean literal, a `$VAR` or
    `${VAR}` reference to an environment-style (upper-case) name, a placeholder the rules write
    (`<credential>`) or a tokenizer marker (`<pad>`, `</s>`, `<|eot_id|>`).
    Numbers are kept, since counts share these names (`eval_token`).
    """
    if not isinstance(value, str):
        return False
    stripped = value.strip()
    return (
        bool(stripped)
        and stripped != "$"
        and stripped.lower() not in _NOT_A_SECRET
        and _REFERENCE_OR_PLACEHOLDER.fullmatch(stripped) is None
    )


def redact_text(text: str) -> tuple[str, dict[str, int]]:
    """Return the text with sensitive values replaced, and the replacements by kind."""
    counts: Counter[str] = Counter()
    # A replacement can expose a match that was not there before (a drive letter followed by
    # `<path>`), so passes repeat until nothing changes, and redacting the result again is a
    # no-op. Placeholders never match a rule, so this settles within a pass or two.
    for _ in range(_MAX_PASSES):
        replaced_this_pass = 0
        present: dict[str, bool] = {}
        for rule in _RULES:
            kind = rule[0] if isinstance(rule, tuple) else rule.kind
            if kind in _TRIGGERS:
                if kind not in present:
                    present[kind] = _TRIGGERS[kind].search(text) is not None
                if not present[kind]:
                    continue
            if isinstance(rule, _ValueRule):
                text, replaced = _apply_value_rule(rule, text)
            elif isinstance(rule, _BackwardRule):
                text, replaced = _apply_backward_rule(rule, text)
            else:
                _, pattern, replacement = rule
                text, replaced = pattern.subn(replacement, text)
            if replaced:
                counts[kind] += replaced
                replaced_this_pass += replaced
        if not replaced_this_pass:
            break
    return text, dict(counts)


def _name_path_count(name: str) -> int:
    """Host paths in a whole name, leaving out matches that start at a `/` inside it."""
    return sum(
        1
        for pattern in _PATH_PATTERNS
        for match in pattern.finditer(name)
        if match.start() == 0 or name[match.start()] != "/"
    )


def redact_name(name: str) -> tuple[str, dict[str, int]]:
    """Redact a relative file name (`folder/file.json`) one part at a time.

    Joined with `/`, harmless parts can read as a host path that no part holds: in
    `baseline (clean)/data/trace.json` the `/data/...` after `)` matches the path rule. So each
    part is checked alone, and the whole name for what spans parts: credentials in a URL, and a
    path, except one that starts at a `/` inside the name, which is that artifact. An absolute
    name (`/Users/...`), and a drive path, UNC path or `file://` URL after any part
    (`run/C:/Users/...`), are still found.
    """
    pieces = [redact_text(part) for part in name.split("/")]
    counts: Counter[str] = Counter()
    for _, kinds in pieces:
        counts.update(kinds)
    whole_text, whole = redact_text(name)
    spanning = Counter({kind: n for kind, n in whole.items() if kind != "path"})
    if paths := _name_path_count(name):
        spanning["path"] = paths
    if spanning - counts:
        return whole_text, dict(counts | spanning)
    return "/".join(text for text, _ in pieces), dict(counts)


def redact_reason(text: str, limit: int = MAX_REASON_CHARS) -> str:
    """Return a nonblank, single-line, redacted reason of at most `limit` characters.

    Live reasons are shared with every viewer of a run, so full error details stay in local
    evidence and only this redacted form is sent.
    """
    cleaned = _CONTROL.sub(" ", text)
    # Lone surrogates cannot be stored as UTF-8 text.
    cleaned = cleaned.encode("utf-8", errors="replace").decode("utf-8")
    cleaned, _ = redact_text(cleaned)
    cleaned = _WHITESPACE.sub(" ", cleaned).strip()
    if not cleaned:
        cleaned = "No reason was recorded"
    if len(cleaned) > limit:
        cleaned = cleaned[: limit - 1].rstrip() + "…"
    return cleaned
