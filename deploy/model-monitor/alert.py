"""When a drift verdict alerts, and what the alert and the metrics say.

Pure functions over the `drift-verdict-v1` document (no I/O, no gcloud, no worker): the previous
verdict decides whether this one alerts, and the current one becomes metric points, a Slack
payload and a job summary.
"""

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

VERDICT_VERSION = "drift-verdict-v1"
REMINDER_INTERVAL = timedelta(hours=24)
TOP_FEATURES = 3
MIN_ALERT_YEAR = 2020  # before AgentWatch could have alerted; an earlier year is a corrupt value
MAX_TIMESTAMP_CHARACTERS = 64  # far above any ISO 8601 timestamp; bounds a hostile value
ALERTING = ("warn", "breach")
QUIET = ("insufficient_data", "no_reference")
STATUSES = ("ok", *ALERTING, *QUIET)
SLACK_ESCAPES = str.maketrans({"&": "&amp;", "<": "&lt;", ">": "&gt;"})


def isoformat(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat()


def usable_previous(previous: object, current: Mapping[str, Any]) -> dict | None:
    """The previous verdict when it is a well-formed, non-dry-run one for the same lane and model."""
    if not isinstance(previous, dict) or previous.get("version") != VERDICT_VERSION:
        return None
    # A dry run's verdict is ignored as previous state: nothing was sent for it. The workflow never
    # uploads one under the state artifact name either (monitor-model.yaml), so this is a backstop.
    if previous.get("dry_run"):
        return None
    if previous.get("status") not in STATUSES:
        return None
    same = all(previous.get(key) == current.get(key) for key in ("lane", "model_version"))
    return previous if same else None


def trusted_moment(raw: object, now: datetime) -> datetime | None:
    """The time in `raw`, or None when the value cannot be trusted.

    Only a timezone-aware ISO 8601 string from `MIN_ALERT_YEAR` on that is not after `now` is
    trusted: a naive one cannot be compared with `now`, one in the future would silence reminders
    (or a cooldown) until that time, and an extreme one (year 1 or 9999 with an offset) overflows
    when converted to UTC, which must read as unreadable rather than crash the run.
    """
    if not isinstance(raw, str) or len(raw) > MAX_TIMESTAMP_CHARACTERS:
        return None
    try:
        moment = datetime.fromisoformat(raw)
        if moment.tzinfo is None or moment.year < MIN_ALERT_YEAR or moment > now:
            return None
        isoformat(moment)  # the serialisation a carried-forward value will go through
    except (ValueError, OverflowError):
        return None
    return moment


def _alerted_at(previous: Mapping[str, Any], now: datetime) -> datetime | None:
    """The time of the previous alert, or None when the value cannot be trusted."""
    return trusted_moment(previous.get("alerted_at"), now)


def carried_alerted_at(previous: Mapping[str, Any] | None, now: datetime) -> str | None:
    """The previous alert's time, re-serialised as UTC, for a run that does not alert itself."""
    if previous is None:
        return None
    moment = _alerted_at(previous, now)
    return isoformat(moment) if moment is not None else None


def should_alert(
    previous: Mapping[str, Any] | None, current: Mapping[str, Any], *, now: datetime
) -> str | None:
    """ "changed", "reminder" or None.

    `insufficient_data` and `no_reference` are not an alert state: they never alert, and a
    previous one counts as no previous. A first run alerts only on warn or breach; afterwards a
    different status alerts (return to ok included) and an unchanged warn or breach reminds once
    24 hours have passed since the last alert (`alerted_at`; an unreadable one counts as due).
    """
    status = current.get("status")
    if status in QUIET:
        return None
    usable = usable_previous(previous, current)
    if usable is not None and usable["status"] in QUIET:
        usable = None
    if usable is None:
        return "changed" if status in ALERTING else None
    if usable["status"] != status:
        return "changed"
    if status not in ALERTING:
        return None
    alerted = _alerted_at(usable, now)
    return "reminder" if alerted is None or now - alerted >= REMINDER_INTERVAL else None


def metric_points(document: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Custom metric points (the workflow adds the `custom.googleapis.com/` prefix).

    Only what was measured is reported, since a zero would claim a reading that was never taken:
    no points without a model version to label them or for `no_reference`, only the rows read for
    `insufficient_data`, and every point for a decided verdict (`psi_max` needs at least one
    feature).
    """
    status, model_version = document["status"], document["model_version"]
    if model_version is None or status == "no_reference":
        return []
    labels = {"lane": document["lane"], "model_version": model_version}
    rows = {"metric": "agentwatch/drift/rows", "value": document["steps"], "labels": labels}
    if status == "insufficient_data":
        return [rows]
    features = document["features"]
    points: list[dict[str, Any]] = []
    if features:
        value = max(feature["psi"] for feature in features.values())
        points.append({"metric": "agentwatch/drift/psi_max", "value": value, "labels": labels})
    breached = sum(1 for feature in features.values() if feature["status"] == "breach")
    points.append(
        {"metric": "agentwatch/drift/breached_features", "value": breached, "labels": labels}
    )
    return [*points, rows]


def _escape(value: object) -> str:
    return str(value).translate(SLACK_ESCAPES)


def _top_features(document: Mapping[str, Any]) -> list[tuple[str, Mapping[str, Any]]]:
    return sorted(document["features"].items(), key=lambda item: -item[1]["psi"])[:TOP_FEATURES]


def slack_payload(document: Mapping[str, Any], reason: str, run_url: str) -> dict[str, str]:
    """The Slack message for an alert, in the shape of the deploy driver's slack.json."""
    breached = sum(1 for f in document["features"].values() if f["status"] == "breach")
    lines = [
        f"AgentWatch model drift, {document['lane']} lane ({reason}): {document['status']}.",
        f"Model {document['model_version']}, {breached} features breaching.",
        *(
            f"{name} PSI {feature['psi']:.3f} ({feature['status']})"
            for name, feature in _top_features(document)
        ),
        f"Run: {run_url or 'not available'}",
    ]
    return {"text": "\n".join(_escape(line) for line in lines)}


MARKDOWN_ESCAPES = str.maketrans(
    {"&": "&amp;", "<": "&lt;", ">": "&gt;", "`": "&#96;", "[": "&#91;", "]": "&#93;"}
)


def markdown_text(value: object) -> str:
    """Text from outside this driver, safe on one Markdown line: no HTML, code, link or heading."""
    text = " ".join(str(value).split()).translate(MARKDOWN_ESCAPES)
    return "\\" + text if text[:1] in ("#", "|") else text


def _names(names: Sequence[object]) -> str:
    return ", ".join(markdown_text(name) for name in names)


def summary_markdown(document: Mapping[str, Any], alert: str | None) -> str:
    lines = [
        f"## Model drift: {document['lane']}",
        "",
        f"- Verdict: {document['status']}",
        (
            f"- Model: {markdown_text(document['model_version'])} "
            f"({markdown_text(document['model_package'])})"
        ),
        f"- Live rows: {document['steps']} steps from {document['runs']} runs"
        f" in the last {document['window_hours']} h"
        + (
            f", read stopped early ({markdown_text(document['truncated_by'])})"
            if document["truncated"]
            else ""
        ),
        *([f"- Reason: {markdown_text(document['reason'])}"] if document["reason"] else []),
        *(
            [f"- Not scored (no live producer): {_names(document['unscored'])}"]
            if document["unscored"]
            else []
        ),
        f"- Alert: {alert or 'none'}",
        f"- Run: {document['run_url'] or 'not available'}",
        *(
            f"- {markdown_text(name)}: PSI {feature['psi']:.3f} ({feature['status']})"
            for name, feature in _top_features(document)
        ),
    ]
    return "\n".join(lines) + "\n"
