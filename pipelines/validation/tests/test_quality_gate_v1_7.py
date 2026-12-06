"""The opt-in steps-v1.7 (ADR 0025) against its committed frozen schema: a steps-v1.7 release
built from the recorded macOS coding run with `build --schema-version steps-v1.7`."""

import shutil
from datetime import UTC, datetime
from pathlib import Path

import pytest
from agentwatch_validation.gate import PASSED, GateError, load_release, validate

HERE = Path(__file__).parent
[FIXTURE] = sorted((HERE / "fixtures-v1.7").iterdir())
SCHEMAS = HERE.parent / "schema"
FROZEN_V1_7 = SCHEMAS / "steps-v1.7.pbtxt"
FROZEN_V1_5 = SCHEMAS / "steps-v1.5.pbtxt"
NOW = datetime(2026, 12, 6, tzinfo=UTC)


@pytest.fixture
def release(tmp_path):
    root = tmp_path / "datasets"
    root.mkdir()
    shutil.copytree(FIXTURE, root / FIXTURE.name)
    return root / FIXTURE.name


def test_the_fixture_is_a_steps_v1_7_release_with_the_37_timing_columns(release):
    contract = load_release(release).contract
    assert contract["schema_version"] == "steps-v1.7"
    names = [column["name"] for column in contract["columns"]]
    assert len(names) == 57 + 37 and names[-1] == "execution_seconds_to_run_median"


def test_the_frozen_steps_v1_7_schema_is_marked_as_reviewed_input():
    assert FROZEN_V1_7.read_text().startswith("# Frozen TFDV schema for steps-v1.7.")


def test_a_steps_v1_7_release_passes_its_frozen_schema(release):
    assert validate(release, FROZEN_V1_7, now=NOW).status == PASSED


def test_the_current_frozen_schema_refuses_a_steps_v1_7_release_by_name(release):
    with pytest.raises(GateError, match="is a steps-v1.7 release, but steps-v1.5.pbtxt is frozen"):
        validate(release, FROZEN_V1_5, now=NOW)
