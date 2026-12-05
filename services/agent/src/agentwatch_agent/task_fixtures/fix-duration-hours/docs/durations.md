# Durations

## Units

`parse_duration` accepts a whole number followed by exactly one of three units: `s` for
seconds, `m` for minutes and `h` for hours. An hour is 3600 seconds, so `2h` is 7200 seconds.
There is no day unit: `d` is rejected.

## Rejected durations

Days are not accepted: a job that needs a day must be split into shorter jobs. A duration with
no number or an unknown unit raises ValueError.
