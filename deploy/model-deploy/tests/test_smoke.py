"""smoke.py: check a deployed worker reports the model the registry version carries. The HTTP
call is injected, so no test touches a network."""

import importlib.util
import json
import urllib.request
from collections.abc import Mapping
from pathlib import Path

import pytest

SMOKE = Path(__file__).resolve().parents[1] / "smoke.py"
spec = importlib.util.spec_from_file_location("smoke", SMOKE)
smoke = importlib.util.module_from_spec(spec)
spec.loader.exec_module(smoke)

ExpectedModel = smoke.ExpectedModel
check_model_status = smoke.check_model_status

BASE_URL = "https://worker.example.test"
TOKEN = "tok-secret-0123456789"
SHA = "5f5124fc89b2f9aedaf547e960e12900fdf9b945006f0f6d934cd03dba9c2c25"
CALIBRATION = "calibration-v1+08119e78"
EXPECTED = ExpectedModel(
    state="ready_not_promoted",
    classifier_sha256=SHA,
    calibration_version=CALIBRATION,
    blocks_promotion=True,
)


def status_body(**overrides) -> str:
    identity = {
        "classifier_sha256": SHA,
        "calibration_version": CALIBRATION,
        "blocks_promotion": True,
    }
    body = {
        "state": "ready_not_promoted",
        "reason": None,
        "identity": identity,
        "not_promoted": True,
        "serving_key": "key",
    }
    body.update(overrides)
    return json.dumps(body)


class FakeFetch:
    def __init__(self, status: int = 200, body: str = "") -> None:
        self.status = status
        self.body = body
        self.calls: list[tuple[str, Mapping[str, str], float]] = []

    def __call__(self, url: str, headers: Mapping[str, str], timeout: float) -> tuple[int, str]:
        self.calls.append((url, headers, timeout))
        return self.status, self.body


def check(fetch, expected: ExpectedModel = EXPECTED, base_url: str = BASE_URL) -> list[str]:
    return check_model_status(fetch, base_url, TOKEN, expected)


def test_matching_status_passes_and_sends_the_bearer_to_the_model_route() -> None:
    fetch = FakeFetch(body=status_body())
    assert check(fetch) == []
    assert fetch.calls == [
        (
            f"{BASE_URL}/v1/live/attribution/model",
            {"Authorization": f"Bearer {TOKEN}"},
            10.0,
        )
    ]


def test_base_url_trailing_slash_is_normalised() -> None:
    fetch = FakeFetch(body=status_body())
    assert check(fetch, base_url=f"{BASE_URL}/") == []
    assert fetch.calls[0][0] == f"{BASE_URL}/v1/live/attribution/model"


def test_wrong_state_reports_problem() -> None:
    problems = check(FakeFetch(body=status_body(state="ready_promoted")))
    assert len(problems) == 1
    assert "state" in problems[0]
    assert "ready_not_promoted" in problems[0]


def test_wrong_classifier_hash_reports_problem() -> None:
    identity = {
        "classifier_sha256": "0" * 64,
        "calibration_version": CALIBRATION,
        "blocks_promotion": True,
    }
    problems = check(FakeFetch(body=status_body(identity=identity)))
    assert len(problems) == 1
    assert "classifier_sha256" in problems[0]


def test_wrong_calibration_and_blocks_promotion_are_each_reported() -> None:
    identity = {
        "classifier_sha256": SHA,
        "calibration_version": "calibration-v9",
        "blocks_promotion": False,
    }
    problems = check(FakeFetch(body=status_body(identity=identity)))
    assert len(problems) == 2
    assert any("calibration_version" in problem for problem in problems)
    assert any("blocks_promotion" in problem for problem in problems)


def test_unauthorized_response_reports_problem_without_token_in_message() -> None:
    problems = check(FakeFetch(status=401, body=f"bad token {TOKEN}"))
    assert len(problems) == 1
    assert "401" in problems[0]
    assert TOKEN not in problems[0]


def test_non_json_body_reports_problem() -> None:
    problems = check(FakeFetch(body="<html>not json</html>"))
    assert len(problems) == 1
    assert "JSON" in problems[0]
    assert "<html>" not in problems[0]


def test_deeply_nested_json_reports_problem_instead_of_raising() -> None:
    problems = check(FakeFetch(body="[" * 500_000 + "]" * 500_000))
    assert len(problems) == 1
    assert "JSON" in problems[0]
    assert TOKEN not in problems[0]


def test_non_text_body_reports_problem_instead_of_raising() -> None:
    def returns_no_body(url: str, headers: Mapping[str, str], timeout: float):
        return 200, None

    problems = check(returns_no_body)
    assert len(problems) == 1
    assert "JSON" in problems[0]
    assert TOKEN not in problems[0]


def test_non_object_json_reports_problem() -> None:
    assert len(check(FakeFetch(body="[1, 2]"))) == 1


def test_missing_identity_reports_problem() -> None:
    for body in (status_body(identity=None), json.dumps({"state": "ready_not_promoted"})):
        problems = check(FakeFetch(body=body))
        assert len(problems) == 1
        assert "identity" in problems[0]


def test_fetch_exception_reports_problem() -> None:
    def failing(url: str, headers: Mapping[str, str], timeout: float) -> tuple[int, str]:
        raise TimeoutError(f"timed out calling {url} with {headers['Authorization']}")

    problems = check(failing)
    assert len(problems) == 1
    assert "TimeoutError" in problems[0]
    assert TOKEN not in problems[0]


def test_token_never_appears_in_any_problem() -> None:
    def leaking(url: str, headers: Mapping[str, str], timeout: float) -> tuple[int, str]:
        raise OSError(headers["Authorization"])

    bodies = [
        FakeFetch(status=403, body=TOKEN),
        FakeFetch(body=TOKEN),
        FakeFetch(body=json.dumps({"state": TOKEN, "identity": {"classifier_sha256": TOKEN}})),
        FakeFetch(body=status_body(state=TOKEN)),
        leaking,
    ]
    for fetch in bodies:
        problems = check(fetch)
        assert problems
        assert all(TOKEN not in problem for problem in problems)


def test_expected_from_registration_for_each_lane() -> None:
    registration = {
        "model": {
            "classifier_sha256": SHA,
            "calibration_version": CALIBRATION,
            "blocks_promotion": False,
        }
    }
    assert smoke.expected_from_registration(registration, "candidate") == ExpectedModel(
        state="ready_not_promoted",
        classifier_sha256=SHA,
        calibration_version=CALIBRATION,
        blocks_promotion=False,
    )
    assert smoke.expected_from_registration(registration, "production").state == "ready_promoted"


def test_expected_from_registration_rejects_a_registration_without_the_model_fields() -> None:
    with pytest.raises(ValueError, match="classifier_sha256"):
        smoke.expected_from_registration({"model": {}}, "candidate")


def test_default_fetch_refuses_redirects() -> None:
    handler = smoke.NoRedirect()
    # None makes urllib surface the 3xx as an HTTPError instead of re-sending the bearer.
    assert (
        handler.redirect_request(
            urllib.request.Request(BASE_URL),
            None,
            302,
            "Found",
            {},
            "https://elsewhere.example.test/",
        )
        is None
    )
