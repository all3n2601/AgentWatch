"""The instrumentation-overhead and attribution-latency gates on synthetic evidence files."""

import json
import tomllib
from dataclasses import replace
from pathlib import Path

import pytest
from agentwatch_model.contract import DEFAULT_CONTRACT, load_contract
from agentwatch_model.evidence_gates import (
    DEFAULT_OVERHEAD_EVIDENCE,
    LATENCY_REPORT_VERSION,
    LIMIT_SOURCE_CONTRACT,
    MIN_LATENCY_STEPS,
    EvidenceError,
    LatencyEvidence,
    latency_gate,
    load_overhead_selection,
    nearest_rank,
    overhead_gate,
)
from evidence_fixtures import (
    HOST,
    OPT_CONTRACT,
    SAMPLING,
    declaration_text,
    entry_for,
    latency_report,
    sha256_of,
    verdict_document,
    write_declaration,
    write_json,
)

REPOSITORY = Path(__file__).resolve().parents[3]
IDENTITY = {
    "training_version": "training-v1+synthetic",
    "calibration_version": "calibration-v1+synthetic",
    "classifier_sha256": "a" * 64,
    "regressor_sha256": "b" * 64,
}


@pytest.fixture(scope="module")
def contract():
    return load_contract(DEFAULT_CONTRACT)


def overhead(tmp_path, contract, verdicts, entries=None, given=None):
    """Write the verdicts, declare them (or `entries`), and judge the given files."""
    paths = [
        write_json(tmp_path / f"verdict-{index}" / "overhead-verdict.json", document)
        for index, document in enumerate(verdicts)
    ]
    declared = entries
    if declared is None:
        settings = [document["groups"][0]["settings"] for document in verdicts]
        declared = [
            entry_for(path, host=group["host_label"], protocol=group["protocol"])
            for path, group in zip(paths, settings, strict=True)
        ]
    selection = load_overhead_selection(
        write_declaration(
            tmp_path / "overhead-evidence.toml", declared, evaluation_contract=contract.version
        )
    )
    return overhead_gate(contract, selection, paths if given is None else given)


# --- The declaration file --------------------------------------------------------------------


LAPTOP = "rtx5070-laptop-wsl2"
PROTOCOL_V2_MEASUREMENTS = [
    ("agent-overhead-v1", LAPTOP),
    ("resource-sampling-overhead-v1", LAPTOP),
    ("resource-sampling-overhead-v2", LAPTOP),
]


COMMITTED_VERDICTS = REPOSITORY / "docs" / "instrumentation-overhead" / "2026-12-04"
# overhead-evidence-v5, kept beside the live declaration for eval-contract-v5 (ADR 0021), and the
# SHA-256 of each verdict file it accepts.
V5_DECLARATION = REPOSITORY / "pipelines" / "model" / "overhead-evidence-v5.toml"
V5_CONTRACT = REPOSITORY / "pipelines" / "model" / "evaluation-contract-v5.toml"
V5_ACCEPTED = {
    "per-step-overhead-verdict.json": (
        "agent-overhead-v1",
        "9d23c12cf20476555426c26971f34775bc6d79fc65b87c82d60491c3dc34cb2f",
    ),
    "ollama-v1-overhead-verdict.json": (
        "resource-sampling-overhead-v1",
        "deaa9837836a1db273a949c0d1db6bf8961f61d2ce34cfc09a7711b5303c271d",
    ),
    "vllm-overhead-verdict.json": (
        "resource-sampling-overhead-v2",
        "41ea23ee5bb147aad25eb520336a893ee9aafbec76eabcc99b67d860d0083b78",
    ),
}


V7_VERDICTS = REPOSITORY / "docs" / "instrumentation-overhead" / "2026-12-05"
# overhead-evidence-v7, kept beside the live overhead-evidence-v10 for eval-contract-v6 (ADR 0022).
V7_DECLARATION = REPOSITORY / "pipelines" / "model" / "overhead-evidence-v7.toml"
V6_CONTRACT = REPOSITORY / "pipelines" / "model" / "evaluation-contract-v6.toml"
# The SHA-256 of each protocol v4 verdict file overhead-evidence-v7 accepts.
V7_ACCEPTED = {
    "per-step-overhead-verdict.json": (
        "agent-overhead-v1",
        "e4abf6c98581cb57cd89552d8cbeae54efed04747f55838e72966801a36d044c",
    ),
    "ollama-v1-overhead-verdict.json": (
        "resource-sampling-overhead-v1",
        "8ff3e19b5c6e5b56bc971d267a643000b52b86f855d012875f1cdda76a3fae3d",
    ),
    "vllm-overhead-verdict.json": (
        "resource-sampling-overhead-v2",
        "d0d7b84090b1233c6c668a70c9cbd741a862f868b244ff38316d084a494d9a8b",
    ),
}


V10_VERDICTS = REPOSITORY / "docs" / "instrumentation-overhead" / "2026-12-05-protocol-v6"
# The SHA-256 of each protocol v6 verdict file overhead-evidence-v10 accepts.
V10_ACCEPTED = {
    "per-step-overhead-verdict.json": (
        "agent-overhead-v1",
        "4e45dae2e7448858b0b71d118400061c46f56b585448877684043c50c496bb42",
    ),
    "ollama-v3-overhead-verdict.json": (
        "resource-sampling-overhead-v3",
        "e9e383952154e8245d3c35ac0a54836c24943e854dfd217a5597c14a44369932",
    ),
    "vllm-overhead-verdict.json": (
        "resource-sampling-overhead-v4",
        "5cb294f24399ec1552893cb8227d309998cf5778a45b7393bae992a7768bd345",
    ),
}


def test_the_committed_declaration_accepts_protocol_v6s_three_measurements(contract):
    """overhead-evidence-v10, for eval-contract-v7, accepts the protocol v6 verdicts, measured
    with the model server edge readings (protocols v3 and v4 of sampling); the protocol v4
    verdicts accepted for eval-contract-v6 do not count."""
    selection = load_overhead_selection(DEFAULT_OVERHEAD_EVIDENCE)
    assert selection.version == "overhead-evidence-v10"
    assert selection.evaluation_contract == contract.version == "eval-contract-v7"
    assert selection.acceptance_protocol == "instrumentation-overhead-acceptance-v6"
    required = [(need.protocol, need.host_label) for need in selection.required]
    assert required == [
        ("agent-overhead-v1", LAPTOP),
        ("resource-sampling-overhead-v3", LAPTOP),
        ("resource-sampling-overhead-v4", LAPTOP),
    ]
    assert [(entry.protocol, entry.host_label) for entry in selection.accepted] == required
    # Declared but not given: nothing is counted.
    gate = overhead_gate(contract, selection, [])
    assert gate["outcome"] == "not_evaluated" and gate["missing"] == []
    # The committed protocol v6 verdict files are the accepted ones, and together they pass.
    files = [V10_VERDICTS / name for name in V10_ACCEPTED]
    assert {path.name: sha256_of(path) for path in files} == {
        name: sha for name, (_, sha) in V10_ACCEPTED.items()
    }
    assert {(entry.protocol, entry.sha256) for entry in selection.accepted} == set(
        V10_ACCEPTED.values()
    )
    passed = overhead_gate(contract, selection, files)
    assert passed["outcome"] == "pass", passed.get("reason")
    assert passed["missing"] == [] and passed["undeclared_files"] == []
    # The verdicts overhead-evidence-v7 accepted for eval-contract-v6 are given but not counted.
    v7_files = [V7_VERDICTS / name for name in V7_ACCEPTED]
    given = overhead_gate(contract, selection, v7_files)
    assert given["outcome"] == "not_evaluated"
    assert given["undeclared_files"] == sorted(path.name for path in v7_files)


V11_VERDICTS = REPOSITORY / "docs" / "instrumentation-overhead" / "2026-12-06-protocol-v8"
# overhead-evidence-v11, beside the live overhead-evidence-v10, for eval-contract-v9 (ADR 0025).
V11_DECLARATION = REPOSITORY / "pipelines" / "model" / "overhead-evidence-v11.toml"
V9_CONTRACT = REPOSITORY / "pipelines" / "model" / "evaluation-contract-v9.toml"
# The SHA-256 of each protocol v8 verdict file overhead-evidence-v11 accepts.
V11_ACCEPTED = {
    "per-step-overhead-verdict.json": (
        "agent-overhead-v3",
        "bb4216f904bfceb1fdf7f1f2f8b3d64ffbd02fd57704880be3d1aa413e57692c",
    ),
    "ollama-v7-overhead-verdict.json": (
        "resource-sampling-overhead-v7",
        "6ab902680d15672dd2421c37c199275bdbbaed0199790738f570766486435dbb",
    ),
    "vllm-v8-overhead-verdict.json": (
        "resource-sampling-overhead-v8",
        "77743b7cc6774bc6e2810d611c38aa40c5ecd8b84087550ed32d50c71c37bd2b",
    ),
}


def test_the_v11_declaration_accepts_protocol_v8s_three_measurements_for_eval_contract_v9(
    contract,
):
    """overhead-evidence-v11 accepts the protocol v8 verdicts (agent-runner-v8's step timings)
    for eval-contract-v9 only; the protocol v6 verdicts accepted for eval-contract-v7 do not
    count under it, and it does not count under the live contract."""
    v9_contract = load_contract(V9_CONTRACT)
    selection = load_overhead_selection(V11_DECLARATION)
    assert selection.version == "overhead-evidence-v11"
    assert selection.evaluation_contract == v9_contract.version == "eval-contract-v9"
    assert selection.acceptance_protocol == "instrumentation-overhead-acceptance-v8"
    required = [(need.protocol, need.host_label) for need in selection.required]
    assert required == [
        ("agent-overhead-v3", LAPTOP),
        ("resource-sampling-overhead-v7", LAPTOP),
        ("resource-sampling-overhead-v8", LAPTOP),
    ]
    assert [(entry.protocol, entry.host_label) for entry in selection.accepted] == required
    # Declared but not given: nothing is counted.
    gate = overhead_gate(v9_contract, selection, [])
    assert gate["outcome"] == "not_evaluated" and gate["missing"] == []
    # The committed protocol v8 verdict files are the accepted ones, and together they pass.
    files = [V11_VERDICTS / name for name in V11_ACCEPTED]
    assert {path.name: sha256_of(path) for path in files} == {
        name: sha for name, (_, sha) in V11_ACCEPTED.items()
    }
    assert {(entry.protocol, entry.sha256) for entry in selection.accepted} == set(
        V11_ACCEPTED.values()
    )
    passed = overhead_gate(v9_contract, selection, files)
    assert passed["outcome"] == "pass", passed.get("reason")
    assert passed["missing"] == [] and passed["undeclared_files"] == []
    # The protocol v6 verdicts, accepted for eval-contract-v7, are given but not counted.
    v10_files = [V10_VERDICTS / name for name in V10_ACCEPTED]
    given = overhead_gate(v9_contract, selection, v10_files)
    assert given["outcome"] == "not_evaluated"
    assert given["undeclared_files"] == sorted(path.name for path in v10_files)
    # Under the live contract this declaration is not the one that counts.
    assert overhead_gate(contract, selection, files)["outcome"] == "not_evaluated"


# overhead-evidence-v12, for eval-contract-v10 (split-v10, ADR 0026): v11's verdicts unchanged.
V12_DECLARATION = REPOSITORY / "pipelines" / "model" / "overhead-evidence-v12.toml"
V10_CONTRACT = REPOSITORY / "pipelines" / "model" / "evaluation-contract-v10.toml"


def test_the_v12_declaration_is_v11_for_eval_contract_v10(contract):
    """eval-contract-v10 changes only eval-contract-v9's split, so overhead-evidence-v12 accepts
    the same protocol v8 verdicts for it; neither declaration counts under the other contract."""
    v9_contract, v10_contract = load_contract(V9_CONTRACT), load_contract(V10_CONTRACT)
    v11, v12 = load_overhead_selection(V11_DECLARATION), load_overhead_selection(V12_DECLARATION)
    assert v12.version == "overhead-evidence-v12"
    assert v12.evaluation_contract == v10_contract.version == "eval-contract-v10"
    assert v12.acceptance_protocol == v11.acceptance_protocol
    assert v12.required == v11.required and v12.accepted == v11.accepted
    parsed_v11 = tomllib.loads(V11_DECLARATION.read_text(encoding="utf-8"))
    parsed_v12 = tomllib.loads(V12_DECLARATION.read_text(encoding="utf-8"))
    for key in ("version", "evaluation_contract"):
        del parsed_v11[key], parsed_v12[key]
    assert parsed_v12 == parsed_v11
    files = [V11_VERDICTS / name for name in V11_ACCEPTED]
    passed = overhead_gate(v10_contract, v12, files)
    assert passed["outcome"] == "pass", passed.get("reason")
    assert passed["missing"] == [] and passed["undeclared_files"] == []
    assert overhead_gate(v10_contract, v11, files)["outcome"] == "not_evaluated"
    assert overhead_gate(v9_contract, v12, files)["outcome"] == "not_evaluated"
    assert overhead_gate(contract, v12, files)["outcome"] == "not_evaluated"


def test_the_kept_v7_declaration_accepts_protocol_v4s_three_measurements():
    """overhead-evidence-v7 accepts the protocol v4 verdicts for eval-contract-v6, not v5's."""
    contract = load_contract(V6_CONTRACT)
    selection = load_overhead_selection(V7_DECLARATION)
    assert selection.version == "overhead-evidence-v7"
    assert selection.evaluation_contract == contract.version == "eval-contract-v6"
    assert selection.acceptance_protocol == "instrumentation-overhead-acceptance-v4"
    required = [(need.protocol, need.host_label) for need in selection.required]
    assert required == PROTOCOL_V2_MEASUREMENTS
    assert [(entry.protocol, entry.host_label) for entry in selection.accepted] == required
    # Declared but not given: nothing is counted.
    gate = overhead_gate(contract, selection, [])
    assert gate["outcome"] == "not_evaluated" and gate["missing"] == []
    # The committed protocol v4 verdict files are the accepted ones, and together they pass.
    files = [V7_VERDICTS / name for name in V7_ACCEPTED]
    assert {path.name: sha256_of(path) for path in files} == {
        name: sha for name, (_, sha) in V7_ACCEPTED.items()
    }
    assert {(entry.protocol, entry.sha256) for entry in selection.accepted} == set(
        V7_ACCEPTED.values()
    )
    passed = overhead_gate(contract, selection, files)
    assert passed["outcome"] == "pass", passed.get("reason")
    assert passed["missing"] == [] and passed["undeclared_files"] == []
    # The verdicts overhead-evidence-v5 accepted for eval-contract-v5 are given but not counted.
    v5_files = sorted(COMMITTED_VERDICTS / name for name in V5_ACCEPTED)
    assert len(v5_files) == 3
    given = overhead_gate(contract, selection, v5_files)
    assert given["outcome"] == "not_evaluated"
    assert [verdict["outcome"] for verdict in given["verdicts"]] == ["not_evaluated"] * 3
    assert given["undeclared_files"] == sorted(path.name for path in v5_files)


def test_the_kept_v5_declaration_passes_its_three_verdicts_under_eval_contract_v5(contract):
    v5_contract = load_contract(V5_CONTRACT)
    selection = load_overhead_selection(V5_DECLARATION)
    # 8abcd9b6 identifies overhead-evidence-v5 as committed on 2026-12-04; the kept file keeps it.
    assert (selection.version, selection.sha256) == ("overhead-evidence-v5", "8abcd9b6")
    assert selection.evaluation_contract == v5_contract.version == "eval-contract-v5"
    files = [COMMITTED_VERDICTS / name for name in V5_ACCEPTED]
    assert {path.name: sha256_of(path) for path in files} == {
        name: sha for name, (_, sha) in V5_ACCEPTED.items()
    }
    assert {(entry.protocol, entry.sha256) for entry in selection.accepted} == set(
        V5_ACCEPTED.values()
    )
    passed = overhead_gate(v5_contract, selection, files)
    assert passed["outcome"] == "pass", passed.get("reason")
    assert passed["missing"] == [] and passed["undeclared_files"] == []
    # Under the live contract the kept declaration is not the one that counts.
    assert overhead_gate(contract, selection, files)["outcome"] == "not_evaluated"


def test_a_declaration_that_requires_nothing_never_passes(tmp_path, contract):
    path = write_declaration(
        tmp_path / "d.toml", [], evaluation_contract=contract.version, required=[]
    )
    gate = overhead_gate(contract, load_overhead_selection(path), [])
    assert gate["outcome"] == "not_evaluated" and "requires no measurement" in gate["reason"]
    verdict = write_json(tmp_path / "v" / "overhead-verdict.json", verdict_document())
    path.write_text(
        declaration_text([entry_for(verdict)], evaluation_contract=contract.version, required=[])
    )
    with pytest.raises(EvidenceError, match="which it does not require"):
        load_overhead_selection(path)


@pytest.mark.parametrize(
    ("required", "message"),
    [
        ([("admission-overhead-v2", HOST)], "protocol must be one of"),
        ([(SAMPLING, "/home/someone")], "host_label"),
        ([(SAMPLING, HOST), (SAMPLING, HOST)], "same measurement more than once"),
    ],
)
def test_a_malformed_required_measurement_is_a_configuration_error(tmp_path, required, message):
    path = tmp_path / "declaration.toml"
    path.write_text(declaration_text([], evaluation_contract="eval-contract-v3", required=required))
    with pytest.raises(EvidenceError, match=message):
        load_overhead_selection(path)


def test_a_declaration_accepts_one_verdict_per_required_measurement(tmp_path):
    first = entry_for(tmp_path, sha256="c" * 64)
    second = entry_for(tmp_path, sha256="d" * 64)
    path = tmp_path / "declaration.toml"
    path.write_text(declaration_text([first, second], evaluation_contract="eval-contract-v3"))
    with pytest.raises(EvidenceError, match="more than one verdict for"):
        load_overhead_selection(path)


def test_a_declaration_must_name_an_acceptance_protocol(tmp_path):
    path = tmp_path / "declaration.toml"
    text = declaration_text([], evaluation_contract="eval-contract-v3", acceptance_protocol="v2")
    path.write_text(text)
    with pytest.raises(EvidenceError, match="acceptance_protocol"):
        load_overhead_selection(path)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"protocol": "admission-overhead-v2"}, "protocol must be one of"),
        ({"protocol": "unknown-protocol"}, "protocol must be one of"),
        ({"sha256": "ABC"}, "sha256"),
        ({"host_label": "/home/someone"}, "host_label"),
        ({"contract_sha256": "0981612"}, "contract_sha256"),
        ({"reason": ""}, "reason"),
    ],
)
def test_a_malformed_declaration_entry_is_a_configuration_error(tmp_path, change, message):
    entry = entry_for(tmp_path, sha256="c" * 64) | change
    path = tmp_path / "declaration.toml"
    path.write_text(declaration_text([entry], evaluation_contract="eval-contract-v3"))
    with pytest.raises(EvidenceError, match=message):
        load_overhead_selection(path)


def test_a_declaration_must_name_its_version_keys_and_no_duplicate(tmp_path):
    entry = entry_for(tmp_path, sha256="c" * 64)
    path = tmp_path / "declaration.toml"
    path.write_text(declaration_text([entry, entry], evaluation_contract="eval-contract-v3"))
    with pytest.raises(EvidenceError, match="more than one verdict"):
        load_overhead_selection(path)
    path.write_text(declaration_text([], evaluation_contract="x", version="overhead-v1"))
    with pytest.raises(EvidenceError, match="version"):
        load_overhead_selection(path)
    path.write_text('version = "overhead-evidence-v1"\naccepted = []\n')
    with pytest.raises(EvidenceError, match="keys must be"):
        load_overhead_selection(path)
    with pytest.raises(EvidenceError, match="cannot be read"):
        load_overhead_selection(tmp_path / "missing.toml")


# --- instrumentation_overhead ----------------------------------------------------------------


def test_a_declared_within_budget_verdict_passes(tmp_path, contract):
    gate = overhead(tmp_path, contract, [verdict_document("within_budget")])
    assert gate["outcome"] == "pass" and gate["threshold"] == 0.05
    (verdict,) = gate["verdicts"]
    assert verdict["verdict"] == "within_budget" and verdict["host_label"] == HOST
    assert verdict["accepted_because"] == "synthetic test verdict"
    assert len(verdict["attempts"]) == 2


def test_an_over_budget_verdict_fails(tmp_path, contract):
    gate = overhead(tmp_path, contract, [verdict_document("over_budget")])
    assert gate["outcome"] == "fail" and "over_budget" in gate["reason"]


def test_an_inconclusive_verdict_is_inconclusive(tmp_path, contract):
    gate = overhead(tmp_path, contract, [verdict_document("inconclusive")])
    assert gate["outcome"] == "inconclusive"


def test_a_missing_required_measurement_keeps_the_gate_from_passing(tmp_path, contract):
    path = write_json(tmp_path / "v" / "overhead-verdict.json", verdict_document())
    required = [(SAMPLING, HOST), ("agent-overhead-v1", HOST)]
    declaration = write_declaration(
        tmp_path / "d.toml",
        [entry_for(path)],
        evaluation_contract=contract.version,
        required=required,
    )
    gate = overhead_gate(contract, load_overhead_selection(declaration), [path])
    assert gate["verdicts"][0]["outcome"] == "pass"
    assert gate["outcome"] == "not_evaluated" and gate["missing"] == [
        f"agent-overhead-v1 on {HOST}"
    ]
    assert gate["reason"] == f"no accepted verdict for agent-overhead-v1 on {HOST}"


def test_an_over_budget_required_measurement_fails_even_with_one_missing(tmp_path, contract):
    path = write_json(tmp_path / "v" / "overhead-verdict.json", verdict_document("over_budget"))
    required = [(SAMPLING, HOST), ("agent-overhead-v1", HOST)]
    declaration = write_declaration(
        tmp_path / "d.toml",
        [entry_for(path)],
        evaluation_contract=contract.version,
        required=required,
    )
    gate = overhead_gate(contract, load_overhead_selection(declaration), [path])
    assert gate["outcome"] == "fail" and "no accepted verdict for" in gate["reason"]


def test_every_declared_verdict_must_pass(tmp_path, contract):
    within = verdict_document("within_budget")
    inconclusive = verdict_document("inconclusive", host="other-host")
    gate = overhead(tmp_path, contract, [within, inconclusive])
    assert gate["outcome"] == "inconclusive" and "other-host" in gate["reason"]
    failing = verdict_document("over_budget", host="third-host")
    gate = overhead(tmp_path / "fail", contract, [within, inconclusive, failing])
    assert gate["outcome"] == "fail"


def test_a_declared_verdict_that_was_not_given_blocks(tmp_path, contract):
    path = write_json(tmp_path / "v" / "overhead-verdict.json", verdict_document())
    gate = overhead(tmp_path, contract, [], entries=[entry_for(path)], given=[])
    assert gate["outcome"] == "not_evaluated" and "was not given" in gate["reason"]


def test_a_missing_verdict_file_blocks_with_the_read_problem(tmp_path, contract):
    path = write_json(tmp_path / "v" / "overhead-verdict.json", verdict_document())
    missing = tmp_path / "absent" / "overhead-verdict.json"
    gate = overhead(tmp_path, contract, [], entries=[entry_for(path)], given=[missing])
    assert gate["outcome"] == "not_evaluated"
    assert "was not given" in gate["reason"] and "regular file" in gate["reason"]
    assert gate["unreadable_files"]


def test_a_verdict_whose_hash_is_not_declared_never_counts(tmp_path, contract):
    path = write_json(tmp_path / "v" / "overhead-verdict.json", verdict_document())
    gate = overhead(
        tmp_path, contract, [], entries=[entry_for(path, sha256="d" * 64)], given=[path]
    )
    assert gate["outcome"] == "not_evaluated" and "was not given" in gate["reason"]
    assert gate["undeclared_files"] == ["overhead-verdict.json"]


@pytest.mark.parametrize(
    ("document", "message"),
    [
        (verdict_document(contract=("opt-contract-other", "89abcdef")), "judged under"),
        (verdict_document(host="another-host"), "0 groups"),
        (verdict_document(protocol="resource-sampling-overhead-v1"), "0 groups"),
        (verdict_document(budget=0.10), "budget of 0.1"),
        (verdict_document(method="overhead-verdict-v0"), "is not an overhead-verdict-v1"),
        (verdict_document(verdict="excellent"), "not a known verdict"),
        (verdict_document(deviated=True), "deviated attempt"),
        (verdict_document(deviated="no"), "deviated flag"),
        (verdict_document() | {"groups": 5}, "groups are not a list"),
        (verdict_document() | {"groups": {"settings": {}}}, "groups are not a list"),
    ],
)
def test_a_verdict_of_another_identity_blocks(tmp_path, contract, document, message):
    path = write_json(tmp_path / "v" / "overhead-verdict.json", document)
    # Declared as the expected group, so only the file's own content disagrees.
    gate = overhead(tmp_path, contract, [], entries=[entry_for(path)], given=[path])
    assert gate["outcome"] == "not_evaluated" and message in gate["reason"]


def test_a_verdict_not_deviated_counts(tmp_path, contract):
    gate = overhead(tmp_path, contract, [verdict_document(deviated=False)])
    assert gate["outcome"] == "pass"


def test_a_verdict_under_another_acceptance_protocol_than_declared_blocks(tmp_path, contract):
    path = write_json(tmp_path / "v" / "overhead-verdict.json", verdict_document())
    declaration = write_declaration(
        tmp_path / "d.toml",
        [entry_for(path)],
        evaluation_contract=contract.version,
        acceptance_protocol="instrumentation-overhead-acceptance-v9",
    )
    gate = overhead_gate(contract, load_overhead_selection(declaration), [path])
    assert gate["outcome"] == "not_evaluated"
    assert "under the declared instrumentation-overhead-acceptance-v9" in gate["reason"]


def test_a_verdict_that_is_not_json_blocks(tmp_path, contract):
    path = tmp_path / "overhead-verdict.json"
    path.write_text("{not json")
    gate = overhead(tmp_path, contract, [], entries=[entry_for(path)], given=[path])
    assert gate["outcome"] == "not_evaluated" and "not valid JSON" in gate["reason"]


def test_a_declaration_for_another_contract_version_blocks(tmp_path, contract):
    path = write_json(tmp_path / "v" / "overhead-verdict.json", verdict_document())
    declaration = write_declaration(
        tmp_path / "d.toml", [entry_for(path)], evaluation_contract="eval-contract-v0"
    )
    gate = overhead_gate(contract, load_overhead_selection(declaration), [path])
    assert gate["outcome"] == "not_evaluated" and "eval-contract-v0" in gate["reason"]


# --- attribution_latency ---------------------------------------------------------------------


def latency(tmp_path, contract, report, *, sha256=None, expected=IDENTITY):
    path = write_json(tmp_path / "latency.json", report)
    evidence = LatencyEvidence(path, sha256 or sha256_of(path))
    return latency_gate(contract, evidence, expected)


def test_a_latency_report_of_the_evaluated_pair_within_the_limit_passes(tmp_path, contract):
    gate = latency(tmp_path, contract, latency_report(IDENTITY, contract.version))
    assert gate["outcome"] == "pass"
    assert gate["value_seconds"] == pytest.approx(2.028) and gate["steps_measured"] == 30
    assert gate["report"]["synthetic_workload"] is False


@pytest.mark.parametrize("synthetic", [True, None])
def test_a_latency_report_of_a_synthetic_workload_is_not_evaluated(tmp_path, contract, synthetic):
    report = latency_report(IDENTITY, contract.version, synthetic_workload=synthetic)
    if synthetic is None:
        del report["synthetic_workload"]
    gate = latency(tmp_path, contract, report)
    assert gate["outcome"] == "not_evaluated" and "real agent runs" in gate["reason"]


@pytest.mark.parametrize(("steps", "outcome"), [(29, "inconclusive"), (30, "pass")])
def test_a_latency_report_needs_the_minimum_step_count(tmp_path, contract, steps, outcome):
    assert MIN_LATENCY_STEPS == 30
    report = latency_report(IDENTITY, contract.version, latencies=[2.0] * steps)
    gate = latency(tmp_path, contract, report)
    assert gate["outcome"] == outcome and gate["steps_measured"] == steps
    if outcome == "inconclusive":
        assert gate["reason"] == "29 steps measured, fewer than the gate's 30"


def test_a_latency_report_above_the_limit_fails(tmp_path, contract):
    slow = [16.0] * 30
    gate = latency(tmp_path, contract, latency_report(IDENTITY, contract.version, latencies=slow))
    assert gate["outcome"] == "fail" and "above the 15.0 s limit" in gate["reason"]


@pytest.mark.parametrize(
    ("options", "message"),
    [
        ({"never_visible": 1}, "never became visible"),
        ({"status": "failed"}, "is failed"),
        ({"serving_key_changed": True}, "changed during the run"),
        # A row with no terminal event seen, or a body the proxy could not read, can hide a step.
        ({"rows_without_terminal_sent": ["run/step"]}, "1 attribution row(s)"),
        ({"unparsed_bodies": 2}, "could not parse 2 body(ies)"),
    ],
)
def test_an_incomplete_latency_run_is_inconclusive(tmp_path, contract, options, message):
    gate = latency(tmp_path, contract, latency_report(IDENTITY, contract.version, **options))
    assert gate["outcome"] == "inconclusive" and message in gate["reason"]


@pytest.mark.parametrize(
    "states", [["ready_promoted"], ["ready_not_promoted", "ready_promoted"], []]
)
def test_the_run_must_have_seen_only_the_final_ready_state(tmp_path, contract, states):
    report = latency_report(IDENTITY, contract.version) | {"model_states_seen": states}
    gate = latency(tmp_path, contract, report)
    assert gate["outcome"] == "inconclusive" and "changed during the run" in gate["reason"]


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"model_states_seen": 5}, "model_states_seen is not a list"),
        ({"model_states_seen": "ready_not_promoted"}, "model_states_seen is not a list"),
        ({"model_states_seen": [1]}, "model_states_seen is not a list"),
        ({"serving_key_changed": "no"}, "serving_key_changed"),
        ({"steps_never_visible": {"count": False}}, "is not a count"),
        ({"steps_never_visible": {"count": "0"}}, "is not a count"),
        ({"steps_never_visible": {"count": -1}}, "is not a count"),
        ({"steps_never_visible": 0}, "is not a count"),
        ({"rows_without_terminal_sent": None}, "rows_without_terminal_sent is not a list"),
        ({"rows_without_terminal_sent": [1]}, "rows_without_terminal_sent is not a list"),
        ({"proxy": None}, "unparsed_bodies None is not a count"),
        ({"proxy": {"unparsed_bodies": True}}, "unparsed_bodies True is not a count"),
        ({"proxy": {"unparsed_bodies": -1}}, "unparsed_bodies -1 is not a count"),
    ],
)
def test_a_malformed_latency_run_record_is_not_evaluated(tmp_path, contract, change, message):
    gate = latency(tmp_path, contract, latency_report(IDENTITY, contract.version) | change)
    assert gate["outcome"] == "not_evaluated" and message in gate["reason"]


@pytest.mark.parametrize("status", [None, 1, "", "  "])
def test_a_latency_report_without_a_run_status_is_not_evaluated(tmp_path, contract, status):
    report = latency_report(IDENTITY, contract.version, status=None)
    if status is not None:
        report["status"] = status
    gate = latency(tmp_path, contract, report)
    assert gate["outcome"] == "not_evaluated"
    assert "does not record whether the run completed" in gate["reason"]
    assert gate["report"]["status"] == status


def test_no_latency_report_is_not_evaluated(contract):
    gate = latency_gate(contract, None, IDENTITY)
    assert gate["outcome"] == "not_evaluated" and "No attribution-latency report" in gate["reason"]


def test_a_missing_latency_report_is_not_evaluated(tmp_path, contract):
    evidence = LatencyEvidence(tmp_path / "absent.json", "e" * 64)
    gate = latency_gate(contract, evidence, IDENTITY)
    assert gate["outcome"] == "not_evaluated" and "regular file" in gate["reason"]


def test_a_latency_report_with_another_hash_is_not_evaluated(tmp_path, contract):
    report = latency_report(IDENTITY, contract.version)
    gate = latency(tmp_path, contract, report, sha256="e" * 64)
    assert gate["outcome"] == "not_evaluated" and "not the declared" in gate["reason"]


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"classifier_sha256": "f" * 64}, "classifier_sha256 differ"),
        ({"calibration_version": "calibration-v1+other"}, "calibration_version differ"),
        ({"training_version": "training-v9+other"}, "training_version differ"),
    ],
)
def test_a_latency_report_of_another_model_pair_is_not_evaluated(
    tmp_path, contract, change, message
):
    report = latency_report(IDENTITY | change, contract.version)
    gate = latency(tmp_path, contract, report)
    assert gate["outcome"] == "not_evaluated" and message in gate["reason"]


@pytest.mark.parametrize("missing", [None, "", "  ", 7])
def test_an_unnamed_expected_identity_value_never_matches(tmp_path, contract, missing):
    # The report omits regressor_sha256, so a missing expected value would compare equal to it.
    served = {key: value for key, value in IDENTITY.items() if key != "regressor_sha256"}
    report = latency_report(served, contract.version)
    expected = IDENTITY | {"regressor_sha256": missing}
    gate = latency(tmp_path, contract, report, expected=expected)
    assert gate["outcome"] == "not_evaluated"
    assert "the evaluated pair has no regressor_sha256" in gate["reason"]


def test_an_empty_expected_identity_never_matches(tmp_path, contract):
    gate = latency(tmp_path, contract, latency_report(IDENTITY, contract.version), expected={})
    assert gate["outcome"] == "not_evaluated" and "has no identity" in gate["reason"]


@pytest.mark.parametrize(
    ("report", "message"),
    [
        (lambda version: latency_report(IDENTITY, "eval-contract-v0"), "does not name"),
        (lambda version: latency_report(IDENTITY, version, limit=30.0), "is not the contract's"),
        (
            lambda version: latency_report(IDENTITY, version) | {"report_version": "v0"},
            "report_version",
        ),
        (
            lambda version: latency_report(IDENTITY, version, state="not_configured"),
            "no model was serving",
        ),
        (
            lambda version: (
                latency_report(IDENTITY, version) | {"client_latency_seconds": {"p95": 1.0}}
            ),
            "recorded p95",
        ),
        (lambda version: latency_report(IDENTITY, version) | {"steps": 21}, "every declared step"),
    ],
)
def test_a_latency_report_of_another_identity_or_inconsistent_is_not_evaluated(
    tmp_path, contract, report, message
):
    gate = latency(tmp_path, contract, report(contract.version))
    assert gate["outcome"] == "not_evaluated" and message in gate["reason"]


def test_a_latency_report_with_nan_is_not_evaluated(tmp_path, contract):
    path = tmp_path / "latency.json"
    report = latency_report(IDENTITY, contract.version, latencies=[2.5] + [2.0] * 19)
    text = json.dumps(report).replace(
        '"client_latency_seconds": 2.5}', '"client_latency_seconds": NaN}'
    )
    path.write_text(text)
    gate = latency_gate(contract, LatencyEvidence(path, sha256_of(path)), IDENTITY)
    assert gate["outcome"] == "not_evaluated" and "no finite" in gate["reason"]


def test_the_worker_report_format_matches_what_the_gate_reads(contract):
    worker = pytest.importorskip("agentwatch_worker.attribution_latency")
    assert worker.REPORT_VERSION == LATENCY_REPORT_VERSION
    limit = worker.load_latency_limit()
    assert limit.contract_version == contract.version
    assert limit.p95_seconds == contract.max_attribution_latency_p95_seconds
    named = LIMIT_SOURCE_CONTRACT.search(limit.source)
    assert named is not None and named.group(1) == contract.version
    values = [0.5, 3.0, 1.0, 2.5, 9.0, 0.1, 4.0]
    assert worker.nearest_rank(sorted(values), 95) == nearest_rank(sorted(values), 95)


def test_the_committed_synthetic_pair_latency_reports_never_count(contract):
    """docs/attribution-latency holds real tool output for the synthetic test pair on a synthetic
    workload (2026-11-18, eval-contract-v3); it counts for no pair, not even its own."""
    v3 = replace(contract, version="eval-contract-v3")
    path = REPOSITORY / "docs" / "attribution-latency" / "2026-11-18-run-A.json"
    served = json.loads(path.read_text())["model_status"]["identity"]
    pair = {key: served[key] for key in IDENTITY}
    gate = latency_gate(v3, LatencyEvidence(path, sha256_of(path)), pair)
    assert gate["outcome"] == "not_evaluated" and "real agent runs" in gate["reason"]
    other = latency_gate(v3, LatencyEvidence(path, sha256_of(path)), IDENTITY)
    assert other["outcome"] == "not_evaluated"


def test_the_overhead_threshold_comes_from_the_contract(tmp_path, contract):
    stricter = replace(contract, max_median_wall_time_increase=0.02)
    path = write_json(tmp_path / "v" / "overhead-verdict.json", verdict_document())
    declaration = write_declaration(
        tmp_path / "d.toml", [entry_for(path)], evaluation_contract=contract.version
    )
    gate = overhead_gate(stricter, load_overhead_selection(declaration), [path])
    assert gate["outcome"] == "not_evaluated" and "budget of 0.05" in gate["reason"]
    assert OPT_CONTRACT[0] in gate["verdicts"][0]["contract"]["version"]
