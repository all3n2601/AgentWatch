"""Platform-admin analyses against isolated PostgreSQL schemas.

Customer health: each status rule reached through stored rows (timestamps written directly so
the real calendar can be tested), missing data reported as null, and admin-only access. Server
load: figures read from live_record_minutes after real ingestion. Every row is synthetic.
"""

import secrets
from datetime import timedelta
from uuid import UUID, uuid4

import pytest
from agentwatch_worker.identity_store import IdentityStore
from psycopg.types.json import Jsonb
from test_live_api import event, sample
from test_tenancy_live import bearer

HEALTH = "/v1/admin/analysis/customer-health"
LOAD = "/v1/admin/analysis/server-load"
DAY = timedelta(days=1)


class Seed:
    """Writes identity and run rows with timestamps relative to the database's now()."""

    def __init__(self, store):
        self.store = store

    def run(self, sql, params=()):
        with self.store.connect() as conn:
            conn.execute(sql, params)

    def enterprise(self, slug, age=60 * DAY, status="active"):
        enterprise_id = uuid4()
        self.run(
            "INSERT INTO enterprises(enterprise_id, name, slug, status, created_at) "
            "VALUES (%s,%s,%s,%s, now() - %s)",
            (enterprise_id, slug.replace("-", " ").title(), slug, status, age),
        )
        return enterprise_id

    def invite(self, enterprise_id, age, accepted_age=None, expires_in=7 * DAY):
        self.run(
            "INSERT INTO invites(token_hash, email, role, enterprise_id, expires_at, accepted_at, "
            "created_at) VALUES (%s,%s,'enterprise_member',%s, now() - %s + %s, "
            "now() - %s::interval, now() - %s)",
            (
                secrets.token_hex(16),
                f"{uuid4().hex[:8]}@example.com",
                enterprise_id,
                age,
                expires_in,
                accepted_age,
                age,
            ),
        )

    def person(self, enterprise_id, status="active", signed_in_age=None):
        user_id = uuid4()
        self.run(
            "INSERT INTO users(user_id, email, password_hash, role, enterprise_id, status) "
            "VALUES (%s,%s,'not-a-hash','enterprise_member',%s,%s)",
            (user_id, f"{uuid4().hex[:8]}@example.com", enterprise_id, status),
        )
        if signed_in_age is not None:
            self.run(
                "INSERT INTO sessions(token_hash, user_id, created_at, last_seen_at, expires_at) "
                "VALUES (%s,%s, now() - %s, now() - %s, now() + interval '1 day')",
                (secrets.token_hex(16), user_id, signed_in_age, signed_in_age),
            )
        return user_id

    def key(self, enterprise_id, age, creator=None, used_age=None, name=None, revoked=False):
        self.run(
            "INSERT INTO api_keys(key_id, enterprise_id, name, visible_prefix, key_hash, "
            "created_by, created_at, last_used_at, revoked_at) VALUES "
            "(%s,%s,%s,'aw_live_TEST',%s,%s, now() - %s, now() - %s::interval, "
            "CASE WHEN %s THEN now() END)",
            (
                uuid4(),
                enterprise_id,
                name or f"key {uuid4().hex[:6]}",
                secrets.token_hex(16),
                creator,
                age,
                used_age,
                revoked,
            ),
        )

    def runs(self, enterprise_id, age, count=1, state="completed"):
        ids = []
        for _ in range(count):
            run_id = uuid4()
            self.run(
                "INSERT INTO live_runs(run_id, request_id, registration, state, enterprise_id, "
                "created_at) VALUES (%s,%s,%s,%s,%s, now() - %s)",
                (run_id, uuid4(), Jsonb({"task_id": "synthetic"}), state, enterprise_id, age),
            )
            ids.append(run_id)
        return ids

    def ticks(self, run_id, submitted_ns, finished_ns, clock="fixture-clock"):
        payload = {
            "submitted_tick_ns": submitted_ns,
            "finished_tick_ns": finished_ns,
            "clock_id": clock,
        }
        self.run(
            "INSERT INTO live_records(record_id, run_id, record_type, step_id, step_revision, "
            "payload, disposition) VALUES (%s,%s,'step_event',%s,0,%s,'applied')",
            (uuid4(), run_id, uuid4().hex, Jsonb(payload)),
        )

    def joined(self, slug, age=60 * DAY, signed_in_age=DAY):
        """An enterprise whose member accepted long ago and signed in recently."""
        enterprise_id = self.enterprise(slug, age)
        self.invite(enterprise_id, age - DAY, accepted_age=age - 2 * DAY)
        creator = self.person(enterprise_id, signed_in_age=signed_in_age)
        return enterprise_id, creator


@pytest.fixture
def admin(auth_client):
    identity = IdentityStore(auth_client.app.state.store)
    password = secrets.token_urlsafe(18)
    identity.create_platform_admin("root@platform.example.com", password)
    token = identity.login("root@platform.example.com", password)["session_token"]
    auth_client.headers.update(bearer(token))
    return Seed(auth_client.app.state.store)


def health(client):
    response = client.get(HEALTH)
    assert response.status_code == 200, response.text
    body = response.json()
    return body, {row["slug"]: row for row in body["enterprises"]}


def status_of(row):
    judgement = row["judgement"]
    return judgement["rule"], judgement["code"], judgement["tone"]


def test_access_is_for_platform_admins_only(auth_client, tenants):
    for path in (HEALTH, LOAD):
        assert auth_client.get(path).status_code == 401
        assert auth_client.get(path, headers=bearer("aw_sess_unknown")).status_code == 401
        for token in (tenants.first.member_token, tenants.first.key_token, tenants.service_token):
            assert auth_client.get(path, headers=bearer(token)).status_code == 403
        assert auth_client.get(path, headers=bearer(tenants.admin_token)).status_code == 200


def test_empty_history_reports_missing_values_as_null(auth_client, admin):
    body, rows = health(auth_client)
    assert rows == {}
    unassigned = body["unassigned"]
    assert status_of(unassigned) == ("R7", "inactive", "wait")
    activity = unassigned["activity"]
    assert activity["failed_share"] is None and activity["usual_failed_share"] is None
    assert activity["typical_run_seconds"] is None and activity["first_run_at"] is None
    assert body["thresholds"]["stuck_days"] == 2

    load = auth_client.get(LOAD).json()
    assert load["totals"]["records"] == 0
    assert load["totals"]["typical_minute_records"] is None
    assert load["totals"]["first_minute"] is None
    assert load["days"] == [] and load["busiest_minutes"] == [] and load["weight"] == []
    assert load["senders"] == [
        {
            "enterprise_id": None,
            "name": None,
            "runs_registered": 0,
            "runs_with_records": 0,
            "records": 0,
            "payload_bytes": 0,
        }
    ]
    assert load["storage"]["projection"] is None and load["storage"]["weeks"] == []
    assert load["storage"]["records_table_bytes"] > 0


def test_every_journey_rule_from_stored_rows(auth_client, admin):
    seed = admin
    seed.enterprise("r1-suspended", status="suspended")
    seed.enterprise("r2-not-started", age=3 * DAY)
    seed.enterprise("r2-just-created", age=DAY)
    stuck_invite = seed.enterprise("r3-stuck", age=5 * DAY)
    seed.invite(stuck_invite, age=3 * DAY)
    waiting = seed.enterprise("r3-waiting", age=5 * DAY)
    seed.invite(waiting, age=DAY)
    expired = seed.enterprise("r3-expired", age=20 * DAY)
    seed.invite(expired, age=10 * DAY)
    nobody, _ = seed.joined("r4-nobody")
    seed.run("UPDATE users SET status='deactivated' WHERE enterprise_id=%s", (nobody,))
    seed.joined("r5-stuck")
    revoked_only, creator = seed.joined("r5-setting-up", age=3 * DAY)
    seed.run(
        "UPDATE invites SET accepted_at = now() - interval '1 day' WHERE enterprise_id=%s",
        (revoked_only,),
    )
    seed.key(revoked_only, age=DAY, creator=creator, revoked=True)
    key_no_run, creator = seed.joined("r6-stuck")
    seed.key(key_no_run, age=3 * DAY, creator=creator, used_age=DAY)
    fresh_key, creator = seed.joined("r6-setting-up")
    seed.key(fresh_key, age=DAY, creator=creator)

    _, rows = health(auth_client)
    assert {slug: status_of(row) for slug, row in rows.items()} == {
        "r1-suspended": ("R1", "suspended", "wait"),
        "r2-not-started": ("R2", "not_started", "help"),
        "r2-just-created": ("R2", "just_created", "wait"),
        "r3-stuck": ("R3", "stuck_before_sign_up", "help"),
        "r3-waiting": ("R3", "invited_waiting", "wait"),
        "r3-expired": ("R3", "invite_expired", "help"),
        "r4-nobody": ("R4", "nobody_active", "help"),
        "r5-stuck": ("R5", "stuck_after_sign_up", "help"),
        "r5-setting-up": ("R5", "setting_up_key", "wait"),
        "r6-stuck": ("R6", "stuck_before_first_run", "help"),
        "r6-setting-up": ("R6", "setting_up_first_run", "wait"),
    }
    assert rows["r3-waiting"]["invites"]["open"] == 1
    assert rows["r6-stuck"]["keys"]["used_this_week"] == 1
    assert rows["r6-stuck"]["keys"]["last_used_at"] is not None
    journey = rows["r6-stuck"]["journey"]
    assert journey["first_key_at"] is not None and journey["first_run_at"] is None
    assert rows["r2-not-started"]["journey"]["first_invited_at"] is None
    assert rows["r5-setting-up"]["keys"] == {
        **rows["r5-setting-up"]["keys"],
        "active": 0,
        "revoked": 1,
        "first_active_at": None,
    }


def test_every_activity_rule_from_stored_rows(auth_client, admin):
    seed = admin
    quiet, _ = seed.joined("r7-quiet")
    seed.runs(quiet, 8 * DAY, 3)
    inactive, _ = seed.joined("r7-inactive")
    seed.runs(inactive, 22 * DAY, 3)
    failing, _ = seed.joined("r8-failing")
    seed.runs(failing, 9 * DAY, 10)
    seed.runs(failing, DAY, 3, state="failed")
    seed.runs(failing, DAY, 1)
    thin_history, _ = seed.joined("r8-thin-history")
    seed.runs(thin_history, 9 * DAY, 4)
    seed.runs(thin_history, DAY, 4, state="failed")
    dropped, _ = seed.joined("r9-dropped")
    seed.runs(dropped, 8 * DAY, 6)
    seed.runs(dropped, DAY, 2)
    new, _ = seed.joined("r10-new")
    seed.runs(new, DAY, 2)
    healthy, creator = seed.joined("r11-healthy")
    seed.runs(healthy, DAY, 2)
    seed.runs(healthy, 15 * DAY, 2)
    risky, creator = seed.joined("f-key-risk")
    seed.runs(risky, DAY, 2)
    seed.runs(risky, 15 * DAY, 2)
    leaver = seed.person(risky, status="deactivated")
    seed.key(risky, age=30 * DAY, creator=leaver, used_age=DAY, name="ci runner")
    seed.key(risky, age=8 * DAY, creator=creator, name="staging")
    seed.runs(None, DAY, 3)
    seed.runs(None, 8 * DAY, 1)

    body, rows = health(auth_client)
    assert {slug: status_of(row) for slug, row in rows.items()} == {
        "r7-quiet": ("R7", "gone_quiet", "help"),
        "r7-inactive": ("R7", "inactive", "wait"),
        "r8-failing": ("R8", "failing_more_than_usual", "help"),
        "r8-thin-history": ("R11", "healthy", "ok"),
        "r9-dropped": ("R9", "activity_dropped", "watch"),
        "r10-new": ("R10", "new", "watch"),
        "r11-healthy": ("R11", "healthy", "ok"),
        "f-key-risk": ("F", "healthy_key_risk", "watch"),
    }
    failing_activity = rows["r8-failing"]["activity"]
    assert failing_activity["weeks"][0] == {"runs": 4, "finished": 4, "failed": 3}
    assert failing_activity["failed_share"] == 0.75
    assert failing_activity["usual_failed_share"] == 0.0
    # Four finished runs of history are too few: the usual share is unknown, never 0.
    thin = rows["r8-thin-history"]["activity"]
    assert thin["usual_failed_share"] is None and thin["usual_finished_runs"] == 4
    flags = rows["f-key-risk"]["judgement"]["flags"]
    assert [(flag["code"], flag["key_name"]) for flag in flags] == [
        ("key_creator_deactivated", "ci runner"),
        ("key_never_used", "staging"),
    ]
    assert rows["r11-healthy"]["journey"]["runs_every_week"] is False
    assert rows["r9-dropped"]["journey"]["runs_every_week"] is True
    assert rows["r10-new"]["people"]["signed_in_this_week"] == 1
    unassigned = body["unassigned"]["activity"]
    assert unassigned["weeks"][0]["runs"] == 3 and unassigned["weeks"][1]["runs"] == 1
    assert status_of(body["unassigned"]) == ("R11", "healthy", "ok")


def test_quiet_sign_in_and_old_runs_outside_the_window(auth_client, admin):
    seed = admin
    quiet, _ = seed.joined("quiet-people", signed_in_age=15 * DAY)
    seed.runs(quiet, DAY, 2)
    seed.runs(quiet, 8 * DAY, 2)
    # Runs older than five weeks count toward "before this week" but no window.
    old, _ = seed.joined("old-history")
    seed.runs(old, 60 * DAY, 9)
    seed.runs(old, DAY, 1)
    _, rows = health(auth_client)
    judgement = rows["quiet-people"]["judgement"]
    assert (judgement["rule"], [flag["code"] for flag in judgement["flags"]]) == (
        "F",
        ["no_recent_sign_in"],
    )
    assert rows["quiet-people"]["people"]["signed_in_this_week"] == 0
    old_activity = rows["old-history"]["activity"]
    assert sum(week["runs"] for week in old_activity["weeks"]) == 1
    assert old_activity["runs_before_this_week"] == 9
    assert status_of(rows["old-history"]) == ("R11", "healthy", "ok")


def test_typical_run_time_uses_one_monotonic_clock_per_run(auth_client, admin):
    seed = admin
    enterprise_id, _ = seed.joined("timed")
    first, second, mixed = seed.runs(enterprise_id, DAY, 3)
    seed.ticks(first, 1_000_000_000, 3_000_000_000)
    seed.ticks(first, 2_000_000_000, 3_500_000_000)  # 2.5 s from first submit to last finish
    seed.ticks(second, 0, 1_500_000_000)  # 1.5 s
    seed.ticks(mixed, 0, 9_000_000_000, clock="fixture-clock")
    seed.ticks(mixed, 0, 1_000_000_000, clock="other-clock")  # two clocks: not comparable
    (failed,) = seed.runs(enterprise_id, DAY, 1, state="failed")
    seed.ticks(failed, 0, 50_000_000_000)  # failed runs are not timed
    _, rows = health(auth_client)
    activity = rows["timed"]["activity"]
    assert activity["timed_runs"] == 2
    assert activity["typical_run_seconds"] == pytest.approx(2.0)


def test_server_load_reads_the_minute_totals(auth_client, tenants, registration):
    admin_headers = bearer(tenants.admin_token)
    key = bearer(tenants.first.key_token)
    owned = auth_client.post(
        "/v1/live/runs",
        json=registration | {"request_id": str(uuid4()), "sampling_interval_seconds": 0.25},
        headers=key,
    ).json()["run_id"]
    unassigned = auth_client.post(
        "/v1/live/runs",
        json=registration | {"request_id": str(uuid4())},
        headers=bearer(tenants.service_token),
    ).json()["run_id"]
    for run_id, token, samples in ((owned, key, 3), (unassigned, bearer(tenants.service_token), 1)):
        records = [event(run_id), *(sample(run_id, tick_ns=n) for n in range(samples))]
        response = auth_client.post(
            f"/v1/live/runs/{run_id}/records", json={"records": records}, headers=token
        )
        assert response.status_code == 200, response.text
    # Close the enterprise's run so it counts toward the per-run weight.
    store = auth_client.app.state.store
    with store.connect() as conn:
        conn.execute("UPDATE live_runs SET state='completed' WHERE run_id=%s", (owned,))

    response = auth_client.get(LOAD, params={"days": 7}, headers=admin_headers)
    assert response.status_code == 200, response.text
    load = response.json()
    totals = load["totals"]
    assert (totals["records"], totals["step_events"], totals["resource_samples"]) == (6, 2, 4)
    assert totals["batches"] == 2 and totals["runs_with_records"] == 2
    assert totals["runs_registered"] == 2
    assert load["window"]["days"] == 7
    assert sum(day["step_events"] + day["resource_samples"] for day in load["days"]) == 6
    assert sum(cell["step_events"] + cell["resource_samples"] for cell in load["hours"]) == 6
    busiest = load["busiest_minutes"][0]
    assert busiest["records"] <= 6 and busiest["tasks"][0]["task_id"] == "synthetic-tool-v1"
    senders = {sender["enterprise_id"]: sender for sender in load["senders"]}
    assert senders[str(tenants.first.enterprise_id)]["records"] == 4
    assert senders[None]["records"] == 2 and senders[None]["name"] is None
    assert senders[str(tenants.second.enterprise_id)]["records"] == 0
    assert sum(sender["payload_bytes"] for sender in load["senders"]) == (
        totals["step_payload_bytes"] + totals["sample_payload_bytes"]
    )
    assert [
        (group["sampling_interval_seconds"], group["runs"], group["median_resource_samples"])
        for group in load["weight"]
    ] == [(0.25, 1, 3.0)]
    storage = load["storage"]
    assert storage["payload_bytes"] == totals["step_payload_bytes"] + totals["sample_payload_bytes"]
    # History starts this week, so there is no complete week to estimate a pace from.
    assert storage["projection"] is None
    assert storage["weeks"][-1]["records"] == 6


def test_server_load_window_is_validated(auth_client, admin):
    for days in ("0", "367", "-1", "x"):
        assert auth_client.get(LOAD, params={"days": days}).status_code == 422
    assert auth_client.get(LOAD, params={"days": 366}).status_code == 200


def test_storage_projection_repeats_complete_weeks_only(auth_client, admin):
    seed = admin
    (run_id,) = seed.runs(None, 30 * DAY)
    # Weekly payloads written straight into the minute totals: 100, 0 (a silent week), 300.
    seed.run(
        "INSERT INTO live_record_minutes(run_id, minute, enterprise_id, step_events, "
        "resource_samples, step_payload_bytes, sample_payload_bytes, batches) "
        "SELECT %s, date_trunc('week', now(), 'UTC') - w * interval '7 days', NULL, 1, 0, b, 0, 1 "
        "FROM (VALUES (3, 100), (1, 300), (0, 50)) v(w, b)",
        (run_id,),
    )
    storage = auth_client.get(LOAD).json()["storage"]
    assert [week["payload_bytes"] for week in storage["weeks"]] == [100, 0, 300, 50]
    projection = storage["projection"]
    assert projection["pace_weeks"] == 3
    assert (projection["low_weekly_bytes"], projection["high_weekly_bytes"]) == (0, 300)
    assert projection["typical_weekly_bytes"] == pytest.approx(400 / 3)
    assert storage["payload_bytes"] == 450


def test_run_weight_counts_a_run_whole_when_it_began_before_the_window(auth_client, admin):
    seed = admin
    (run_id,) = seed.runs(None, 2 * DAY)
    # 30 samples the minute before today's window and 10 inside it: the run stored 40.
    seed.run(
        "INSERT INTO live_record_minutes(run_id, minute, enterprise_id, step_events, "
        "resource_samples, step_payload_bytes, sample_payload_bytes, batches) "
        "SELECT %s, date_trunc('day', now(), 'UTC') + m * interval '1 minute', NULL, 1, s, 100, "
        "s * 10, 1 FROM (VALUES (-1, 30), (0, 10)) v(m, s)",
        (run_id,),
    )
    load = auth_client.get(LOAD, params={"days": 1}).json()
    # The window itself still counts only what arrived in it.
    assert load["totals"]["resource_samples"] == 10
    [group] = load["weight"]
    assert group["runs"] == 1
    assert (group["median_step_events"], group["median_resource_samples"]) == (2.0, 40.0)
    assert group["median_sample_payload_bytes"] == 400.0


def test_window_starts_at_midnight_utc_in_a_daylight_saving_session(auth_client, admin):
    from datetime import UTC, datetime

    from psycopg.conninfo import conninfo_to_dict, make_conninfo

    store = auth_client.app.state.store
    options = conninfo_to_dict(store.dsn).get("options", "")
    store.dsn = make_conninfo(store.dsn, options=f"{options} -cTimeZone=America/New_York")
    with store.connect() as conn:
        # The shortest window whose first day lies across a New York daylight-saving change, so
        # `days - 1` calendar days in that zone is not a whole number of UTC days.
        days = conn.execute(
            "SELECT min(d) AS days FROM generate_series(1, 366) d WHERE "
            "extract(hour FROM (date_trunc('day', now(), 'UTC') - (d - 1) * interval '1 day') "
            "AT TIME ZONE 'UTC') <> 0"
        ).fetchone()["days"]
        today = conn.execute("SELECT date_trunc('day', now(), 'UTC') AS t").fetchone()["t"]
    assert days is not None
    load = auth_client.get(LOAD, params={"days": days}).json()
    start = datetime.fromisoformat(load["window"]["start"])
    # Exact UTC arithmetic: Python adds timedeltas to an aware datetime in its own zone.
    assert start == today.astimezone(UTC) - timedelta(days=days - 1)
    assert (start.astimezone(UTC).hour, start.utcoffset()) == (0, timedelta(0))
    assert datetime.fromisoformat(load["as_of"]).utcoffset() == timedelta(0)


def test_run_times_that_run_out_of_time_are_unavailable_and_the_rest_is_read(
    auth_client, admin, monkeypatch
):
    from agentwatch_worker import admin_analysis_store

    seed = admin
    enterprise_id, _ = seed.joined("timed-out")
    (run_id,) = seed.runs(enterprise_id, DAY, 1)
    seed.ticks(run_id, 0, 2_000_000_000)
    before, before_rows = health(auth_client)
    assert before["run_times_available"] is True
    assert before_rows["timed-out"]["activity"]["typical_run_seconds"] == pytest.approx(2.0)
    # A run-time statement slower than its (shortened) timeout, standing in for a large history.
    monkeypatch.setattr(admin_analysis_store, "RUN_TIME_STATEMENT_TIMEOUT", "50ms")
    monkeypatch.setattr(
        admin_analysis_store,
        "RUN_TIME_SQL",
        "SELECT NULL::uuid AS enterprise_id, 1.0 AS typical_run_seconds, 1 AS timed_runs "
        "FROM pg_sleep(1) WHERE %(week)s IS NOT NULL AND %(limit)s IS NOT NULL",
    )
    after, rows = health(auth_client)
    assert after["run_times_available"] is False
    activity = rows["timed-out"]["activity"]
    assert (activity["typical_run_seconds"], activity["timed_runs"]) == (None, 0)
    assert after["unassigned"]["activity"]["typical_run_seconds"] is None

    # Everything else is still read, and no rule changes its decision.
    def without_run_times(row):
        return {
            **row,
            "activity": {
                key: value
                for key, value in row["activity"].items()
                if key not in ("typical_run_seconds", "timed_runs")
            },
        }

    assert without_run_times(rows["timed-out"]) == without_run_times(before_rows["timed-out"])
    assert after["thresholds"] == before["thresholds"]


def test_run_times_are_available_when_read_in_time(auth_client, admin):
    body, _ = health(auth_client)
    assert body["run_times_available"] is True


def test_runs_declaring_equal_intervals_written_differently_are_one_group(auth_client, admin):
    seed = admin
    store = auth_client.app.state.store
    for declared in (1, 1.0, 0.5):
        run_id = uuid4()
        seed.run(
            "INSERT INTO live_runs(run_id, request_id, registration, state) "
            "VALUES (%s,%s,%s,'completed')",
            (
                run_id,
                uuid4(),
                Jsonb({"task_id": "synthetic", "sampling_interval_seconds": declared}),
            ),
        )
        seed.run(
            "INSERT INTO live_record_minutes(run_id, minute, enterprise_id, step_events, "
            "resource_samples, step_payload_bytes, sample_payload_bytes, batches) "
            "VALUES (%s, date_trunc('minute', now()), NULL, 1, 4, 10, 40, 1)",
            (run_id,),
        )
    with store.connect() as conn:
        written = conn.execute(
            "SELECT registration->>'sampling_interval_seconds' AS v FROM live_runs ORDER BY 1"
        ).fetchall()
    # The stored JSON really differs as text, which is what used to split the group.
    assert [row["v"] for row in written] == ["0.5", "1", "1.0"]
    weight = auth_client.get(LOAD, params={"days": 1}).json()["weight"]
    assert [(group["sampling_interval_seconds"], group["runs"]) for group in weight] == [
        (1.0, 2),
        (0.5, 1),
    ]


def test_customer_health_answers_503_when_the_database_times_out(auth_client, admin, monkeypatch):
    import psycopg
    from agentwatch_worker.admin_analysis_store import AdminAnalysisStore

    def timed_out(self):
        raise psycopg.errors.QueryCanceled("canceling statement due to statement timeout")

    monkeypatch.setattr(AdminAnalysisStore, "customer_health", timed_out)
    response = auth_client.get(HEALTH)
    assert response.status_code == 503
    assert response.json() == {"detail": "Database unavailable"}


def test_enterprise_ids_are_uuids(auth_client, admin):
    admin.joined("shape")
    _, rows = health(auth_client)
    assert UUID(rows["shape"]["enterprise_id"])
