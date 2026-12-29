# Decisions

Every judgement call behind the map, with the evidence for it and how to reverse it. Newest first within each
section. The sources themselves are in `SOURCES.md`; the per-country register checks in
`pipeline/sources/registry_status.csv`; the shared rules for register modules in `pipeline/registers/RULES.md`.

## Combining OpenStreetMap with official registers

**Bangladesh primary-school management from IPEMIS (2026-12-04).** The Directorate of Primary Education's
[public primary school directory](https://ipemis.dpe.gov.bd/search-school?lang=en_EN) gives a school code, name,
district, upazila and school type. Its school list and a sampled detail page lack coordinates. The adapter accepts
government primary schools, schools explicitly listed as newly nationalised, and the DPE-managed Primary Teachers'
Training Institute experimental schools. The IPEMIS licence is Not stated. The two public JSON routes are recorded in
`bd_banbeis.py` and cached through the download manifest, with at least two seconds between requests.

IPEMIS shares the existing Bangladesh type-only adapter with the 2014 BANBEIS workbook, so each name must be unique
across both registers within the same OCHA COD-AB upazila (CC BY 3.0 IGO). District spelling variants are listed in the
adapter. An exact pair explicitly listed as a public primary school by both agencies is logged as one school.
Ambiguous or unmatched localities and records with unresolved management cannot supply a type.

The [LGED public WFS](https://gis.lged.gov.bd/Map/Public/published-map) full schema and all returned features have
institution categories, locality codes and survey IDs. The omitted serial is reused across records and the image field
is null. There are no school names or common national IDs to connect LGED's points to IPEMIS. The current public
[BANBEIS Institute Search](https://institute-search.ieims.banbeis.gov.bd/) lists EIIN and institution types. The sampled
institution detail adds management and locality fields but lacks point coordinates. The
[Bangladesh GIS Platform](https://gis.gov.bd/) catalog responded with TLS verification enabled and listed zero maps
under Education. These checks leave LGED's historical non-government and community categories unresolved.

The 4 December snapshot returned 65,569 distinct school codes across 64 districts in 98 school-list pages.
The type-only parquet retained 45,394 IPEMIS rows. The drop log records 20,067 without a matched locality or name
and 108 public-primary duplicates from the BANBEIS workbook. In the Bangladesh-only comparison against the
existing 84,134-school map, 27 previously unknown schools gained a public type and zero gained a private type.
One existing private assignment became unknown because a public primary and a private secondary had the same
name in one upazila. Both current official directories confirmed their respective classifications. IPEMIS matched
28 OpenStreetMap schools, of which one already carried an OpenStreetMap type tag and agreed with the source.
The projected unknown count fell from 47,215 to 47,189. Both register builds and drop logs were byte-identical
across repeated runs against the same inputs. The comparison used the Bangladesh slice of
`schools_osm.parquet` and `schools.parquet`; the local results are in
`data/interim/bd_type_audit/ipemis_verification.json`.

**Approximate locations from locality-only registers (2026-12-04).** The Sudan build starts with 3,841
OpenStreetMap schools in `schools_osm.parquet`. The 2021 Ministry of Education and UNICEF workbook lists
roughly 19,000 records. A unique name match within the same locality keeps the OpenStreetMap location
and uses the register's ownership if specified. The remaining register schools with valid locality codes
share one point inside their OCHA COD-AB locality, and the map draws one ring per locality, sized by the number of
schools. A first version spread each locality's schools around that point about 300 m apart; in Khartoum that drew
dense discs of several hundred rings that looked like real clusters of schools, so it was replaced the same day. The
cost of the ring is that the map shows where a locality's schools are listed, not where they stand. A map setting
hides the rings. The download identifies their coordinate precision as `admin_area`. Type: the register's status
field marks 3,141 schools "nongovernmental" and 14,723 "normal", with nomadic, quranic, special-needs and other
categories for the rest; no value says government. Typing only the non-governmental schools would make every typed
Sudanese school private, which the single-category rule in `pipeline/registers/RULES.md` forbids (Zambia's community
schools are the precedent), so all Sudanese register schools are type unknown and the raw value is kept. Evidence for
the other reading: the non-governmental share of the list, 16%, lies between UIS's private shares for primary (10.6%)
and secondary (20.2%) in 2019, which fits "normal" meaning government. Reading "normal" as public would be an
inference the register does not state; it is left to the project owner.

**Sudan's "normal" schools counted as public (2026-12-04).** Decided by the project owner, on the evidence above:
"normal" schools count as public, with the group `public_inferred`, so they remain distinguishable. Tooltips say
"inferred", the country card shows them as a sub-level of public, and the downloads give `operator_group =
public_inferred`. With two ownership categories typed, "nongovernmental" now counts as private (unspecified funding),
and the single-category rule is met. Nomadic, Quranic, special-needs, displaced and complementary schools stay unknown,
because those values describe the population or programme, not the operator. Change: `pipeline/crosswalks/sd_moe.csv`.

**OpenStreetMap-only schools hidden by default (2026-12-04).** Decided by the project owner. In a country whose
register covers the whole country, an OpenStreetMap school that matches no register school is now hidden on the map
unless the reader turns on "Show OpenStreetMap schools that no official register lists". This build has 162,459 such
schools, most in the United States, where many are old imports of closed or non-school sites. They stay in the data,
the country counts and the downloads, flagged `osm_only`. Change: `osmonly` in `DEFAULTS` in `site/app.js`.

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
register covers only some regions (Spain) they are not labelled, because the register's absence there means nothing. (Spain is now covered by regional, national type-only and Eurostat registers together; it is still treated as partial, because no single register covers it.) Updated 2026-12-04: a school that a type-only register typed is no longer labelled OpenStreetMap only.

**Register without a type for a school (2026-12-03).** Where a register has no management type for a school (German
Länder without an ownership field) and the matched OpenStreetMap school has one, the register record keeps the
OpenStreetMap type, marked in `mgmt_type_raw` and logged as `register_type_from_osm_flag`.

**Registers that list only public schools (2026-12-03).** Pakistan (four provinces), Thailand, Malaysia, Sri Lanka,
Tunisia, Uruguay and the US territories publish open lists of public schools only. They are used, marked as partial
coverage, so their unmatched OpenStreetMap schools are not labelled "not in the register" and private schools still
come from OpenStreetMap. The cost: adding many public schools that OpenStreetMap lacked lowers the private share in the
Tagged share view for those countries, because no private register balances them. The Enrolment view (UNESCO figures)
is not affected and remains the comparison to use across countries. Thailand reverses the earlier decision to leave
it out: with partial coverage marked, its register labels only schools that are public.

**Registers with locations but no management field (2026-12-03).** Cambodia (2014 census), Papua New Guinea (2012
map), Samoa (ministry map) and Honduras (SIPLIE 2020) give official school locations without a public or private
field. They add schools with type unknown; a register school matched to an OpenStreetMap school keeps the
OpenStreetMap type (the rule for German Länder without an ownership field).

**Where a classification follows what the country reports to UNESCO (2026-12-03).** When a register's own categories
allow either reading, the class is chosen to agree with the country's UIS figures, as for Ireland and the
Netherlands. Hong Kong's aided schools and Singapore's government-aided schools are public: aided schools are most of
Hong Kong's schools and about a third of Singapore's primary schools, while UIS puts the private primary share at 21%
and 4.8%. Hong Kong's register gives 20% non-state schools after the change. Malaysia's government-aided schools are
public for the same reason (UIS 9%).

**Registers without coordinates (type-only) (2026-12-03).** A register that lists schools with public or private
status but no coordinates (Italy) adds no schools. An OpenStreetMap school takes its type when its normalised name
matches exactly one register school in the same municipality and no other OpenStreetMap school there shares the
name. A second pass, for schools still unmatched, uses a looser key where the module provides one. For Italy that key
is the last word of the name plus any number ('G. Pascoli' and 'Giovanni Pascoli' agree; 'Roma 3' and 'Roma 4' do
not). Evidence: 5,436 schools typed against 1,847 with the full name only; agreement with existing OpenStreetMap
tags 673 of 675 (99.7%), against 291 of 291 for the full name. Change: `normalize_loose()` in the module.

## Scope and classification by country

- **The Philippines: DepEd's SY 2024-2025 public school coordinates, released under FOI (2026-12-28).**
  - **Source:** DepEd's Planning Service, Education Management Information System Division (EMISD), sent the workbook
    "SY 2024-2025 List of Schools with Longitude & Latitude" on 2026-12-21 in answer to Freedom of Information request
    FOI-2026-12-0497. It lists 47,954 DepEd-managed public schools from the Learner Information System (as of
    2025-01-30), with coordinates from the National School Building Inventory (as of 2025-07-07). EMISD wrote that
    DepEd has no coordinates for private schools, so the register is public only and flagged so. The reply did not
    say whether the data may be republished, so the licence is recorded as "Not stated" and the map credits DepEd
    EMISD in its attribution line, its source list and the README, as the register rules require for official data
    without a stated licence.
  - **Access:** DepEd released the workbook to the project; it does not publish it. The file stays local under
    `data/raw/registers/ph_deped_foi/` and is neither committed nor mirrored. `ph_deped_foi.fetch()` checks its
    SHA-256 and fails when the file is absent, so the monthly refresh keeps the last local build of this register.
  - **Replaces `ph_geo_deped`:** the Global Education Observatory copy of the SY 2015/16 coordinates (40,543 points)
    is retired, because the two lists cover the same public schools and the newer one is larger and current. The
    SY 2020/21 master list (`ph_deped`) still types OpenStreetMap schools, private ones included.
  - **Schools kept:** 46,315. Dropped, each logged: 736 points outside the school's region on OCHA COD-AB v03
    (checked against the "Old Region" column, because the boundaries predate the Negros Island Region; MIMAROPA maps
    to Region IV-B), 540 without coordinates or at (0, 0), 190 at a point shared by three or more schools or by two
    schools in different localities, 68 with both coordinates given to one decimal place (about 11 km), 61 outside
    the country, 36 second schools at the same point and locality collapsed into the first, and 8 mobile schools.
    Level comes from "Modified COC": purely elementary is primary, junior or senior high only is secondary, and K to 10
    or K to 12 is multiple.
  - **Effect:** the register matches 40,832 of the 50,093 OpenStreetMap schools in the Philippines, against 26,973
    for the 2015/16 copy, and agrees with their `operator:type` tag for 99.85% of the 39,878 tagged matches. The
    Philippines falls from 63,663 to 55,576 schools: the newer list replaces 13,859 more OpenStreetMap schools that
    the old copy left standing beside its own points. With fewer unmatched OpenStreetMap schools left, `ph_deped`
    types 3,879 instead of 13,251, and the known-type share in the Philippines moves from 94.3% to 94.0%. The refresh
    gate reports both register changes as failures; they are this intended replacement, not a regression.

- **Pacific Community school locations, twelve places (2026-12-18).**
  - **Source and access:** SPC's "Geographic mapping of school locations in the Pacific" on the Pacific Data Hub
    (Statistics for Development Division, from national EMIS, temporal coverage 2015, ODC-By 1.0). The catalogue still
    returns HTTP 403 to scripted requests, and that block was not circumvented. The twelve GeoJSON files were downloaded on 2026-12-18 in an ordinary browser session and mirrored
    unmodified, with SHA-256 checksums, on the release `source-spc-schools-2026-12-18`. Tuvalu's file matches the
    catalogue's MD5. `_pacific_spc.fetch()` downloads the mirror and refuses a file whose checksum differs. SPC's
    support desk (ticket #PDH491) confirmed that republishing is fine under the licence and asked for a link back to
    the Pacific Data Hub; the module, release notes and status rows carry that link. When SPC finishes moving the data
    to its GeoServer (expected by the end of January 2027), the modules switch to it only if it serves scripted
    requests.
  - **Modules:** one per place, written by the shared helper `_pacific_spc.py`: `ck_spc`, `fj_spc`, `fm_spc`,
    `ki_spc`, `mh_spc`, `nu_spc`, `nr_spc`, `pw_spc`, `sb_spc`, `tk_spc`, `to_spc` and `tv_spc`. Papua New Guinea,
    Samoa and Vanuatu are in the same dataset but keep their governments' own registers (`pg_doe`, `ws_semis`,
    `vu_moet`).
  - **Schools kept:** 2,273 sites:
    - Fiji 911, Solomon Islands 708, Tonga 165, Micronesia 152, Kiribati 140 and Marshall Islands 111;
    - Tuvalu 30, Cook Islands 29, Palau 16, Nauru 6, Tokelau 3 and Niue 2.
    Reference year 2015, except Tuvalu, which SPC replaced in July 2024.
  - **Scope:** Where a file has a level field (Micronesia, Marshall Islands, Niue, Nauru and Palau), its ECE,
    kindergarten, preschool and college values are dropped. Other files have no level field, so names with an
    unambiguous pre-primary word (ECE, Kindy, Kindergarten, Preschool, Nursery) are dropped instead. Solomon Islands
    loses 476 kindergartens this way. Six institutions outside primary and secondary education are named one by
    one and dropped: four Kiribati training and teacher-training bodies, Palau Community College and Fiji's Early
    Intervention Centre. No rule uses words such as "College", which most Pacific secondary schools carry.
  - **Locations dropped or flagged:** 106 points at (0, 0) are dropped (Solomon Islands 74, Tonga 17, Micronesia
    15). Four records repeating a name at the same point are collapsed to one site. Palau's file gives a source for
    each point: the 6 points copied from OpenStreetMap and the 3 copied from Google Maps places are dropped under
    the project's no-OpenStreetMap-derived, no-commercial-POI rule. Its 2 island-level positions are kept and flagged.
  - **Classification:** Only four files record who runs a school, and the crosswalks use only those fields:
    - Micronesia `School Typ`: Public, or the misspelling Publuc, maps to `public`; Private maps to
      `private_unspecified`.
    - Marshall Islands `Authority`: Public maps to `public`. Six named churches map to `private_unspecified`, group
      `religious`. The cooperative board maps to group `community`. A private individual maps to group `private`.
    - Niue `typ` Pub maps to `public`.
    - Palau `type`: Pub maps to `public`; Priv maps to `private_unspecified`.
    The other eight places are location-only (`unknown`). Name prefixes such as Tonga's GPS (Government Primary
    School) are not used to classify.

- **Nepal, Ethiopia, Jordan and Turkey retries (2026-12-04).**
  - **Nepal (`np_moest`, type-only):** Added the official Ministry of Education, Science and Technology school
    directory (`school_list_B.tsv` from `moest-np/incubator`, CC0 1.0, May–June 2024) matched to all 753 OCHA
    COD-AB v02 ADM3 municipalities (CC BY 3.0 IGO): 39,324 schools (28,105 `public`, 8,112 `private_independent`,
    1,280 `private_unspecified` / group `religious`, 1,827 `unknown`). The source documents only code 2 (community or government); codes 1 and 3 are decoded, not stated, from the match between their provincial counts and the ministry's own Flash I report, which is strong evidence but an inference, recorded here so it can be reversed in `pipeline/crosswalks/np_moest.csv`. Type codes are checked against CEHRD Flash
    I Report 2081 provincial totals: `2` = Community/Samudayik (documented in `PROBLEM_STATEMENT.md`, 28,459 active
    vs 26,103–27,990 in Flash I 2080–2081), `1` = Institutional/Sansthagat (privately run and fee-funded, 8,123
    active vs 8,149 in Flash I 2081, consistent with UIS private enrolment shares of 25.4% primary and 23.8%
    secondary), `3` = Religious/traditional (Madarsa, Gumba/Vihar, Gurukul/Ashram; 1,281 active vs 1,195 in Flash I
    2081; partial grants are not recorded per school so `private_unspecified`, group `religious`), and `4` =
    undocumented mixed code (left `unknown`). Dropped 78 inactive (`status=0`) and 396 unambiguous pre-primary-only
    records (ECD/Bal Bikas Kendra/Kindergarten/Nursery without formal school-level words). Used `type_only` rather
    than `approximate` because OpenStreetMap already maps 25,367 schools in Nepal (18,272 untyped) and adding
    unmatched rows at municipality points would double-count schools with spelling or Devanagari differences. Other
    Nepal sources were checked and excluded: `emis.cehrd.gov.np`, `iemis.doe.gov.np`, `nationalgeoportal.gov.np`
    and several municipal portals timed out; `gis.kathmandu.gov.np` Layer 1 (`School`, 821 polygons) carries
    OpenStreetMap `@id` (`relation/...`) and `amenity=school` tags; BIPAD Portal's education layer
    (`bipadportal.gov.np`) incorporates OpenStreetMap baseline data; HDX's OSGeo Nepal (`OvertureMap`), HOT OSM and
    Kathmandu Valley Open Cities Project layers are OpenStreetMap/Overture-derived.
  - **Ethiopia (`et_moe`, approximate):** Retried Ethiopian NSDI/SSGI: `ethionsdi.gov.et` still closes HTTP
    connections and presents a self-signed TLS certificate on HTTPS (not bypassed), `nsdi.ssgi.gov.et` serves an
    IIS default page, `www.moe.gov.et` timed out, and `emis.gov.et` (Addis Ababa) has no downloadable school table.
    Added the official Ministry of Education woreda-level school list via OCHA Ethiopia on HDX (`ethiopia-schools`,
    CC BY 4.0, 2023) as an approximate-location register paired with OCHA COD-AB v04 ADM3 woredas (CC BY 3.0 IGO),
    following the Sudan (`sd_moe`) pattern (Ethiopia has only 1,933 OpenStreetMap schools for 135M people). Kept
    39,455 formal school sites (36,281 primary, 3,132 secondary, 42 combined collapsed on identical woreda+name),
    all with `mgmt_type` and `group` `unknown` (no ownership field in the workbook); dropped 31,255 rows
    (`register_out_of_scope`: ANFE 19,940, non-formal ABE 4,296, KG 4,068, Pre-primary 1,969, placeholder `NA` 980,
    O'Class/ASR/C2C 2). Reconciled 5,771 rows whose 2022/23 woreda P-codes changed after Ethiopia's 2023 regional
    reorganization (SNNP split into Central/South/South West Ethiopia and Sidama, Shager City, contested Tigray
    areas) to COD-AB v04 by unique within-region name match and 16 explicit 1-to-1 aliases (39,404 of 39,455 sites
    in polygons; 51 sites in split/polygon-less woredas `ET010106`, `ET041099` and `ET041798` stay on their source
    P-code and are logged).
  - **Jordan and Turkey retries:** Jordan: `opendata.gov.jo` refused connections (`Connection refused` on HTTP and
    HTTPS); `moe.gov.jo` and `portal.jordan.gov.jo` timed out; DoS (`dosweb.dos.gov.jo`, `jdp.dos.gov.jo`), RJGC
    and Amman municipality hold no open school directory; HDX has only OpenStreetMap exports. Turkey: retried all
    nine previously timed-out metropolitan portals — Istanbul (`data.ibb.gov.tr`, `sehirharitasi.ibb.gov.tr`),
    Antalya (`acikveri.antalya.bel.tr`), Kocaeli, Kayseri (`acikveri`/`arcgis`, while `cbsanaliz` requires login),
    Manisa and Malatya still timed out; Eskişehir and Balıkesir returned HTTPS read timeouts / HTTP 504; Antalya's
    public ArcGIS server (`cbs.antalya.bel.tr`) holds only an empty `Nokta_Harita` layer, municipal offices,
    park/beach fixtures and the excluded OSM-tagged building layer; Ankara's `seffaf.ankara.bel.tr` backend uses
    encrypted requests and `acikveri.ankara.bel.tr` does not resolve.

- **Turkey metropolitan municipalities (2026-12-04).** Added two metropolitan municipal GIS registers from undocumented
  public ArcGIS MapServer endpoints (no login or key, cached): Denizli (`tr_denizli`, 560 school sites: 516 public
  from `MEB_Resmi_Kurumlar` and 44 private_independent from `MEB_Ozel_Kurumlar`) and Muğla (`tr_mugla`, 96 location-only
  sites, partial coverage concentrated in Menteşe). In Denizli, private MEB schools under Law 5580 are classified
  `private_independent` (group `private`, matching OECD reporting, including secular educational foundations), and
  multi-level schools sharing a MERNİS building code within the same management layer are collapsed to one site (101
  rows collapsed; 581 non-schools such as pre-primary units, courses, dormitories, driving schools, therapy centres,
  BİLSEM, Halk Eğitimi and ministry offices dropped). Other Turkish metropolitan portals were retried or surveyed:
  Istanbul (`data.ibb.gov.tr`, `sehirharitasi.ibb.gov.tr`), Antalya (`acikveri.antalya.bel.tr`), Kocaeli, Kayseri,
  Balıkesir, Eskişehir, Manisa, Malatya and BulutKBS timed out; Ankara's Kent Rehberi API returned HTTP 401 and its
  public ArcGIS catalog holds only district attainment statistics and municipal facilities; Antalya's public ArcGIS
  building layer carries OpenStreetMap tags (`building=*`) and is excluded; Sakarya's CityGuide API returned HTTP 403
  requiring an `Origin`/`Referer` header (not bypassed) while its CKAN school workbook lacks coordinates and management;
  Bursa, Denizli CKAN, Çanakkale and Kadıköy have no usable school point list; Tuzla's CSV lacks coordinates and an
  explicit management field; Trabzon, Ordu and Tekirdağ GIS hosts were blocked (HTTP 403/500 or login).

- **Bangladesh, the Philippines and more of Indonesia (2026-12-04).** Bangladesh: the Local Government Engineering
  Department's GIS gives 77,748 school sites from an undated survey, without names; government primary schools are
  public, and the former non-government and community primary schools, nationalised from 2013, are left unknown. With
  no names, these points match OpenStreetMap schools only by distance. The Philippines: DepEd's 2015/16 coordinates of
  public schools, through the Global Education Observatory's CC BY copy, each checked by school ID against the
  2020/21 master list; the register is public only and flagged so. (Superseded on 2026-12-28: DepEd's SY 2024-2025
  list, released under FOI, replaces these coordinates; see the Philippines entry under Scope and classification.)
  Indonesia: the education ministry's 2015 school
  facilities (via OCHA, CC BY) and 267 public-works madrasah sites, both restricted to areas no other Indonesian
  register covers, with no exact or near duplicates against them.

- **Independent review and fixes (2026-12-04).** A second model (Gemini) reviewed every crosswalk and decision. Changed:
  (1) England's voluntary aided and Wales's voluntary aided schools and Northern Ireland's Catholic maintained schools
  were public with group religious, so they counted as both public and religious (2,536 schools, and the UK country
  card summed to 108%); they are now group public, as Ireland's church-patroned schools are, and the counts of
  private, religious and community schools now include only non-state schools, with a build check that the counts add
  up. (2) Zambia's community subtype is now unknown: typing only community schools made Zambia read as 84% non-state
  against 3.2% in UIS, and the rules now forbid typing one category while the rest are unknown. (3) Rwanda's
  government-aided church schools and Vanuatu's church education authorities are now public, as their UIS shares imply
  (7.1% and 5.0% private at primary), the same rule as Hong Kong and Singapore. (4) Yogyakarta's private madrasahs and
  Christian schools are now in the religious group, as madrasahs are in India and Bangladesh. (5) OpenStreetMap schools
  typed by a type-only register are no longer labelled OpenStreetMap only. (6) Brazil's point register (81% of schools)
  and Sierra Leone's are marked as partial coverage. (7) Bulgaria's and Croatia's Eurostat points now carry the
  ministry's ownership (they had none, which kept the type-only registers from typing them). (8) Registers that list
  only public schools carry a public_only flag, and the country card and Tagged share tooltip warn that the non-state
  share there is too low. (9) Pakistan's placeholder rule counts differently named schools, not rows (13,024 dropped
  instead of 13,043); the public register has only 247 schools on shared points, so the asymmetry is negligible.
  Left as they are, with the reason: the UIS-consistent classes (church-run state schools public in Ireland, Kenya,
  DR Congo, Hong Kong and Singapore, but government-dependent private in the Netherlands, Belgium and Mauritius)
  follow what each country reports and are compared within a country against the Enrolment view; US and Alberta
  charter schools are public and England's academies government-dependent private for the same reason; Bolivia's
  register folds convenio (church-run, state-funded) schools into its fiscal sector, so they show as public; Spanish
  regions tag Catholic concertados as religious only where their register says so; the US public-school file has no
  grade field, so public pre-kindergarten and adult units cannot be removed. Licences stated as not stated are official
  data used with attribution, as the rules allow; the third-party copies (Base dos Dados for Brazil, India Data Portal,
  Data Darbar, jedeschule.de) are named as such in SOURCES.md.

- **Eurostat GISCO education points (2026-12-04).** Eurostat's education dataset republishes national school lists
  with coordinates. It defers to each national provider's terms, so a country is used only where those terms are
  open or the data is public-sector information with no conditions under national reuse law (Bulgaria, Latvia, Malta,
  Portugal, Slovenia, Lithuania); Albania, Cyprus, Denmark and Hungary are excluded because the terms could not be
  verified. Points are checked against the current national register before use (Italy against the 2025/26 MIM
  files, Bulgaria and Latvia against active schools; GISCO codes many Bulgarian kindergartens as primary). Each module
  is restricted to areas no other point register of the country covers (Spain's eight regions without a regional
  file, Lithuania outside Vilnius, Belgium's German-speaking Community). Existing type-only registers stay: they type
  OpenStreetMap schools that no point matched. Luxembourg uses the 2023 release because the 2026 one includes a
  source that restricts redistribution. Swedish independent (fristående) schools are government-dependent private.

- **Retried sources (2026-12-04).** Tanzania's ministry (PO-RALG) workbooks give 28,181 mainland schools with
  ownership; 20 records sharing coordinates across different wards are dropped. Romania is type-only by SIRUTA
  municipality from the ministry's school network as republished by Eurostat (GISCO) under Romania's open government
  licence; its coordinates are not used. (Superseded later the same day: ro_gisco_points uses the same release's coordinates as a point register; see the Eurostat entry.) Wuhan's 2025 directories are type-only. The Pacific Community's school file
  (ODC Attribution, from national EMIS data) answers the pipeline with an anti-bot challenge, so the eleven Pacific
  states it covers stay unadded; Macao's map needs prior authorization to redistribute. (Superseded on 2026-12-18:
  see the Pacific entry.)

- **Every country checked; small territories (2026-12-04).** All 241 countries and territories on the map now have a
  recorded check. French overseas collectivities with their own map codes (New Caledonia, French Polynesia,
  Saint-Martin, Saint-Barthélemy, Saint-Pierre-et-Miquelon) use the French national directory or the territory's own
  layer; Åland's schools move from Finland's register to Åland's map code. In Cabo Verde, Guinea-Bissau, the Comoros,
  Laos, Mauritania and the Seychelles the only openly geolocated schools are the one to six schools of the French
  overseas network (AEFE); they are not used, because a foreign network's schools are not a national register and
  would mark those countries as covered. Monaco's schools, which belong to that network by agreement, are used. The
  Gambia's 2025 school list is type-only by district (grant-aided schools are government-dependent private).

- **Pakistan private schools and Indonesia's outer islands (2026-12-03).** The Pakistan Institute of Education's maps
  (with WFP) add Punjab's private and non-government schools (2016), Khyber Pakhtunkhwa's merged districts and
  Gilgit-Baltistan (2017); none overlap the public-school register. 13,043 Punjab records that share exact coordinates
  with two or more unrelated schools are dropped as placeholders; non-formal programmes are out of scope. Indonesia's
  national mapping agency (BIG) base map adds 25,502 school points on the outer islands and its gazetteer 711 on Java,
  each restricted to areas no other Indonesian register covers, so no school is counted twice; they have no management
  field. Point registers of one country are never matched against each other, so every new register is restricted to
  areas the others do not cover.

- **DR Congo (2026-12-03).** The education ministry's public school map (DINACOPE) gives 62,822 school sites with
  public or private status in all 26 provinces; it replaces GRID3's five-province layer, which had no management field.
  Public covers conventionné schools (run by churches under agreement with the state), as the ministry's yearbook and
  UNESCO count them; the map does not say which network runs a school, so they are not put in the religious group.
  9,643 records that share coordinates with four or more differently named schools are dropped as placeholders, as are
  3,644 offices and 3,676 pre-primary units. EPST has fewer usable sites than GRID3 in Kasaï, Kasaï-Oriental and Lomami.

- **Locations without a management field, and request limits (2026-12-03).** To close the largest gaps, official
  school location lists without a public or private field are used everywhere (DR Congo's GRID3 layer, all of Zambia's
  GRID3 points, Angola, Zimbabwe, Sierra Leone, Liberia, Konya and İzmir), as Cambodia and Honduras already were.
  Undocumented endpoints may take up to about 1,000 requests when the endpoint is a government's own public map, the
  requests are at least 2 seconds apart and every response is cached; DR Congo's EPST school map needs about 940.
- **China (2026-12-03).** Zhejiang's open-data platform publishes the province's school register (2024) under an
  agreement that allows copying and sharing with attribution; it has no coordinates, so it is type-only, matched
  within prefecture-level cities because the only open county polygons (geoBoundaries) predate today's counties.
  Hangzhou's campus list has coordinates in GCJ-02, the offset datum Chinese law requires for published maps; they are
  converted to WGS84 (median 38 m from matching OpenStreetMap schools, against 521 m unconverted). Rural collective and
  local-enterprise schools are left unknown. Portals that require login or an application are not used.
  Later additions: Wenzhou's place-name points are kept only where the provincial register confirms the school;
  Changzhou, Heze and Yichang are type-only within their prefecture; Ninghai's primary schools are points. Zhuji's
  file is excluded because its identifiers are commercial map POI IDs (AMap), and Cixi's because 61 of 130 schools
  share one placeholder point. Guangdong and Shenzhen publish full school lists but only behind login and
  real-name verification, so they are not used.
- **Second round in Africa and Asia (2026-12-03).** Uganda's 2004 national inventory is reprojected from Arc 1960 (the
  datum shift checked against the file's own coordinates). Sierra Leone's census portal marks government support, not
  management, so its schools are type unknown. Ghana, Niger, Burkina Faso, Bangladesh and the Philippines are
  type-only by district, commune, upazila or municipality. In Indonesia four more provincial or local layers are used;
  the East Java geoportal is not on a government (go.id) domain but presents itself as the provincial education
  office's site and agrees with the national directory. Myanmar (MIMU) and Afghanistan (UNDP) are not used: their
  terms forbid redistribution.

- **Rest of Europe and the Caucasus (2026-12-03).** Belgium now has both large communities: Flanders' free subsidised
  schools are government-dependent private, split into religious and other by their umbrella body, which agrees with
  Belgium's UIS private share (54% at primary). About 333 Flemish points stored in the wrong Belgian projection are
  reprojected and flagged. Switzerland: six cantons publish open school layers, public schools only except
  Basel-Landschaft. Denmark: only Copenhagen and Randers publish open files with ownership; the national register sits
  behind an anti-bot check, which is not circumvented. Moldova's register marks about 49 public schools as non-public in
  one field, so ownership is read from the founder instead; Transnistria is not covered. Estonian and Slovak private
  and church schools are government-dependent (per-pupil state funding by law). Portugal, Slovakia, Bulgaria, Croatia,
  Serbia, North Macedonia, Latvia, Luxembourg, Georgia and Azerbaijan are type-only by municipality, district or
  county. Their boundaries come from geoBoundaries or national services, not Eurostat's, whose municipal boundaries
  are licensed for non-commercial use only. Portugal uses the national CAOP boundaries because geoBoundaries' Portugal
  layer is shifted about 2 km. In Georgia, Batumi, Kutaisi, Rustavi and Poti have no polygon of their own, so they are
  matched within the municipality that contains them. Hungary is not added: its open copy is non-commercial.

- **Honduras (2026-12-03).** SIPLIE, the Secretaría de Educación's infrastructure planning register, has no
  management field and nothing says it lists only public schools; some names suggest private bilingual schools. Its
  schools have type unknown. Change: `pipeline/crosswalks/hn_se.csv`, if the Secretaría confirms SIPLIE is public only.
- **United States territories (2026-12-03).** OpenStreetMap and the map treat Puerto Rico, the US Virgin Islands, Guam,
  American Samoa and the Northern Mariana Islands as separate countries, so their NCES public schools are separate
  registers under those codes; before, they carried USA and could never match. Puerto Rico's private school directory
  is a type-only register by municipio.
- **Spain, national register (2026-12-03).** The Ministry's Registro Estatal de Centros Docentes (no licence stated)
  types OpenStreetMap schools in the eight communities without an open regional file, Cantabria included: the regional
  Cantabrian file is non-commercial, the Ministry's register is a different source. It has no bulk file; the module
  uses its search form (126 requests, one second apart), named in the module's notes.
- **Canada and Australia (2026-12-03).** Statistics Canada's Open Database of Educational Facilities covers the ten
  jurisdictions without a provincial file (2021-22; about 40% of rows in Saskatchewan, Manitoba, Newfoundland and the
  territories lack coordinates and are left out). Manitoba's funded independent schools are government-dependent
  private; separate (Catholic) and First Nations schools and Alberta charter schools are public. Australia now covers
  all eight jurisdictions; New South Wales and South Australia publish government schools only. The NSW spatial
  layer is not used: it is a copy of ACARA's restricted file.
- **Brazil, schools without coordinates (2026-12-03).** The 25,172 in-scope schools that Base dos Dados' copy gives
  without coordinates form a type-only register by IBGE municipality, with the same crosswalk as the point register.
- **Italy, Trento (2026-12-03).** The province's CC0 register is type-only, like the national one; Bolzano and Valle
  d'Aosta publish no open list.
- **Africa (2026-12-03).** Kenya's register is the 2010 ministry inventory (the 2024 census is published only as a
  report), so it is marked as covering the schools listed in 2010. South Sudan (2015) and Libya (2012) are historical
  surveys; records sharing exact coordinates across different schools (South Sudan) or marked unreliable (Libya) are
  dropped, and Libya's transposed latitude and longitude columns are corrected after checking named schools. Somalia's
  partner file is not used: schools labelled Baidoa lie near Mogadishu. Mozambique's official layer distinguishes
  public, private and community schools; Zambia's GRID3 layer identifies only community schools, so only those are (superseded twice: all GRID3 points were added on 2026-12-03, and on 2026-12-04 the community subtype was set to unknown; see the review entry)
  used. Namibia's sector counts match the ministry's 2023 census totals. Mauritius: Roman Catholic aided primary
  schools are government-dependent and religious. Morocco, Mali and Uganda are type-only by commune or sub-county.
  Tunisia lists public schools only.
- **Asia and the Pacific (2026-12-03).** Pakistan uses Data Darbar's CC BY compilation of provincial government files,
  keeping only official coordinates. Sri Lanka joins the 2024 government census to the national spatial layer by school
  number. Kazakhstan's government-participation schools (Nazarbayev Intellectual Schools) are public by statute.
  Lebanon's free private schools are government-dependent, fee-paying ones independent, and UNRWA schools unknown
  (intergovernmental). Abu Dhabi charter schools are government-dependent private. Taiwan is type-only by township
  postal code. Indonesia: only Jakarta's education office map is used; the national and West Java downloads refuse the
  pipeline's client and are not worked around.

- **Lower agreement with OpenStreetMap tags (2026-12-03).** Where matched OpenStreetMap schools carried a type tag,
  agreement with the register is 92% or more in most countries, but 77% in Ecuador, 75% in Peru, 82% in Nigeria and 83%
  in Ukraine. In Ecuador and Peru much of the gap is definitional: OpenStreetMap often tags fiscomisional (Ecuador) and
  'public with private management' (Peru) schools as public, while the registers' own codes make them
  government-dependent private. The register's type is used in every case. The figures are in SOURCES.md.
  Ireland (20%) and the Netherlands (76%) show the same effect in opposite directions: OpenStreetMap mappers tag
  Ireland's church-patroned state schools as religious or private, which Ireland reports as public; and they tag
  Dutch publicly funded 'bijzonder' schools as public, which the Netherlands reports as government-dependent private.
  The registers match what each country reports to UNESCO, which is what the Enrolment view shows.
  The same holds for three registers added later. Kenya (67% of 2,408): 618 of the disagreements are schools that
  OpenStreetMap tags with a religious operator, which the ministry lists as public; churches sponsor many Kenyan public
  schools without running them. Hong Kong (6% of 33): OpenStreetMap tags aided schools by their sponsoring body
  (association, church). Zambia (2 of 26): OpenStreetMap tags community schools as public; the register's community
  subtype is used. Mali, type-only, agrees for 79% of 1,299.
  DR Congo (27% of 263): 189 of the 192 disagreements are schools OpenStreetMap tags with a religious operator;
  they are conventionné schools, run by churches under agreement with the state, which the ministry counts as public.
  Checked against UIS shares: Mauritius (44% private at primary) counts its aided Catholic schools as private, as the
  register does; DR Congo (11%) and Kenya (16%) count church-run schools as public, as the registers do. Zambia is
  unclear: UIS reports 3.2% private (2013), which suggests community schools are counted as public or left out, but
  the rules class community-run schools as non-state, so the register's community subtype stays community. Change:
  `pipeline/crosswalks/zm_grid3.csv`.

- **Europe (2026-12-03).** France: overseas collectivities with their own country codes are dropped; (they now come from the French directory under their own codes; see 'Every country checked') schools under
  contract are government-dependent private, outside contract independent. United Kingdom: academies and free schools
  are government-dependent private, maintained schools public (voluntary aided with a religious character in the
  religious group), independent schools independent; Northern Ireland's file dates from 2016. Netherlands: bijzonder
  (special) schools are government-dependent private, as Dutch statistics report them. Belgium: only the French-speaking (superseded: Flanders and the German-speaking Community were added later)
  community publishes an open file, so it is partial coverage. Sweden: type-only, because the register's bulk API has
  no coordinates. Greece: fetched over plain HTTP because the HTTPS endpoint needs legacy TLS renegotiation.
- **Guatemala (2026-12-03).** The 2022 workbook has coordinates almost only for public schools (13,548 of 13,904 kept
  sites are public), so the register is treated as partial coverage: it does not mark unmatched OpenStreetMap schools
  as "not in the register", and private schools keep their OpenStreetMap types.
- **Poland (2026-12-03).** Coordinates come from the undocumented RSPO map endpoint (29 requests, one second apart),
  joined to the official CC BY 4.0 bulk file on the RSPO number. Schools run by a public university or a
  local-government legal person are public. Schools for adults, in prisons and hospitals, and post-secondary schools are
  dropped.
- **Brazil (2026-12-03).** INEP removed coordinates from its census microdata, so the source is Base dos Dados' copy of
  INEP's Catálogo de Escolas (Censo Escolar 2023); 19% of in-scope schools lack coordinates there and are left out.
  The 8,063 private schools with an agreement with a public authority (conveniada) stay private_unspecified, because
  the flag says nothing about the funding share. Ensino Fundamental is coded primary.
- **Ukraine (2026-12-03).** The EDEBO register is used type-only, by hromada. Where a matched OpenStreetMap school
  already had a type tag, 109 of 132 agreed; the disagreements checked are OpenStreetMap schools tagged private that
  the register lists as communal, and the register's type is used.
- **Colombia (2026-12-03).** Two workers built the same DANE release; one module is kept.

- **Chile (2026-12-03).** Functioning establishments that report no enrolment this year and have no teaching codes
  (1,203) are dropped: they teach no students. Speech and language schools (escuelas de lenguaje) are kept as
  special-education schools, although most serve preschool children. Voucher schools are government-dependent private.
- **Mexico (2026-12-03).** Upper-secondary campus records (PLANTEL MEDIA SUPERIOR) are kept as school sites (about
  4,000 stand alone in their building; the rest collapse into the building's school). USAER support teams are dropped:
  they work inside other schools. The subsidised private subcontrol is not used, so private schools stay unspecified.
- **Japan (2026-12-03).** 202 schools carry an undocumented closure code 9; they look suspended (for example island
  schools) but are kept and flagged, because the code is not documented.
- **Germany (2026-12-03).** Fachschulen and Fachakademien are dropped as post-secondary. The jedeschule snapshot lacks
  ownership fields for Baden-Württemberg, Hessen and Sachsen. Private schools identified as Ersatzschulen are
  government-dependent private, as German statistics report them.
- **Germany (2026-12-04).** Baden-Württemberg joins the Kultusministerium / IBBW Schulfinder by site UUID, including
  branches, and uses the ministry's public (041) and private (043) school-number prefixes for unmatched numbered
  records. Hessen joins the Hessisches Statistisches Landesamt's 2026 general and vocational directories by school
  number. Sachsen joins the Sächsische Schuldatenbank by institution ID and uses the operator type or name to identify
  religious providers. Private funding status is unspecified. Schulfinder and the Schuldatenbank API have no stated
  data licence. Hessen's workbooks permit copying and redistribution with attribution.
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
- **Undocumented public endpoints (2026-12-03).** Allowed when they need no login, the build sends at most a few hundred (raised on 2026-12-03 to about 1,000 for a government's own public map, spaced at least 2 seconds apart and cached; see 'Locations without a management field, and request limits')
  requests with pauses, and nothing gets around a block or limit. Each use is named in the module's META notes,
  starting "Undocumented endpoint:", and so appears in SOURCES.md.
- **Indonesia (2026-12-03).** Not added: (Superseded: the national API is still not used, but regional and national mapping-agency registers now cover much of Indonesia; see 'Pakistan private schools and Indonesia's outer islands'.) the open Dapodik API answers the pipeline's HTTP client with 403 while
  another client gets through, which is a filter on clients; the rules do not allow getting around it.
- **Restrictive terms (2026-12-03).** Not used: Dubai's KHDA school data (terms restrict alteration), Senegal's ANSD
  layer (no derivatives), Turkey's school finder (all rights reserved), Iraq's EMIS (release by request only) and
  ACARA's national Australian file (redistribution restricted).
- **Panama and Cantabria (2026-12-03).** Excluded: non-commercial licences.
- **Thailand (2026-12-03).** Not used: (Superseded on 2026-12-03: used as a public-only, partial register; see 'Registers that list only public schools'.) the 2025 ministry file could not be reached, and the 2023 copy leaves out all
  private, Buddhist and Bangkok schools, which would misrepresent the country.
- **Giga (2026-12-03).** Not used: its data need an approved key and each government sets its own terms.

## Display

- **Monthly refresh (2026-12-04).** Approved by the project owner. A scheduled workflow downloads every source again on
  the 3rd of each month and publishes only if `tools/refresh_gate.py` passes. The limits (3% for the world, 15% or 15
  points for a country with 1,000 schools or more, 20% for a register with 500 or more) are set to let a normal new
  vintage through and stop a failed or truncated download. A source that is down keeps its previous copy, so one
  unreachable site does not block the month; the report names it, with the date of the copy used. Each refresh is a
  new data vintage in the sense of the research guardrails: the gate report, committed with the data, records what
  changed. Change: the constants at the top of `tools/refresh_gate.py`.
  First trial run (4 December 2026, publishing off): 161 of 167 registers downloaded from GitHub's servers, and the
  gate refused the build because six did not. Chile's archive needed `bsdtar`, which the runner lacked; the Welsh
  list had moved to a new address; Mozambique's server did not answer GitHub's servers; Norway's map service timed
  out; Hubei's boundary file came back corrupt; Shandong's portal refused the connection. Each attempt to reach
  Mozambique waited 30 minutes, so the run took 2.5 hours. Fixes: a 30-second connect timeout, `bsdtar` on the runner,
  the UK module looks up the current GIAS and Welsh files, and a point register whose server cannot be reached keeps
  its last published build, so one server that blocks GitHub cannot stop every month's publication. Type-only and
  approximate registers cannot do that, because they also need their boundary files, so they are skipped and the gate
  counts the schools they typed.
  Second trial run (same day): the gate passed (3,802,511 schools before, 3,802,500 after). Chile, the UK, Mozambique and
  Norway downloaded. QLever answered 403 Forbidden to all seven OpenStreetMap queries, two hours after serving the first
  run, probably a rate limit; the run kept the first run's copies and the report named them. The pipeline does not get
  around such limits. Hubei (79 typed schools) and Shandong (110) were skipped again and reported as warnings.
- **Second independent review (2026-12-04).** Gemini Neon reviewed the day's changes and found ten problems, all
  checked against the code and fixed. Regions: the tiles started at zoom 2, so the view was blank at the opening zoom;
  schools were placed in any country's units, so Rwanda's Western Province carried 443 schools and the label of DR
  Congo (now 199 Rwandan schools), and points on a shared border fell through to an unordered nearest-unit search.
  Each school now goes to a unit of its own country, boundary points included, and `06_checks.py` reconciles the
  region totals. Refresh: the dated release was created before the commit it should point to, the history line was
  added after `SOURCES.md` was written, `CITATION.cff` never changed, a partly refused QLever download could mix two
  snapshots, a failed build still saved its downloads as next month's fallback, a skipped approximate register
  crashed the checks, and the kept-build fallback trusted old row counts. All are fixed: commit, then release on that
  commit; the seven QLever files are replaced together or not at all; the cache is saved only after a good build.
  Chart: five countries whose register has no type field (Papua New Guinea, Zambia, Malta, Angola, Zimbabwe) were drawn
  as register countries; the chart now asks where most of a country's types come from, using a per-country count of
  register-typed schools in `coverage.json`. UK: the module sent a browser User-Agent; the Welsh site serves the
  project's own, so it now does. Smaller fixes: the World Bank and UIS requests run to the current year, the keep-alive
  job has no permissions, manual trial runs no longer open issues, and the About text, README and download README
  match the code.
- **States and provinces (2026-12-04).** The Tagged share view can count schools by Natural Earth's first-level units
  (1:10m, public domain) as well as by grid squares, with the same counts and colours. Natural Earth's units are not
  always the current official ones (it is a cartographic product, last updated 2022), so a region's name or outline can
  differ from the country's own; they were chosen because they cover every country under one licence. Schools are
  placed by containment, else in the nearest unit within 0.05 degrees; the 2,459 schools further offshore have no region.
  Change: `pipeline/04c_regions.py`.
- **Downloads (2026-12-04).** Every school on the map can be downloaded, by country or for the world, with the source
  and licence of each record on its row and the sources used listed in each file. Because the files combine
  OpenStreetMap with registers, they are distributed under the ODbL as a whole, and register rows keep their
  publishers' terms; "Not stated" licences are flagged in the README as needing a check before reuse beyond research.
  The 641 schools outside every country outline (OpenStreetMap schools on small islands) are in the world files only.
  `type_source` is read from the markers that `03b_registers.py` writes into `mgmt_type_raw`, so it needs no change
  to the combined table. Files are release assets, not part of the site, so the site stays small; a dated release per
  cited build keeps citations stable.
- **Map against enrolment (2026-12-04).** The coverage panel plots each country's non-state share of typed schools on
  the map against its UIS private share of primary enrolment, for countries with at least 50 typed schools. It is a
  diagnostic, not a validation: the two measure different things (schools against students, every level against
  primary), so a country close to the line is consistent, not proven right, and one far from it usually has a
  coverage problem. Dots are filled for countries with an official register and hollow for OpenStreetMap tags only,
  in the text colour, so the map's type colours keep their meaning.
- **School search (2026-12-04).** Search finds schools by name only among the points already loaded for the area in
  view (zoom 8 and closer). A world-wide name index would add several hundred megabytes to the site.
- **Reporting problems (2026-12-04).** A pinned school tooltip links to a pre-filled GitHub issue with the record ID.
  OpenStreetMap schools also link to OpenStreetMap, where the fix belongs.

- **Registers that type only one category (2026-12-04).** The Schools view colours a square by the most common known
  type, so where a register marks only one category and leaves the rest unknown, that category wins wherever it
  appears. Zambia's GRID3 layer types only its community schools, so much of Zambia shows green although most of its
  schools are government schools of unknown type in that source. The country card gives the counts, including unknown.

- **Dot drawing order (2026-12-03).** Large dots are drawn first and small dots on top, so a dense square never hides
  its neighbours. Before the change, India read as mostly private at world zoom although 4,295 of its 4,616 squares
  are mostly public.
- **Most common type (2026-12-02).** Ties between types go to public, then private, then religious, then community.
