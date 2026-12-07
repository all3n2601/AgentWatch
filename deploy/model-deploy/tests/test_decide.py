"""decide.py: which registry version a lane deploys. Pure decisions over plain values; nothing
here reads a registry or calls gcloud."""

import importlib.util
from pathlib import Path

import pytest

DECIDE = Path(__file__).resolve().parents[1] / "decide.py"
spec = importlib.util.spec_from_file_location("decide", DECIDE)
decide_module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(decide_module)

Decision = decide_module.Decision
DecisionError = decide_module.DecisionError
RegistryVersion = decide_module.RegistryVersion
Serving = decide_module.Serving
decide = decide_module.decide

OLDER = RegistryVersion(name="m-aaaaaaaaaaaa", created="2026-12-01T10:00:00Z")
NEWER = RegistryVersion(name="m-bbbbbbbbbbbb", created="2026-12-05T10:00:00Z")
VERSIONS = [NEWER, OLDER]  # registry listing order must not matter
NOTHING_SERVING = Serving(version=None, pinned=False)


def automatic(versions=VERSIONS, serving=NOTHING_SERVING, lane="candidate") -> Decision:
    return decide(lane, versions, serving, requested=None, unpin=False, manual=False)


def manual(requested=None, unpin=False, serving=NOTHING_SERVING, lane="production") -> Decision:
    return decide(lane, VERSIONS, serving, requested=requested, unpin=unpin, manual=True)


def test_packages_name_the_registry_package_of_each_lane() -> None:
    assert decide_module.PACKAGES == {
        "candidate": "attribution-candidate",
        "production": "attribution-champion",
    }


def test_no_versions_skips_with_no_champion_reason_for_production() -> None:
    assert automatic(versions=[], lane="production") == Decision(
        action="skip",
        version=None,
        reason="no version in attribution-champion: no champion exists yet",
        pin=False,
    )


def test_no_versions_skips_for_candidate() -> None:
    assert automatic(versions=[], lane="candidate") == Decision(
        action="skip",
        version=None,
        reason="no version in attribution-candidate",
        pin=False,
    )


def test_automatic_run_deploys_newest_when_different() -> None:
    serving = Serving(version=OLDER.name, pinned=False)
    assert automatic(serving=serving) == Decision(
        action="deploy",
        version=NEWER.name,
        reason="newest version m-bbbbbbbbbbbb is not serving (serving m-aaaaaaaaaaaa)",
        pin=False,
    )


def test_automatic_run_skips_when_newest_is_serving() -> None:
    serving = Serving(version=NEWER.name, pinned=False)
    assert automatic(serving=serving) == Decision(
        action="skip",
        version=NEWER.name,
        reason="newest version m-bbbbbbbbbbbb is already serving",
        pin=False,
    )


def test_automatic_run_skips_when_pinned() -> None:
    serving = Serving(version=OLDER.name, pinned=True)
    assert automatic(serving=serving) == Decision(
        action="skip",
        version=OLDER.name,
        reason="service is pinned to m-aaaaaaaaaaaa; run manually to change or unpin it",
        pin=True,
    )


def test_manual_run_of_older_version_deploys_and_pins() -> None:
    serving = Serving(version=NEWER.name, pinned=False)
    assert manual(requested=OLDER.name, serving=serving) == Decision(
        action="deploy",
        version=OLDER.name,
        reason="requested version m-aaaaaaaaaaaa is not the newest; pinning it",
        pin=True,
    )


def test_manual_run_of_newest_version_does_not_pin() -> None:
    serving = Serving(version=OLDER.name, pinned=False)
    assert manual(requested=NEWER.name, serving=serving) == Decision(
        action="deploy",
        version=NEWER.name,
        reason="requested version m-bbbbbbbbbbbb is the newest",
        pin=False,
    )


def test_manual_run_without_version_deploys_newest_and_clears_pin() -> None:
    serving = Serving(version=OLDER.name, pinned=True)
    assert manual(serving=serving) == Decision(
        action="deploy",
        version=NEWER.name,
        reason="no version requested; deploying the newest, m-bbbbbbbbbbbb",
        pin=False,
    )


def test_unpin_clears_pin_even_when_version_given_is_newest() -> None:
    serving = Serving(version=NEWER.name, pinned=True)
    assert manual(requested=NEWER.name, unpin=True, serving=serving) == Decision(
        action="deploy",
        version=NEWER.name,
        reason="requested version m-bbbbbbbbbbbb is the newest; clearing the pin",
        pin=False,
    )


def test_unpin_with_older_version_deploys_it_without_a_pin() -> None:
    serving = Serving(version=NEWER.name, pinned=False)
    decision = manual(requested=OLDER.name, unpin=True, serving=serving)
    assert (decision.action, decision.version, decision.pin) == ("deploy", OLDER.name, False)


def test_manual_run_of_the_serving_version_changes_nothing() -> None:
    serving = Serving(version=OLDER.name, pinned=True)
    assert manual(requested=OLDER.name, serving=serving) == Decision(
        action="skip",
        version=OLDER.name,
        reason="requested version m-aaaaaaaaaaaa is already serving with the same pin",
        pin=True,
    )


@pytest.mark.parametrize("versions", [VERSIONS, []])
def test_requested_version_missing_from_registry_raises_decision_error(versions) -> None:
    with pytest.raises(DecisionError, match="m-cccccccccccc"):
        decide(
            "production",
            versions,
            NOTHING_SERVING,
            requested="m-cccccccccccc",
            unpin=False,
            manual=True,
        )


def test_nothing_serving_deploys_newest() -> None:
    assert automatic(serving=NOTHING_SERVING) == Decision(
        action="deploy",
        version=NEWER.name,
        reason="newest version m-bbbbbbbbbbbb is not serving (nothing is serving)",
        pin=False,
    )


def test_newest_ties_on_creation_time_break_by_name() -> None:
    first = RegistryVersion(name="m-111111111111", created="2026-12-05T10:00:00Z")
    second = RegistryVersion(name="m-222222222222", created="2026-12-05T10:00:00Z")
    assert automatic(versions=[second, first]).version == second.name
