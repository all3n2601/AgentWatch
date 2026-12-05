# Recipe tags

## Stored form

`normalize_tag` stores a tag in lowercase with single spaces between its words: spaces at
either end are removed, and every run of spaces inside the tag, however long, becomes one
space. So `  Green   Tea ` (three spaces inside) is stored as `green tea`. Tabs and line breaks
count as spaces.
