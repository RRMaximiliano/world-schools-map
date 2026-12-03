# Decisions

Every judgement call behind the map, with the evidence for it and how to reverse it. Newest first within each
section. The sources themselves are in `SOURCES.md`; the per-country register checks in
`pipeline/sources/registry_status.csv`; the shared rules for register modules in `pipeline/registers/RULES.md`.

## Combining OpenStreetMap with official registers

**Matching OpenStreetMap schools to register schools (2026-12-03).** An OpenStreetMap school is the same school as a
register school, and is replaced by it, when it lies within 75 m, or within 400 m with a name similarity of at least
0.88 (Jaro-Winkler on names folded to lower-case letters and digits). A second tier, applied only to schools the first
leaves unmatched, treats as probable duplicates: within 250 m with similarity 0.80 or more; within 600 m with 0.92 or
more; or within 100 m when the OpenStreetMap entry has no name. Evidence: where the OpenStreetMap school carried a
type tag, it agreed with the register on public against non-state for 97.2%, 97.8% and 93% of tier-2 matches, against
92% to 99% for tier 1 in most countries. Every match is in `data/logs/drops_matching.csv.gz` with its tier.
Change: `MATCH_*` and `TIER2` in `pipeline/03b_registers.py`.

**OpenStreetMap schools no register matched (2026-12-03).** In a country with a national point register, an
OpenStreetMap school that matches no register school stays on the map and is labelled "OpenStreetMap only". Some are
schools the register lacks (the US private-school survey misses schools, for example); many are kindergartens,
colleges or closed schools that OpenStreetMap tags as schools: in the US, 21,877 of 54,386 lay more than about 1 km
from any register school. The page has a switch to hide them, which shrinks dot sizes accordingly. In countries whose
register covers only some regions (Spain) they are not labelled, because the register's absence there means nothing.

**Register without a type for a school (2026-12-03).** Where a register has no management type for a school (German
Länder without an ownership field) and the matched OpenStreetMap school has one, the register record keeps the
OpenStreetMap type, marked in `mgmt_type_raw` and logged as `register_type_from_osm_flag`.

**Registers without coordinates (type-only) (2026-12-03).** A register that lists schools with public or private
status but no coordinates (Italy) adds no schools. An OpenStreetMap school takes its type when its normalised name
matches exactly one register school in the same municipality and no other OpenStreetMap school there shares the
name. A second pass, for schools still unmatched, uses a looser key where the module provides one. For Italy that key
is the last word of the name plus any number ('G. Pascoli' and 'Giovanni Pascoli' agree; 'Roma 3' and 'Roma 4' do
not). Evidence: 5,436 schools typed against 1,847 with the full name only; agreement with existing OpenStreetMap
tags 673 of 675 (99.7%), against 291 of 291 for the full name. Change: `normalize_loose()` in the module.

## Scope and classification by country

- **Chile (2026-12-03).** Functioning establishments that report no enrolment this year and have no teaching codes
  (1,203) are dropped: they teach no students. Speech and language schools (escuelas de lenguaje) are kept as
  special-education schools, although most serve preschool children. Voucher schools are government-dependent private.
- **Mexico (2026-12-03).** Upper-secondary campus records (PLANTEL MEDIA SUPERIOR) are kept as school sites (about
  4,000 stand alone in their building; the rest collapse into the building's school). USAER support teams are dropped:
  they work inside other schools. The subsidised private subcontrol is not used, so private schools stay unspecified.
- **Japan (2026-12-03).** 202 schools carry an undocumented closure code 9; they look suspended (for example island
  schools) but are kept and flagged, because the code is not documented.
- **Germany (2026-12-03).** Fachschulen and Fachakademien are dropped as post-secondary. Baden-Württemberg, Hessen and
  Sachsen publish no ownership field, so their schools have a type only where a matched OpenStreetMap school had one.
  Private schools (Ersatzschulen) are government-dependent private, as German statistics report them.
- **Spain (2026-12-03).** 11 regional directories are used. Cantabria is excluded because its licence is
  non-commercial, which cannot be mixed into the map's openly licensed files. The Basque register's undocumented
  private codes 32 and 33 (by school names, the ikastolas and the Catholic network) are both kept as private, not
  religious, because the codes are undocumented.
- **Italy (2026-12-03).** Paritarie (recognised non-state schools) are private_unspecified: the register has no
  managing-body field. Valle d'Aosta, Trento and Bolzano are not in the national registers.
- **United States (2026-12-03).** Private schools are independent private (they receive no general public funding, as
  OECD reporting treats them). The public-school location file has no level field, so public schools have level unknown.
- **India (2026-12-03).** Government-aided schools are government-dependent private; private unaided and unrecognised
  schools are independent private; recognised madrasas are private_unspecified with group religious. The source is a
  third-party copy (India Data Portal) of UDISE+ from about 2021-22.
- **Nigeria (2026-12-03).** GRID3 lists each school once per layer; the copies are identical and collapsed.
- **OpenStreetMap tags (2026-12-02).** US charter schools and Canada's First Nations band-operated schools are public;
  religious and community operators are private. See `pipeline/crosswalks/osm_operator_type.csv`.

## Sources

- **Licences (2026-12-03).** Open licences and official data with no stated licence are used, with attribution.
  Non-commercial or no-derivatives licences, and data behind a login, key or agreement, are not.
- **Undocumented public endpoints (2026-12-03).** Allowed when they need no login, the build sends at most a few hundred
  requests with pauses, and nothing gets around a block or limit. Each use is named in the module's META notes,
  starting "Undocumented endpoint:", and so appears in SOURCES.md.
- **Thailand (2026-12-03).** Not used: the 2025 ministry file could not be reached, and the 2023 copy leaves out all
  private, Buddhist and Bangkok schools, which would misrepresent the country.
- **Giga (2026-12-03).** Not used: its data need an approved key and each government sets its own terms.

## Display

- **Dot drawing order (2026-12-03).** Large dots are drawn first and small dots on top, so a dense square never hides
  its neighbours. Before the change, India read as mostly private at world zoom although 4,295 of its 4,616 squares
  are mostly public.
- **Most common type (2026-12-02).** Ties between types go to public, then private, then religious, then community.
