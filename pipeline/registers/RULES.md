# Rules for official school registers

Every register module in this folder follows these rules, so the map means the same thing in every country. The
module contract (META, fetch, build, and the matching and boundary functions for registers without coordinates) is in
`__init__.py`.
Finished examples: `cl_mineduc.py` (point register, small), `us_nces.py` (two files merged), `pe_escale.py` (services
collapsed to sites), `es_regions.py` (several regional sources in one module), `it_mim.py` (type-only register).

## What counts as a school (scope)

Keep primary and secondary schools, general and vocational, including special-education schools and combined schools.
Drop pre-primary-only units (kindergartens, nurseries, early-childhood centres), higher education, adult and
non-formal programmes, offices and other non-school work centres, and closed or inactive units. Where the register
has one row per service, shift or level at the same site, collapse to one row per site. Log every dropped or collapsed
record with `log.add(source, record_id, reason, detail)`; common reasons are `register_out_of_scope`,
`register_inactive` and `register_collapsed_to_site`. Flags (records kept but worth a look) end in `_flag`.

## Public or private (classification)

The target is the UIS/OECD classification, which goes by who controls and manages a school, not who funds it.
Every raw management value goes through `pipeline/crosswalks/<source>.csv` (`value,mgmt_type,group,note`).

| Raw situation | mgmt_type | group |
|---|---|---|
| Run by a public authority (state, region, municipality, ministry, army, public university) | `public` | `public` |
| Privately run and mostly publicly funded (voucher, concertado, aided, contract, Ersatzschule) | `private_government_dependent` | `private` |
| Privately run, not publicly funded (fee-paying, unaided, unrecognised) | `private_independent` | `private` |
| Privately run, funding unknown | `private_unspecified` | `private` |
| Run by a church or religious body | the matching private class | `religious` |
| Run by a community, NGO, cooperative or charity | the matching private class | `community` |
| Not recorded, ambiguous or conflicting | `unknown` | `unknown` |

Charter schools and similar publicly funded schools that national statistics count as public stay `public`, with a
note. Never infer a type from a school's name alone. A raw value missing from the crosswalk maps to unknown and is
logged once with its count (`register_unmapped_management_value_flag`).

## Sources and licences

- Include: open licences (public domain, CC BY, CC BY-SA, ODbL, OGL, Licence Ouverte, Datenlizenz Deutschland,
  IODL and similar) and official data with no stated licence (record `"Not stated"`; used with attribution).
- Exclude: non-commercial or no-derivatives licences, and data that needs a login, an API key or a signed agreement.
  Record the country in your report with the reason.
- Third-party copies of official data (for example a research portal's copy) are allowed when the copy's licence
  allows reuse; say so in META notes.
- Undocumented public endpoints (such as the JSON behind an official website's map) are allowed when they need no
  login, you send no more than a few hundred requests with a pause between them, and you do not get around a block,
  CAPTCHA or rate limit. Up to about 1,000 requests are allowed when the endpoint is a government's own public map, the
  requests are spaced at least 2 seconds apart, and every response is cached so later builds send none. Say exactly which endpoint you used in META notes, starting with "Undocumented endpoint:".
- Never scrape page by page at scale (thousands of HTML pages), never use headless browsers on dashboards.

## Registers without coordinates (type-only)

If a full register has a public/private field and a municipality code but no coordinates, write a type-only module
(META `kind: "type_only"`). It adds no schools; the pipeline gives its type to OpenStreetMap schools whose normalised
name matches exactly one register school in the same municipality. You also need an open boundary file for those
municipalities whose codes match the register's.

## Registers with approximate locations

A register with administrative codes can add schools at approximate positions if the register and its
boundary source are openly licensed. Set META `kind: "approximate"`, record both sources and their licences,
and provide `admin_polygons()` alongside `admin_codes()` and `normalize()`. The polygons are keyed by the
register's administrative codes and use WGS84.

First match within the area on a normalised name that is unique on both sides. Keep the OpenStreetMap
location and use the register's management class when known. Log the matched register record. For the
remaining schools, use one interior point of their area (`point_on_surface`) for every school in it. Do not spread
them around that point: generated spreads look like real clusters of schools. The map draws one ring per area and
type, sized by the number of schools. Log each record without a matching polygon. Set `loc_approx` on these schools
and use the `admin_area` precision label in downloads. A category such as nomadic or special needs describes the
population served. Classify ownership only when the register states it explicitly.

## Registers without a management field (locations only)

An official school list with coordinates but no public or private field is still worth a module: it puts schools on
the map that OpenStreetMap lacks. Map every record to `mgmt_type` unknown and group unknown through the crosswalk (one
row); a register school matched to an OpenStreetMap school keeps the OpenStreetMap type. Examples: `kh_moeys`,
`pg_doe`, `hn_se`. The source must still be official (a ministry, statistics office, or a programme such as GRID3
working with the government), openly licensed, and not derived from OpenStreetMap. Set META `coverage` if it misses
part of the country. Do not type a list where only one category is marked (for example only community schools)
and the rest are unknown: the Schools view colours each square by its most common known type, so that category
would look dominant. Leave the whole list unknown and say so in the crosswalk. A field that marks public and private
for some levels only (Malawi's primary schools) is fine.

## Engineering

- Download only through `common.fetch()` into `raw_dir(META)`; prefer dated file names so builds are reproducible.
- Coordinates in WGS84 decimal degrees; convert projected systems yourself (there is no pyproj; see the UTM inverse
  in `es_regions.py` or `it_mim.py`) and spot-check three known schools.
- Add a rough country bounding-box check (`register_coordinates_outside_country`).
- Builds must be deterministic: run the module twice and compare the parquet checksum.
- Do not change dependencies, `pipeline/*.py`, `registry_status.csv` or `history.csv`; report status lines instead.

## Report for each country checked

One CSV line in the `registry_status.csv` format:
`iso3,status,register_name,publisher,register_url,licence,has_coordinates,management_field,checked,notes`
with status `integrated` (module written and built), `available` (qualifies, not written), `partial` (exists with
gaps), or `none` (nothing open found), plus the build stats for modules you wrote.
