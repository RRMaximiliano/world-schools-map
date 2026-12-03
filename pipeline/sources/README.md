# Official school registers

`registry_status.csv` records, per country, whether an official school register could supply public or private
status where OpenStreetMap tags are missing. The page shows it in the Coverage by country table and the country card.

`status` takes one of these values:

| Value | Meaning |
|---|---|
| `integrated` | The register is in the pipeline and colours that country's schools |
| `available` | An open register with coordinates and a public/private field exists but is not yet integrated |
| `partial` | A register exists but lacks coordinates, bulk access or full coverage |
| `none` | No open register with coordinates and public/private status was found |

Countries absent from the file have not been checked yet. `checked` is the date of the last check (YYYY-MM-DD).
