"""split-v5: split-v4's assignment for step-features-v2 rows (ADR 0020).

Every row here is synthetic. Experiment names are chosen by their split-v3 hash position, which
split-v5 keeps (exp-0 is 0.023, below the validation share; exp-1 is 0.812, above it).
"""

import json
import tomllib
from pathlib import Path

import pytest
from agentwatch_data.slices import load_assignment as load_slice_assignment
from agentwatch_data.split_assignment import AssignmentError, load_assignment, partition_v3
from agentwatch_data.splits import METHODS, PARTITIONS, checks_key, load_contract
from test_split_v3 import FRACTIONS, row, v3_text
from test_split_v4 import TRAINING_TASKS, v4_text

ROOT = Path(__file__).resolve().parents[3]
PACKAGED_V4 = ROOT / "pipelines/data/src/agentwatch_data/split-assignment-v4.toml"
PACKAGED_V5 = ROOT / "pipelines/data/src/agentwatch_data/split-assignment-v5.toml"
LIVE_CONTRACT = ROOT / "pipelines/model/evaluation-contract.toml"
V4_CONTRACT = ROOT / "pipelines/model/evaluation-contract-v4.toml"
OVERHEAD_EVIDENCE = ROOT / "pipelines/model/overhead-evidence.toml"
V1, V2 = "step-features-v1", "step-features-v2"
# The identifier of eval-contract-v4 (canonical hash of the parsed file), which evaluation 1 on
# dataset v3 recorded; the kept file must keep it.
V4_SHA256 = "cea1ed2a"


def v5_text(**overrides) -> str:
    return v4_text(**{"version": '"split-v5"', "feature_versions": f'["{V2}"]'} | overrides)


def loaded(tmp_path: Path, text: str | None = None):
    path = tmp_path / "assignment.toml"
    path.write_text(text if text is not None else v5_text(), encoding="utf-8")
    return load_assignment(path)


def as_v2(rows: list[dict]) -> list[dict]:
    return [r | {"feature_version": V2} for r in rows]


def test_the_packaged_v5_assignment_is_v4_for_step_features_v2():
    v4, v5 = load_assignment(PACKAGED_V4), load_assignment(PACKAGED_V5)
    assert (v4.version, v5.version) == ("split-v4", "split-v5")
    assert (v4.feature_versions, v5.feature_versions) == ((V1,), (V2,))
    assert v5.test_task_groups == v4.test_task_groups
    assert v5.held_out_injection_methods == v4.held_out_injection_methods
    assert v5.held_out_protocol_version == v4.held_out_protocol_version
    assert v5.held_out_protocol_sha256 == v4.held_out_protocol_sha256
    parsed_v4 = tomllib.loads(PACKAGED_V4.read_text(encoding="utf-8"))
    parsed_v5 = tomllib.loads(PACKAGED_V5.read_text(encoding="utf-8"))
    for key in ("version", "feature_versions"):
        del parsed_v4[key], parsed_v5[key]
    assert parsed_v5 == parsed_v4


def test_the_live_contract_selects_split_v5_and_keeps_v4_beside_it():
    live, v4 = load_contract(LIVE_CONTRACT), load_contract(V4_CONTRACT)
    assert (live.version, live.status, live.method) == ("eval-contract-v5", "accepted", "split-v5")
    assert (v4.version, v4.method) == ("eval-contract-v4", "split-v4")
    assert v4.sha256 == V4_SHA256
    assert (v4.schema_version, live.schema_version) == ("steps-v1.3", "steps-v1.4")
    assert live.assignment == PACKAGED_V5.resolve()
    assert v4.assignment == PACKAGED_V4.resolve()


def test_v5_changes_only_the_split_selection_and_its_schema():
    v4 = tomllib.loads(V4_CONTRACT.read_text(encoding="utf-8"))
    v5 = tomllib.loads(LIVE_CONTRACT.read_text(encoding="utf-8"))
    changed = {
        ("version",): ("eval-contract-v4", "eval-contract-v5"),
        ("dataset", "schema_version"): ("steps-v1.3", "steps-v1.4"),
        ("splits", "method"): ("split-v4", "split-v5"),
        ("splits", "assignment"): (
            "../data/src/agentwatch_data/split-assignment-v4.toml",
            "../data/src/agentwatch_data/split-assignment-v5.toml",
        ),
    }
    for (*tables, key), (old, new) in changed.items():
        table_v4, table_v5 = v4, v5
        for table in tables:
            table_v4, table_v5 = table_v4[table], table_v5[table]
        assert (table_v4.pop(key), table_v5.pop(key)) == (old, new)
    assert v5 == v4


def test_the_overhead_evidence_is_declared_for_eval_contract_v5():
    declaration = tomllib.loads(OVERHEAD_EVIDENCE.read_text(encoding="utf-8"))
    assert declaration == {
        "version": "overhead-evidence-v6",
        "evaluation_contract": "eval-contract-v5",
        "acceptance_protocol": "instrumentation-overhead-acceptance-v2",
        "required": [
            {"protocol": protocol, "host_label": "rtx5070-laptop-wsl2"}
            for protocol in (
                "agent-overhead-v1",
                "resource-sampling-overhead-v1",
                "resource-sampling-overhead-v2",
            )
        ],
        "accepted": declaration["accepted"],
    }
    # Measurement 2 (resource-sampling-overhead-v1) is not accepted: it ran out of order.
    assert [entry["protocol"] for entry in declaration["accepted"]] == [
        "agent-overhead-v1",
        "resource-sampling-overhead-v2",
    ]


def test_split_v5_is_partitioned_with_split_v3_rules():
    assert "split-v5" in METHODS
    assert PARTITIONS["split-v5"] is partition_v3
    assert checks_key("split-v5") == "split_v5_checks"


@pytest.mark.parametrize(
    "text",
    [
        v5_text(feature_versions=None),
        v5_text(feature_versions="[]"),
        v5_text(extra="1"),
        v5_text().split("[held_out_protocol]")[0],
        v5_text(version='"split-v6"'),
    ],
)
def test_an_invalid_v5_assignment_is_rejected(tmp_path, text):
    with pytest.raises(AssignmentError):
        loaded(tmp_path, text)


def test_v5_places_step_features_v2_rows_where_v4_placed_their_v1_rows(tmp_path):
    rows = [
        row(task, f"{task}-{n}", f"exp-{n % 2}-{task}", plan=f"{task}-p{n}")
        for task in (*TRAINING_TASKS, "fix-window-count", "fix-config-precedence")
        for n in range(4)
    ]
    v4_path = tmp_path / "v4.toml"
    v4_path.write_text(v4_text(), encoding="utf-8")
    v4_groups, v4_members, _ = partition_v3(rows, load_assignment(v4_path), FRACTIONS)
    v5_groups, v5_members, _ = partition_v3(as_v2(rows), loaded(tmp_path), FRACTIONS)
    assert v5_groups == v4_groups
    assert v5_members == {name: as_v2(members) for name, members in v4_members.items()}


def test_v5_leaves_step_features_v1_rows_out_of_every_split(tmp_path):
    rows = [row("fix-mean-empty", "a", "exp-1", plan="p1")] + as_v2(
        [row("fix-mean-empty", "b", "exp-1", plan="p2")]
    )
    _, members, checks = partition_v3(rows, loaded(tmp_path), FRACTIONS)
    assert [r["run_id"] for r in members["train"]] == ["b"]
    assert checks["excluded_feature_versions"] == {V1: {"rows": 1, "runs": 1}}


def test_slices_read_split_v5_placement(tmp_path):
    checks = {
        "validation_experiments": ["exp-0"],
        "excluded_feature_versions": {V1: {"rows": 1, "runs": 1}},
        "held_out_evaluation": {"protocol_sha256": ["abc"]},
    }
    release = tmp_path / "steps-v1.4+000000000000"
    path = tmp_path / "split.json"
    document = {
        "release": release.name,
        "groups": {"fix-mean-empty": "train", "fix-config-precedence": "test"},
        "contract": {"group_key": "task_group"},
        "excluded_runs": [],
        "split_v5_checks": checks,
    }
    path.write_text(json.dumps(document), encoding="utf-8")
    assignment = load_slice_assignment(path, release)
    assert assignment.validation_experiments == frozenset({"exp-0"})
    assert assignment.left_out_feature_versions == frozenset({V1})
    assert assignment.held_out_protocol_sha256 == frozenset({"abc"})


def test_a_v3_text_with_the_v5_version_is_a_v5_assignment(tmp_path):
    """The version decides the rules; the feature definitions are the file's own."""
    assignment = loaded(tmp_path, v3_text(version='"split-v5"', feature_versions=f'["{V2}"]'))
    assert (assignment.version, assignment.feature_versions) == ("split-v5", (V2,))
