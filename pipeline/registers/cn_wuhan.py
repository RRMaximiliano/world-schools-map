"""Wuhan's 2025 primary, secondary, vocational and special-school directories."""
from collections import Counter
from html.parser import HTMLParser

import duckdb

import common
from registers import _cn_prefectures as cnp
from registers import load_crosswalk, raw_dir, write_type_only

BASE = "https://jyj.wuhan.gov.cn/zfxxgk/fdzdgknr/tjxx/xxmdml/"
DIRECTORIES = {
    "primary": "2776215",
    "junior-secondary": "2776216",
    "senior-secondary": "2776219",
    "special": "2776224",
    "dedicated": "2776227",
    "vocational": "2776232",
}
META = {
    "source": "cn_wuhan",
    "country_iso3": "CHN",
    "kind": "type_only",
    "name": "武汉市学校基本情况分校一览表 (Wuhan school directories), 2025",
    "publisher": "Wuhan Municipal Education Bureau (武汉市教育局)",
    "url": BASE,
    "download_urls": [BASE + f"202606/t20260611_{number}.shtml" for number in DIRECTORIES.values()]
                     + [cnp.cn_zhejiang.URL_BOUNDS],
    "licence": "Not stated (school tables); PDDL 1.0 (geoBoundaries CHN ADM2)",
    "licence_url": None,
    "reference_year": 2025,
    "coverage": "Wuhan (Hubei)",
    "notes": ("Six downloadable HTML tables published by the city education bureau. School operator comes from "
              "举办者. School codes common to several education levels are collapsed. Vocational classes hosted "
              "by tertiary or adult institutions are excluded. Names are matched within "
              "the prefecture (420100), using the union of the historic Wuhan, Huangpi and Xinzhou polygons."),
}

WUHAN = "420100"
PREFECTURES = {
    WUHAN: ["17275852B52250123531455", "17275852B68795699662733", "17275852B42041968712265"],
}
LEVELS = {
    "小学": "primary", "小学教学点": "primary", "附设小学班": "primary",
    "初级中学": "secondary", "高级中学": "secondary", "完全中学": "secondary", "附设普通高中班": "secondary",
    "职业高中学校": "secondary", "中等技术学校": "secondary", "附设中职班": "secondary",
    "调整后中等职业学校": "secondary", "专门学校": "secondary",
    "九年一贯制学校": "multiple", "十二年一贯制学校": "multiple",
    "聋人学校": "unknown", "培智学校": "unknown", "盲人学校": "unknown",
}
TERTIARY_HOSTS = {
    "4142011072",  # 江汉大学
    "4242050046",  # 武汉开放大学
    "4242051773",  # 武汉冶金管理干部学院
    "4142011796",  # 武汉城市职业学院
    "4142012978",  # 武汉软件工程职业学院
}


def fetch(refresh: bool) -> None:
    d = raw_dir(META)
    for name, number in DIRECTORIES.items():
        common.fetch(BASE + f"202606/t20260611_{number}.shtml", d / f"wuhan-{name}-2025.html",
                     refresh=refresh, note=f"Wuhan Education Bureau's 2025 {name} school table")
    cnp.fetch_bounds(refresh)


class _Table(HTMLParser):
    def __init__(self):
        super().__init__()
        self.rows = []
        self.row = []
        self.cell = None

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self.row = []
        elif tag == "td":
            self.cell = []

    def handle_data(self, data):
        if self.cell is not None:
            self.cell.append(data)

    def handle_endtag(self, tag):
        if tag == "td" and self.cell is not None:
            self.row.append("".join(self.cell).strip())
            self.cell = None
        elif tag == "tr" and self.row:
            self.rows.append(self.row)


def _register_rows(name):
    text = (raw_dir(META) / f"wuhan-{name}-2025.html").read_text(encoding="utf-8")
    article = text.partition('id="article-box"')[2]
    table = article.partition("<table")[2].partition("</table>")[0]
    parser = _Table()
    parser.feed("<table" + table + "</table>")
    header = ["学校代码", "学校名称", "办学类型", "举办者", "负责人", "学校地址"]
    if header not in parser.rows:
        raise ValueError(f"Wuhan {name}: missing school table")
    for row in parser.rows:
        if row[0].isdigit():
            sid, school, kind, operator, _, address = row
            yield sid, school, kind, operator, address


def build(log: common.DropLog) -> dict:
    src = META["source"]
    crosswalk = load_crosswalk(src)
    schools = {}
    unmapped = Counter()
    for directory in DIRECTORIES:
        for sid, name, kind, raw, address in _register_rows(directory):
            level = LEVELS.get(kind)
            if level is None or sid in TERTIARY_HOSTS:
                log.add(src, sid, "register_out_of_scope", kind)
                continue
            if sid in schools:
                old_name, old_level, old_raw, old_address = schools[sid]
                if (name, raw, address) != (old_name, old_raw, old_address):
                    raise ValueError(f"Wuhan school {sid}: conflicting entries across directories")
                if level == "unknown":
                    level = old_level
                elif old_level not in ("unknown", level):
                    level = "multiple"
                log.add(src, sid, "register_collapsed_to_site", directory)
            schools[sid] = (name, level, raw, address)

    records = []
    for sid, (name, level, raw, _) in sorted(schools.items()):
        classification = crosswalk.get(raw)
        if classification is None:
            unmapped[raw] += 1
            classification = {"mgmt_type": "unknown", "group": "unknown"}
        records.append((src, sid, META["country_iso3"], WUHAN, name, level, raw,
                        classification["mgmt_type"], META["reference_year"], classification["group"]))
    for value, count in sorted(unmapped.items()):
        log.add(src, value, "register_unmapped_management_value_flag", f"{count} schools")
    with duckdb.connect() as con:
        con.execute("""CREATE TABLE reg (
            source VARCHAR, source_id VARCHAR, country_iso3 VARCHAR, admin_code VARCHAR, name VARCHAR,
            level VARCHAR, mgmt_type_raw VARCHAR, mgmt_type VARCHAR, year INTEGER, "group" VARCHAR
        )""")
        con.executemany("INSERT INTO reg VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", records)
        return write_type_only(con, "reg", META, log)


def admin_codes(lat, lon) -> list:
    return cnp.admin_codes(PREFECTURES, lat, lon)


def normalize(name) -> str:
    return cnp.normalize(name, "湖北省")
