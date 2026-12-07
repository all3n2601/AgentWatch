"""verify_model.py: the per-lane checks on a fetched model pair, run against a fixture folder
laid out like the registry download (candidates/, calibration/, registration.json)."""

import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

VERIFY_MODEL = Path(__file__).resolve().parents[2] / "cloudbuild" / "verify_model.py"
spec = importlib.util.spec_from_file_location("verify_model", VERIFY_MODEL)
verify_model = importlib.util.module_from_spec(spec)
spec.loader.exec_module(verify_model)

IDENTITY_SHA256 = "008af1ca38796124c114673e9b1a086825db154517f97cd5451d3ae4a47b2878"
VERSION_NAME = "m-008af1ca3879"
CALIBRATION_VERSION = "calibration-v1+08119e78"


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def build_folder(
    root: Path,
    *,
    calibration_blocks: bool,
    eligible: bool = True,
    registration_blocks: bool = False,
    registered_calibration_version: str = CALIBRATION_VERSION,
    registered_identity: str = IDENTITY_SHA256,
    write_registration: bool = True,
) -> str:
    """Write a consistent pair and return the calibration SHA-256 to pin."""
    candidates = root / "candidates"
    candidates.mkdir(parents=True)
    files = {
        "classifier.txt": b"classifier",
        "regressor.txt": b"regressor",
        "preprocessing.json": b"{}",
    }
    for name, content in files.items():
        (candidates / name).write_bytes(content)
    report = {
        "model_files": {
            "classifier": sha256(files["classifier.txt"]),
            "regressor": sha256(files["regressor.txt"]),
        },
        "preprocessing": {"sha256": sha256(files["preprocessing.json"])},
    }
    (candidates / "report.json").write_text(json.dumps(report), encoding="utf-8")

    calibration_dir = root / "calibration"
    calibration_dir.mkdir()
    calibration = json.dumps(
        {"version": CALIBRATION_VERSION, "blocks_promotion": calibration_blocks}
    )
    (calibration_dir / "calibration.json").write_text(calibration, encoding="utf-8")

    if write_registration:
        registration = {
            "model": {
                "eligible": eligible,
                "blocks_promotion": registration_blocks,
                "calibration_version": registered_calibration_version,
                "identity_sha256": registered_identity,
            }
        }
        (root / "registration.json").write_text(json.dumps(registration), encoding="utf-8")
    return sha256(calibration.encode("utf-8"))


def run(root: Path, calibration_sha256: str, lane: str, version: str = VERSION_NAME) -> int:
    return verify_model.main([str(root), calibration_sha256, "--lane", lane, "--version", version])


def test_candidate_accepts_blocking_calibration(tmp_path, capsys):
    pinned = build_folder(tmp_path, calibration_blocks=True, registration_blocks=True)
    assert run(tmp_path, pinned, "candidate") == 0


def test_candidate_refuses_non_blocking_calibration(tmp_path, capsys):
    pinned = build_folder(tmp_path, calibration_blocks=False)
    assert run(tmp_path, pinned, "candidate") == 1
    assert "blocks_promotion: true" in capsys.readouterr().err


def test_production_accepts_eligible_non_blocking_pair(tmp_path):
    pinned = build_folder(tmp_path, calibration_blocks=False)
    assert run(tmp_path, pinned, "production") == 0


def test_production_refuses_blocking_calibration(tmp_path, capsys):
    pinned = build_folder(tmp_path, calibration_blocks=True)
    assert run(tmp_path, pinned, "production") == 1
    assert "blocks_promotion: false" in capsys.readouterr().err


def test_production_refuses_registration_not_eligible(tmp_path, capsys):
    pinned = build_folder(tmp_path, calibration_blocks=False, eligible=False)
    assert run(tmp_path, pinned, "production") == 1
    assert "eligible" in capsys.readouterr().err


def test_production_refuses_registration_blocks_promotion(tmp_path, capsys):
    pinned = build_folder(tmp_path, calibration_blocks=False, registration_blocks=True)
    assert run(tmp_path, pinned, "production") == 1
    assert "registration.json must record blocks_promotion: false" in capsys.readouterr().err


def test_refuses_calibration_version_that_differs_from_registration(tmp_path, capsys):
    pinned = build_folder(
        tmp_path, calibration_blocks=False, registered_calibration_version="calibration-v1+other"
    )
    assert run(tmp_path, pinned, "production") == 1
    assert "calibration version" in capsys.readouterr().err


def test_refuses_registration_identity_that_differs_from_version_name(tmp_path, capsys):
    pinned = build_folder(tmp_path, calibration_blocks=False)
    assert run(tmp_path, pinned, "production", version="m-ffffffffffff") == 1
    assert "identity" in capsys.readouterr().err


def test_missing_registration_json_refused(tmp_path, capsys):
    pinned = build_folder(tmp_path, calibration_blocks=True, write_registration=False)
    assert run(tmp_path, pinned, "candidate") == 1
    assert "cannot be checked" in capsys.readouterr().err


def test_registration_without_a_model_object_refused(tmp_path, capsys):
    pinned = build_folder(tmp_path, calibration_blocks=True)
    (tmp_path / "registration.json").write_text('{"model": []}', encoding="utf-8")
    assert run(tmp_path, pinned, "candidate") == 1
    assert "cannot be checked" in capsys.readouterr().err


def test_calibration_hash_mismatch_still_refused(tmp_path, capsys):
    build_folder(tmp_path, calibration_blocks=True)
    assert run(tmp_path, "0" * 64, "candidate") == 1
    assert "pinned SHA-256" in capsys.readouterr().err


def test_lane_argument_required(tmp_path, capsys):
    pinned = build_folder(tmp_path, calibration_blocks=True)
    assert verify_model.main([str(tmp_path), pinned, "--version", VERSION_NAME]) == 1
    assert "--lane" in capsys.readouterr().err


def test_unknown_lane_refused(tmp_path):
    pinned = build_folder(tmp_path, calibration_blocks=True)
    assert verify_model.main([str(tmp_path), pinned, "--lane", "staging"]) == 1


@pytest.mark.parametrize("lane", ["candidate", "production"])
def test_messages_do_not_echo_file_contents(tmp_path, capsys, lane):
    pinned = build_folder(
        tmp_path,
        calibration_blocks=lane == "candidate",
        registered_calibration_version="secret-looking-value",
    )
    assert run(tmp_path, pinned, lane) == 1
    assert "secret-looking-value" not in capsys.readouterr().err
