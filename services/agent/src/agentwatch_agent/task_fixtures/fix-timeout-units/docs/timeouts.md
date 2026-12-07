# Request timeouts

## Units

The `timeout_ms` setting is in milliseconds. `timeout_seconds` converts it to seconds by
dividing by 1000 and keeps any fraction of a second, so a `timeout_ms` of 2500 is 2.5 seconds,
never 2 or 3 seconds.

## Missing setting

Every crawler settings file must set `timeout_ms`.
