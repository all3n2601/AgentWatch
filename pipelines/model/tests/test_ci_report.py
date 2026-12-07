"""The CI verdict and Slack message, from synthetic registration records (no MLflow, no network)."""

import json

import pytest
from agentwatch_model.ci_report import (
    CANDIDATE_PACKAGE,
    CHAMPION_PACKAGE,
    ChampionRead,
    ReportError,
    champion_decision,
    decide_champion,
    main,
    message,
    read_champion_record,
    stage,
    stage_upload,
    verdict,
)

IDENTITY = "ab12cd34ef56" + "0" * 52
OTHER_IDENTITY = "99aa88bb77cc" + "1" * 52
DATASET = "steps-v1.7+53429e1e159d"
SPLIT = "13b2d6c3" + "0" * 56
RUN_URL = "https://github.com/example/repo/actions/runs/1"
PROMOTE = (True, "no champion exists yet")  # what stage passes for an eligible model
KEEP = (False, "its test macro F1 is below the champion's")


def registration(**model):
    """A synthetic registration.json; eligible unless the overrides say otherwise."""
    base = {
        "identity_sha256": IDENTITY,
        "training_version": "training-v3+71c4dd58",
        "calibration_version": "calibration-v1+08119e78",
        "macro_f1": 0.79,
        "failed_gates": [],
        "bias_test_outcome": "pass",
        "blocks_promotion": False,
        "eligible": True,
        "ineligible_because": [],
    }
    return {
        "model_name": "agentwatch-attribution",
        "model": base | model,
        "tags": tags(IDENTITY, base["macro_f1"]),
    }


def tags(identity=IDENTITY, macro_f1=0.79, *, dataset=DATASET, split=SPLIT):
    """The registry tags a registration record keeps (macro_f1 is stored as repr text)."""
    return {
        "dataset_version": dataset,
        "split_sha256": split,
        "macro_f1": repr(macro_f1),
        "identity_sha256": identity,
    }


def tagged(identity=IDENTITY, macro_f1=0.79, **kwargs):
    return {"tags": tags(identity, macro_f1, **kwargs)}


def blocked(reasons=("it blocks promotion (a contract gate did not pass)",), **model):
    return registration(eligible=False, ineligible_because=list(reasons), **model)


def test_eligible_model_goes_to_both_packages():
    decision = verdict(registration(), PROMOTE)

    assert decision["packages"] == [CANDIDATE_PACKAGE, CHAMPION_PACKAGE]
    assert decision["package_version"] == "m-ab12cd34ef56"


def test_ineligible_model_goes_only_to_the_candidate_package():
    decision = verdict(blocked(blocks_promotion=True, bias_test_outcome="fail"), PROMOTE)

    assert decision["packages"] == [CANDIDATE_PACKAGE]
    assert decision["eligible"] is False


@pytest.mark.parametrize(
    "override",
    [
        {"identity_sha256": "short"},
        {"identity_sha256": "AB12CD34EF56" + "0" * 52},
        {"eligible": "yes"},
        {"eligible": True, "ineligible_because": ["x"]},
        {"eligible": False, "ineligible_because": []},
        {"macro_f1": 1},
        {"failed_gates": "none"},
        {"blocks_promotion": None},
    ],
)
def test_malformed_model_record_is_refused(override):
    with pytest.raises(ReportError):
        verdict(registration(**override), PROMOTE)


def test_record_without_a_model_is_refused():
    with pytest.raises(ReportError, match="'model' must be an object"):
        verdict({"model_name": "agentwatch-attribution"}, PROMOTE)


def lay_out_outputs(root, *, classifier=True, ineligible=False):
    for folder, names in (
        ("candidates", ("classifier.txt", "regressor.txt", "report.json")),
        ("calibration", ("calibration.json", "report.json")),
    ):
        (root / folder).mkdir(parents=True)
        for name in names:
            if name == "classifier.txt" and not classifier:
                continue
            (root / folder / name).write_text(f"{folder}/{name}")
    (root / "registry").mkdir()
    record = root / "registry" / "registration.json"
    record.write_text(json.dumps(blocked() if ineligible else registration()))
    return record


def test_stage_copies_model_files_by_folder(tmp_path):
    record = lay_out_outputs(tmp_path / "outputs")

    stage_upload(tmp_path / "outputs", record, tmp_path / "upload")

    assert (tmp_path / "upload" / "candidates" / "classifier.txt").read_text() == (
        "candidates/classifier.txt"
    )
    assert (tmp_path / "upload" / "calibration" / "report.json").read_text() == (
        "calibration/report.json"
    )
    assert not (tmp_path / "upload" / "candidates" / "preprocessing.json").exists()
    assert (tmp_path / "upload" / "registration.json").is_file()


def test_stage_refuses_a_model_without_its_classifier(tmp_path):
    record = lay_out_outputs(tmp_path / "outputs", classifier=False)

    with pytest.raises(ReportError, match="classifier.txt is missing"):
        stage_upload(tmp_path / "outputs", record, tmp_path / "upload")


def write_reference(root):
    (root / "reference").mkdir()
    (root / "reference" / "reference-stats.json").write_text('{"features": {}}')


def test_reference_is_staged_when_present(tmp_path):
    lay_out_outputs(tmp_path / "outputs")
    write_reference(tmp_path / "outputs")

    decision = stage(tmp_path / "outputs", tmp_path / "ci", ChampionRead.NONE)

    staged = tmp_path / "ci" / "upload-reference" / "reference-stats.json"
    assert decision["reference_staged"] is True
    assert staged.read_text() == '{"features": {}}'
    assert json.loads((tmp_path / "ci" / "verdict.json").read_text())["reference_staged"] is True


def test_missing_reference_is_not_an_error(tmp_path):
    lay_out_outputs(tmp_path / "outputs")

    decision = stage(tmp_path / "outputs", tmp_path / "ci", ChampionRead.NONE)

    assert decision["reference_staged"] is False
    assert not (tmp_path / "ci" / "upload-reference").exists()
    assert (tmp_path / "ci" / "upload" / "candidates" / "classifier.txt").is_file()


def test_reference_never_enters_the_model_upload(tmp_path):
    lay_out_outputs(tmp_path / "outputs")
    write_reference(tmp_path / "outputs")

    stage(tmp_path / "outputs", tmp_path / "ci", ChampionRead.NONE)

    model_files = sorted(
        path.relative_to(tmp_path / "ci" / "upload").as_posix()
        for path in (tmp_path / "ci" / "upload").rglob("*")
        if path.is_file()
    )
    assert "reference-stats.json" not in " ".join(model_files)
    assert model_files == [
        "calibration/calibration.json",
        "calibration/report.json",
        "candidates/classifier.txt",
        "candidates/regressor.txt",
        "candidates/report.json",
        "registration.json",
    ]


def test_message_reports_an_eligible_model_that_was_pushed():
    text = message(verdict(registration(), PROMOTE), "pushed", RUN_URL)

    assert text.startswith(":white_check_mark:")
    assert "attribution-candidate, attribution-champion as m-ab12cd34ef56" in text
    assert "Failed gates: none" in text
    assert RUN_URL in text


def test_message_lists_why_a_model_is_not_eligible():
    decision = verdict(
        blocked(
            ("failed gate(s): macro_f1", "the bias check fails on test"),
            failed_gates=["macro_f1"],
            bias_test_outcome="fail",
        ),
        PROMOTE,
    )

    text = message(decision, "pushed", RUN_URL)

    assert text.startswith(":warning:")
    assert "Failed gates: macro_f1" in text
    assert "Bias check on test: fail" in text
    assert "• Not eligible: the bias check fails on test" in text
    assert "attribution-champion" not in text


def test_message_says_when_the_push_failed_or_was_skipped():
    decision = verdict(registration(), PROMOTE)

    assert message(decision, "failed", RUN_URL).startswith(":x:")
    assert "did not complete" in message(decision, "failed", RUN_URL)
    assert "not pushed" in message(decision, "skipped", RUN_URL)


def test_message_reports_missing_bias_result_as_unavailable():
    text = message(verdict(registration(bias_test_outcome=None), PROMOTE), "skipped", RUN_URL)

    assert "Bias check on test: unavailable" in text


def test_message_escapes_slack_markup():
    text = message(verdict(blocked(("<!channel> & more",)), PROMOTE), "skipped", RUN_URL)

    assert "&lt;!channel&gt; &amp; more" in text
    assert "<!channel>" not in text


def test_message_rejects_an_unknown_push_status():
    with pytest.raises(ReportError, match="push status"):
        message(verdict(registration(), PROMOTE), "maybe", RUN_URL)


def test_cli_stages_then_writes_the_slack_payload(tmp_path, capsys):
    lay_out_outputs(tmp_path / "outputs")
    output = tmp_path / "ci"

    stage_arguments = ["stage", "--root", str(tmp_path / "outputs"), "--output", str(output)]
    assert main([*stage_arguments, "--no-champion"]) == 0
    printed = capsys.readouterr().out.splitlines()
    assert printed == [
        "package_version=m-ab12cd34ef56",
        "eligible=true",
        "packages=attribution-candidate attribution-champion",
        "reference_staged=false",
    ]

    arguments = ["message", "--output", str(output), "--push-status", "pushed"]
    assert main([*arguments, "--run-url", RUN_URL]) == 0
    payload = json.loads((output / "slack.json").read_text())
    assert payload["text"].startswith(":white_check_mark:")


def test_cli_stage_fails_without_a_registration_record(tmp_path, capsys):
    arguments = ["stage", "--root", str(tmp_path), "--output", str(tmp_path / "ci")]
    assert main([*arguments, "--no-champion"]) != 0
    assert "registration record" in capsys.readouterr().err


def test_cli_message_refuses_a_verdict_that_lost_its_fields(tmp_path, capsys):
    (tmp_path / "verdict.json").write_text(json.dumps({"eligible": True}))

    code = main(
        ["message", "--output", str(tmp_path), "--push-status", "pushed", "--run-url", RUN_URL]
    )

    assert code != 0
    assert "verdict.json" in capsys.readouterr().err


# --- champion_decision: a new model replaces the champion only if it is comparable and not worse


def decide(new, current, *, drop=0.0):
    return champion_decision(new, current, max_macro_f1_drop=drop)


def test_no_champion_yet_promotes():
    assert decide(tagged(), None) == (True, "no champion exists yet")


def test_a_better_model_on_the_same_evidence_promotes():
    promoted, reason = decide(tagged(OTHER_IDENTITY, 0.80), tagged(IDENTITY, 0.79))

    assert promoted is True
    assert "0.8" in reason and "0.79" in reason


def test_equal_macro_f1_promotes_because_registry_v2_says_at_least_as_good():
    assert decide(tagged(OTHER_IDENTITY, 0.79), tagged(IDENTITY, 0.79))[0] is True


def test_a_worse_model_keeps_the_champion_and_the_reason_has_both_values():
    promoted, reason = decide(tagged(OTHER_IDENTITY, 0.79 - 1e-9), tagged(IDENTITY, 0.79))

    assert promoted is False
    assert "macro F1" in reason and "0.78999999" in reason and "0.79" in reason


def test_the_drop_allowance_is_inclusive_at_its_boundary_and_no_further():
    current = tagged(IDENTITY, 0.5)

    assert decide(tagged(OTHER_IDENTITY, 0.5 - 0.05), current, drop=0.05)[0] is True
    assert decide(tagged(OTHER_IDENTITY, 0.5 - 0.05 - 1e-9), current, drop=0.05)[0] is False


def test_a_different_dataset_is_not_comparable_even_if_the_score_is_higher():
    promoted, reason = decide(
        tagged(OTHER_IDENTITY, 0.99, dataset="steps-v1.4+aaaaaaaaaaaa"), tagged(IDENTITY, 0.5)
    )

    assert promoted is False
    assert "dataset_version" in reason
    assert "steps-v1.4+aaaaaaaaaaaa" in reason and DATASET in reason


def test_a_different_split_is_not_comparable_even_if_the_score_is_higher():
    other_split = "f" * 64

    promoted, reason = decide(
        tagged(OTHER_IDENTITY, 0.99, split=other_split), tagged(IDENTITY, 0.5)
    )

    assert promoted is False
    assert "split_sha256" in reason and other_split in reason and SPLIT in reason


def test_the_champions_own_identity_is_already_the_champion():
    assert decide(tagged(IDENTITY, 0.79), tagged(IDENTITY, 0.79)) == (False, "already the champion")


@pytest.mark.parametrize("which", ["new", "current"])
@pytest.mark.parametrize(
    "broken",
    [
        {},
        {"tags": None},
        {"tags": {}},
        {"tags": tags() | {"dataset_version": ""}},
        {"tags": tags() | {"split_sha256": 7}},
        {"tags": {k: v for k, v in tags().items() if k != "macro_f1"}},
        {"tags": {k: v for k, v in tags().items() if k != "identity_sha256"}},
        {"tags": tags() | {"macro_f1": "not a number"}},
        {"tags": tags() | {"macro_f1": "nan"}},
        {"tags": tags() | {"macro_f1": "inf"}},
        {"tags": tags() | {"macro_f1": "-inf"}},
        {"tags": tags() | {"macro_f1": 0.8}},  # a float, not the text the registry stores
    ],
)
def test_an_unreadable_registration_never_promotes(which, broken):
    good = tagged(OTHER_IDENTITY, 0.99)
    new, current = (broken, tagged(IDENTITY, 0.5)) if which == "new" else (good, broken)

    promoted, reason = decide(new, current)

    assert promoted is False
    assert reason


def test_decide_does_not_mutate_its_inputs():
    new, current = tagged(OTHER_IDENTITY, 0.8), tagged(IDENTITY, 0.7)
    before = json.dumps([new, current])

    decide(new, current)

    assert json.dumps([new, current]) == before


# --- verdict: the champion package follows eligibility AND the champion decision


def test_an_eligible_model_the_champion_gate_refuses_goes_only_to_the_candidate_package():
    decision = verdict(registration(), KEEP)

    assert decision["eligible"] is True
    assert decision["champion_decision"] is False
    assert decision["champion_reason"] == KEEP[1]
    assert decision["packages"] == [CANDIDATE_PACKAGE]


def test_an_ineligible_model_is_not_promoted_whatever_the_champion_gate_says():
    decision = verdict(blocked(), PROMOTE)

    assert decision["champion_decision"] is False
    assert "not eligible" in decision["champion_reason"]
    assert decision["packages"] == [CANDIDATE_PACKAGE]


def test_a_promoted_model_records_the_decision_and_goes_to_both_packages():
    decision = verdict(registration(), PROMOTE)

    assert decision["champion_decision"] is True
    assert decision["champion_reason"] == "no champion exists yet"
    assert decision["packages"] == [CANDIDATE_PACKAGE, CHAMPION_PACKAGE]


# --- message


def test_message_says_plainly_that_an_eligible_model_kept_the_current_champion():
    decision = verdict(registration(), (False, "dataset_version differs: <a> vs b & c"))

    text = message(decision, "pushed", RUN_URL)

    assert not text.startswith(":white_check_mark:")
    assert "eligible but was not promoted" in text.splitlines()[0]
    assert "Kept the current champion: dataset_version differs: &lt;a&gt; vs b &amp; c" in text
    assert "pushed to attribution-candidate as m-ab12cd34ef56" in text
    assert "attribution-champion" not in text


def test_message_for_a_promoted_model_names_the_reason():
    text = message(verdict(registration(), PROMOTE), "pushed", RUN_URL)

    assert "Champion: promoted (no champion exists yet)" in text


@pytest.mark.parametrize("push_status", ["skipped", "failed"])
def test_message_does_not_claim_a_promotion_the_push_did_not_make(push_status):
    text = message(verdict(registration(), PROMOTE), push_status, RUN_URL)

    assert "Champion: would be promoted (no champion exists yet)" in text
    assert "Champion: promoted" not in text


# --- the stage CLI: exactly one of --current-champion PATH, --no-champion, --champion-unknown,
# --champion-not-read


def stage_output(tmp_path, *champion):
    lay_out_outputs(tmp_path / "outputs")
    output = tmp_path / "ci"
    code = main(["stage", "--root", str(tmp_path / "outputs"), "--output", str(output), *champion])
    return code, output


def read_verdict(output):
    return json.loads((output / "verdict.json").read_text())


def write_champion(tmp_path, document):
    path = tmp_path / "champion" / "registration.json"
    path.parent.mkdir()
    path.write_text(json.dumps(document))
    return path


def test_cli_requires_exactly_one_champion_state(tmp_path):
    lay_out_outputs(tmp_path / "outputs")
    base = ["stage", "--root", str(tmp_path / "outputs"), "--output", str(tmp_path / "ci")]
    champion = write_champion(tmp_path, tagged())

    for extra in (
        [],
        ["--no-champion", "--champion-unknown"],
        ["--no-champion", "--current-champion", str(champion)],
        ["--champion-unknown", "--current-champion", str(champion)],
        ["--champion-not-read", "--champion-unknown"],
        ["--champion-not-read", "--no-champion"],
        ["--champion-not-read", "--current-champion", str(champion)],
    ):
        with pytest.raises(SystemExit) as exit_info:
            main([*base, *extra])
        assert exit_info.value.code == 2
    assert not (tmp_path / "ci").exists()


def test_cli_no_champion_promotes(tmp_path, capsys):
    code, output = stage_output(tmp_path, "--no-champion")

    assert code == 0
    assert "packages=attribution-candidate attribution-champion" in capsys.readouterr().out
    decision = read_verdict(output)
    assert decision["champion_decision"] is True
    assert decision["champion_reason"] == "no champion exists yet"
    assert decision["packages"] == [CANDIDATE_PACKAGE, CHAMPION_PACKAGE]


def test_cli_champion_unknown_never_pushes_the_champion_package(tmp_path, capsys):
    code, output = stage_output(tmp_path, "--champion-unknown")

    assert code == 0
    assert "packages=attribution-candidate\n" in capsys.readouterr().out
    decision = read_verdict(output)
    assert decision["champion_decision"] is False
    assert "could not be read" in decision["champion_reason"]
    assert decision["packages"] == [CANDIDATE_PACKAGE]


def test_cli_a_better_current_champion_is_kept_and_slack_says_so(tmp_path, capsys):
    champion = write_champion(tmp_path, tagged(OTHER_IDENTITY, 0.95))

    code, output = stage_output(tmp_path, "--current-champion", str(champion))

    assert code == 0
    assert "packages=attribution-candidate\n" in capsys.readouterr().out
    decision = read_verdict(output)
    assert decision["champion_decision"] is False
    assert "macro F1" in decision["champion_reason"]
    arguments = ["message", "--output", str(output), "--push-status", "pushed"]
    assert main([*arguments, "--run-url", RUN_URL]) == 0
    text = json.loads((output / "slack.json").read_text())["text"]
    assert "eligible but was not promoted" in text
    assert "Kept the current champion" in text


def test_cli_a_worse_current_champion_is_replaced(tmp_path, capsys):
    champion = write_champion(tmp_path, tagged(OTHER_IDENTITY, 0.5))

    code, output = stage_output(tmp_path, "--current-champion", str(champion))

    assert code == 0
    assert "packages=attribution-candidate attribution-champion" in capsys.readouterr().out
    assert read_verdict(output)["champion_decision"] is True


def test_cli_a_current_champion_from_another_dataset_is_kept(tmp_path, capsys):
    champion = write_champion(
        tmp_path, tagged(OTHER_IDENTITY, 0.1, dataset="steps-v1.4+bbbbbbbbbbbb")
    )

    code, output = stage_output(tmp_path, "--current-champion", str(champion))

    assert code == 0
    assert "packages=attribution-candidate\n" in capsys.readouterr().out
    assert "dataset_version" in read_verdict(output)["champion_reason"]


@pytest.mark.parametrize("content", ["not json", "[]", '{"tags": {}}'])
def test_cli_an_unreadable_current_champion_never_promotes_but_still_stages(
    tmp_path, capsys, content
):
    path = tmp_path / "registration.json"
    path.write_text(content)

    code, output = stage_output(tmp_path, "--current-champion", str(path))

    assert code == 0
    assert "packages=attribution-candidate\n" in capsys.readouterr().out
    assert read_verdict(output)["champion_decision"] is False
    assert (output / "upload" / "candidates" / "classifier.txt").is_file()


def test_cli_an_undecodable_current_champion_never_promotes_but_still_stages(tmp_path, capsys):
    path = tmp_path / "registration.json"
    path.write_bytes(b'{"tags": "\xff\xfe"}')

    code, output = stage_output(tmp_path, "--current-champion", str(path))

    assert code == 0
    assert "packages=attribution-candidate\n" in capsys.readouterr().out
    decision = read_verdict(output)
    assert decision["champion_decision"] is False
    assert "could not be read" in decision["champion_reason"]


def test_cli_a_symbolic_link_as_the_current_champion_never_promotes(tmp_path, capsys):
    target = tmp_path / "real.json"
    target.write_text(json.dumps(tagged(OTHER_IDENTITY, 0.1)))
    link = tmp_path / "registration.json"
    link.symlink_to(target)

    code, output = stage_output(tmp_path, "--current-champion", str(link))

    assert code == 0
    assert "packages=attribution-candidate\n" in capsys.readouterr().out
    assert "symbolic link" in read_verdict(output)["champion_reason"]


def test_cli_an_oversized_current_champion_never_promotes(tmp_path, capsys):
    path = tmp_path / "registration.json"
    path.write_text(" " * 1_000_001)

    code, output = stage_output(tmp_path, "--current-champion", str(path))

    assert code == 0
    assert "packages=attribution-candidate\n" in capsys.readouterr().out
    assert "larger than 1000000 bytes" in read_verdict(output)["champion_reason"]


def test_a_champion_record_at_the_size_limit_is_read(tmp_path):
    path = tmp_path / "registration.json"
    body = json.dumps(tagged())
    path.write_text(body + " " * (1_000_000 - len(body)))

    assert read_champion_record(path) == tagged()


def test_a_found_champion_without_a_path_is_a_programming_error():
    with pytest.raises(ReportError, match="needs the path"):
        decide_champion(registration(), ChampionRead.FOUND, None)


def test_cli_a_missing_current_champion_file_never_promotes(tmp_path, capsys):
    code, output = stage_output(tmp_path, "--current-champion", str(tmp_path / "absent.json"))

    assert code == 0
    assert "packages=attribution-candidate\n" in capsys.readouterr().out
    assert read_verdict(output)["champion_decision"] is False


def test_cli_champion_not_read_never_pushes_the_champion_and_says_no_decision_was_made(
    tmp_path, capsys
):
    code, output = stage_output(tmp_path, "--champion-not-read")

    assert code == 0
    assert "packages=attribution-candidate\n" in capsys.readouterr().out
    decision = read_verdict(output)
    assert decision["champion_decision"] is False
    assert decision["champion_reason"] == (
        "the registry was not read (no push configured), so no champion decision was made"
    )
    assert "could not be read" not in decision["champion_reason"]


def test_an_ineligible_model_does_not_need_a_readable_champion(tmp_path):
    lay_out_outputs(tmp_path / "outputs", ineligible=True)
    output = tmp_path / "ci"
    arguments = ["stage", "--root", str(tmp_path / "outputs"), "--output", str(output)]

    assert main([*arguments, "--champion-unknown"]) == 0
    assert "not eligible" in read_verdict(output)["champion_reason"]


def test_champion_read_names_the_four_states():
    assert {state.value for state in ChampionRead} == {"found", "none", "unknown", "not_read"}
