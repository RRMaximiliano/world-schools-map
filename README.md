# World schools map

Live site: https://www.rrmaximiliano.com/world-schools-map/

An interactive world map of public and private schooling, as far as open data allow. It is a static site with
no server, built with MapLibre GL JS and PMTiles from a reproducible Python and DuckDB pipeline.

![Schools: one dot per quarter-degree square, coloured by the most common tagged type](docs/screenshot_schools.png)
![Layer A: private share of primary enrolment](docs/screenshot_layer_a.png)
![Individual schools in Paris, coloured by operator type](docs/screenshot_schools_paris.png)
![Country summary card for Kenya, dark mode](docs/screenshot_country_card.png)
![Layer B: OpenStreetMap schools, private share among schools with a known operator type](docs/screenshot_layer_b.png)
![Layer B: tag coverage, the share of mapped schools with a known operator type](docs/screenshot_coverage.png)

## What the two layers measure

The two layers measure different things. The page labels each one, so neither can be read as the other.

| Layer | Estimand | Unit | Source |
|---|---|---|---|
| **A. Students, by country** | Share of enrolled **students** attending private institutions, by level (pre-primary, primary, secondary), in each country's **latest reported year** | Country or territory | UNESCO Institute for Statistics (UIS) `ETOIP.02.PR`, `ETOIP.1.PR`, `ETOIP.2T3.PR` |
| **B. Mapped schools, gridded** | Among **schools on the map whose operator type is known**, the share run by a non-state operator; plus type coverage (share known) and density (schools per 1,000 km²) | 1° squares (zoom 0–3), 0.25° squares (zoom 4+) | OpenStreetMap `amenity=school` via QLever, combined with official school registers (see below) |

**Schools dot map (the opening view).** Modelled on the places-of-worship figure in Tristan Hotham's *Faith on the
map*. Each dot is a 0.25° square with at least one school on the map. It is coloured by the most common *known*
operator type among its schools (from an official register or an OpenStreetMap tag): public, private, religious, or
community/NGO, with ties going to the earlier type in that order. It is sized by the number of schools. Grey dots are
squares where no school has a known type. Buttons show one type at a time, sized by that type's count. From zoom 8,
every school is drawn individually (3,782,711 in all). Hovering shows the name, the raw type and the level;
clicking an OpenStreetMap school opens it on openstreetmap.org. Below zoom 5 the background is plain land and sea; the street map takes over from zoom 5.
The dots show where schools are mapped and tagged, not shares.

Layer A is a share of students. Layer B is a share of schools on the map with a known type. Private schools are often
smaller than public ones, so the two would differ even with complete data, and the map is not complete: where a
country's official register lists only public schools, Layer B understates the non-state share, and the page says so.

**Years.** Layer A takes each country's latest year, so the map mixes years, and it says so. Every tooltip shows
the year. A "Year of data" view colours countries by year, and an "Oldest year shown" filter greys out stale values.
A UIS "year" is the calendar year in which the school year ends.

## Using the map

The page is set in Source Sans 3 for text, controls and numbers (with tabular figures), and Source Serif 4 for the
titles. Both come from Google Fonts under the SIL Open Font Licence.

- Three views: **Schools** (dot map), **Enrolment** (UIS private share of enrolment by country) and **Tagged share**
  (private share, tag coverage and density of OpenStreetMap schools by grid square).
- Search finds any country or one of the 7,342 Natural Earth populated places. Picking a country zooms to it and opens
  its summary. From zoom 8, where the school points are loaded, it also finds schools in view by name.
- Clicking a country opens a summary card. It shows the UIS private share for each level with its year, a flag for
  any jump of 20 points or more, and the mapped OpenStreetMap schools by operator type with tag coverage and density.
- Clicking a school (zoom 8 and closer) pins a tooltip with a link to the feature on openstreetmap.org, where anyone
  can correct it, and a "report a problem" link that opens a GitHub issue with the school's record ID filled in.
- Each country card links to that country's school list (a zip with a CSV, `sources.csv` and a README). "Download
  data", at the foot of the sidebar, has the whole world as a zipped CSV and as Parquet, the licence terms and the
  citation. The files are assets of the `data-latest` release; `pipeline/07_export.py` builds them.
- The URL keeps the view, options, map position and open country, so a copied link reopens the same map.
- "Coverage by country", at the foot of the sidebar, lists every country with its mapped schools, the share with a
  tagged type, the status of an official school register and the latest enrolment year. The register checks are in
  `pipeline/sources/registry_status.csv`, explained in `pipeline/sources/AUDIT_2026-12.md`. Below the table, a
  chart sets each country's non-state share of typed schools on the map against its UIS private share of primary
  enrolment (countries with at least 50 typed schools), to show where the map's types can be trusted.
- The globe button under the zoom controls flies back to the world view. "Reset the map", at the foot of the
  sidebar, also restores every option and closes the country summary.
- If the school tiles fail to load, most often because the local server has stopped, the page says so instead of
  showing an empty map.
- The legend sits in the sidebar under the controls. On screens narrower than 47.5rem (760px), the controls become a
  bottom sheet and the legend becomes a small collapsible card on the map.

## Definition of private and the crosswalk

The target classification is the UIS/OECD one, based on who controls and manages a school rather than who funds it:

| Class (`mgmt_type`) | Meaning |
|---|---|
| `public` | Controlled and managed by a public authority |
| `private_government_dependent` | Privately managed, mostly publicly funded |
| `private_independent` | Privately managed, mostly privately funded |
| `private_unspecified` | Private, but the source cannot make the split |
| `unknown` | Type not recorded, or recorded ambiguously. Never imputed. |

- **Layer A** cannot make the split, because UIS publishes the private total. It therefore combines both kinds of private.
- **Layer B** classifies official register schools with each register's crosswalk in `pipeline/crosswalks/`, and
  OpenStreetMap schools with [`pipeline/crosswalks/osm_operator_type.csv`](pipeline/crosswalks/osm_operator_type.csv).
  That file maps 109 normalised `operator:type` values to `mgmt_type`, with a finer `osm_group` (public, private,
  religious, community, ngo_nonprofit). A note column explains each non-obvious row. The split is possible only for
  India's `private_aided` (government-dependent) and `private_unaided`/`un_recognised` (independent) among OpenStreetMap
  tags; many official registers make it (Chile, Spain, the UK, Australia, Sweden and others). Everything else private is
  `private_unspecified`. The map offers two definitions of private:
  - all non-state operators (the default, consistent with UIS);
  - `operator:type=private` only.
- Rows marked `OPEN QUESTION` in the crosswalk are judgement calls for the project owner: US charter schools →
  public, First Nations band-operated schools → public, religious → private, community → private.
- `data/processed/operator_type_values.csv` lists every raw value seen with its class and count. Values not in the
  crosswalk stay `unknown` and are logged (`unmapped_operator_type_value_flag`).

Country notes, also in the page's About panel:

- **Netherlands.** Most schools are privately governed but publicly funded. UIS reports 74.4% private in primary for
  2024, against 0.3% for 2022: a reporting reclassification.
- **Chile.** Voucher-funded *particular subvencionado* schools are government-dependent private.
- **Australia, Ireland.** Both have large Catholic systems, classified in opposite ways. Australia reports its
  Catholic schools as private; Ireland reports its state-funded, church-patroned primary schools as public (1.0% private).
- **United Kingdom.** England's academies count as government-dependent private, so the share has risen every year since 2012.
- **Lagos and Pakistan.** Unregistered low-fee private schools are undercounted in official data.

Layer A flags any latest value that is 20 or more points from the previous observation, and the map hatches it.
Flagged in this build: pre-primary BMU, MLI, NLD, SSD, SWZ; primary NLD, SOM, UGA; secondary NLD.

## Run it locally

Requirements:

- [uv](https://docs.astral.sh/uv/). Python 3.12 is pinned in `.python-version`, dependencies in `pyproject.toml` and `uv.lock`.
- [tippecanoe](https://github.com/felt/tippecanoe) ≥ 2.17 for PMTiles output (`brew install tippecanoe`). This build used v2.79.0.
- Optional: Node 22+ and Google Chrome, for `tools/screenshot.mjs`.

```sh
uv sync
uv run python pipeline/run_all.py            # rebuild everything; raw downloads are cached in data/raw/
uv run python pipeline/run_all.py --refresh  # re-download every source first (new data vintage)
uv run python pipeline/serve.py              # http://127.0.0.1:8000 (serves byte ranges, which PMTiles needs)
```

A full run from cached raw files takes about a minute. With `--refresh` it adds about two minutes of downloads.
`python -m http.server` will not work, because it ignores HTTP Range requests.
`site/` is a self-contained static site; any static host that supports Range requests can serve it. `site/data/schools_points.pmtiles` is about 155 MB, too large for git, so run the pipeline (or `04b_points.py`) before serving or deploying.

Screenshot: `node tools/screenshot.mjs http://127.0.0.1:8000/ out.png 1440 860`

## Publishing

GitHub Pages hosts the site through `.github/workflows/pages.yml`, which deploys `site/` on every push to `main`.
`site/data/schools_points.pmtiles` (about 155 MB) stays out of git. It is an asset on the GitHub Release tagged
`data-latest`, and the workflow downloads it before deploying. After rebuilding the data:

```sh
gh release upload data-latest site/data/schools_points.pmtiles --clobber
gh release upload data-latest data/export/*.zip data/export/schools_world.parquet --clobber   # downloads
git add -A && git commit -m "New data build" && git push   # or: gh workflow run pages.yml
```

Each build that is meant to be cited also gets its own release, tagged `data-<build date>` (for example
`data-2026-12-04`), holding the two world files. Those never change, so a citation of a build keeps working after
`data-latest` moves on. `CITATION.cff` gives the reference.

## Pipeline

| Step | Does | Main outputs |
|---|---|---|
| `01_download.py` | Downloads UIS, World Bank, Natural Earth, and OSM via QLever (one SPARQL query per element type, plus ID lists for reconciliation). Records URL, time, size and SHA-256 in `data/raw/manifest.json`. | `data/raw/**` (git-ignored) |
| `02_countries.py` | Layer A: latest UIS value per country and level, with year, UIS flags and jump flag; World Bank cross-check | `data/processed/private_enrolment_latest.csv`, `private_enrolment_all_years.csv`, `stats_layer_a.json` |
| `03_schools.py` | Layer B points: parse, reconcile, crosswalk, assign country (Natural Earth 1:10m), deduplicate within OSM | `data/processed/schools_osm.parquet` (git-ignored, 40 MB), `stats_schools.json`, `operator_type_values.csv` |
| `03b_registers.py` | Downloads and builds the official registers, matches OpenStreetMap schools to them, writes the combined table | `data/processed/schools.parquet` (git-ignored), `stats_registers.json`, `data/logs/drops_registers.csv.gz`, `drops_matching.csv.gz` |
| `04_grid.py` | 1° and 0.25° grids, PMTiles, OSM coverage by country | `site/data/schools_grid.pmtiles`, `data/processed/grid_*.csv`, `osm_by_country.csv` |
| `04b_points.py` | Every school as a point (category, name, raw `operator:type`, level, OSM ID) for zoom 8 and closer | `site/data/schools_points.pmtiles` (about 155 MB, git-ignored), `stats_points.json` |
| `04c_regions.py` | Schools by Natural Earth first-level region (state, province), same counts as the grid squares | `site/data/regions.pmtiles`, `data/processed/regions.csv`, `stats_regions.json` |
| `05_site.py` | Country GeoJSON (Natural Earth 1:50m) with Layer A values and OSM coverage, plus `meta.json` | `site/data/countries.geojson`, `site/data/meta.json`, `data/processed/summary.json` |
| `06_checks.py` | Asserts that every count reconciles with the drop logs and the site data | (fails loudly) |
| `07_export.py` | Downloadable school lists: one zip per country and one for the world (CSV, `sources.csv`, README), plus Parquet. Zips carry a fixed timestamp, so an unchanged build gives identical files | `data/export/*` (git-ignored; release assets), `site/data/downloads.json` |

**Why QLever.** The public QLever endpoint for the full OSM planet (University of Freiburg, via osm2rdf) returns
all 1.45 million `amenity=school` features, with server-side centroids for ways and relations, in about one minute.
There is no planet download (about 80 GB) and no osmium run. A global Overpass query of this size is impractical on the public instances, which limit run time and memory. This build's
index is `planet-260921` (21 September 2026). Hotham's religion map uses the same endpoint.

**Determinism.** Every output is overwritten, never appended. Rows are sorted on unique keys (`source_id`; grid
`y, x`), and ties are broken explicitly. Running the full pipeline twice from the same raw files gave byte-identical
CSVs, JSON, drop logs, GeoJSON and PMTiles. There is no random step, so there is no seed to set.

**Drop logs.** `data/logs/drops_<stage>.csv` has columns `stage, source, record_id, reason, detail`. Reasons ending
in `_flag` mark records that are kept but flagged; all other reasons mark records that are removed.

| Reason | Count | Meaning |
|---|---:|---|
| `no_geometry_in_qlever` | 16 | OSM school with no geometry in the index; cannot be placed |
| `duplicate_within_osm` | 27,763 | Same normalised name within 250 m as a better record (area beats node, then lowest ID) |
| `operator_type_merged_from_duplicate_flag` | 1,068 | The kept record had no `operator:type`; it takes the value from its dropped duplicate |
| `no_country_match_flag` | 655 | No Natural Earth country within 0.1° (offshore or on small islands); kept without a country |
| `unmapped_operator_type_value_flag` | 194 values | Rare `operator:type` values not in the crosswalk, kept as unknown |
| `suspicious_lat_equals_lon_flag` | 1 | Latitude equals longitude, a typical entry error; kept as mapped |
| `aggregate_not_country`, `boundary_without_uis_value`, `uis_unit_without_separate_boundary` | (Layer A) | e.g. French overseas departments have UIS values but are drawn inside France's polygon |

## Official school registers

Every judgement call (matching rules, scope and classification by country, sources not used) is in
`DECISIONS.md`, with the evidence for it and how to reverse it.

120 countries and territories use one or more of 164 official school registers. The list is in `SOURCES.md` (generated
by the build, with each register's version, retrieval date, licence, rows used and agreement with OpenStreetMap tags,
plus a dated history), and the page's coverage table shows every country's status; `pipeline/sources/registry_status.csv`
records the check for all 240 countries and territories on the map, with the reason wherever no usable open register was found.

Registers come in three kinds:

- **Point registers** (131) have coordinates. Their schools replace matching OpenStreetMap schools and add the rest.
  Some cover only part of a country (some regions, or public schools only); they are marked as partial coverage.
- **Type-only registers** (33) list schools with public or private status but no coordinates (Italy, Portugal, Ukraine,
  the Philippines, Bangladesh, Ghana, Niger, Morocco, Taiwan, Zhejiang in China, much of the Balkans and the Caucasus,
  Spain's national register for regions without an open file).
  They add no schools: an OpenStreetMap school takes the register's status when its name matches exactly one register
  school in the same municipality, and no other OpenStreetMap school there has that name (33,706 schools typed).
- **Location-only registers** (Angola, Zimbabwe, Sierra Leone, Liberia, Cambodia, Papua New Guinea, Samoa,
  Honduras, Konya and İzmir in Turkey, most of Zambia) have coordinates but no management field.
  Their schools have type unknown unless a matched OpenStreetMap school has one, the rule also used for German Länder
  without an ownership field.

`pipeline/03b_registers.py` combines them with OpenStreetMap. An OpenStreetMap school within 75 m of a register
school, or within 400 m with a similar name (Jaro-Winkler 0.88 or more), is treated as the same school and replaced
by the register record; a second tier catches probable duplicates. 723,905 OpenStreetMap schools matched (27,458 in
the second tier); every match is in `data/logs/drops_matching.csv.gz`. OpenStreetMap schools with no match stay on the
map; in countries whose register covers the whole country they are labelled OpenStreetMap only (162,459), and a switch
on the page hides them. Where a matched OpenStreetMap school had an `operator:type` tag, it agreed with the register
on public against non-state for 92% to 100% of schools in most countries; the exceptions (Ireland, Hong Kong, Kenya,
Peru, the Netherlands, Ecuador, Mali, Nigeria, Ukraine, DR Congo) are explained in `DECISIONS.md`, and in each the register's
type is used.

Registers that list only public schools (Pakistan, Thailand, Malaysia, Sri Lanka, Tunisia, Uruguay, the US
territories) lower the Tagged share view's private share in those countries, because no private register balances
them. The Enrolment view, from UNESCO figures, is unaffected and is the one to compare across countries.

The map now holds 3,782,711 schools, 80% with a known public or private type: 1,419,681 from OpenStreetMap, of which
723,905 were replaced by register records, and 3,086,935 from registers.

## Common schema

`data/processed/schools.parquet` (OpenStreetMap plus registers) begins with the common schema.

| Column | Type | Notes |
|---|---|---|
| `source` | text | `osm` or a register id such as `us_nces` (one per module in `pipeline/registers/`; type-only registers add no rows) |
| `source_id` | text | Unique within `source` (`node/123`, an NCES ID, a UDISE code, ...) |
| `country_iso3` | text | ISO 3166-1 alpha-3, or the Natural Earth `ADM0_A3` code where none exists (e.g. `KOS`) |
| `lat`, `lon` | double | WGS84; ways and relations use their centroid |
| `level` | text | `pre_primary`, `primary`, `secondary`, `multiple`, `unknown` |
| `mgmt_type_raw` | text | The source's own value, verbatim |
| `mgmt_type` | text | The UIS/OECD class, via `pipeline/crosswalks/<source>.csv` |
| `year` | int | Reference year (OSM: snapshot year) |

To add a register, write `pipeline/registers/<source>.py` following the contract in `pipeline/registers/__init__.py`
(a `META` dict, `fetch()` and `build()`), add `pipeline/crosswalks/<source>.csv`, and add a line to
`pipeline/sources/history.csv`. `03b_registers.py` picks it up on the next run. The checks of other countries are in
`pipeline/sources/registry_status.csv` and `pipeline/sources/AUDIT_2026-12.md`.

## Sources and licences

| Source | Used for | Licence and attribution |
|---|---|---|
| UNESCO Institute for Statistics, Data API (release 20261125, published 2026-11-25) | Layer A | CC BY-SA 3.0 IGO. Derived Layer A files (`private_enrolment_*.csv`, Layer A values in `countries.geojson`) are shared under the same licence. |
| World Bank WDI: `SE.PRE/PRM/SEC.PRIV.ZS`, `SP.POP.TOTL` | Cross-check of Layer A; population for densities | CC BY 4.0, © World Bank |
| OpenStreetMap, via QLever (University of Freiburg) | Layer B | © OpenStreetMap contributors, ODbL 1.0. `schools.parquet`, `grid_*.csv`, `osm_by_country.csv` and `schools_grid.pmtiles` are derived databases under the ODbL. |
| Natural Earth admin-0 countries, 1:10m and 1:50m (v5.x) | Boundaries | Public domain. Shows de facto boundaries; no position on disputes is implied. |
| OpenFreeMap "positron" base map | Page background | © OpenMapTiles, data © OpenStreetMap contributors. Loaded at runtime; the page falls back to a plain background if it is unreachable. |
| MapLibre GL JS 4.7.1, PMTiles 3.2.1 (unpkg) | Front end | BSD-3-Clause |
| UNICEF/ITU **Giga** school locations | **Not used** | The API (`uni-ooi-giga-maps-service.azurewebsites.net/api/v1/schools_location/...`) answers `401 Access denied. Token is missing.` without a registered key. Giga says its 2.1 million locations come from about 50 government bodies, OSM and its own AI model, so terms probably vary by country. Using it needs a key and a per-country licence check. |
| Tristan Hotham, *Faith on the map* ([site](https://maps.tristanhotham.com/religion-map/), [code](https://github.com/Tristan-Hotham/religion-map), [paper](https://doi.org/10.5281/zenodo.23842991)) | Inspiration | His code is MIT. No code was copied. Borrowed ideas: QLever for the global OSM pull, the dot map (quarter-degree squares coloured by the most common tagged category and sized by count), mapping density per 100,000 people, and an up-front caveats panel. Credited in the page legend, the About panel, `site/app.js` and `pipeline/04_grid.py`. |

The code is MIT-licensed (see `LICENSE`). The data files keep their sources' licences, listed in `LICENSE` and above.

## Known limitations

- **OSM coverage is uneven.** Mapped schools per 100,000 people range from 42.2 (Latin America and the Caribbean)
  and 40.5 (Europe and Central Asia) to 4.5 (South Asia). India has 37,215 mapped schools; it has roughly 1.5
  million in total. Only 25.0% of mapped schools have a usable `operator:type`. Tagging comes mostly from national
  imports: 84% of mapped schools in France and 90% in the Philippines have a known type, against 1.5% in China and 2.2% in Peru.
- **The tagged subset may be selective.** Where few schools are tagged, they may be tagged *because* they are private
  (or public). The default hides squares with fewer than 5 typed schools, and the coverage view shows where this applies.
- **Deduplication is name-based.** Unnamed node-plus-area duplicates remain. Two distinct schools with the same name
  within 250 m (e.g. separate primary and secondary schools on one campus that share a name) are merged.
- **Country assignment** uses Natural Earth 1:10m. 1.3% of points (coastal) are assigned to the nearest country
  within 0.1°. 641 points have no country.
- **Layer A classification follows national reporting.** Similar systems can be classified differently across
  countries (Ireland against the Netherlands), and reclassifications move series by tens of points.
- **Layer A drawing.** UIS units without their own Natural Earth 1:50m polygon (French overseas departments,
  Gibraltar, Tokelau, former Netherlands Antilles) are not drawn; French overseas departments take France's colour.
- **No students in Layer B.** OSM has no enrolment data. School counts are not student counts.
