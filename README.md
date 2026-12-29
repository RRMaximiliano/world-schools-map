# World schools map

Live site: https://www.rrmaximiliano.com/world-schools-map/

An interactive world map of public and private schools, built from open data. The site is static, with no server. It
uses MapLibre GL JS and PMTiles, and a Python and DuckDB pipeline builds every file it reads.

![Schools: one dot per quarter-degree square, coloured by the most common tagged type](docs/screenshot_schools.png)
![Layer A: private share of primary enrolment](docs/screenshot_layer_a.png)
![Individual schools in Paris, coloured by operator type](docs/screenshot_schools_paris.png)
![Country summary card for Kenya, dark mode](docs/screenshot_country_card.png)
![Layer B: OpenStreetMap schools, private share among schools with a known operator type](docs/screenshot_layer_b.png)
![Layer B: tag coverage, the share of mapped schools with a known operator type](docs/screenshot_coverage.png)

## What the two layers measure

The two layers measure different things, and the page labels each one.

| Layer | Estimand | Unit | Source |
|---|---|---|---|
| A. Students, by country | Share of enrolled students who attend private institutions, by level (pre-primary, primary, secondary), in each country's latest reported year | Country or territory | UNESCO Institute for Statistics (UIS), indicators `ETOIP.02.PR`, `ETOIP.1.PR` and `ETOIP.2T3.PR` |
| B. Schools on the map | Among schools on the map whose operator type is known, the share run by a non-state operator. Also the share with a known type, and schools per 1,000 km² | 1° squares at zoom 0 to 3, 0.25° squares from zoom 4, or states and provinces | OpenStreetMap `amenity=school` through QLever, combined with official school registers |

**The Schools view.** The page opens on a dot map modelled on the places-of-worship figure in Tristan Hotham's *Faith on
the map*. Each dot is a 0.25° square with at least one school. Its colour is the most common known operator type among
the square's schools, taken from an official register or an OpenStreetMap tag. The types are public, private,
religious, and community or NGO. A tie goes to the type listed first. The dot's size is the number of schools. A grey
dot is a square where no school has a known type. Buttons show one type at a time, sized by that type's count.

From zoom 8 the map draws each of the 3,835,683 schools as its own dot. Hovering over a school shows its name, raw type
and level. Clicking an OpenStreetMap school links to it on openstreetmap.org. Below zoom 5 the background is plain land
and sea, and the street map appears from zoom 5. The dots show where schools are mapped and tagged. They do not show a
share of students.

Layer A is a share of students. Layer B is a share of the schools on the map that have a known type. Private schools
are often smaller than public ones, so the two would differ even with complete data. The data are not complete. Where a
country's register lists only public schools, Layer B understates the non-state share, and the page says so.

**Years.** Layer A takes each country's latest year, so the map mixes years. Every tooltip shows the year. The "Year of
data" option colours countries by year, and the "Oldest year shown" option greys out older values. A UIS year is the
calendar year in which the school year ends.

## Using the map

The page uses Source Sans 3 for text, controls and numbers, with tabular figures, and Source Serif 4 for titles. Both
come from Google Fonts under the SIL Open Font Licence.

- The page has three views. Schools is the dot map. Enrolment shows the UIS private share of enrolment by country.
  Tagged share shows the private share, the share with a known type and the density of schools, by grid square or by
  state and province.
- Search finds any country and the 7,342 populated places in Natural Earth. Picking a country zooms to it and opens its
  card. From zoom 8, search also finds schools on screen by name.
- Clicking a country opens a card. The card gives the UIS private share for each level with its year, and flags any
  jump of 20 points or more. It counts the schools on the map by type, and names the source of each school's type.
- Clicking a school from zoom 8 pins its tooltip. For an OpenStreetMap school the tooltip links to the entry on
  openstreetmap.org, where anyone can correct it. Every pinned tooltip has a "report a problem" link that opens a
  GitHub issue with the school's record ID filled in.
- From zoom 8, a hollow ring marks the schools a register lists by locality without coordinates: one ring per
  locality, sized by the number of schools. "Show schools with approximate locations", in the Schools view's Map
  settings, hides the rings.
- Each country card links to that country's school list, a zip with a CSV, `sources.csv` and a README. "Download
  data", at the foot of the sidebar, has the whole world as a zipped CSV and as Parquet, with the licence terms and the
  citation. The files are assets of the `data-latest` release, and `pipeline/07_export.py` builds them.
- The URL stores the view, the options, the map position and the open country, so a copied link reopens the same map.
- "Coverage by country", at the foot of the sidebar, lists every country with its schools on the map, the share with a
  known type, the status of its official register and its latest enrolment year. The register checks are in
  `pipeline/sources/registry_status.csv` and `pipeline/sources/AUDIT_2026-12.md`. Below the table, a chart plots each
  country's non-state share of typed schools on the map against its UIS private share of primary enrolment. It
  includes the 123 countries with at least 50 typed schools and a UIS figure.
- The globe button under the zoom controls returns to the world view. "Reset", at the foot of the sidebar, also
  restores every option and closes the country card.
- If the school tiles fail to load, the page says so. The usual cause is a stopped local server.
- On wide screens the key sits in the sidebar under the controls. On screens narrower than 47.5rem (760 px), the
  controls become a bottom sheet and the key becomes a small card on the map.

## Definition of private and the crosswalk

The map uses the UIS and OECD classification. It asks who controls and manages a school, not who pays for it.

| Class (`mgmt_type`) | Meaning |
|---|---|
| `public` | Controlled and managed by a public authority |
| `private_government_dependent` | Privately managed, mostly publicly funded |
| `private_independent` | Privately managed, mostly privately funded |
| `private_unspecified` | Private, but the source cannot make the split |
| `unknown` | Type not recorded, or recorded ambiguously. Never imputed. |

- Layer A cannot split private schools, because UIS publishes only the private total.
- Layer B classifies register schools with each register's crosswalk in `pipeline/crosswalks/`. It classifies
  OpenStreetMap schools with [`pipeline/crosswalks/osm_operator_type.csv`](pipeline/crosswalks/osm_operator_type.csv),
  which maps 109 normalised `operator:type` values to `mgmt_type` and to a finer `osm_group`: public, private,
  religious, community or ngo_nonprofit. A note column explains each row that is not obvious.
- Among OpenStreetMap tags, only India's values make the split: `private_aided` is government-dependent, and
  `private_unaided` and `un_recognised` are independent. Many registers make it, among them Chile, Spain, the UK,
  Australia and Sweden. Every other private school is `private_unspecified`.
- The Tagged share view offers two definitions of private. The default counts all non-state operators, as UIS does.
  The other counts only `operator:type=private`.
- Rows marked `OPEN QUESTION` in the crosswalk are judgement calls for the project owner. They classify US charter
  schools as public, First Nations band-operated schools as public, religious operators as private and community
  operators as private.
- `data/processed/operator_type_values.csv` lists every raw value with its class and count. Values missing from the
  crosswalk stay `unknown` and are logged as `unmapped_operator_type_value_flag`.

The page's About panel has the same country notes:

- **Netherlands.** Most schools are privately governed and publicly funded. UIS reports 74.4% of primary students in
  private schools for 2024, against 0.3% for 2022, because the Netherlands changed how it reports these schools.
- **Chile.** The voucher-funded *particular subvencionado* schools are government-dependent private schools.
- **Australia and Ireland.** Both have large Catholic school systems and classify them in opposite ways. Australia
  reports its Catholic schools as private. Ireland reports its state-funded, church-patroned primary schools as public,
  and UIS gives it 1.0% private.
- **United Kingdom.** England reports its academies as government-dependent private, so the private share has risen in
  every year since 2012.
- **Lagos and Pakistan.** Official data miss many unregistered low-fee private schools.

Layer A flags any latest value 20 or more points away from the previous one, and the map hatches it. This build flags
pre-primary in BMU, MLI, NLD, SSD and SWZ, primary in NLD, SOM and UGA, and secondary in NLD.

## Run it locally

Requirements:

- [uv](https://docs.astral.sh/uv/). `.python-version` pins Python 3.12, and `pyproject.toml` and `uv.lock` pin the
  dependencies.
- [tippecanoe](https://github.com/felt/tippecanoe) 2.17 or later, for the PMTiles files (`brew install tippecanoe`).
  This build used 2.79.0.
- Optional: Node 22 or later and Google Chrome, for `tools/screenshot.mjs`.

```sh
uv sync
uv run python pipeline/run_all.py            # rebuild everything; raw downloads are cached in data/raw/
uv run python pipeline/run_all.py --refresh  # download every source again first (a new data vintage)
uv run python pipeline/serve.py              # http://127.0.0.1:8000, serving the byte ranges that PMTiles needs
```

Most of a run from cached files goes to `03b_registers.py`, which builds 181 registers, and to tippecanoe. A run with
`--refresh` downloads about 3.4 GB and sends up to about 1,000 spaced requests to some government map servers, so it
takes much longer. `python -m http.server` does not work, because it ignores HTTP Range requests.

`site/` is a static site that any host supporting Range requests can serve. `site/data/schools_points.pmtiles` is
about 192 MB, too large for git, so run the pipeline, or at least `04b_points.py`, before serving or deploying.

Screenshot: `node tools/screenshot.mjs http://127.0.0.1:8000/ out.png 1440 860`

## Publishing

GitHub Pages hosts the site through `.github/workflows/pages.yml`, which deploys `site/` on every push to `main`.
`site/data/schools_points.pmtiles` stays out of git. It is an asset of the GitHub release tagged `data-latest`, and the
workflow downloads it before deploying. After a rebuild:

```sh
gh release upload data-latest site/data/schools_points.pmtiles --clobber
gh release upload data-latest data/export/*.zip data/export/schools_world.parquet --clobber   # downloads
tar -czf /tmp/register_builds.tar.gz -C data/interim/registers . && gh release upload data-latest /tmp/register_builds.tar.gz --clobber   # refresh fallback
git add -A && git commit -m "New data build" && git push   # or: gh workflow run pages.yml
```

A build meant for citation also gets its own release, tagged `data-<build date>`, for example `data-2026-12-04`. It
holds the two world files and never changes, so a citation keeps working after `data-latest` moves on.
`CITATION.cff` gives the reference.

**Monthly refresh.** `.github/workflows/refresh.yml` runs on the 3rd of every month. It downloads every source again,
rebuilds the data and runs `tools/refresh_gate.py`, which compares the new build with the one in git. The gate refuses
to publish when the world total moves by more than 3%, when a country with at least 1,000 schools loses more than 15%
of them or 15 points of its known-type share, or when a register with at least 500 schools loses more than 20% or
disappears. A source that cannot be reached keeps last month's download. A point register with no earlier download
keeps its last published build, which the release `data-latest` holds as `register_builds.tar.gz`. The report lists
both cases. When the gate passes,
the workflow uploads the new files, creates a dated release, commits the data and redeploys the site. When the run
fails, it publishes nothing and opens an issue with the report. A manual run from the Actions tab builds and reports
without publishing unless "publish" is ticked. The figures in this README are from the last build of 4 December 2026. The
site, `SOURCES.md` and the download files carry the figures of the latest build.

## Pipeline

| Step | What it does | Main outputs |
|---|---|---|
| `01_download.py` | Downloads UIS, World Bank, Natural Earth and OpenStreetMap through QLever: one SPARQL query per element type, plus ID lists to reconcile them. Records the URL, time, size and SHA-256 of every file in `data/raw/manifest.json`. | `data/raw/**`, not in git |
| `02_countries.py` | Layer A: the latest UIS value per country and level, with its year, UIS flags and jump flag, and a World Bank cross-check | `data/processed/private_enrolment_latest.csv`, `private_enrolment_all_years.csv`, `stats_layer_a.json` |
| `03_schools.py` | OpenStreetMap schools: parse, reconcile, apply the crosswalk, assign a country from Natural Earth 1:10m, remove duplicates | `data/processed/schools_osm.parquet` (40 MB, not in git), `stats_schools.json`, `operator_type_values.csv` |
| `03b_registers.py` | Downloads and builds the official registers, matches OpenStreetMap schools to them and writes the combined table | `data/processed/schools.parquet` (not in git), `stats_registers.json`, `data/logs/drops_registers.csv.gz`, `drops_matching.csv.gz` |
| `04_grid.py` | 1° and 0.25° grids as PMTiles, and counts by country | `site/data/schools_grid.pmtiles`, `data/processed/grid_*.csv`, `osm_by_country.csv` |
| `04b_points.py` | Every school as a point, with its type, name, raw type value, level and ID, for zoom 8 and closer | `site/data/schools_points.pmtiles` (about 192 MB, not in git), `stats_points.json` |
| `04c_regions.py` | Schools by Natural Earth first-level region, a state or province, with the same counts as the grid squares | `site/data/regions.pmtiles`, `data/processed/regions.csv`, `stats_regions.json` |
| `05_site.py` | Country GeoJSON from Natural Earth 1:50m with the Layer A values and school counts, and `meta.json` | `site/data/countries.geojson`, `site/data/meta.json`, `data/processed/summary.json` |
| `06_checks.py` | Checks that every count reconciles with the drop logs and the site data, and stops the run if one does not | none |
| `07_export.py` | Download files: one zip per country and one for the world, each with a CSV, `sources.csv` and a README, plus a Parquet file of every school. The zips carry a fixed timestamp, so an unchanged build gives identical files. | `data/export/*` (release assets, not in git), `site/data/downloads.json` |

**Why QLever.** The public QLever endpoint for the OpenStreetMap planet, run by the University of Freiburg with
osm2rdf, returns all 1.45 million `amenity=school` features in about one minute. It computes centroids for ways and
relations on the server. The alternative is a planet download of about 80 GB and an osmium run. The public Overpass
servers limit run time and memory, so a global query of this size fails there. This build uses the index
`planet-260921`, of 21 September 2026. Hotham's religion map uses the same endpoint.

**Determinism.** Every step overwrites its outputs and never appends. Rows are sorted on unique keys, `source_id` for
schools and `y, x` for grid squares, and every tie is broken by a stated rule. Two full runs from the same raw files
gave byte-identical CSV, JSON, drop logs, GeoJSON and PMTiles. No step is random, so there is no seed.

**Drop logs.** `data/logs/drops_<stage>.csv` has the columns `stage, source, record_id, reason, detail`. A reason
ending in `_flag` marks a record that is kept and flagged. Every other reason marks a removed record.

| Reason | Count | Meaning |
|---|---:|---|
| `no_geometry_in_qlever` | 16 | OpenStreetMap school with no geometry in the index, so it cannot be placed |
| `duplicate_within_osm` | 27,763 | Same normalised name within 250 m as a better record. An area beats a node, then the lowest ID wins. |
| `operator_type_merged_from_duplicate_flag` | 1,068 | The kept record had no `operator:type` and takes the value of its dropped duplicate |
| `no_country_match_flag` | 641 | No Natural Earth country within 0.1°, offshore or on small islands. Kept without a country. |
| `unmapped_operator_type_value_flag` | 194 values | Rare `operator:type` values missing from the crosswalk, kept as unknown |
| `suspicious_lat_equals_lon_flag` | 1 | Latitude equals longitude, a common entry error. Kept as mapped. |
| `aggregate_not_country`, `boundary_without_uis_value`, `uis_unit_without_separate_boundary` | Layer A | For example, the French overseas departments have UIS values but sit inside France's polygon |

## Official school registers

`DECISIONS.md` records every judgement call, with its evidence and how to reverse it: the matching rules, the scope
and classification of each country's register, and the sources not used.

135 countries and territories use at least one of 181 official school registers. `SOURCES.md`, written by the build,
lists each register with its version, retrieval date, licence, rows used and agreement with OpenStreetMap tags, and a
dated history. `pipeline/sources/registry_status.csv` records the check of all 240 countries and territories on the
map, with the reason wherever no usable open register was found. The page's coverage table shows the same status.

There are four kinds of register:

- **Point registers.** 145 registers give coordinates. Their schools replace the matching OpenStreetMap schools, and
  the rest are added. A register that covers only some regions, or only public schools, is marked as partial.
- **Type-only registers.** 34 registers list schools with public or private status but no coordinates. Examples are
  Italy, Portugal, Ukraine, the Philippines, Bangladesh, Nepal, Ghana, Niger, Morocco, Taiwan, Zhejiang in China, much of the
  Balkans and the Caucasus, and Spain's national register in regions without an open file. They add no schools. An
  OpenStreetMap school takes the register's status when its name matches exactly one register school in the same
  municipality and no other OpenStreetMap school there has that name. 39,884 schools got their type this way.
- **Location-only registers.** Angola, Zimbabwe, Sierra Leone, Liberia, Cambodia, Papua New Guinea, Samoa, Honduras,
  Konya, İzmir and Muğla in Turkey, and most of Zambia publish coordinates without a management field. So do eight
  of the twelve Pacific Island countries and territories in the Pacific Community's school file, including Fiji, the
  Solomon Islands and Tonga ([Pacific Data Hub](https://pacificdata.org/data/dataset/geographic-mapping-of-school-locations-in-the-pacific),
  ODC-By). That file records public or private status for the other four: Micronesia, the Marshall Islands, Niue
  and Palau. Schools from location-only registers
  have an unknown type unless a matched OpenStreetMap school has one. The same rule applies to German register
  records whose state list has no ownership field.
- **Approximate-location registers.** Sudan's and Ethiopia's ministries list schools by locality without
  coordinates; together they add 58,728 schools at approximate locations. Ethiopia's list (2023, via OCHA) has 39,378
  placed schools across 964 districts and no ownership field, so their type is unknown. Sudan's register lists 19,379
  schools by locality. 16
  have no usable locality code and are dropped. 13 match exactly one OpenStreetMap school by name in their locality,
  which keeps its location. The other 19,350 share one point inside their locality, and the map draws one hollow ring
  per locality, sized by the number of schools. The downloads give each school that point and mark it `admin_area` in
  `location_precision`. The register's status field says "nongovernmental" or "normal", never "government". By the
  project owner's decision, "normal" schools count as public under a sub-level, `public_inferred`, which tooltips,
  the country card and the downloads show separately. Nomadic, Quranic and other population categories stay unknown.

`pipeline/03b_registers.py` combines the registers with OpenStreetMap. An OpenStreetMap school within 75 m of a
register school, or within 400 m with a similar name, is the same school, and the register record replaces it. A
similar name means a Jaro-Winkler similarity of 0.88 or more. A second tier catches probable duplicates. 724,111
OpenStreetMap schools matched, 27,465 of them in the second tier, and `data/logs/drops_matching.csv.gz` lists every
match.

OpenStreetMap schools with no match stay on the map. In countries whose register covers the whole country, the page
labels them "OpenStreetMap only" and hides them by default; a switch in Map settings shows them. This build has
162,459. Where a matched OpenStreetMap
school had an `operator:type` tag, the tag agreed with the register on public against non-state for 92% to 100% of
schools in most countries. `DECISIONS.md` explains the exceptions: Ireland, Hong Kong, Kenya, Peru, the Netherlands,
Ecuador, Mali, Nigeria, Ukraine and DR Congo. In each of them the map uses the register's type.

Some registers list only public schools: Pakistan, Thailand, Malaysia, Sri Lanka, Tunisia, Uruguay and the US
territories. No private register balances them, so the Tagged share view understates the private share in those
countries. The Enrolment view uses UNESCO figures and is the one to compare across countries.

The map holds 3,835,683 schools, and 79.4% have a known public or private type. 1,419,681 come from OpenStreetMap,
and register records replaced 738,362 of them. 3,154,364 come from registers, 58,728 of them at approximate locations.

## Common schema

`data/processed/schools.parquet`, which combines OpenStreetMap and the registers, begins with these columns.

| Column | Type | Notes |
|---|---|---|
| `source` | text | `osm` or a register ID such as `us_nces`, one per module in `pipeline/registers/`. Type-only registers add no rows. |
| `source_id` | text | Unique within `source`: `node/123`, an NCES ID, a UDISE code and so on |
| `country_iso3` | text | ISO 3166-1 alpha-3, or Natural Earth's `ADM0_A3` code where none exists, such as `KOS` |
| `lat`, `lon` | double | WGS84. Ways and relations use their centroid. |
| `level` | text | `pre_primary`, `primary`, `secondary`, `multiple` or `unknown` |
| `mgmt_type_raw` | text | The source's own value, verbatim |
| `mgmt_type` | text | The UIS and OECD class, from `pipeline/crosswalks/<source>.csv` |
| `year` | int | Reference year. For OpenStreetMap, the snapshot year. |

To add a register, write `pipeline/registers/<source>.py` with the contract in `pipeline/registers/__init__.py`: a
`META` dict, `fetch()` and `build()`. Then add `pipeline/crosswalks/<source>.csv` and a line in
`pipeline/sources/history.csv`. `03b_registers.py` picks up the module on the next run. `pipeline/registers/RULES.md`
has the rules every register follows.

## Sources and licences

| Source | Used for | Licence and attribution |
|---|---|---|
| UNESCO Institute for Statistics, Data API, release 20261125, published 2026-11-25 | Layer A | CC BY-SA 3.0 IGO. The files derived from it, `private_enrolment_*.csv` and the Layer A values in `countries.geojson`, are shared under the same licence. |
| World Bank WDI: `SE.PRE/PRM/SEC.PRIV.ZS`, `SP.POP.TOTL` | Cross-check of Layer A, and population for densities | CC BY 4.0, © World Bank |
| OpenStreetMap, through QLever (University of Freiburg) | Layer B | © OpenStreetMap contributors, ODbL 1.0. `schools.parquet`, `grid_*.csv`, `osm_by_country.csv`, `schools_grid.pmtiles` and the download files are derived databases under the ODbL. |
| Official school registers | Layer B | Each register keeps its publisher's terms. `SOURCES.md` lists them, and every download file repeats them in `sources.csv`. |
| Department of Education (DepEd), Planning Service, Education Management Information System Division (EMISD), *SY 2024-2025 List of Schools with Longitude & Latitude* | Layer B, public school locations in the Philippines | Released to Rony Rodriguez-Ramirez under Freedom of Information request FOI-2026-12-0497 on 21 December 2026. DepEd states no licence, so the map credits DepEd EMISD wherever it shows these schools. The list covers public schools only, because DepEd does not hold coordinates for private schools. The workbook itself is not redistributed. |
| Natural Earth admin-0 countries at 1:10m and 1:50m, admin-1 states and provinces at 1:10m, and populated places (v5.x) | Boundaries, regions and search | Public domain. Natural Earth draws de facto boundaries, and the map takes no position on any dispute. |
| OpenFreeMap "positron" base map | Page background | © OpenMapTiles, data © OpenStreetMap contributors. The page loads it at runtime and falls back to a plain background if it is unreachable. |
| MapLibre GL JS 4.7.1, PMTiles 3.2.1, from unpkg | Front end | BSD-3-Clause |
| UNICEF and ITU Giga school locations | Not used | The API (`uni-ooi-giga-maps-service.azurewebsites.net/api/v1/schools_location/...`) answers `401 Access denied. Token is missing.` without a registered key. Giga says its 2.1 million locations come from about 50 government bodies, OpenStreetMap and its own AI model, so the terms likely differ by country. Using it needs a key and a licence check for each country. |
| Tristan Hotham, *Faith on the map* ([site](https://maps.tristanhotham.com/religion-map/), [code](https://github.com/Tristan-Hotham/religion-map), [paper](https://doi.org/10.5281/zenodo.23842991)) | Inspiration | His code is MIT-licensed, and none of it was copied. The map borrows four ideas: QLever for the global OpenStreetMap pull, the dot map of quarter-degree squares coloured by the most common tagged category and sized by count, density per 100,000 people, and a caveats panel up front. The page legend, the About panel, `site/app.js` and `pipeline/04_grid.py` credit him. |

The code is MIT-licensed (see `LICENSE`). The data files keep their sources' licences, listed in `LICENSE` and above.

## Known limitations

- **OpenStreetMap coverage is uneven.** In OpenStreetMap alone, schools per 100,000 people range from 42.2 in Latin
  America and the Caribbean and 40.5 in Europe and Central Asia down to 4.5 in South Asia. OpenStreetMap has 37,215
  schools in India, and India's UDISE+ register, which the map uses, has 1.37 million. Only 25.0% of OpenStreetMap
  schools have a usable `operator:type`. Most tags come from national imports: 84% of OpenStreetMap schools in France
  and 90% in the Philippines have a known type, against 1.5% in China and 2.2% in Peru.
- **The tagged schools may be a selective sample.** Where few schools are tagged, they may be tagged because they are
  private, or because they are public. The Tagged share view hides squares with fewer than 5 typed schools by
  default, and the coverage option shows where this applies.
- **Duplicates are found by name.** Unnamed duplicates of a node and an area remain. Two different schools with the
  same name within 250 m are merged, for example a primary and a secondary school that share a campus and a name.
- **Country assignment uses Natural Earth 1:10m.** 18,351 OpenStreetMap schools, 1.3%, lie just outside every outline,
  mostly on coasts, and take the nearest country within 0.1°. 641 have no country.
- **Layer A follows each country's reporting.** Similar school systems can be classified differently, as in Ireland
  and the Netherlands, and one reclassification can move a series by tens of points.
- **Some UIS units are not drawn.** Units without their own Natural Earth 1:50m polygon are missing: the French
  overseas departments, Gibraltar, Tokelau and the former Netherlands Antilles. The French overseas departments take
  France's colour.
- **Layer B counts schools, not students.** Neither OpenStreetMap nor most registers give enrolment.
