"""The shopping basket of the grocery checkout."""


def add_item(item, basket=None):
    """Add item to basket and return the basket."""
    if not basket:
        basket = []
    basket.append(item)
    return basket
