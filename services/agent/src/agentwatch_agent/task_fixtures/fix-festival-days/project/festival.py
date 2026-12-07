"""The calendar of the summer music festival."""

from datetime import timedelta


def festival_days(first_day, last_day):
    """Return the dates of a festival that runs from first_day to last_day."""
    length = (last_day - first_day).days
    return [first_day + timedelta(days=offset) for offset in range(length)]
