"""Decide which registry version a model-deploy lane puts on its Cloud Run service.

Pure decisions over plain values: the caller lists the registry package and reads the serving
revision's labels; nothing here talks to GCP. "Newest" is the version with the latest creation
time, ties broken by name, so the choice is deterministic. The production lane deploys only a
version that appears in the list it is given (the champion package's), never anything else.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

Lane = Literal["candidate", "production"]

PACKAGES: Mapping[Lane, str] = {
    "candidate": "attribution-candidate",
    "production": "attribution-champion",
}


@dataclass(frozen=True)
class RegistryVersion:
    name: str
    created: str  # RFC 3339 UTC, so lexicographic order is chronological order


@dataclass(frozen=True)
class Serving:
    version: str | None  # None when the service has no revision carrying a model version
    pinned: bool


@dataclass(frozen=True)
class Decision:
    action: Literal["deploy", "skip"]
    version: str | None
    reason: str
    pin: bool  # the pin state the service should carry after this decision


class DecisionError(ValueError):
    """The request cannot be honoured, so the run must fail rather than skip."""


def newest(versions: Sequence[RegistryVersion]) -> RegistryVersion:
    return max(versions, key=lambda version: (version.created, version.name))


def decide(
    lane: Lane,
    versions: Sequence[RegistryVersion],
    serving: Serving,
    requested: str | None,
    unpin: bool,
    manual: bool,
    rebuild: bool = False,
) -> Decision:
    """Return whether to deploy and which version.

    An automatic run deploys the newest version unless it is already serving or the service is
    pinned by an earlier manual rollback. A manual run deploys the requested version (default
    the newest) and pins the service only when that version is not the newest, so the next
    automatic run does not undo the rollback; `unpin` or omitting the version clears the pin.

    `rebuild` (manual runs only) deploys the target again when it is already serving, which is how
    a worker code change reaches a service whose model version did not change; the pin rule is
    unchanged. For any other target it has no effect.
    """
    if rebuild and not manual:
        raise DecisionError("rebuild is only for a manual run; an automatic run never rebuilds")
    package = PACKAGES[lane]
    names = {version.name for version in versions}
    if requested is not None and requested not in names:
        raise DecisionError(f"requested version {requested} is not in {package}")
    if not versions:
        suffix = ": no champion exists yet" if lane == "production" else ""
        return Decision("skip", None, f"no version in {package}{suffix}", pin=False)

    newest_name = newest(versions).name
    if not manual:
        return _decide_automatic(newest_name, serving)

    target = requested or newest_name
    pin = requested is not None and target != newest_name and not unpin
    if rebuild and target == serving.version:
        reason = (
            f"rebuild requested: {target} is serving; redeploying it with the current worker code"
        )
        return Decision("deploy", target, reason, pin)
    if target == serving.version and pin == serving.pinned:
        return Decision(
            "skip", target, f"requested version {target} is already serving with the same pin", pin
        )
    if requested is None:
        reason = f"no version requested; deploying the newest, {target}"
    elif pin:
        reason = f"requested version {target} is not the newest; pinning it"
    elif target == newest_name:
        clearing = "; clearing the pin" if unpin else ""
        reason = f"requested version {target} is the newest{clearing}"
    else:
        reason = f"requested version {target} is not the newest; unpin requested, so not pinning it"
    return Decision("deploy", target, reason, pin)


def _decide_automatic(newest_name: str, serving: Serving) -> Decision:
    if serving.pinned:
        return Decision(
            "skip",
            serving.version,
            f"service is pinned to {serving.version}; run manually to change or unpin it",
            pin=True,
        )
    if serving.version == newest_name:
        return Decision(
            "skip", newest_name, f"newest version {newest_name} is already serving", pin=False
        )
    serving_text = "nothing is serving" if serving.version is None else f"serving {serving.version}"
    return Decision(
        "deploy",
        newest_name,
        f"newest version {newest_name} is not serving ({serving_text})",
        pin=False,
    )
