"""Price labels for the shop's receipts."""

import decimal

CENT = decimal.Decimal("0.01")


def format_price(amount):
    """Return the receipt label for amount, a decimal string such as "12.345"."""
    rounded = decimal.Decimal(amount).quantize(CENT, rounding=decimal.ROUND_DOWN)
    return f"{rounded} EUR"
