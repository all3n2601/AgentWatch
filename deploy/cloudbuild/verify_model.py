"""Check a fetched model pair against the SHA-256 values its own report records.

Usage: python verify_model.py <model folder holding candidates/ and calibration/>
Exits 1 with the reason when any file is missing or does not match, so the image is never built
from a damaged or substituted pair.
"""

import hashlib
import json
import sys
from pathlib import Path


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print("Usage: python verify_model.py <model folder>", file=sys.stderr)
        return 1
    candidates = Path(argv[0]) / "candidates"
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
        if not (Path(argv[0]) / "calibration" / "calibration.json").is_file():
            print("calibration/calibration.json is missing", file=sys.stderr)
            return 1
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f"The model pair cannot be checked: {error!r}", file=sys.stderr)
        return 1
    print("The model files match their recorded SHA-256 values")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
