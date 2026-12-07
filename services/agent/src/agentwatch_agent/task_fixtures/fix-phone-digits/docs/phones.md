# Phone numbers

## Stored form

`normalize_phone` stores a phone number as its digits, with the `+` kept when the number
starts with one. Spaces, dashes, dots and brackets are removed, so `+1 (555) 123-4567` is
stored as `+15551234567` and `555.123.4567` as `5551234567`. The `+` is never removed.
