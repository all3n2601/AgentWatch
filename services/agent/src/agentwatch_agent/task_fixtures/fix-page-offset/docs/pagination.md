# Pagination

## Page numbers

Pages are numbered from 1. Page 1 starts at the first item, so page `number` starts at item
`(number - 1) * size` and holds at most `size` items. The last page holds whatever items remain.

## Out of range

A page after the last one is empty. A page number or size below 1 raises ValueError.
