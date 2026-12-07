"""Check a fetched model pair against the SHA-256 values its own report records, then against
the checks of the lane that will serve it.

Usage: python verify_model.py <model folder holding candidates/, calibration/ and registration.json>
           <calibration SHA-256> --lane candidate|production [--version <registry version name>]
Exits 1 with the reason when any file is missing or does not match, so the image is never built
from a damaged or substituted pair. The calibration file is pinned by the SHA-256 argument, and
its version must be the one registration.json records. With --version, registration.json's
identity must also be the one that version name derives from (`m-` and the first 12 hex digits).

The candidate lane serves the pair as not promoted: calibration.json must record
`blocks_promotion: true`. The production lane serves it as promoted: registration.json must
record `eligible: true` and `blocks_promotion: false`, and calibration.json
`blocks_promotion: false`. The worker labels predictions from the calibration file.
"""

import argparse
import hashlib
import json
import sys
from pathlib import Path

LANES = ("candidate", "production")
VERSION_NAME_HEX_DIGITS = 12


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def parse_arguments(argv: list[str]) -> argparse.Namespace | None:
    parser = argparse.ArgumentParser(prog="verify_model.py")
    parser.add_argument("folder", help="model folder holding candidates/ and calibration/")
    parser.add_argument("calibration_sha256", help="SHA-256 pinning calibration/calibration.json")
    parser.add_argument("--lane", required=True, choices=LANES)
    parser.add_argument("--version", help="registry version name, m-<first 12 hex of identity>")
    try:
        return parser.parse_args(argv)
    except SystemExit:  # argparse has already written the reason to stderr
        return None


def check_lane(lane: str, registration: dict, calibration: dict, version: str | None) -> str | None:
    """Return the failed check's description, or None when the pair suits the lane."""
    if calibration.get("version") != registration.get("calibration_version"):
        return (
            "calibration.json's version differs from the calibration version in registration.json"
        )
    identity = registration.get("identity_sha256")
    if version is not None and version != f"m-{str(identity)[:VERSION_NAME_HEX_DIGITS]}":
        return "registration.json's identity does not match the --version name"
    if lane == "candidate":
        if calibration.get("blocks_promotion") is not True:
            return "calibration.json must record blocks_promotion: true for the candidate lane"
        return None
    if registration.get("eligible") is not True:
        return "registration.json must record eligible: true for the production lane"
    if registration.get("blocks_promotion") is not False:
        return "registration.json must record blocks_promotion: false for the production lane"
    if calibration.get("blocks_promotion") is not False:
        return "calibration.json must record blocks_promotion: false for the production lane"
    return None


def main(argv: list[str]) -> int:
    arguments = parse_arguments(argv)
    if arguments is None:
        return 1
    folder = Path(arguments.folder)
    candidates = folder / "candidates"
    try:
        report = json.loads((candidates / "report.json").read_text(encoding="utf-8"))
        recorded = {
            "classifier.txt": report["model_files"]["classifier"],
            "regressor.txt": report["model_files"]["regressor"],
            "preprocessing.json": report["preprocessing"]["sha256"],
        }
        for name, expected in recorded.items():
            if sha256(candidates / name) != expected:
                print(f"{name} does not match the SHA-256 its report records", file=sys.stderr)
                return 1
        calibration_path = folder / "calibration" / "calibration.json"
        if sha256(calibration_path) != arguments.calibration_sha256.lower():
            print("calibration.json does not match the pinned SHA-256", file=sys.stderr)
            return 1
        calibration = json.loads(calibration_path.read_text(encoding="utf-8"))
        registration_file = json.loads((folder / "registration.json").read_text(encoding="utf-8"))
        failure = check_lane(
            arguments.lane, registration_file["model"], calibration, arguments.version
        )
        if failure is not None:
            print(failure, file=sys.stderr)
            return 1
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        print(f"The model pair cannot be checked: {error!r}", file=sys.stderr)
        return 1
    print(f"The model files match their recorded SHA-256 values and suit the {arguments.lane} lane")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
