"""Reuse a run analysis until the data it reads changes (ADR 0018).

Each entry is one report for one (endpoint, resolved read scope, query parameters) key, so a
report is only ever served to a caller whose `read_scope` resolved to the same scope. Before an
entry is served, the scope's change marker is read again (a few milliseconds); the entry is
served only when that marker equals the one read in the entry's own snapshot, otherwise the
report is recalculated and replaces it. A marker read that fails fails the request, so a stale
report is never served in its place, and a failed or partial calculation is never stored.

The cache lives in one worker process: each process (and each restart) keeps its own entries,
so a report can be calculated once per process. Entries are bounded (least recently used is
dropped first). Identical requests that miss together share one calculation: the first
calculates, the others wait for it and receive its report, or its error. A waiter checks the
report's marker again before using it, since the calculation may have started before the waiter
asked, and calculates anew when the scope changed in between.
"""

import threading
from collections import OrderedDict
from collections.abc import Callable, Hashable
from concurrent.futures import Future
from typing import Protocol, TypeVar

from agentwatch_worker.auth import Scope
from agentwatch_worker.run_analysis_store import ChangeMarker, MarkedReport, RunAnalysisStore

# The review copy's largest slow-run report is about 56 KB of JSON and 170 KB as Python
# objects (a paths report a few KB), so 128 entries hold at most about 22 MB while covering
# every scope and task an admin is likely to open between changes.
MAX_CACHED_REPORTS = 128


class Marked(Protocol):
    @property
    def marker(self) -> Hashable: ...


Entry = TypeVar("Entry", bound=Marked)


class AnalysisCache:
    """A bounded, thread-safe map from a key to the newest entry calculated for it."""

    def __init__(self, max_entries: int = MAX_CACHED_REPORTS):
        if max_entries < 1:
            raise ValueError("max_entries must be at least 1")
        self.max_entries = max_entries
        self._lock = threading.Lock()
        self._entries: OrderedDict[Hashable, Marked] = OrderedDict()
        self._calculating: dict[Hashable, Future] = {}

    def __len__(self) -> int:
        with self._lock:
            return len(self._entries)

    def read(
        self,
        key: Hashable,
        current_marker: Callable[[], Hashable],
        calculate: Callable[[], Entry],
    ) -> Entry:
        """The entry for `key` if its marker is still current, otherwise a new calculation.

        Every entry this returns was checked against `current_marker()` after this call began,
        or calculated by this call: a report another request calculated (stored or awaited) is
        returned only while its marker is still current, because its snapshot may predate this
        request.
        """
        stale = None  # the newest entry this call has already found stale
        while True:
            owner = False
            with self._lock:
                entry = self._entries.get(key)
                if entry is not None:
                    self._entries.move_to_end(key)
                if entry is None or entry is stale:
                    entry = None
                    pending = self._calculating.get(key)
                    if pending is None:
                        pending = self._calculating[key] = Future()
                        owner = True
            if owner:
                return self._calculate(key, pending, calculate)
            if entry is None:
                # Another request is calculating: share its report, or its error.
                entry = pending.result()
            # Outside the lock: the marker is a database read.
            if entry.marker == current_marker():
                return entry
            # Stale. Look again in case another request stored a newer entry meanwhile.
            stale = entry

    def _calculate(self, key: Hashable, pending: Future, calculate: Callable[[], Entry]) -> Entry:
        """Calculate as the owner of `pending`, store the entry and hand it to any waiters."""
        try:
            entry = calculate()
            with self._lock:
                self._entries[key] = entry
                self._entries.move_to_end(key)
                while len(self._entries) > self.max_entries:
                    self._entries.popitem(last=False)
            pending.set_result(entry)
            return entry
        except BaseException as error:
            pending.set_exception(error)
            raise
        finally:
            with self._lock:
                del self._calculating[key]


class CachedRunAnalyses:
    """The run analyses of `RunAnalysisStore`, reused while their scope's marker is unchanged."""

    def __init__(self, store: RunAnalysisStore, cache: AnalysisCache):
        self.store = store
        self.cache = cache

    def read(self, key: Hashable, scope: Scope, calculate: Callable[[], MarkedReport]) -> dict:
        def current_marker() -> ChangeMarker:
            return self.store.change_marker(scope)

        return self.cache.read(key, current_marker, calculate).report

    def slow_runs(self, scope: Scope) -> dict:
        return self.read(("slow-runs", scope), scope, lambda: self.store.slow_runs(scope))

    def paths(self, scope: Scope, task_id: str | None, server: str | None) -> dict:
        return self.read(
            ("paths", scope, task_id, server),
            scope,
            lambda: self.store.paths(scope, task_id, server),
        )
