"""Numbered pages of search results for the catalog browser."""


def page(items, number, size):
    """Return the items shown on page `number` when each page holds `size` items."""
    if number < 1 or size < 1:
        raise ValueError("page number and size must be positive")
    start = number * size
    return items[start : start + size]
