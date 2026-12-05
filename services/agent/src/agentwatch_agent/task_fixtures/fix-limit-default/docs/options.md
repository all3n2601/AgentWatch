# Report options

## Arguments

Options are given as `--name=value`. The tool accepts `--format`, `--limit` and `--sort`; any
other option raises ValueError.

## Default limit

Without `--limit`, a report lists at most 50 rows. A limit of 0 would print an empty report,
and no limit at all would print the whole inventory, so neither is the default.

## Other defaults

Reports are plain text and sorted by name unless `--format` or `--sort` says otherwise.
