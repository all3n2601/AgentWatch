"""Tags that readers attach to recipes."""


def normalize_tag(text):
    """Return the stored form of a tag a reader typed."""
    return text.strip().lower()
