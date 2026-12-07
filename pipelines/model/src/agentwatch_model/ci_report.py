"""CI verdict for a model pipeline run: what to push to GCP Artifact Registry and what to tell Slack.

The workflow (.github/workflows/model.yaml) runs the model pipeline image, which registers the
evaluated model in MLflow and writes registration.json. This module reads that record and
decides, without any network access:

- `stage` writes verdict.json and a folder holding the model files for upload. Every evaluated
  model goes to the candidate package; an eligible one (registry.toml: no failed gate, no
  failed bias check on test, not blocking promotion) also goes to the champion package, but only
  if `champion_decision` agrees: the registry's current champion (read by the workflow, since
  MLflow's database does not outlive a CI run) was scored on the same dataset and split and is not
  better. The training reference for drift monitoring, when the run produced one, is staged separately as
  the attribution-reference package under the same version.
- `message` turns the verdict and the push outcome into the Slack payload, so a failed gate or
  bias check is reported rather than a quiet channel standing in for a clean run.

The package version is the model's identity hash, so a rerun of the same model names the same
version and the workflow skips an upload that already exists. The champion is the newest version
of the champion package (the rule deploy/model-deploy/decide.py uses), so a model that is not
promoted here is never what the deploy workflow serves, and a rollback is still choosing an
earlier version.
"""

import argparse
import json
import math
import shutil
import sys
from collections.abc import Mapping
from enum import Enum
from pathlib import Path

from agentwatch_data.files import json_text, write_atomic

from agentwatch_model.reference_stats import REFERENCE_FILE
from agentwatch_model.register_model import (
    CALIBRATION_FILES,
    CANDIDATE_FILES,
    RECORD,
    load_registry_config,
)
from agentwatch_model.rule_baseline import EXIT_ERROR

CANDIDATE_PACKAGE = "attribution-candidate"
CHAMPION_PACKAGE = "attribution-champion"
# The drift reference is its own package under the model's version, never a file of the model
# package, so the model package stays byte-identical and the reference is not part of its identity.
REFERENCE_PACKAGE = "attribution-reference"
IDENTITY_DIGITS = 12
VERDICT = "verdict.json"
SLACK_PAYLOAD = "slack.json"
UPLOAD_FOLDER = "upload"
REFERENCE_UPLOAD_FOLDER = "upload-reference"
REFERENCE_FOLDER = "reference"  # the pipeline's `make reference-stats` output, under the results
PUSH_STATUSES = ("pushed", "skipped", "failed")
# Slack reads <...> as links and mentions and & as an entity.
SLACK_ESCAPES = str.maketrans({"&": "&amp;", "<": "&lt;", ">": "&gt;"})


class ReportError(ValueError):
    """The registration record or a model file is missing or does not have the expected shape."""


class ChampionRead(Enum):
    """What the workflow learned about the registry's current champion before deciding."""

    FOUND = "found"  # its registration.json was downloaded: compare against it
    NONE = "none"  # the registry was read and holds no champion version
    UNKNOWN = "unknown"  # a read was attempted and failed: never promote on a guess
    NOT_READ = "not_read"  # no read was attempted (no push configured), so no decision was made


NO_CHAMPION_REASON = "no champion exists yet"
CHAMPION_UNKNOWN_REASON = (
    "the current champion could not be read from the registry, so the champion is kept"
)
CHAMPION_NOT_READ_REASON = (
    "the registry was not read (no push configured), so no champion decision was made"
)
NOT_ELIGIBLE_REASON = "the model is not eligible, so it is not compared with the champion"


# A downloaded champion record is untrusted input: bound its size and refuse a link.
MAX_CHAMPION_RECORD_BYTES = 1_000_000


def read_object(path: Path, what: str) -> dict:
    try:
        document = json.loads(path.read_text())
    except (OSError, ValueError) as error:  # ValueError: bad JSON or undecodable bytes
        raise ReportError(f"{what} {path} could not be read: {error}") from error
    if not isinstance(document, dict):
        raise ReportError(f"{what} {path} is not a JSON object")
    return document


def read_champion_record(path: Path) -> dict:
    """The downloaded champion registration: a regular file of bounded size, or ReportError."""
    what = "current champion registration"
    try:
        if path.is_symlink():
            raise ReportError(f"{what} {path} is a symbolic link")
        if path.stat().st_size > MAX_CHAMPION_RECORD_BYTES:
            raise ReportError(f"{what} {path} is larger than {MAX_CHAMPION_RECORD_BYTES} bytes")
    except OSError as error:
        raise ReportError(f"{what} {path} could not be read: {error}") from error
    return read_object(path, what)


def require(document: Mapping, key: str, kind: type, where: str):
    value = document.get(key)
    if type(value) is not kind:
        raise ReportError(f"{where}: {key!r} must be {kind.__name__}, got {value!r}")
    return value


def comparable_evidence(registration: Mapping, which: str) -> dict:
    """The tags that make two registrations comparable, or ReportError naming what is wrong.

    The registry stores every tag as text; macro F1 is its repr, so it must parse to a finite float.
    """
    tags = registration.get("tags")
    if not isinstance(tags, Mapping):
        raise ReportError(f"the {which} registration has no 'tags' object")
    evidence: dict = {}
    for key in ("dataset_version", "split_sha256", "identity_sha256", "macro_f1"):
        value = tags.get(key)
        if not isinstance(value, str) or not value:
            raise ReportError(f"the {which} registration's tag {key!r} is missing or not text")
        evidence[key] = value
    try:
        macro_f1 = float(evidence["macro_f1"])
    except ValueError as error:
        raise ReportError(
            f"the {which} registration's macro_f1 {evidence['macro_f1']!r} is not a number"
        ) from error
    if not math.isfinite(macro_f1):
        raise ReportError(
            f"the {which} registration's macro_f1 {evidence['macro_f1']!r} is not finite"
        )
    evidence["macro_f1"] = macro_f1
    return evidence


def champion_decision(
    registration: Mapping, current: Mapping | None, *, max_macro_f1_drop: float
) -> tuple[bool, str]:
    """Whether an eligible model may become the champion: registry-v2's rule, across CI runs.

    `current` is the registration record of the registry's champion, or None when none exists.
    The model replaces it only when it is a different model, was scored on the same dataset and
    split (otherwise the scores are not comparable), and its macro F1 is at least the champion's
    minus `max_macro_f1_drop`. Anything unreadable keeps the champion. Pure: no network.
    """
    if current is None:
        return True, NO_CHAMPION_REASON
    try:
        new = comparable_evidence(registration, "new model's")
        old = comparable_evidence(current, "current champion's")
    except ReportError as error:
        return False, f"{error}; the champion is kept"
    if new["identity_sha256"] == old["identity_sha256"]:
        return False, "already the champion"
    for key in ("dataset_version", "split_sha256"):
        if new[key] != old[key]:
            return False, (
                f"{key} differs, so the scores are not comparable: "
                f"new model {new[key]}, current champion {old[key]}"
            )
    floor = old["macro_f1"] - max_macro_f1_drop
    if new["macro_f1"] < floor:
        return False, (
            f"test macro F1 {new['macro_f1']!r} is below the current champion's "
            f"{old['macro_f1']!r} (allowed drop {max_macro_f1_drop!r})"
        )
    return True, (
        f"test macro F1 {new['macro_f1']!r} is at least the current champion's "
        f"{old['macro_f1']!r} (allowed drop {max_macro_f1_drop!r}) on the same dataset and split"
    )


def verdict(registration: Mapping, champion: tuple[bool, str]) -> dict:
    """The push decision for one registered model, from registration.json's contents.

    `champion` is champion_decision's answer; it only matters for an eligible model.
    """
    model = registration.get("model")
    if not isinstance(model, dict):
        raise ReportError(f"{RECORD}: 'model' must be an object")
    identity = require(model, "identity_sha256", str, f"{RECORD} model")
    if len(identity) < IDENTITY_DIGITS or any(c not in "0123456789abcdef" for c in identity):
        raise ReportError(f"{RECORD} model: 'identity_sha256' is not a lowercase hex digest")
    eligible = require(model, "eligible", bool, f"{RECORD} model")
    reasons = model.get("ineligible_because")
    if not isinstance(reasons, list) or not all(isinstance(reason, str) for reason in reasons):
        raise ReportError(f"{RECORD} model: 'ineligible_because' must be a list of strings")
    if eligible == bool(reasons):
        raise ReportError(f"{RECORD} model: eligible={eligible} contradicts its reasons {reasons}")
    macro_f1 = model.get("macro_f1")
    if type(macro_f1) is not float:
        raise ReportError(f"{RECORD} model: 'macro_f1' must be a float, got {macro_f1!r}")
    failed_gates = model.get("failed_gates")
    if not isinstance(failed_gates, list) or not all(isinstance(g, str) for g in failed_gates):
        raise ReportError(f"{RECORD} model: 'failed_gates' must be a list of strings")
    promote, champion_reason = champion if eligible else (False, NOT_ELIGIBLE_REASON)
    return {
        "model_name": require(registration, "model_name", str, RECORD),
        "package_version": f"m-{identity[:IDENTITY_DIGITS]}",
        "identity_sha256": identity,
        "training_version": require(model, "training_version", str, f"{RECORD} model"),
        "calibration_version": require(model, "calibration_version", str, f"{RECORD} model"),
        "macro_f1": macro_f1,
        "failed_gates": failed_gates,
        "bias_test_outcome": model.get("bias_test_outcome"),
        "blocks_promotion": require(model, "blocks_promotion", bool, f"{RECORD} model"),
        "eligible": eligible,
        "ineligible_because": reasons,
        "champion_decision": promote,
        "champion_reason": champion_reason,
        "packages": [CANDIDATE_PACKAGE, *([CHAMPION_PACKAGE] if promote else [])],
    }


def stage_upload(root: Path, registration_path: Path, destination: Path) -> None:
    """Copy the model files, calibration, reports and the registration record into destination."""
    destination.mkdir(parents=True, exist_ok=True)
    shutil.copy2(registration_path, destination / RECORD)
    for folder, names in (("candidates", CANDIDATE_FILES), ("calibration", CALIBRATION_FILES)):
        (destination / folder).mkdir(exist_ok=True)
        for name in names:
            source = root / folder / name
            if source.is_file():
                shutil.copy2(source, destination / folder / name)
    # A model without its classifier is not a registrable model, whatever the record says.
    if not (destination / "candidates" / "classifier.txt").is_file():
        raise ReportError(f"{root / 'candidates' / 'classifier.txt'} is missing; nothing to upload")


def stage_reference(root: Path, destination: Path) -> bool:
    """Copy the training reference into its own upload folder; False when the run has none.

    Runs from before the reference existed push the model package only, so absence is not an error.
    """
    source = root / REFERENCE_FOLDER / REFERENCE_FILE
    if not source.is_file():
        return False
    destination.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, destination / REFERENCE_FILE)
    return True


def slack_text(value: object) -> str:
    return str(value).translate(SLACK_ESCAPES)


def champion_lines(decision: Mapping, push_status: str) -> list[str]:
    """What happened to the champion, said plainly; nothing for a model that was not eligible.

    "Promoted" is claimed only when the push succeeded; otherwise the model merely would be.
    """
    if not decision["eligible"]:
        return []
    if decision["champion_decision"]:
        verb = "promoted" if push_status == "pushed" else "would be promoted"
        return [f"Champion: {verb} ({decision['champion_reason']})"]
    return [f"Kept the current champion: {decision['champion_reason']}"]


def message(decision: Mapping, push_status: str, run_url: str) -> str:
    """The Slack text: outcome first, then the gates, the bias result and where the model went."""
    if push_status not in PUSH_STATUSES:
        raise ReportError(f"push status must be one of {PUSH_STATUSES}, got {push_status!r}")
    if push_status == "failed":
        heading = ":x: AgentWatch model pipeline finished, but the registry push failed"
    elif decision["eligible"] and not decision["champion_decision"]:
        heading = (
            ":information_source: AgentWatch model pipeline finished: "
            "model is eligible but was not promoted"
        )
    elif decision["eligible"]:
        heading = ":white_check_mark: AgentWatch model pipeline finished: model is eligible"
    else:
        heading = ":warning: AgentWatch model pipeline finished: model is not eligible"
    where = {
        "pushed": f"pushed to {', '.join(decision['packages'])} as {decision['package_version']}",
        "skipped": "not pushed (GCP registry not configured, or this run is not on main)",
        "failed": f"push to {', '.join(decision['packages'])} did not complete",
    }[push_status]
    lines = [
        heading,
        (
            f"Model: {decision['training_version']} with {decision['calibration_version']}, "
            f"test macro F1 {decision['macro_f1']:.4f}"
        ),
        f"Failed gates: {', '.join(decision['failed_gates']) or 'none'}",
        f"Bias check on test: {decision['bias_test_outcome'] or 'unavailable'}",
        f"Registry: {where}",
        *(f"• Not eligible: {reason}" for reason in decision["ineligible_because"]),
        *champion_lines(decision, push_status),
        f"Run: {run_url}",
    ]
    return "\n".join(slack_text(line) for line in lines)


def decide_champion(
    registration: Mapping, read: ChampionRead, current_path: Path | None
) -> tuple[bool, str]:
    """champion_decision for what the workflow learned about the registry's champion."""
    if read is ChampionRead.NONE:
        current = None
    elif read is ChampionRead.UNKNOWN:
        return False, CHAMPION_UNKNOWN_REASON
    elif read is ChampionRead.NOT_READ:
        return False, CHAMPION_NOT_READ_REASON
    else:
        if current_path is None:
            raise ReportError("a found champion needs the path of its registration record")
        try:
            current = read_champion_record(current_path)
        except ReportError as error:
            # An unreadable record means the champion is unknown, not absent: keep it, still stage.
            return False, f"{error}; the champion is kept"
    max_drop = load_registry_config().max_macro_f1_drop
    return champion_decision(registration, current, max_macro_f1_drop=max_drop)


def stage(root: Path, output: Path, read: ChampionRead, current_path: Path | None = None) -> dict:
    registration_path = root / "registry" / RECORD
    registration = read_object(registration_path, "registration record")
    decision = verdict(registration, decide_champion(registration, read, current_path))
    stage_upload(root, registration_path, output / UPLOAD_FOLDER)
    decision["reference_staged"] = stage_reference(root, output / REFERENCE_UPLOAD_FOLDER)
    write_atomic(output / VERDICT, json_text(decision))
    return decision


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Decide the registry push and Slack message.")
    commands = parser.add_subparsers(dest="command", required=True)
    staging = commands.add_parser("stage", help="write the verdict and the upload folder")
    staging.add_argument("--root", type=Path, required=True, help="model pipeline outputs folder")
    staging.add_argument("--output", type=Path, required=True)
    champion = staging.add_mutually_exclusive_group(required=True)
    champion.add_argument(
        "--current-champion",
        type=Path,
        help="registration.json of the registry's current champion version",
    )
    champion.add_argument(
        "--no-champion",
        action="store_true",
        help="the registry was read and holds no champion version",
    )
    champion.add_argument(
        "--champion-unknown",
        action="store_true",
        help="reading the registry was attempted and failed; the champion package is not pushed",
    )
    champion.add_argument(
        "--champion-not-read",
        action="store_true",
        help="no read was attempted (no push configured); the champion package is not pushed",
    )
    notify = commands.add_parser("message", help="write the Slack payload from the verdict")
    notify.add_argument("--output", type=Path, required=True, help="folder holding verdict.json")
    notify.add_argument("--push-status", choices=PUSH_STATUSES, required=True)
    notify.add_argument("--run-url", required=True)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        if args.command == "stage":
            if args.current_champion is not None:
                read = ChampionRead.FOUND
            elif args.no_champion:
                read = ChampionRead.NONE
            elif args.champion_unknown:
                read = ChampionRead.UNKNOWN
            else:
                read = ChampionRead.NOT_READ
            decision = stage(args.root, args.output, read, args.current_champion)
            # key=value lines, appended to $GITHUB_OUTPUT by the workflow
            print(f"package_version={decision['package_version']}")
            print(f"eligible={str(decision['eligible']).lower()}")
            print(f"packages={' '.join(decision['packages'])}")
            print(f"reference_staged={str(decision['reference_staged']).lower()}")
        else:
            decision = read_object(args.output / VERDICT, "verdict")
            text = message(verdict_from_file(decision), args.push_status, args.run_url)
            write_atomic(args.output / SLACK_PAYLOAD, json_text({"text": text}))
    except ReportError as error:
        print(f"CI report error: {error}", file=sys.stderr)
        return EXIT_ERROR
    return 0


def verdict_from_file(decision: dict) -> dict:
    """A verdict.json read back must still have the shape message() relies on."""
    for key, kind in (
        ("packages", list),
        ("package_version", str),
        ("eligible", bool),
        ("champion_decision", bool),
        ("champion_reason", str),
        ("training_version", str),
        ("calibration_version", str),
        ("macro_f1", float),
        ("failed_gates", list),
        ("ineligible_because", list),
    ):
        require(decision, key, kind, VERDICT)
    return decision


if __name__ == "__main__":
    sys.exit(main())
