# Contact export

## Separator

`export_line` joins a row's fields with a comma and no spaces, so the fields `Mira`, `Holt`
and `42` become `Mira,Holt,42`. A caller may pass another separator.

## Quoting

Fields are written as given; the export never adds quotes.
