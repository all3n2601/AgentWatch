"""Request timeouts of the web crawler."""

from time_units import MILLISECONDS_PER_SECOND


def timeout_seconds(settings):
    """Return the request timeout in seconds, given the crawler settings."""
    return settings["timeout_ms"] * MILLISECONDS_PER_SECOND
