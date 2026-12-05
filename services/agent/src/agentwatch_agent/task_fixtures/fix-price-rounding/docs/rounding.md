# Price rounding

## Nearest cent

`format_price` rounds an amount to the nearest cent and always shows two decimals. An amount
exactly halfway between two cents rounds away from zero, so 0.125 shows as 0.13 and -0.125 shows
as -0.13. Cutting off the extra digits would undercharge every amount that is not already whole
cents.

## Input

Amounts arrive as decimal strings and are rounded with Python's `decimal` module, never as
floats.
