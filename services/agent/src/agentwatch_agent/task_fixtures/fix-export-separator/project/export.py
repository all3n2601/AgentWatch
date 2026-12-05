"""Lines of the contact list export."""

from export_settings import SEPARATOR


def export_line(fields, separator=SEPARATOR):
    """Return one exported line: the row's fields joined by separator."""
    return separator.join(fields)
