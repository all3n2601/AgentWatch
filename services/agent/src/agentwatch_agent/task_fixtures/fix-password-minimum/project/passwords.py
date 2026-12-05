"""Password checks for the account signup form."""

MIN_LENGTH = 12


def is_long_enough(password):
    """Return whether password is long enough for the signup form."""
    return len(password) > MIN_LENGTH
