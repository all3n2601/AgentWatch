"""Parse the job timeouts written in scheduler files."""

from units import UNIT_SECONDS


def parse_duration(text):
    """Return the number of seconds in a duration such as "90s" or "5m"."""
    count, unit = text[:-1], text[-1:]
    if not count.isdigit() or unit not in UNIT_SECONDS:
        raise ValueError(f"invalid duration: {text!r}")
    return int(count) * UNIT_SECONDS[unit]
