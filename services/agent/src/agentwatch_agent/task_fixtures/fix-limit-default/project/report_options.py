"""Command-line options of the inventory report tool."""

from option_defaults import DEFAULTS


def parse_options(argv):
    """Return the report options: the defaults, overridden by --name=value arguments."""
    options = dict(DEFAULTS)
    for argument in argv:
        name, separator, value = argument.removeprefix("--").partition("=")
        if not argument.startswith("--") or not separator or name not in DEFAULTS:
            raise ValueError(f"unknown option: {argument!r}")
        options[name] = int(value) if name == "limit" else value
    return options
