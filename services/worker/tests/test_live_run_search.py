"""The live run list searches and filters in SQL over the caller's scope, with cursor paging
and whole-history counts. Synthetic runs only."""

from uuid import uuid4

import pytest
from agentwatch_sdk.live import MAX_RUN_SEARCH_LENGTH
from agentwatch_worker.live_run_filter import RunFilter, like_literal, normalized_search

RUNS = "/v1/live/runs"


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def new_run(client, token, registration, **changes):
    body = registration | {"request_id": str(uuid4())} | changes
    response = client.post(RUNS, json=body, headers=bearer(token))
    assert response.status_code == 201, response.text
    return response.json()["run_id"]


def move(client, token, run_id, *states):
    """Apply run-level state changes in order, starting from queued (revision 0)."""
    for revision, state in enumerate(states):
        response = client.post(
            f"{RUNS}/{run_id}/state",
            json={
                "change_id": str(uuid4()),
                "expected_revision": revision,
                "state": state,
                "reason": "Fixture closure" if state in {"failed", "cancelled"} else None,
            },
            headers=bearer(token),
        )
        assert response.status_code == 200, response.text


def listing(client, token, **params):
    response = client.get(RUNS, params=params, headers=bearer(token))
    assert response.status_code == 200, response.text
    return response.json()


def ids(page):
    return [run["run_id"] for run in page["runs"]]


def every_page(client, token, **params):
    """Follow next_cursor with the same filters; return the ids in order and the page count."""
    seen, cursor, pages = [], None, 0
    while True:
        page = listing(client, token, **params, **({"before": cursor} if cursor else {}))
        pages += 1
        seen += ids(page)
        cursor = page["next_cursor"]
        if cursor is None:
            return seen, pages
        assert pages < 50


# --- Pure filter rules -------------------------------------------------------------------------


def test_like_wildcards_are_escaped():
    assert like_literal(r"50%_a\b") == r"50\%\_a\\b"


@pytest.mark.parametrize(
    ("raw", "expected"), [(None, None), ("", None), ("   ", None), ("  fix-1 ", "fix-1")]
)
def test_search_text_is_trimmed_and_blank_means_no_search(raw, expected):
    assert normalized_search(raw) == expected


@pytest.mark.parametrize(
    "raw", ["a\x00b", "tab\tinside", "\x7f", "x" * (MAX_RUN_SEARCH_LENGTH + 1)]
)
def test_search_text_with_control_characters_or_over_the_limit_is_refused(raw):
    with pytest.raises(ValueError, match="Search text"):
        normalized_search(raw)


def test_default_filter_matches_everything_and_binds_every_value():
    assert RunFilter().predicate() == ("TRUE", ())
    sql, params = RunFilter(search="A'b", states=frozenset({"failed", "cancelled"})).predicate()
    assert "A'b" not in sql
    assert params == ("a'b%", "%A'b%", "%A'b%", ["cancelled", "failed"])


# --- Search, state filter, paging and counts against PostgreSQL ---------------------------------


def test_search_matches_id_prefix_full_id_task_and_model(auth_client, tenants, registration):
    token = tenants.first.member_token
    labelled = new_run(
        auth_client, token, registration, task_id="fix-slug-case-r1", model="Qwen3:1.7B"
    )
    other = new_run(auth_client, token, registration, task_id="fix-mean-empty-r1")

    assert ids(listing(auth_client, token, q=labelled)) == [labelled]
    assert ids(listing(auth_client, token, q=labelled[:8].upper())) == [labelled]
    assert ids(listing(auth_client, token, q="SLUG-case")) == [labelled]
    assert ids(listing(auth_client, token, q="qwen3:1.7")) == [labelled]
    assert ids(listing(auth_client, token, q="  fix-  ")) == [other, labelled]
    # A run id matches only from its start, so an inner fragment of the id finds nothing.
    assert ids(listing(auth_client, token, q=labelled[9:18])) == []


def test_state_filter_maps_onto_recorded_states(auth_client, tenants, registration):
    token = tenants.first.member_token
    queued = new_run(auth_client, token, registration)
    running = new_run(auth_client, token, registration)
    move(auth_client, token, running, "running")
    completed = new_run(auth_client, token, registration)
    move(auth_client, token, completed, "running", "completed")
    failed = new_run(auth_client, token, registration)
    move(auth_client, token, failed, "failed")
    cancelled = new_run(auth_client, token, registration)
    move(auth_client, token, cancelled, "running", "cancelled")

    def matching(*states):
        page = listing(auth_client, token, state=list(states), include_counts="true")
        assert page["counts"] == {"total": 5, "matched": len(page["runs"])}
        return set(ids(page))

    assert matching("failed", "cancelled") == {failed, cancelled}
    assert matching("queued", "running") == {queued, running}
    assert matching("completed") == {completed}
    assert matching("completed", "completed") == {completed}


def test_cursor_paging_under_a_filter_neither_repeats_nor_skips(auth_client, tenants, registration):
    token = tenants.first.member_token
    expected = []
    for index in range(7):
        task = "match-task" if index % 2 == 0 else "noise-task"
        run_id = new_run(auth_client, token, registration, task_id=task)
        if task == "match-task":
            expected.append(run_id)
    # Another enterprise's matching runs sit between ours in sequence order and must not appear.
    foreign = new_run(auth_client, tenants.second.member_token, registration, task_id="match-task")

    seen, pages = every_page(auth_client, token, q="match", limit=1)
    assert seen == list(reversed(expected))
    assert pages == len(expected)
    assert foreign not in seen
    first = listing(auth_client, token, q="match", limit=2, include_counts="true")
    assert first["counts"] == {"total": 7, "matched": 4}
    # Counts describe the whole history, not the page, and stay the same on later pages.
    later = listing(
        auth_client, token, q="match", limit=2, before=first["next_cursor"], include_counts="true"
    )
    assert later["counts"] == {"total": 7, "matched": 4}
    assert ids(first) + ids(later) == list(reversed(expected))


def test_search_and_counts_never_cross_enterprises(auth_client, tenants, registration):
    own = new_run(auth_client, tenants.first.member_token, registration, task_id="shared-task")
    foreign = new_run(auth_client, tenants.second.key_token, registration, task_id="shared-task")
    unassigned = new_run(auth_client, tenants.service_token, registration, task_id="shared-task")

    member = tenants.first.member_token
    page = listing(auth_client, member, q="shared", include_counts="true")
    assert ids(page) == [own]
    assert page["counts"] == {"total": 1, "matched": 1}
    # A member searching another enterprise's run id, even with a forged filter, finds nothing.
    for params in (
        {},
        {"enterprise": str(tenants.second.enterprise_id)},
        {"enterprise": "unassigned"},
    ):
        forged = listing(auth_client, member, q=foreign, include_counts="true", **params)
        assert ids(forged) == []
        assert forged["counts"] == {"total": 1, "matched": 0}

    admin = tenants.admin_token
    assert set(ids(listing(auth_client, admin, q="shared"))) == {own, foreign, unassigned}
    second = listing(
        auth_client,
        admin,
        q="shared",
        enterprise=str(tenants.second.enterprise_id),
        include_counts="true",
    )
    assert ids(second) == [foreign]
    assert second["counts"] == {"total": 1, "matched": 1}
    nobody = listing(auth_client, admin, q=foreign, enterprise="unassigned", include_counts="true")
    assert ids(nobody) == []
    assert nobody["counts"] == {"total": 1, "matched": 0}


@pytest.mark.parametrize("needle", ["%", "_", "\\", "' OR '1'='1", "'); DROP TABLE live_runs; --"])
def test_wildcards_and_quotes_match_only_themselves(auth_client, tenants, registration, needle):
    token = tenants.first.member_token
    plain = new_run(auth_client, token, registration, task_id="plain-task")
    literal = new_run(auth_client, token, registration, task_id=f"task{needle}end")

    page = listing(auth_client, token, q=needle, include_counts="true")
    assert ids(page) == [literal]
    assert page["counts"] == {"total": 2, "matched": 1}
    assert plain in ids(listing(auth_client, token))


def test_no_match_is_an_empty_page_with_zero_matched(auth_client, tenants, registration):
    token = tenants.first.member_token
    new_run(auth_client, token, registration)

    page = listing(auth_client, token, q="no-run-has-this", include_counts="true")
    assert page == {"runs": [], "next_cursor": None, "counts": {"total": 1, "matched": 0}}
    empty = listing(auth_client, tenants.second.member_token, include_counts="true")
    assert empty["counts"] == {"total": 0, "matched": 0}


def test_counts_are_left_out_unless_asked_for(auth_client, tenants, registration):
    token = tenants.first.member_token
    new_run(auth_client, token, registration)
    assert listing(auth_client, token)["counts"] is None
    assert listing(auth_client, token, q="synthetic")["counts"] is None


@pytest.mark.parametrize(
    "params",
    [
        {"q": "x" * (MAX_RUN_SEARCH_LENGTH + 1)},
        {"q": "nul\x00byte"},
        {"q": "line\nbreak"},
        {"state": "done"},
        {"state": ["queued", "running", "completed", "failed", "cancelled", "queued"]},
        {"include_counts": "maybe"},
    ],
)
def test_invalid_filters_are_422(auth_client, tenants, params):
    response = auth_client.get(RUNS, params=params, headers=bearer(tenants.first.member_token))
    assert response.status_code == 422, response.text


def test_search_at_the_length_limit_is_accepted(auth_client, tenants, registration):
    token = tenants.first.member_token
    new_run(auth_client, token, registration)
    page = listing(auth_client, token, q="x" * MAX_RUN_SEARCH_LENGTH, include_counts="true")
    assert page["counts"] == {"total": 1, "matched": 0}


def test_sdk_client_sends_the_filters(auth_client, tenants, registration, monkeypatch):
    from agentwatch_sdk import LiveClient

    token = tenants.first.member_token
    wanted = new_run(auth_client, token, registration, task_id="sdk-filter-task")
    new_run(auth_client, token, registration)
    requested = []

    def fake_request(self, path, model, body=None):
        requested.append(path)
        response = auth_client.get(path, headers=bearer(token))
        assert response.status_code == 200, response.text
        return model.model_validate(response.json())

    monkeypatch.setattr(LiveClient, "_request", fake_request)
    page = LiveClient("http://worker.invalid", api_key="aw_live_TEST_unused").list_runs(
        search="sdk filter", states=["queued"], include_counts=True
    )
    assert [str(run.run_id) for run in page.runs] == []
    assert requested == ["/v1/live/runs?limit=50&q=sdk+filter&state=queued&include_counts=true"]
    page = LiveClient("http://worker.invalid", api_key="aw_live_TEST_unused").list_runs(
        search="sdk-filter", include_counts=True
    )
    assert [str(run.run_id) for run in page.runs] == [wanted]
    assert page.counts is not None
    assert (page.counts.total, page.counts.matched) == (2, 1)


@pytest.mark.parametrize(
    ("kwargs", "error"),
    [
        ({"search": "x" * (MAX_RUN_SEARCH_LENGTH + 1)}, ValueError),
        ({"states": ["done"]}, ValueError),
        ({"states": "failed"}, TypeError),
    ],
)
def test_sdk_client_refuses_invalid_filters_before_sending(kwargs, error):
    from agentwatch_sdk import LiveClient

    with pytest.raises(error):
        LiveClient("http://worker.invalid", api_key="aw_live_TEST_unused").list_runs(**kwargs)
