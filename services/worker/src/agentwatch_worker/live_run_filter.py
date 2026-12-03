"""Search and state filters for the live run list, applied in SQL over the caller's scope.

The list is filtered in the database so a search covers every run the caller may read, not one
loaded page. Every value reaches PostgreSQL as a bound parameter; only fixed fragments written
here are joined into the statement.
"""

import re
from dataclasses import dataclass

from agentwatch_sdk.live import MAX_RUN_SEARCH_LENGTH, State

# Rejected rather than stripped: PostgreSQL text cannot hold NUL, and a search for an invisible
# character is never what the caller meant.
CONTROL_CHARACTERS = re.compile(r"[\x00-\x1f\x7f]")
LIKE_SPECIAL = re.compile(r"([\\%_])")


def like_literal(text: str) -> str:
    """Escape LIKE wildcards so the text matches only itself (backslash is the escape)."""
    return LIKE_SPECIAL.sub(r"\\\1", text)


def normalized_search(raw: str | None) -> str | None:
    """The search text with surrounding whitespace removed; None when nothing is left.

    Raises ValueError for text over MAX_RUN_SEARCH_LENGTH characters or with control characters.
    """
    if raw is None:
        return None
    if len(raw) > MAX_RUN_SEARCH_LENGTH:
        raise ValueError(f"Search text exceeds {MAX_RUN_SEARCH_LENGTH} characters")
    if CONTROL_CHARACTERS.search(raw):
        raise ValueError("Search text must not contain control characters")
    text = raw.strip()
    return text or None


@dataclass(frozen=True)
class RunFilter:
    """Which runs of a scope a list request asks for; the default matches every run.

    `search` matches a run id by prefix of its canonical lowercase form (a full id is its own
    prefix), or the registered task id or model label by case-insensitive substring. `states`
    holds recorded run states; empty means any state.
    """

    search: str | None = None
    states: frozenset[State] = frozenset()

    @property
    def active(self) -> bool:
        return self.search is not None or bool(self.states)

    def predicate(self) -> tuple[str, tuple[object, ...]]:
        """Return a SQL fragment over `live_runs` columns and its parameters."""
        clauses: list[str] = []
        params: list[object] = []
        if self.search is not None:
            needle = like_literal(self.search)
            # The id is compared as text because a prefix is not a UUID; the run list is small
            # enough per scope that this scan stays within the statement timeout (see
            # docs/ingestion-api.md for measured timings).
            clauses.append(
                "(run_id::text LIKE %s OR registration->>'task_id' ILIKE %s "
                "OR registration->>'model' ILIKE %s)"
            )
            params += [needle.lower() + "%", f"%{needle}%", f"%{needle}%"]
        if self.states:
            clauses.append("state = ANY(%s)")
            params.append(sorted(self.states))
        return (" AND ".join(clauses) or "TRUE"), tuple(params)


NO_FILTER = RunFilter()
