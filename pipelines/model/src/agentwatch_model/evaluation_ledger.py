"""How often a test split's tasks have already been evaluated, read from a declared ledger.

The evaluation contract caps promotion evaluations per test split
(`max_promotion_evaluations_per_test_split`) and asks for a new test split, frozen from newly
measured runs, after that. No code enforces the cap, and a new split that keeps the old test
tasks on the same evidence would restart any count kept per split name. So every recorded
evaluation that scored a test split is declared in `pipelines/model/test-split-uses.toml`, and
each evaluated report carries `test_split_uses`:

- the evaluations recorded on this split, and on other splits that share one of its test task
  groups (their rows come from the same tasks, and their results were seen);
- the contract's cap, marked as not enforced;
- `evidence`: `development` when the ledger declares the split not independent of the design,
  when another split's evaluation already scored one of its test task groups, or when this
  split's recorded evaluations reach the cap; `held_out` otherwise. Each reason is listed.

Nothing here changes a gate. The report states the count so a reader never takes a reused test
split for independent held-out evidence.
"""

import tomllib
from dataclasses import dataclass
from pathlib import Path

from agentwatch_data.extract import canonical_sha256

from agentwatch_model.generalization_gates import groups

DEFAULT_LEDGER = Path(__file__).resolve().parents[2] / "test-split-uses.toml"
HASH_DIGITS = 8  # as the contract identifier
ENTRY_STRINGS = ("date", "split", "contract", "scored", "record")
DEVELOPMENT = "development"
HELD_OUT = "held_out"


class LedgerError(ValueError):
    """A test-split ledger that cannot be read as declared."""


@dataclass(frozen=True)
class Evaluation:
    date: str
    split: str
    contract: str
    test_task_groups: frozenset[str]
    scored: str
    record: str

    def summary(self) -> dict:
        return {
            "date": self.date,
            "split": self.split,
            "contract": self.contract,
            "scored": self.scored,
            "record": self.record,
        }


@dataclass(frozen=True)
class Ledger:
    version: str
    identifier: str
    evaluations: tuple[Evaluation, ...]
    # Split method (such as "split-v5") -> why its test rows are not independent of the design.
    not_independent: dict[str, str]


def text(table: dict, key: str, where: str) -> str:
    value = table.get(key)
    if not isinstance(value, str) or not value:
        raise LedgerError(f"{where} {key} must be a non-empty string")
    return value


def evaluation(table: object, index: int) -> Evaluation:
    where = f"Test-split ledger evaluation {index}"
    if not isinstance(table, dict):
        raise LedgerError(f"{where} must be a table")
    values = {key: text(table, key, where) for key in ENTRY_STRINGS}
    task_groups = table.get("test_task_groups")
    if (
        not isinstance(task_groups, list)
        or not task_groups
        or not all(isinstance(group, str) and group for group in task_groups)
    ):
        raise LedgerError(f"{where} test_task_groups must be a non-empty list of names")
    return Evaluation(test_task_groups=frozenset(task_groups), **values)


def load_ledger(path: Path = DEFAULT_LEDGER) -> Ledger:
    """The declared ledger; a malformed one is refused (LedgerError), never read as empty."""
    try:
        parsed = tomllib.loads(path.read_text())
    except (OSError, tomllib.TOMLDecodeError) as error:
        raise LedgerError(f"Cannot read the test-split ledger {path}: {error}") from error
    version = text(parsed, "version", "Test-split ledger")
    entries = parsed.get("evaluation")
    if not isinstance(entries, list) or not entries:
        raise LedgerError("Test-split ledger must declare at least one [[evaluation]]")
    declared = parsed.get("not_independent", [])
    if not isinstance(declared, list) or not all(isinstance(item, dict) for item in declared):
        raise LedgerError("Test-split ledger not_independent must be a list of tables")
    not_independent = {
        text(item, "split", "Test-split ledger not_independent"): text(
            item, "reason", "Test-split ledger not_independent"
        )
        for item in declared
    }
    return Ledger(
        version=version,
        identifier=canonical_sha256(parsed)[:HASH_DIGITS],
        evaluations=tuple(evaluation(entry, index) for index, entry in enumerate(entries)),
        not_independent=not_independent,
    )


def split_method(split_id: str) -> str:
    """`split-v5+c98bdd1fd1b1` -> `split-v5`."""
    return split_id.split("+", 1)[0]


def recorded_uses(ledger: Ledger, split: Path, test_rows: list[dict], cap: int) -> dict:
    """The report block for an evaluation scoring `test_rows` of the split file `split`.

    The split is identified by its file name (`<split id>.json`, as splits are written), and its
    test task groups by the rows' `task_group`, or `task_id` for a row without one, as the
    unseen-tasks gate reads them.
    """
    split_id = split.name.removesuffix(".json")
    task_groups = groups(test_rows)
    same = [entry for entry in ledger.evaluations if entry.split == split_id]
    other = [
        entry
        for entry in ledger.evaluations
        if entry.split != split_id and entry.test_task_groups & task_groups
    ]
    reasons = []
    declared = ledger.not_independent.get(split_method(split_id))
    if declared is not None:
        reasons.append(declared)
    if other:
        shared = sorted(set().union(*(entry.test_task_groups for entry in other)) & task_groups)
        reasons.append(
            f"{len(other)} recorded evaluations on other splits already scored test task "
            f"groups {shared}"
        )
    if len(same) >= cap:
        reasons.append(
            f"{len(same)} recorded evaluations on this split reach the contract's cap of {cap}"
        )
    return {
        "ledger": {"version": ledger.version, "hash": ledger.identifier},
        "split": split_id,
        "test_task_groups": sorted(task_groups),
        "recorded_on_this_split": len(same),
        "recorded_on_other_splits_sharing_test_tasks": len(other),
        "max_promotion_evaluations_per_test_split": cap,
        "cap_enforced": False,
        "recorded": [entry.summary() for entry in (*same, *other)],
        "evidence": DEVELOPMENT if reasons else HELD_OUT,
        "reasons": reasons,
        "note": (
            "The counts are of evaluations recorded in the ledger before this report; a rerun "
            "of a recorded evaluation is already counted."
        ),
    }
