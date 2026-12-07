"""Phone numbers in the customer address book."""

from phone_format import REMOVED_CHARACTERS


def normalize_phone(text):
    """Return the stored form of a phone number a customer typed."""
    return "".join(character for character in text if character not in REMOVED_CHARACTERS)
