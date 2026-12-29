/* Schools on the map: MapLibre GL JS + PMTiles, no server needed.
 *
 * The "Schools" dot map follows the places-of-worship figure in Tristan Hotham's "Faith on the map"
 * (https://maps.tristanhotham.com/religion-map/; code MIT, https://github.com/Tristan-Hotham/religion-map):
 * one dot per quarter-degree square, coloured by the most common tagged category, sized by the count.
 * The code here is our own (MapLibre rather than his Leaflet canvas layer).
 */
"use strict";

const BASE_STYLE = "https://tiles.openfreemap.org/styles/positron";
const DETAIL_ZOOM = 5;   // street-map detail comes in from here; below it, plain land and sea as in Hotham's figure
const PTS_ZOOM = 8;      // individual schools from here
// osmonly: OpenStreetMap-only schools (no register match in a full-register country) are hidden by default.
const DEFAULTS = { view: "schools", dsel: "top", showunk: true, osmonly: false, showapprox: true, level: "prm", amode: "value", minyear: 0, dots: false,
  bmode: "share", pdef: "priv", minknown: 5, bunit: "grid" };
const S = { ...DEFAULTS };
const LEVEL = { pre: "pre-primary", prm: "primary", sec: "secondary" };
const narrow = () => matchMedia("(max-width: 47.5rem)").matches;

/* ---------- map colours (one source; CSS swatches are set from these) ---------- */
const SEA = "#f4f1ea", LAND = "#e6dfd1";
// School types: 0 public, 1 private, 2 religious, 3 community/NGO, 4 unknown (same codes as the tiles).
const TYPE_COL = ["#3b5ba9", "#c8364f", "#e39b1b", "#2e8b57", "#a89e8e"];
const POINT_TYPE_COL = ["match", ["get", "c"], 0, TYPE_COL[0], 1, TYPE_COL[1], 2, TYPE_COL[2], 3, TYPE_COL[3], TYPE_COL[4]];
const APPROX_POINT = ["has", "ap"];
const TYPE_LAB = ["Public", "Private", "Religious operator", "Community or NGO", "Type unknown"];
const TYPE_KEY = ["public", "private", "religious", "community_ngo", "unknown"];
const NONSTATE_COL = "#8e2a6b";
const SEL = {  // dot-map selections: property counted, colour, label, point categories at zoom 8+
  top: { col: null, lab: "Most common tagged type", cats: null },
  n: { prop: "n", col: "#1f1d2b", lab: "All mapped schools", cats: null },
  pub: { prop: "pub", col: TYPE_COL[0], lab: "Public schools", cats: [0] },
  priv: { prop: "priv", col: NONSTATE_COL, lab: "Schools with a non-state operator", cats: [1, 2, 3] },
  privn: { prop: "privn", col: TYPE_COL[1], lab: "Private schools (operator:type = private)", cats: [1] },
  rel: { prop: "rel", col: TYPE_COL[2], lab: "Schools with a religious operator", cats: [2] },
  com: { prop: "com", col: TYPE_COL[3], lab: "Community or NGO schools", cats: [3] },
  unk: { prop: null, col: "#8a8174", lab: "Schools with no tagged type", cats: [4] },
};
const BRK_PCT = [5, 10, 20, 30, 50, 75];
const RAMP_A = ["#f2f8d0", "#c7e9b4", "#7fcdbb", "#41b6c4", "#1d91c0", "#225ea8", "#0c2c84"];
const RAMP_B = ["#fde7ef", "#fbc2d4", "#f78fb3", "#ec5f9a", "#cf2c84", "#a10f6f", "#6a0560"];
const YEAR_BRK = [2010, 2015, 2020, 2022];
const RAMP_YEAR = ["#c2492f", "#ec9a54", "#f3d77a", "#a5d48e", "#2f8f5b"];
const YEAR_LAB = ["before 2010", "2010 to 2014", "2015 to 2019", "2020 to 2021", "2022 or later"];
const BRK_COV = [5, 25, 50, 75];
const RAMP_COV = ["#d9d1c3", "#cfe3df", "#8ec5bc", "#3f9a8f", "#0d5f58"];
const BRK_DEN = [1, 5, 20, 50, 200, 1000];
const RAMP_DEN = ["#fff6d5", "#fde39a", "#fbbf5c", "#f2913a", "#d9622b", "#a63a1f", "#6b1f12"];
const BAR_COL = RAMP_A[5];  // one solid fill for card bars; the printed value carries the number
const NODATA = "#d9d5cd", OLD = "#ebe8e2", NOTYPE = "#c4beb3", FEW = "#e7e3db";

const $ = (s) => document.querySelector(s);
const fmt = (n) => Number(n).toLocaleString("en-GB");
const pct = (x, d = 1) => (x == null ? "no data" : `${Number(x).toFixed(d)}%`);
const esc = (t) => String(t).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
let DOWNLOADS = null;   // data/downloads.json: per-country files on the GitHub Release (optional)
const REPO = "https://github.com/RRMaximiliano/world-schools-map";
const mb = (b) => (b < 1e6 ? `${Math.max(1, Math.round(b / 1e3))} kB` : `${(b / 1e6).toFixed(b < 1e7 ? 1 : 0)} MB`);
let SOURCES = {}, META = null, BYISO = {}, NAMES = {}, A3NAME = {}, PLACES = [], COVERAGE = [], COVBYISO = {}, map, selected = null;

function step(input, colors, breaks) {
  const e = ["step", input, colors[0]];
  breaks.forEach((b, i) => e.push(b, colors[i + 1]));
  return e;
}

/* ---------- dot map expressions ---------- */
// xo / xou: OpenStreetMap schools in register countries that matched no register school (all / of unknown type).
const XO = ["coalesce", ["get", "xo"], 0], XOU = ["coalesce", ["get", "xou"], 0];
function selValue() {
  if (S.dsel === "top" || S.dsel === "n") return S.osmonly ? ["get", "n"] : ["-", ["get", "n"], XO];
  if (S.dsel === "unk") return ["-", ["-", ["get", "n"], ["get", "known"]], S.osmonly ? 0 : XOU];
  return ["coalesce", ["get", SEL[S.dsel].prop], 0];
}
// Dot radius grows with the square root of the count (area proportional to count) and with zoom.
function dotRadius() {
  const v = ["sqrt", selValue()];
  const at = (a, b, cap) => ["min", cap, ["+", a, ["*", b, v]]];
  return ["interpolate", ["exponential", 1.5], ["zoom"], 0, at(0.45, 0.2, 2.6), 3, at(0.95, 0.36, 6), 5, at(1.7, 0.62, 10), 7, at(3, 1.3, 20)];
}
function dotColor() {
  if (S.dsel !== "top") return SEL[S.dsel].col;
  return ["match", ["get", "top"], 0, TYPE_COL[0], 1, TYPE_COL[1], 2, TYPE_COL[2], 3, TYPE_COL[3], TYPE_COL[4]];
}
function dotFilter() {
  const f = ["all", ["==", ["geometry-type"], "Point"], ["==", ["get", "res"], "025"], [">", selValue(), 0]];
  if (S.dsel === "top" && !S.showunk) f.push(["!=", ["get", "top"], 4]);
  return f;
}
function ptsCats() {
  if (S.view === "share") return null;
  if (S.dsel === "top" && !S.showunk) return [0, 1, 2, 3];
  return SEL[S.dsel].cats;
}
function ptsFilter() {
  const cats = ptsCats();
  const f = ["all", cats ? ["in", ["get", "c"], ["literal", cats]] : ["has", "c"]];
  if (!S.osmonly && S.view !== "share") f.push(["!", ["has", "x"]]);
  if (!S.showapprox) f.push(["!", APPROX_POINT]);
  return f;
}

/* ---------- enrolment and share expressions ---------- */
function aColor() {
  const v = ["get", `${S.level}_v`], y = ["get", `${S.level}_y`];
  const body = S.amode === "year" ? step(y, RAMP_YEAR, YEAR_BRK) : step(v, RAMP_A, BRK_PCT);
  return ["case", ["!", ["has", `${S.level}_v`]], NODATA, ["<", y, S.minyear], OLD, body];
}
function bColor() {
  const n = ["get", "n"], known = ["get", "known"];
  if (S.bmode === "count") return step(["*", 1000, ["/", n, ["get", "km2"]]], RAMP_DEN, BRK_DEN);
  if (S.bmode === "coverage") return step(["*", 100, ["/", known, n]], RAMP_COV, BRK_COV);
  const share = ["*", 100, ["/", ["coalesce", ["get", S.pdef], 0], ["max", known, 1]]];
  return ["case", ["==", known, 0], NOTYPE, ["<", known, S.minknown], FEW, step(share, RAMP_B, BRK_PCT)];
}

/* ---------- legend ---------- */
function ramp(colors, ticks, title, extra = "") {
  return `<div class="lt">${title}</div><div class="ramp">${colors.map((c) => `<i style="background:${c}"></i>`).join("")}</div>
    <div class="ticks">${ticks.map((t) => `<span>${t}</span>`).join("")}</div>${extra}`;
}
const sw = (c, label, style = "") => `<div class="row"><i style="background:${c};${style}"></i><span>${label}</span></div>`;
const dotRow = (c, label) => `<div class="row"><i class="dot" style="background:${c}"></i><span>${label}</span></div>`;
const typeCount = (i) => (META ? ` <span class="n">(${fmt(META.points[TYPE_KEY[i]])})</span>` : "");
function schoolsLegend(z) {
  // In the Schools view on a wide screen the type list in the sidebar is the key, so only a caption goes here.
  const listIsKey = S.view === "schools" && !$("#legend-card").classList.contains("floating");
  const credit = `© OpenStreetMap contributors, ODbL. Dot-map design after Tristan Hotham's <i>Faith on the map</i>.`;
  const ring = `<div class="row"><i class="dot ring" aria-hidden="true"></i><span>Schools a register lists by locality, without coordinates: one ring per locality, sized by number</span></div>`;
  if (listIsKey) return (S.showapprox ? ring : "") + `<p class="cap">${credit}</p>`;
  if (z >= PTS_ZOOM) {
    const cats = ptsCats() || [0, 1, 2, 3, 4];
    return `<div class="lt">Each marker is one mapped school</div>` +
      cats.map((i) => dotRow(TYPE_COL[i], TYPE_LAB[i] + typeCount(i))).join("") + (S.showapprox ? ring : "");
  }
  const h = S.dsel === "top"
    ? `<div class="lt">Most common tagged type in the square</div>` +
      [0, 1, 2, 3].map((i) => dotRow(TYPE_COL[i], TYPE_LAB[i] + typeCount(i))).join("") +
      (S.showunk ? dotRow(TYPE_COL[4], "No school has a tagged type" + typeCount(4)) : "")
    : `<div class="lt">${SEL[S.dsel].lab}</div>` + dotRow(SEL[S.dsel].col, "A 0.25° square with at least one such school");
  return h + `<p class="cap">Counts in brackets are schools. Zoom past level ${PTS_ZOOM} to see every school.
    © OpenStreetMap contributors, ODbL. Dot-map design after Tristan Hotham's <i>Faith on the map</i>.</p>`;
}
function legend() {
  const z = map ? map.getZoom() : 0;
  let h = "";
  if (S.view === "schools") h = schoolsLegend(z);
  else if (S.view === "enrol") {
    h = S.amode === "year"
      ? `<div class="lt">Year of the latest ${LEVEL[S.level]} value</div>` + RAMP_YEAR.map((c, i) => sw(c, YEAR_LAB[i])).reverse().join("")
      : ramp(RAMP_A, ["0", ...BRK_PCT, "100%"], `Students in private institutions, ${LEVEL[S.level]} (%)`);
    h += sw(NODATA, "No UIS value") + (S.minyear ? sw(OLD, `Latest value older than ${S.minyear}`) : "") +
      sw("repeating-linear-gradient(45deg,#333 0 1.5px,transparent 1.5px 5px)", "Latest value 20 or more points away from the previous one, probably a reclassification");
    if (S.dots) h += schoolsLegend(z);
  } else {
    if (S.bmode === "share") {
      const what = S.pdef === "priv" ? "non-state operator" : "operator:type = private";
      h = ramp(RAMP_B, ["0", ...BRK_PCT, "100%"], `Schools with a ${what}, as a % of mapped schools with a known type`) +
        sw(FEW, `Fewer than ${S.minknown} schools of known type`) + sw(NOTYPE, "No school has a known type");
    } else if (S.bmode === "coverage") {
      h = ramp(RAMP_COV, ["0", ...BRK_COV, "100%"], "Share of mapped schools with a known operator type (%)");
    } else {
      h = ramp(RAMP_DEN, ["", ...BRK_DEN.map(fmt), ""], "Schools per 1,000 km²",
        `<p class="cap">${S.bunit === "region" ? "Per state, province or region." : "Squares are 1° at world view and 0.25° when zoomed in."}</p>`);
    }
    if (z >= PTS_ZOOM) h += schoolsLegend(z);
  }
  $("#legend").innerHTML = h;
  // With the type list as the key, the key section is only a credit line: no "Key" heading to open and close.
  const lc = $("#legend-card");
  if (lc.classList.contains("floating")) return;
  lc.classList.toggle("plain", S.view === "schools");
  // In the sidebar the key sits with the view it explains, before that view's Map settings (reading order = DOM order).
  const sec = $(`#ctl-${S.view}`), before = S.view === "schools" ? null : sec.querySelector(".settings");
  if (lc.parentNode !== sec || lc.nextElementSibling !== before) sec.insertBefore(lc, before);
}

/* ---------- state -> map and controls ---------- */
const vis = (id, on) => map.setLayoutProperty(id, "visibility", on ? "visible" : "none");
function syncControls() {
  for (const [id, key] of [["#dsel", "dsel"], ["#level", "level"], ["#amode", "amode"], ["#bmode", "bmode"], ["#bunit", "bunit"]]) {
    $(id).querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.v === String(S[key]))));
  }
  $("#minyear").value = String(S.minyear); $("#pdef").value = S.pdef; $("#minknown").value = String(S.minknown);
  $("#showunk").checked = S.showunk; $("#dots").checked = S.dots; $("#osmonly").checked = S.osmonly;
  $("#showapprox").checked = S.showapprox;
  for (const k of ["schools", "enrol", "share"]) {
    $(`#ctl-${k}`).hidden = S.view !== k;
    $(`#tab-${k}`).setAttribute("aria-selected", String(S.view === k));
    $(`#tab-${k}`).tabIndex = S.view === k ? 0 : -1;
  }
  $("#b-share-opts").hidden = S.bmode !== "share";
  $("#b-caption").textContent = S.bunit === "region"
    ? "Schools counted by state, province or region (Natural Earth first-level units). The private share is a share of schools with a known type, not of students and not of all schools."
    : "Schools counted in grid squares. The private share is a share of schools with a known type, not of students and not of all schools.";
  $("#minknown-label").textContent = S.bunit === "region" ? "Hide regions with fewer than" : "Hide squares with fewer than";
  $("#showunk-row").hidden = S.dsel !== "top";
  if (META) {
    const L = META.layer_a[S.level], b = L.drawn_latest_year_bins;
    $("#a-years").innerHTML = `The latest year varies by country, from <b>${L.drawn_latest_year_min} to ${L.drawn_latest_year_max}</b>, with a median of ${L.drawn_latest_year_median}. ` +
      `${b["2020+"] || 0} of ${L.n_units_drawn_on_map} countries and territories have a value for 2020 or later.`;
  }
}
function apply() {
  syncControls();
  if (!map || !map.getLayer("cells")) return;
  const v = S.view;
  ["a-fill", "a-hatch", "a-line"].forEach((id) => vis(id, v === "enrol"));
  ["b-fill", "b-line"].forEach((id) => vis(id, v === "share" && S.bunit === "grid"));
  ["r-fill", "r-line"].forEach((id) => vis(id, v === "share" && S.bunit === "region"));
  vis("cells", v === "schools" || (v === "enrol" && S.dots));
  vis("pts", v !== "enrol" || S.dots);
  map.setPaintProperty("a-fill", "fill-color", aColor());
  map.setFilter("a-hatch", ["all", ["has", `${S.level}_pv`], [">=", ["get", `${S.level}_y`], S.minyear]]);
  map.setPaintProperty("b-fill", "fill-color", bColor());
  map.setPaintProperty("r-fill", "fill-color", bColor());
  map.setFilter("cells", dotFilter());
  map.setPaintProperty("cells", "circle-color", dotColor());
  map.setPaintProperty("cells", "circle-radius", dotRadius());
  map.setFilter("pts", ptsFilter());
  legend();
  hideTip();
  if (selected) renderCard(selected);
  writeHash();
}

/* ---------- URL state: #v=…&t=…&m=zoom/lat/lng&c=ISO ---------- */
const HASH = { v: "view", t: "dsel", u: "showunk", xo: "osmonly", ap: "showapprox", lv: "level", am: "amode", my: "minyear", d: "dots", bm: "bmode", pd: "pdef", mk: "minknown", bu: "bunit" };
const ALLOWED = { view: ["schools", "enrol", "share"], dsel: Object.keys(SEL), level: Object.keys(LEVEL), amode: ["value", "year"],
  minyear: [0, 2015, 2020], bmode: ["share", "coverage", "count"], pdef: ["priv", "privn"], minknown: [1, 5, 20], bunit: ["grid", "region"] };
function readHash() {
  const p = new URLSearchParams(location.hash.slice(1)), out = {};
  for (const [k, key] of Object.entries(HASH)) {
    if (!p.has(k)) continue;
    let v = p.get(k);
    if (typeof DEFAULTS[key] === "boolean") v = v === "1";
    else if (typeof DEFAULTS[key] === "number") v = Number(v);
    if (ALLOWED[key] && !ALLOWED[key].includes(v)) continue;
    S[key] = v;
  }
  const m = (p.get("m") || "").split("/").map(Number);
  if (m.length === 3 && m.every(Number.isFinite)) out.view = { zoom: m[0], center: [m[2], m[1]] };
  if (p.get("c")) out.country = p.get("c");
  return out;
}
let hashTimer = 0;
function writeHash() {
  clearTimeout(hashTimer);
  hashTimer = setTimeout(() => {
    const p = new URLSearchParams();
    for (const [k, key] of Object.entries(HASH)) {
      if (S[key] !== DEFAULTS[key]) p.set(k, typeof S[key] === "boolean" ? (S[key] ? "1" : "0") : String(S[key]));
    }
    if (map) { const c = map.getCenter(); p.set("m", `${map.getZoom().toFixed(2)}/${c.lat.toFixed(3)}/${c.lng.toFixed(3)}`); }
    if (selected) p.set("c", selected);
    history.replaceState(null, "", `#${p.toString().replaceAll("%2F", "/")}`);
  }, 250);
}

/* ---------- tooltips ---------- */
const tip = $("#tip");
const row = (k, v, cur = false) => `<div class="r${cur ? " cur" : ""}"><span>${k}</span><span>${v}</span></div>`;
function hideTip() { tip.hidden = true; tip.classList.remove("pinned"); if (map && map.getLayer("hover-a")) setHover(null); }
function place(e) {
  const pad = 14, r = tip.getBoundingClientRect();
  let x = e.originalEvent.clientX + pad, y = e.originalEvent.clientY + pad;
  if (x + r.width > innerWidth - 8) x = e.originalEvent.clientX - r.width - pad;
  if (y + r.height > innerHeight - 8) y = e.originalEvent.clientY - r.height - pad;
  tip.style.left = `${Math.max(8, x)}px`; tip.style.top = `${Math.max(8, y)}px`;
}
function flagText(f) {
  return { UIS_EST: ", UIS estimate", NAT_EST: ", national estimate", NIL: ", reported as nil", NA: ", not applicable because no private sector is reported" }[f] || "";
}
function aTip(p) {
  let h = `<b class="t">${esc(p.name)}</b><div class="note">Students in private institutions</div>`;
  for (const lv of ["pre", "prm", "sec"]) {
    const v = p[`${lv}_v`];
    h += row(LEVEL[lv][0].toUpperCase() + LEVEL[lv].slice(1), v == null ? "no data" : `${pct(v)} in ${p[`${lv}_y`]}${flagText(p[`${lv}_f`])}`, lv === S.level);
  }
  const pv = p[`${S.level}_pv`];
  if (pv != null) h += `<p class="warn">The previous value was ${pct(pv)} in ${p[`${S.level}_py`]}. A jump this large usually comes from a change in how schools are classified, not a change in schooling.</p>`;
  if (p[`${S.level}_y`] != null && p[`${S.level}_y`] < S.minyear) h += `<p class="warn">This value is older than the year filter.</p>`;
  return h + `<div class="note">Click for the full country summary.</div>`;
}
function cellName(p) {
  const d = p.res === "1" ? 1 : 0.25;
  const la = (v) => `${Math.abs(v).toFixed(2)}°${v >= 0 ? "N" : "S"}`, lo = (v) => `${Math.abs(v).toFixed(2)}°${v >= 0 ? "E" : "W"}`;
  return `${la(p.y * d)} to ${la((p.y + 1) * d)}, ${lo(p.x * d)} to ${lo((p.x + 1) * d)}`;
}
function cellTip(p) {
  const g = (k) => p[k] || 0, k = p.known, cur = (key) => S.dsel === key;
  const lab = (i, t) => `<i class="dot" style="background:${TYPE_COL[i]}"></i> ${t}`;
  let h = `<b class="t">${esc(NAMES[p.iso] || "Square")}</b><div class="note">0.25° square ${cellName(p)}</div>` +
    row("Schools", fmt(p.n), cur("n")) +
    row(lab(0, "Public"), fmt(g("pub")), cur("pub")) + row(lab(1, "Private"), fmt(g("privn")), cur("privn")) +
    row(lab(2, "Religious operator"), fmt(g("rel")), cur("rel")) + row(lab(3, "Community or NGO"), fmt(g("com")), cur("com")) +
    row(lab(4, "Type unknown"), fmt(p.n - k), cur("unk"));
  h += k > 0 ? `<div class="note">Most common tagged type: <b>${TYPE_LAB[p.top]}</b>.${k < 5 ? ` Only ${k} ${k === 1 ? "school here is" : "schools here are"} tagged.` : ""}</div>`
    : `<p class="warn">No school here has an operator type tag.</p>`;
  return h;
}
// A country whose official list covers public schools only: register schools are all public, so the non-state share of
// typed schools on the map is too low.
const PUBLIC_ONLY_NOTE = "This country's official school list covers public schools only (or mostly), so the non-state share on the map is too low. The enrolment figures are the better guide.";
const pubInf = (iso) => (COVBYISO[iso] && COVBYISO[iso].pub_inferred) || 0;
const publicOnly = (iso) => !!(COVBYISO[iso] && COVBYISO[iso].reg && COVBYISO[iso].reg.public_only);
function bTip(p) {
  const k = p.known, n = p.n, g = (key) => p[key] || 0;
  let h = (p.rid ? `<b class="t">${esc(p.rn)}</b><div class="note">${esc(p.rt || "Region")}, ${esc(NAMES[p.iso] || p.iso)}</div>`
    : `<b class="t">${esc(NAMES[p.iso] || "Square")}</b><div class="note">${p.res === "1" ? "1°" : "0.25°"} square ${cellName(p)}</div>`) +
    row("Schools", fmt(n), S.bmode === "count") +
    row("Per 1,000 km²", (1000 * n / p.km2).toFixed(1)) +
    row("Known operator type", `${fmt(k)} (${pct(100 * k / n, 0)})`, S.bmode === "coverage");
  if (k > 0) {
    h += `<hr>` + row("Public", fmt(g("pub"))) +
      row("Non-state operator, all", `${fmt(g("priv"))} (${pct(100 * g("priv") / k, 0)} of known)`, S.bmode === "share" && S.pdef === "priv") +
      row("&nbsp;&nbsp;of which private", `${fmt(g("privn"))} (${pct(100 * g("privn") / k, 0)} of known)`, S.bmode === "share" && S.pdef === "privn") +
      row("&nbsp;&nbsp;religious", fmt(g("rel"))) + row("&nbsp;&nbsp;community or NGO", fmt(g("com")));
    if (k < S.minknown && S.bmode === "share") h += `<p class="warn">Too few schools of known type to show a share.</p>`;
  }
  if (k === 0) h += `<p class="warn">No mapped school here has an operator type.</p>`;
  else if (k / n < 0.25) h += `<p class="warn">Most schools here have no known operator type, so the share describes the few that do.</p>`;
  if (k > 0 && publicOnly(p.iso)) h += `<p class="warn">${PUBLIC_ONLY_NOTE}</p>`;
  return h;
}
const LV = { pre_primary: "pre-primary", primary: "primary", secondary: "secondary", multiple: "several levels" };
function reportLink(p, ll) {
  const title = `Problem with a school: ${p.nm || p.id}`;
  const body = [`School: ${p.nm || "(no name)"}`, `Record: ${p.s || "osm"}:${p.id}`,
    ll ? `${p.ap ? "Approximate map position" : "Location"}: ${ll[1].toFixed(5)}, ${ll[0].toFixed(5)}` : "", `Shown as: ${TYPE_LAB[p.c]}`, "",
    "What is wrong (wrong type, wrong place, closed, duplicate, not a school)?", ""].join("\n");
  return `${REPO}/issues/new?title=${encodeURIComponent(title)}&body=${encodeURIComponent(body)}`;
}
const INF_NOTE = "Counted as public because the register's only other ownership category is non-governmental; the register itself does not say government.";
function ptTip(p, pinned, ll) {
  if (p.ap) {   // schools a register lists by locality only: one ring per locality and type
    const src = SOURCES[p.s] || { name: p.s, publisher: "" };
    return `<b class="t">${fmt(p.ap)} ${p.ap === 1 ? "school" : "schools"} listed in this locality</b>` +
      `<div class="row-cat"><i class="dot" style="background:${TYPE_COL[p.c]}"></i>${TYPE_LAB[p.c]}${p.inf ? ", inferred" : ""}</div>` +
      (p.inf ? `<div class="note">${INF_NOTE}</div>` : "") +
      `<div class="note">${esc(src.name)}${src.publisher ? `, ${esc(src.publisher)}` : ""}, gives localities but no coordinates. ` +
      `The ring marks a point inside the locality, not the schools. Each school is a row in the country's download, at this point, marked <code>admin_area</code>.</div>` +
      (pinned ? `<div class="note"><a href="${esc(reportLink({ ...p, nm: `${p.ap} schools listed in this locality` }, ll))}" target="_blank" rel="noopener">Report a problem with these schools</a></div>`
        : `<div class="note">Click to report a problem.</div>`);
  }
  const head = `<b class="t">${p.nm ? esc(p.nm) : "<i>No name</i>"}</b>` +
    `<div class="row-cat"><i class="dot" style="background:${TYPE_COL[p.c]}"></i>${TYPE_LAB[p.c]}${p.inf ? ", inferred" : ""}</div>` +
    (p.inf ? `<div class="note">${INF_NOTE}</div>` : "");
  const lv = p.lv ? row("Level", LV[p.lv] || p.lv) : "";
  if (p.s) {   // a school from an official register
    const src = SOURCES[p.s] || { name: p.s, publisher: "" };
    return head + row("Register value", p.op ? `<code>${esc(p.op)}</code>` : "none") + lv +
      `<div class="note">From ${esc(src.name)}${src.publisher ? `, ${esc(src.publisher)}` : ""}.</div>` +
      (p.ap ? `<div class="note">Approximate location: placed inside its locality; the register gives no coordinates.</div>` : "") +
      (pinned ? `<div class="note"><a href="${esc(reportLink(p, ll))}" target="_blank" rel="noopener">Report a problem with this school</a></div>`
        : `<div class="note">Click to report a problem.</div>`);
  }
  const xo = p.x ? `<p class="warn">OpenStreetMap only: no school in this country's official register matched it. It may be a school the register lacks, or a kindergarten, college or closed school mapped as a school.</p>` : "";
  return head + row("operator:type", p.op ? `<code>${esc(p.op)}</code>` : "not tagged") + lv + xo +
    (pinned ? `<div class="note"><a href="https://www.openstreetmap.org/${esc(p.id)}" target="_blank" rel="noopener">Open ${esc(p.id)} in OpenStreetMap</a>, where anyone can correct it, ` +
        `or <a href="${esc(reportLink(p, ll))}" target="_blank" rel="noopener">report a problem</a>.</div>`
      : `<div class="note">From OpenStreetMap. Click for a link to the entry.</div>`);
}
function setHover(f, kind) {
  map.setFilter("hover-a", ["==", ["get", "iso"], kind === "a" ? f.properties.iso : ""]);
  const p = kind === "b" ? f.properties : null;
  map.setFilter("hover-b", p && !p.rid ? ["all", ["==", ["geometry-type"], "Polygon"], ["==", ["get", "y"], p.y], ["==", ["get", "x"], p.x], ["==", ["get", "res"], p.res]] : ["==", ["get", "y"], -9999]);
  map.setFilter("hover-r", ["==", ["get", "rid"], p && p.rid ? p.rid : ""]);
}
const near = (e, layers, b = 4) => map.queryRenderedFeatures([[e.point.x - b, e.point.y - b], [e.point.x + b, e.point.y + b]], { layers });
function show(e, html, cursor = "default") { tip.innerHTML = html; tip.hidden = false; place(e); map.getCanvas().style.cursor = cursor; }
const pointsOn = () => map.getZoom() >= PTS_ZOOM && map.getLayoutProperty("pts", "visibility") !== "none";
function onMove(e) {
  if (tip.classList.contains("pinned")) return;
  const z = map.getZoom();
  if (pointsOn()) {
    const pt = near(e, ["pts"])[0];
    if (pt) { setHover(null); return show(e, ptTip(pt.properties, false), "pointer"); }
  }
  if (z < PTS_ZOOM && map.getLayoutProperty("cells", "visibility") !== "none") {
    const fs = near(e, ["cells"], 2).sort((a, b) => b.properties.n - a.properties.n);  // largest dot under the pointer
    if (fs[0]) {
      let h = cellTip(fs[0].properties);
      if (S.view === "enrol") { const c = map.queryRenderedFeatures(e.point, { layers: ["a-fill"] })[0]; if (c) h = aTip(c.properties) + "<hr>" + h; }
      setHover(null); return show(e, h);
    }
  }
  const layer = S.view === "enrol" ? "a-fill" : S.view === "share" ? (S.bunit === "region" ? "r-fill" : "b-fill") : null;
  const f = layer && map.queryRenderedFeatures(e.point, { layers: [layer] })[0];
  if (!f) { tip.hidden = true; setHover(null); map.getCanvas().style.cursor = ""; return; }
  setHover(f, S.view === "enrol" ? "a" : "b");
  show(e, S.view === "enrol" ? aTip(f.properties) : bTip(f.properties));
}
function onClick(e) {
  if (pointsOn()) {
    const pt = near(e, ["pts"], 6)[0];
    if (pt) { tip.classList.add("pinned"); return show(e, ptTip(pt.properties, true, pt.geometry.coordinates), "pointer"); }
  }
  hideTip();
  const c = map.queryRenderedFeatures(e.point, { layers: ["land"] })[0];
  if (c) openCard(c.properties.iso); else closeCard();
}

/* ---------- country card ---------- */
const card = $("#card");
function bars(p) {
  return ["pre", "prm", "sec"].map((lv) => {
    const v = p[`${lv}_v`], y = p[`${lv}_y`];
    const fill = v == null ? "" : `<i style="inline-size:${Math.max(0.5, v)}%;background:${BAR_COL}"></i>`;
    return `<div class="bar-row${S.view === "enrol" && lv === S.level ? " cur" : ""}"><span>${LEVEL[lv][0].toUpperCase() + LEVEL[lv].slice(1)}</span>` +
      `<span class="bar" role="img" aria-label="${v == null ? "no data" : pct(v)}">${fill}</span><span>${v == null ? "no data" : `${pct(v)} in ${y}`}</span></div>`;
  }).join("");
}
function renderCard(iso) {
  const p = BYISO[iso];
  if (!p) return;
  const jl = ["pre", "prm", "sec"].filter((lv) => p[`${lv}_pv`] != null).map((lv) => `${LEVEL[lv]} ${pct(p[`${lv}_pv`])} in ${p[`${lv}_py`]}`);
  const list = jl.length > 1 ? `${jl.slice(0, -1).join(", ")} and ${jl[jl.length - 1]}` : jl[0];
  const jumps = jl.length ? `<p class="warn">The previous ${jl.length > 1 ? "values were" : "value was"} ${list}. A jump of 20 points or more usually comes from a change in how schools are classified.</p>` : "";
  let osm = `<p class="note">No schools on the map.</p>`;
  if (p.osm_n) {
    const n = p.osm_n, k = p.osm_known || 0;
    const parts = [[0, p.osm_pub || 0], [1, p.osm_privn || 0], [2, p.osm_rel || 0], [3, p.osm_com || 0], [4, n - k]];
    osm = `<div class="kv"><span>Schools on the map</span><span>${fmt(n)}</span></div>` +
      `<div class="stack" role="img" aria-label="Schools by operator type">${parts.map(([i, c]) => c ? `<i style="inline-size:${100 * c / n}%;background:${TYPE_COL[i]}"></i>` : "").join("")}</div>` +
      parts.map(([i, c]) => `<div class="kv"><span><i class="sw" style="background:${TYPE_COL[i]}"></i>${TYPE_LAB[i]}</span><span>${fmt(c)} (${pct(100 * c / n, 0)})</span></div>` +
        (i === 0 && pubInf(iso) ? `<div class="kv sub"><span>of which inferred from a register category</span><span>${fmt(pubInf(iso))}</span></div>` : "")).join("") +
      `<div class="kv"><span>Per 100,000 people</span><span>${p.osm_per100k != null ? p.osm_per100k.toFixed(1) : "no data"}</span></div>` +
      (k ? `<div class="kv"><span>Non-state share of typed schools</span><span>${pct(100 * (p.osm_priv || 0) / k, 0)}</span></div>` : "") +
      (k / n < 0.25 ? `<p class="warn">Only ${pct(100 * k / n, 0)} of schools here have a known type, so type shares describe a small and possibly selective sample.</p>` : "") +
      (publicOnly(iso) ? `<p class="warn">${PUBLIC_ONLY_NOTE}</p>` : "");
  }
  card.innerHTML = `<div class="card-head"><div><h2 id="card-title">${esc(p.name)}</h2></div>` +
    `<button class="close" type="button" aria-label="Close the country summary">×</button></div>` +
    `<section><h3>Students in private institutions</h3>${bars(p)}${jumps}<p class="note">UNESCO Institute for Statistics, latest reported year for each level.</p></section>` +
    `<section><h3>Schools on the map</h3>${osm}<p class="note">A share of schools on the map, not of students.</p></section>` +
    `<section><h3>Source of public or private status</h3><p class="note">${sourceText(iso)}</p></section>` +
    `<div class="card-actions"><button class="primary" type="button" data-zoom="${esc(iso)}">Zoom to ${esc(p.name)}</button>${downloadLink(iso)}</div>`;
}
function downloadLink(iso) {
  const d = DOWNLOADS && DOWNLOADS.countries[iso];
  if (!d) return "";
  return `<a class="dl" href="${esc(DOWNLOADS.base_url + d.file)}" download>Download ${fmt(d.n)} ${d.n === 1 ? "school" : "schools"}` +
    ` <span class="dl-meta">CSV in a zip, ${mb(d.bytes)}</span></a>`;
}
function openCard(iso) {
  if (!BYISO[iso]) return;
  selected = iso;
  renderCard(iso);
  card.classList.remove("closing");
  card.classList.add("open");
  map.setFilter("sel-line", ["==", ["get", "iso"], iso]);
  writeHash();
}
function closeCard() {
  if (!selected) return;
  selected = null;
  map.setFilter("sel-line", ["==", ["get", "iso"], ""]);
  card.classList.add("closing");
  setTimeout(() => card.classList.remove("open", "closing"), 150);
  writeHash();
}
function zoomTo(iso) {
  const bb = BYISO[iso] && BYISO[iso].bb;
  if (!bb) return;
  map.fitBounds([[bb[0], bb[1]], [bb[2], bb[3]]], { padding: fitPadding(), maxZoom: 7, duration: 900 });
}
function fitPadding() {
  if (narrow()) return { top: 48, left: 24, right: 24, bottom: Math.round(innerHeight * 0.45) };
  const left = 48;   // the map starts at the panel's edge, so it needs no extra room for it
  const right = card.classList.contains("open") ? Math.round(innerWidth - card.getBoundingClientRect().left) + 24 : 48;
  return { top: 48, bottom: 48, left, right };
}

/* ---------- coverage by country ---------- */
const SRC_LAB = { integrated: "Added", available: "Found, not yet added", partial: "Found, with gaps", none: "None found", unchecked: "Not yet checked" };
function sourceText(iso) {
  const r = COVBYISO[iso], reg = r && r.reg;
  if (reg && reg.status === "integrated") {
    const srcs = Object.values(SOURCES).filter((x) => x.country_iso3 === iso), parts = [];
    const pts = srcs.filter((x) => !x.type_only && !x.approximate), typ = srcs.filter((x) => x.type_only);
    const approx = srcs.filter((x) => x.approximate);
    const by = (x) => `${esc(x.name)} (${esc(x.publisher)}, ${esc(x.licence)})`;
    const agree = (x, what) => x.agreement != null ? ` Where ${what} already had an OpenStreetMap type tag, it agreed with the register on public or non-state for ${pct(100 * x.agreement, 0)} of ${fmt(x.agreement_n)}.` : "";
    if (pts.length) {
      const cov = pts.filter((x) => x.coverage).map((x) => pts.length > 1 ? `${esc(x.name)} covers ${esc(x.coverage)}` : `The register covers ${esc(x.coverage)}`);
      const nPointSchools = r.n_register - approx.reduce((n, x) => n + x.placed, 0);
      parts.push(`${fmt(nPointSchools)} schools and their public or private status come from ${pts.map(by).join(" and ")}.` +
        (reg.coverage ? ` ${cov.join("; ")}; other schools come from OpenStreetMap.` : "") +
        ` ${fmt(pts.reduce((a, x) => a + (x.osm_matched || 0), 0))} OpenStreetMap schools matched a register school and were replaced by it; ${fmt(r.n_osm)} more OpenStreetMap schools with no match stay on the map.` +
        (pts.length === 1 ? agree(pts[0], "a matched school") : ""));
    }
    for (const x of typ) {
      parts.push(`${by(x)} lists schools with public or private status but no coordinates${x.coverage ? `, used for ${esc(x.coverage)}` : ""}, so it adds no schools. ` +
        `${fmt(x.osm_typed)} OpenStreetMap schools took its type because their name matched one register school in the same municipality, and no other.${agree(x, "those schools")}`);
    }
    for (const x of approx) {
      const b = x.boundaries;
      parts.push(`${by(x)} gives localities for its schools. The map places ${fmt(x.placed)} schools approximately within their localities using ` +
        `<a href="${esc(b.url)}">${esc(b.name)}</a> by ${esc(b.publisher)} (${esc(b.licence)}). ` +
        `${fmt(x.matched_by_name)} schools matched by name and locality and keep their OpenStreetMap coordinates. ` +
        `${fmt(x.osm_typed)} of those took their type from the register.${agree(x, "those schools")}`);
    }
    if (!pts.length) parts.push(`In all, ${pct(100 * r.pct, 0)} of the ${fmt(r.n)} schools on the map here have a known type.`);
    return parts.join(" ");
  }
  const osmPart = r && r.n ? `OpenStreetMap tags cover ${pct(100 * r.pct, 0)} of the ${fmt(r.n)} schools on the map.` : "No schools are mapped in OpenStreetMap.";
  if (!reg) return `${osmPart} No official register has been checked yet.`;
  const name = reg.register_name ? esc(reg.register_name) : "an official register";
  const lead = { integrated: `The map also uses ${name}.`, available: `${name} is available but not yet added.`,
    partial: `${name} exists but has gaps: ${esc(reg.notes || "see the coverage table")}`, none: "No open official register with coordinates and public or private status was found." }[reg.status] || "";
  return `${osmPart} ${lead}`;
}
const covSort = { key: "n", dir: -1 };
function renderCoverage() {
  const t = norm($("#cov-q").value), src = $("#cov-src").value;
  const rows = COVERAGE.filter((r) => (!t || norm(r.name).includes(t)) && (!src || r.src === src));
  const k = covSort.key, d = covSort.dir;
  rows.sort((a, b) => {
    const x = a[k], y = b[k];
    if (x == null && y == null) return a.name.localeCompare(b.name);
    if (x == null) return 1;
    if (y == null) return -1;
    return (typeof x === "string" ? x.localeCompare(y) : x - y) * d || a.name.localeCompare(b.name);
  });
  $("#cov-table tbody").innerHTML = rows.map((r) => `<tr data-iso="${esc(r.iso)}" tabindex="0">` +
    `<th scope="row">${esc(r.name)}</th><td>${r.n ? fmt(r.n) : "0"}</td><td>${r.per100k != null ? r.per100k.toFixed(1) : ""}</td>` +
    `<td class="pct"><span class="mini" aria-hidden="true"><i style="inline-size:${r.pct ? Math.max(1, 100 * r.pct) : 0}%"></i></span>${r.pct != null ? pct(100 * r.pct, 0) : ""}</td>` +
    `<td class="src src-${r.src}">${SRC_LAB[r.src]}${r.reg && r.reg.coverage ? `<span class="cov-part" title="${esc(r.reg.coverage)}">${esc(r.reg.coverage)}</span>` : ""}${r.reg && r.reg.type_only ? `<span class="cov-part">types existing schools; no coordinates</span>` : ""}</td><td>${r.prm_y || ""}</td></tr>`).join("") ||
    `<tr><td colspan="6" class="empty">No country matches.</td></tr>`;
  document.querySelectorAll("#cov-table th[data-sort]").forEach((th) =>
    th.setAttribute("aria-sort", th.dataset.sort === k ? (d < 0 ? "descending" : "ascending") : "none"));
}
function coverageSummary() {
  const withN = COVERAGE.filter((r) => r.n >= 100), half = withN.filter((r) => r.pct >= 0.5).length;
  const pts = META.points, total = Object.values(pts).reduce((a, b) => a + b, 0), known = total - pts.unknown;
  const counts = { integrated: 0, available: 0, partial: 0, none: 0 };
  COVERAGE.forEach((r) => { if (r.src in counts) counts[r.src]++; });
  const checked = counts.integrated + counts.available + counts.partial + counts.none;
  $("#cov-summary").innerHTML =
    `<div><b>${fmt(total)}</b><span>schools on the map in ${fmt(COVERAGE.filter((r) => r.n).length)} countries and territories</span></div>` +
    `<div><b>${pct(100 * known / total, 0)}</b><span>of them have a known public or private type</span></div>` +
    `<div><b>${half} of ${withN.length}</b><span>countries with 100 or more schools on the map have a known type for at least half</span></div>` +
    `<div><b>${counts.integrated} countries</b><span>use an official school register; ${counts.available} more ${counts.available === 1 ? "register" : "registers"} found, ${checked} countries checked</span></div>`;
}
function wireCoverage() {
  // The chart is drawn after the dialog opens, at the width it has, so its labels stay readable on a phone.
  $("#coverage-btn").addEventListener("click", () => { renderCoverage(); $("#coverage").showModal(); renderCompare(); });
  $("#cov-q").addEventListener("input", renderCoverage);
  $("#cov-src").addEventListener("change", renderCoverage);
  $("#cov-table thead").addEventListener("click", (e) => {
    const th = e.target.closest("th[data-sort]"); if (!th) return;
    const k = th.dataset.sort;
    covSort.dir = covSort.key === k ? -covSort.dir : (k === "name" || k === "src" ? 1 : -1);
    covSort.key = k;
    renderCoverage();
  });
  const go = (tr) => { if (!tr || !BYISO[tr.dataset.iso]) return; $("#coverage").close(); openCard(tr.dataset.iso); zoomTo(tr.dataset.iso); };
  $("#cov-table tbody").addEventListener("click", (e) => go(e.target.closest("tr[data-iso]")));
  $("#cov-table tbody").addEventListener("keydown", (e) => { if (e.key === "Enter") go(e.target.closest("tr[data-iso]")); });
  const svg = $("#cmp-chart");
  svg.addEventListener("click", (e) => go(e.target.closest("[data-iso]")));
  svg.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); go(e.target.closest("[data-iso]")); } });
  svg.addEventListener("pointerover", (e) => cmpTip(e.target.closest("[data-iso]")));
  svg.addEventListener("focusin", (e) => cmpTip(e.target.closest("[data-iso]")));
  svg.addEventListener("pointerleave", () => cmpTip(null));
  svg.addEventListener("focusout", () => cmpTip(null));
}

/* ---------- the map against enrolment: one dot per country with enough typed schools ---------- */
const CMP_MIN = 50;   // typed schools needed for a country to appear; below this the share is mostly noise
function cmpRows() {
  return Object.keys(BYISO).map((iso) => {
    const p = BYISO[iso], k = p.osm_known || 0;
    if (k < CMP_MIN || p.prm_v == null) return null;
    const c = COVBYISO[iso] || {};
    // Filled when most of the country's typed schools take their type from an official register (not every register
    // has a type field: location-only registers leave typing to OpenStreetMap tags).
    return { iso, name: p.name, x: p.prm_v, xy: p.prm_y, y: 100 * (p.osm_priv || 0) / k, k, reg: (c.reg_typed || 0) >= k / 2, po: publicOnly(iso) };
  }).filter(Boolean).sort((a, b) => a.reg - b.reg || b.k - a.k);   // registers drawn last, on top
}
function renderCompare() {
  const W = Math.max(300, Math.round($("#cmp-wrap").clientWidth || 640)), H = Math.round(Math.min(420, Math.max(260, W * 0.66)));
  const rows = cmpRows(), m = { t: 12, r: 16, b: 44, l: 52 };
  $("#cmp-chart").setAttribute("viewBox", `0 0 ${W} ${H}`);
  const sx = (v) => m.l + (v / 100) * (W - m.l - m.r), sy = (v) => H - m.b - (v / 100) * (H - m.t - m.b);
  const ticks = [0, 25, 50, 75, 100];
  const grid = ticks.map((t) => `<line class="g" x1="${sx(0)}" x2="${sx(100)}" y1="${sy(t)}" y2="${sy(t)}"/>` +
    `<text class="ty" x="${sx(0) - 8}" y="${sy(t)}" dy="0.32em">${t}%</text>` +
    `<text class="tx" x="${sx(t)}" y="${sy(0) + 18}">${t}%</text>`).join("");
  const dots = rows.map((r) => `<circle class="${r.reg ? "reg" : "osm"}" cx="${sx(r.x).toFixed(1)}" cy="${sy(r.y).toFixed(1)}" r="4.5" ` +
    `data-iso="${esc(r.iso)}" tabindex="0" role="button" aria-label="${esc(r.name)}: ${pct(r.x, 0)} of primary students private; ${pct(r.y, 0)} of typed schools on the map non-state"/>`).join("");
  $("#cmp-chart").innerHTML = `<g aria-hidden="true">${grid}<line class="ref" x1="${sx(0)}" y1="${sy(0)}" x2="${sx(100)}" y2="${sy(100)}"/>` +
    `<text class="ref-lab" x="${sx(88)}" y="${sy(88)}" dy="-0.5em" text-anchor="end">equal shares</text>` +
    `<text class="ax" x="${(sx(0) + sx(100)) / 2}" y="${H - 6}">Students in private primary schools (UNESCO)</text>` +
    `<text class="ax" transform="translate(14 ${(sy(0) + sy(100)) / 2}) rotate(-90)">Non-state share of typed schools on the map</text></g>${dots}`;
  const near = rows.filter((r) => Math.abs(r.y - r.x) <= 10), regs = rows.filter((r) => r.reg), regNear = regs.filter((r) => Math.abs(r.y - r.x) <= 10);
  $("#cmp-sum").textContent = `${rows.length} countries have at least ${CMP_MIN} schools with a known type and a UNESCO primary figure. ` +
    `In ${near.length} of them the two shares are within 10 points; among the ${regs.length} where most types come from an official register, ${regNear.length}.`;
}
function cmpTip(el) {
  const t = $("#cmp-tip");
  if (!el) { t.hidden = true; return; }
  const r = cmpRows().find((x) => x.iso === el.dataset.iso);
  if (!r) return;
  t.innerHTML = `<b class="t">${esc(r.name)}</b>` + row("Private primary students", `${pct(r.x, 1)} in ${r.xy}`) +
    row("Non-state typed schools", pct(r.y, 1)) + row("Schools with a known type", fmt(r.k)) +
    `<div class="note">${r.reg ? "Most types come from an official register." : "Most types come from OpenStreetMap tags."}${r.po ? " The register lists public schools only, so the map's share is too low." : ""} Click to open.</div>`;
  t.hidden = false;
  const box = $("#cmp-wrap").getBoundingClientRect(), c = el.getBoundingClientRect();
  let x = c.right - box.left + 10, y = c.top - box.top - 10;
  if (x + t.offsetWidth > box.width) x = c.left - box.left - t.offsetWidth - 10;
  t.style.left = `${Math.max(0, x)}px`; t.style.top = `${Math.max(0, Math.min(y, box.height - t.offsetHeight))}px`;
}

/* ---------- search: countries and Natural Earth populated places ---------- */
const q = $("#q"), list = $("#q-list");
let results = [], active = -1;
const norm = (s) => s.normalize("NFD").replace(/\p{Diacritic}/gu, "").toLowerCase().trim();
function search(text) {
  const t = norm(text);
  if (!t) return [];
  const out = [];
  for (const [iso, name] of Object.entries(NAMES)) {
    const n = norm(name);
    if (n.startsWith(t)) out.push({ s: 0, kind: "country", iso, name });
    else if (n.includes(t)) out.push({ s: 2, kind: "country", iso, name });
  }
  for (const pl of PLACES) {
    if (out.length > 60) break;
    const [name, ascii, a3, lon, lat] = pl, n = norm(name), a = ascii.toLowerCase();
    if (n.startsWith(t) || a.startsWith(t)) out.push({ s: 1, kind: "city", name, a3, lon, lat });
    else if (t.length > 2 && (n.includes(t) || a.includes(t))) out.push({ s: 3, kind: "city", name, a3, lon, lat });
  }
  out.sort((a, b) => a.s - b.s);
  return [...out.slice(0, 8 - Math.min(4, schoolHits(t).length)), ...schoolHits(t)].slice(0, 8);
}
// From zoom 8 the school points are loaded for the area in view, so their names can be searched too.
let hitCache = { t: null, hits: [] };
function schoolHits(t) {
  if (hitCache.t === t) return hitCache.hits;
  const hits = [];
  if (map && t.length >= 3 && map.getZoom() >= PTS_ZOOM && map.getSource("points")) {
    const seen = new Set(), b = map.getBounds();
    for (const f of map.querySourceFeatures("points", { sourceLayer: "schools" })) {
      const p = f.properties, key = `${p.s || "osm"}:${p.id}`;
      if (!p.nm || seen.has(key)) continue;
      const [lon, lat] = f.geometry.coordinates;
      if (!b.contains([lon, lat])) continue;
      const n = norm(p.nm);
      if (!n.includes(t)) continue;
      seen.add(key);
      hits.push({ s: n.startsWith(t) ? 0 : 1, kind: "school", name: p.nm, lon, lat, c: p.c });
    }
    hits.sort((a, b) => a.s - b.s || a.name.localeCompare(b.name));
  }
  hitCache = { t, hits: hits.slice(0, 4) };
  return hitCache.hits;
}
function renderList() {
  q.setAttribute("aria-expanded", String(!list.hidden));
  if (!results.length) {
    const hint = map && map.getZoom() >= PTS_ZOOM ? "No country, city or school in view matches" : "No country or city matches. Zoom in to search school names";
    list.innerHTML = `<li class="empty" role="option" aria-disabled="true">${hint}</li>`; return;
  }
  list.innerHTML = results.map((r, i) => `<li role="option" id="q-opt-${i}" aria-selected="${i === active}" data-i="${i}">` +
    `<span>${esc(r.name)}</span><span class="kind">${r.kind === "country" ? "Country" : r.kind === "school" ? `School, ${TYPE_LAB[r.c].toLowerCase()}` : esc(A3NAME[r.a3] || r.a3)}</span></li>`).join("");
  q.setAttribute("aria-activedescendant", active >= 0 ? `q-opt-${active}` : "");
}
function choose(r) {
  if (!r) return;
  q.value = r.name; list.hidden = true; q.setAttribute("aria-expanded", "false");
  if (r.kind === "country") { openCard(r.iso); zoomTo(r.iso); }
  else map.flyTo({ center: [r.lon, r.lat], zoom: r.kind === "school" ? 15 : 11, duration: 1600 });
  if (narrow()) setSheet(false);
}
function wireSearch() {
  q.addEventListener("input", () => { hitCache.t = null; results = search(q.value); active = results.length ? 0 : -1; list.hidden = !q.value.trim(); renderList(); });
  q.addEventListener("keydown", (e) => {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      if (list.hidden || !results.length) return;
      e.preventDefault();
      active = (active + (e.key === "ArrowDown" ? 1 : -1) + results.length) % results.length;
      renderList();
      $(`#q-opt-${active}`)?.scrollIntoView({ block: "nearest" });
    } else if (e.key === "Enter") { e.preventDefault(); choose(results[Math.max(0, active)]); }
    else if (e.key === "Escape") { if (!list.hidden) { list.hidden = true; renderList(); } else q.value = ""; }
  });
  list.addEventListener("pointerdown", (e) => { const li = e.target.closest("li[data-i]"); if (li) { e.preventDefault(); choose(results[+li.dataset.i]); } });
  q.addEventListener("blur", () => setTimeout(() => { list.hidden = true; q.setAttribute("aria-expanded", "false"); }, 120));
}

/* ---------- controls ---------- */
function seg(id, key) {
  $(id).addEventListener("click", (e) => {
    const b = e.target.closest("button"); if (!b) return;
    S[key] = b.dataset.v;
    apply();
  });
}
function setSheet(open) {
  $("#panel").classList.toggle("collapsed", !open);
  $("#sheet-toggle").setAttribute("aria-expanded", String(open));
  $("#sheet-toggle").textContent = open ? "Close" : "Options";
}
// The legend lives in the sidebar under the controls; on narrow screens the sidebar is a collapsed sheet, so the
// legend moves onto the map as a small collapsible card instead.
function placeLegend() {
  const lc = $("#legend-card"), floating = narrow();
  if (floating && !lc.classList.contains("floating")) { document.body.appendChild(lc); lc.classList.add("floating"); lc.open = false; }
  else if (!floating && lc.classList.contains("floating")) {
    $("#sheet-body").insertBefore(lc, $("#sheet-body footer")); lc.classList.remove("floating"); lc.open = true;
  }
  if (map) legend();
}
function wire() {
  const tabs = [...document.querySelectorAll(".tabs button")];
  tabs.forEach((b, i) => {
    b.addEventListener("click", () => { S.view = b.dataset.view; apply(); });
    b.addEventListener("keydown", (e) => {   // arrow keys move between tabs
      if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return;
      const t = tabs[(i + (e.key === "ArrowRight" ? 1 : -1) + tabs.length) % tabs.length];
      t.focus(); t.click();
    });
  });
  seg("#dsel", "dsel"); seg("#level", "level"); seg("#amode", "amode"); seg("#bmode", "bmode"); seg("#bunit", "bunit");
  $("#showunk").addEventListener("change", (e) => { S.showunk = e.target.checked; apply(); });
  $("#osmonly").addEventListener("change", (e) => { S.osmonly = e.target.checked; apply(); });
  $("#showapprox").addEventListener("change", (e) => { S.showapprox = e.target.checked; apply(); });
  $("#dots").addEventListener("change", (e) => { S.dots = e.target.checked; apply(); });
  $("#minyear").addEventListener("change", (e) => { S.minyear = +e.target.value; apply(); });
  $("#pdef").addEventListener("change", (e) => { S.pdef = e.target.value; apply(); });
  $("#minknown").addEventListener("change", (e) => { S.minknown = +e.target.value; apply(); });
  $("#about-btn").addEventListener("click", () => $("#about").showModal());
  $("#download-btn").addEventListener("click", () => { renderDownloads(); $("#download").showModal(); });
  document.addEventListener("click", (e) => {   // links between dialogs
    const b = e.target.closest("[data-open]"); if (!b) return;
    b.closest("dialog")?.close();
    if (b.dataset.open === "coverage") renderCoverage();
    $(`#${b.dataset.open}`).showModal();
    if (b.dataset.open === "coverage") renderCompare();
  });
  $("#reset-btn").addEventListener("click", () => resetView(true));
  $("#sheet-toggle").addEventListener("click", () => setSheet($("#panel").classList.contains("collapsed")));
  $("#cities").addEventListener("click", (e) => {
    const b = e.target.closest("button"); if (!b || !map) return;
    map.flyTo({ center: b.dataset.city.split(",").map(Number), zoom: 11, duration: 1800 });
    if (narrow()) setSheet(false);
  });
  card.addEventListener("click", (e) => {
    if (e.target.closest(".close")) closeCard();
    const z = e.target.closest("[data-zoom]"); if (z) zoomTo(z.dataset.zoom);
  });
  document.addEventListener("keydown", (e) => {
    if (e.key !== "Escape" || $("#about").open || $("#coverage").open || $("#download").open || document.activeElement === q) return;
    if (tip.classList.contains("pinned")) hideTip(); else closeCard();
  });
  // List swatches take their colours from the map palette above.
  const swatch = { all: SEL.n.col, nonstate: NONSTATE_COL };
  document.querySelectorAll("[data-type]").forEach((i) => { i.style.background = swatch[i.dataset.type] || TYPE_COL[+i.dataset.type]; });
  document.querySelectorAll(".sw-mix").forEach((i) => {
    i.style.background = `conic-gradient(${TYPE_COL[0]} 0 50%, ${TYPE_COL[1]} 0 70%, ${TYPE_COL[2]} 0 85%, ${TYPE_COL[3]} 0)`;
  });
  if (narrow()) setSheet(false);
  placeLegend();
  matchMedia("(max-width: 47.5rem)").addEventListener("change", placeLegend);
}

/* ---------- downloads ---------- */
function renderDownloads() {
  const box = $("#dl-files");
  if (!DOWNLOADS) { box.innerHTML = `<p class="warn">The list of files could not be loaded. They are on the <a href="${REPO}/releases/tag/data-latest" target="_blank" rel="noopener">data-latest release</a>.</p>`; return; }
  const d = DOWNLOADS, w = d.world_zip, pq = d.world_parquet;
  box.innerHTML = `<ul class="dl-list">` +
    `<li><a href="${esc(d.base_url + w.file)}" download>Every school, CSV in a zip</a> <span class="dl-meta">${fmt(w.n)} schools, ${mb(w.bytes)}</span></li>` +
    `<li><a href="${esc(d.base_url + pq.file)}" download>Every school, Parquet</a> <span class="dl-meta">same rows, ${mb(pq.bytes)}, for R, Python, DuckDB or Stata 18</span></li></ul>` +
    `<p class="note">Build ${esc(d.version)}. One file per country is on each country's card, and all ${Object.keys(d.countries).length} are on the <a href="${REPO}/releases/tag/data-latest" target="_blank" rel="noopener">data-latest release</a>. ` +
    `${d.n_no_country ? `${fmt(d.n_no_country)} schools on small islands outside every country outline are in the world files only.` : ""}</p>`;
  const cite = $("#dl-cite");
  cite.textContent = `Rodriguez Ramirez, Rony Rodrigo Maximiliano (${d.version.slice(0, 4)}). World schools map: school locations and public or private status from OpenStreetMap and official registers. Data build ${d.version}. ${REPO}`;
}

/* ---------- About panel numbers come from the build, never typed in ---------- */
function fillAbout() {
  const m = META, s = m.schools, pts = m.points;
  const total = Object.values(pts).reduce((a, b) => a + b, 0);
  const counts = { ...pts, all: total, nonstate: pts.private + pts.religious + pts.community_ngo };
  document.querySelectorAll("[data-count]").forEach((el) => { el.textContent = fmt(counts[el.dataset.count]); });
  const set = (k, v) => document.querySelectorAll(`[data-m="${k}"]`).forEach((el) => (el.textContent = v));
  set("nregisters", fmt(m.sources.filter((x) => x.kind === "register").length));
  set("known", pct(100 * s.share_known_type)); set("n", fmt(s.n_schools_deduplicated));
  set("radius", s.dedup_radius_m); set("dups", fmt(s.n_duplicates_within_osm));
  set("split", fmt((s.by_mgmt_type.private_government_dependent || 0) + (s.by_mgmt_type.private_independent || 0)));
  set("uis", m.built_from.uis_release); set("osm", m.built_from.osm_snapshot);
  document.querySelectorAll("[data-c]").forEach((el) => {
    const [iso, lv] = el.dataset.c.split(":"), p = BYISO[iso] || {};
    el.textContent = p[`${lv}_v`] != null ? `${pct(p[`${lv}_v`])} in ${p[`${lv}_y`]}` : "no value";
  });
  const rg = m.registers;
  set("near", rg.match_rule.near_m); set("far", rg.match_rule.far_m); set("matched", fmt(rg.n_osm_matched)); set("nreg", fmt(rg.n_register));
  $("#reg-table tbody").innerHTML = m.sources.filter((x) => x.kind === "register").map((x) =>
    `<tr><td>${esc(NAMES[x.country_iso3] || x.country_iso3)}</td><td><a href="${esc(x.url)}" target="_blank" rel="noopener">${esc(x.name)}</a></td>` +
    `<td>${esc(x.version)}</td><td>${x.approximate ? `${fmt(x.placed)} placed approximately, types ${fmt(x.osm_typed)} OSM schools` :
      fmt(x.rows) + (x.type_only ? `, types ${fmt(x.osm_typed)} OSM schools` : "")}</td><td>${x.agreement != null ? `${pct(100 * x.agreement, 0)} of ${fmt(x.agreement_n)}` : "no typed matches"}</td></tr>`).join("");
  $("#src-list").innerHTML = m.sources.map((x) => `<li><a href="${esc(x.url)}" target="_blank" rel="noopener">${esc(x.name)}</a>, ${esc(x.publisher)}` +
    `${x.version ? `, ${esc(x.version)}` : ""}${x.retrieved ? `, retrieved ${esc(x.retrieved)}` : ""}. ${esc(x.licence)}.` +
    `${x.rows ? ` ${fmt(x.rows)} schools ${x.approximate ? "listed" : "used"}.` : ""}</li>` +
    (x.boundaries ? `<li><a href="${esc(x.boundaries.url)}">${esc(x.boundaries.name)}</a>, ${esc(x.boundaries.publisher)}. ` +
      `<a href="${esc(x.boundaries.licence_url)}">${esc(x.boundaries.licence)}</a>. Used to generate approximate coordinates.</li>` : "")).join("");
  $("#density tbody").innerHTML = m.by_region.map((r) => `<tr><td>${r.region}</td><td>${fmt(r.n_schools)}</td><td>${r.schools_per_100k.toFixed(1)}</td><td>${pct(100 * r.share_known, 0)}</td></tr>`).join("");
  const L = m.layer_a;
  $("#about-years").textContent = ["pre", "prm", "sec"].map((k) =>
    `${L[k].name} has values for ${L[k].n_units_drawn_on_map} countries and territories, with latest years from ${L[k].drawn_latest_year_min} to ${L[k].drawn_latest_year_max} and a median of ${L[k].drawn_latest_year_median}.`).join(" ");
  $("#b-cov").innerHTML = `<b>${pct(100 * s.share_known_type)}</b> of the ${fmt(s.n_schools_deduplicated)} OpenStreetMap schools have a known operator type, in the OpenStreetMap snapshot of ${m.built_from.osm_snapshot}.`;
}

/* ---------- reset and data errors ---------- */
const WORLD = () => ({ center: [5, 20], zoom: narrow() ? 0.6 : 1.35 });
// Back to the world view; with all = true, also restore every option and close the country summary.
function resetView(all) {
  hideTip();
  if (all) { Object.assign(S, DEFAULTS); q.value = ""; closeCard(); apply(); }
  map.flyTo({ ...WORLD(), duration: 1200 });
}
class HomeControl {
  onAdd() {
    const div = document.createElement("div");
    div.className = "maplibregl-ctrl maplibregl-ctrl-group";
    div.innerHTML = `<button type="button" class="home-btn" aria-label="Back to the world view" title="Back to the world view">
      <svg viewBox="0 0 20 20" width="18" height="18" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.5">
        <circle cx="10" cy="10" r="7"/><path d="M3 10h14M10 3c2.2 2 2.2 12 0 14M10 3c-2.2 2-2.2 12 0 14"/></svg></button>`;
    div.querySelector("button").addEventListener("click", () => resetView(false));
    return div;
  }
  onRemove() {}
}
// School data comes from the PMTiles files next to the page. If they fail (most often: the local server has
// stopped), say so instead of showing an empty map.
let dataErrorShown = false;
function onMapError(e) {
  if (dataErrorShown || !e.sourceId || !["grid", "points", "regions"].includes(e.sourceId)) return;
  dataErrorShown = true;
  const st = $("#status");
  st.innerHTML = `The school data did not load, so the map shows no schools. If you are running the site on your own
    computer, start the server again with <code>uv run python pipeline/serve.py</code> and reload the page.`;
  st.hidden = false;
}

/* ---------- map ---------- */
function hatch() {
  const n = 8, d = new Uint8Array(n * n * 4);
  for (let y = 0; y < n; y++) for (let x = 0; x < n; x++) {
    if ((x + y) % n < 1.5) { const i = 4 * (y * n + x); d[i] = d[i + 1] = d[i + 2] = 30; d[i + 3] = 200; }
  }
  return { width: n, height: n, data: d };
}
// Plain sea and land at world view (as in Hotham's figure); the OpenFreeMap street map takes over from DETAIL_ZOOM.
async function baseStyle() {
  const sea = { id: "sea", type: "background", paint: { "background-color": SEA } };
  try {
    const r = await fetch(BASE_STYLE); if (!r.ok) throw new Error(r.status);
    const st = await r.json();
    st.layers = [sea, ...st.layers.map((l) => ({ ...l, minzoom: Math.max(l.minzoom || 0, DETAIL_ZOOM) }))];
    return st;
  } catch (err) {
    console.warn("Street map unavailable, using plain land and sea only", err);
    return { version: 8, sources: {}, layers: [sea] };
  }
}
async function init() {
  const fromHash = readHash();
  syncControls();
  const protocol = new pmtiles.Protocol();
  maplibregl.addProtocol("pmtiles", protocol.tile);
  const [style, meta, countries, places, coverage] = await Promise.all([
    baseStyle(), fetch("data/meta.json").then((r) => r.json()), fetch("data/countries.geojson").then((r) => r.json()),
    fetch("data/places.json").then((r) => r.json()), fetch("data/coverage.json").then((r) => r.json())]);
  fetch("data/downloads.json").then((r) => (r.ok ? r.json() : null)).then((d) => { DOWNLOADS = d; if (selected) renderCard(selected); }).catch(() => {});
  META = meta; PLACES = places;
  meta.sources.filter((x) => x.kind === "register").forEach((x) => { SOURCES[x.source] = x; });
  COVERAGE = coverage.rows.map((r) => ({ ...r, pct: r.n ? r.known / r.n : null, src: r.reg ? r.reg.status : "unchecked" }));
  COVERAGE.forEach((r) => { COVBYISO[r.iso] = r; });
  countries.features.forEach((f) => {
    const p = f.properties;
    if (!BYISO[p.iso]) { BYISO[p.iso] = p; NAMES[p.iso] = p.name; }
    A3NAME[p.a3] = p.name;
  });
  const start = fromHash.view || WORLD();
  map = new maplibregl.Map({ container: "map", style, ...start, minZoom: 0.4, maxZoom: 14,
    attributionControl: { compact: true }, dragRotate: false, pitchWithRotate: false });
  map.touchZoomRotate.disableRotation();
  window.wsm = { map, S, apply, openCard };  // for tools/screenshot.mjs and console debugging
  map.addControl(new HomeControl(), "bottom-right");
  map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "bottom-right");
  map.on("load", () => {
    const layers = map.getStyle().layers;
    const firstSymbol = (layers.find((l) => l.type === "symbol") || {}).id;
    const afterSea = layers[1] && layers[1].id;  // the first street-map layer (hidden below DETAIL_ZOOM)
    map.addImage("hatch", hatch(), { pixelRatio: 2 });
    map.addSource("countries", { type: "geojson", data: countries,
      attribution: 'Enrolment: <a href="https://uis.unesco.org">UNESCO UIS</a> (CC BY-SA 3.0 IGO) · Boundaries: Natural Earth' });
    const osm = 'Schools © <a href="https://www.openstreetmap.org/copyright">OpenStreetMap contributors</a> (ODbL)'
      + ' · Philippine public schools: <a href="https://www.deped.gov.ph/">DepEd</a> EMISD (FOI-2026-12-0497)';
    map.addSource("grid", { type: "vector", url: "pmtiles://" + new URL("data/schools_grid.pmtiles", location.href).href, attribution: osm });
    map.addSource("regions", { type: "vector", url: "pmtiles://" + new URL("data/regions.pmtiles", location.href).href, attribution: "Regions: Natural Earth" });
    map.addSource("points", { type: "vector", url: "pmtiles://" + new URL("data/schools_points.pmtiles", location.href).href, attribution: osm });
    // Plain land under everything; the street map's own land and water cover it from DETAIL_ZOOM.
    map.addLayer({ id: "land", type: "fill", source: "countries", paint: { "fill-color": LAND } }, afterSea);
    map.addLayer({ id: "land-line", type: "line", source: "countries", maxzoom: DETAIL_ZOOM,
      paint: { "line-color": "#ffffff", "line-width": 0.6 } }, afterSea);
    const add = (l) => map.addLayer(l, firstSymbol);
    add({ id: "a-fill", type: "fill", source: "countries",
      paint: { "fill-color": aColor(), "fill-opacity": ["interpolate", ["linear"], ["zoom"], 6, 0.9, 9, 0.4] } });
    add({ id: "a-hatch", type: "fill", source: "countries", paint: { "fill-pattern": "hatch", "fill-opacity": 0.6 } });
    add({ id: "a-line", type: "line", source: "countries", paint: { "line-color": "#ffffff", "line-width": 0.5 } });
    add({ id: "b-fill", type: "fill", source: "grid", "source-layer": "grid", filter: ["==", ["geometry-type"], "Polygon"],
      paint: { "fill-color": bColor(), "fill-opacity": ["interpolate", ["linear"], ["zoom"], 7, 0.88, 9, 0.3] } });
    add({ id: "b-line", type: "line", source: "grid", "source-layer": "grid", minzoom: 6, filter: ["==", ["geometry-type"], "Polygon"],
      paint: { "line-color": "#ffffff", "line-width": 0.4, "line-opacity": 0.7 } });
    add({ id: "r-fill", type: "fill", source: "regions", "source-layer": "regions",
      paint: { "fill-color": bColor(), "fill-opacity": ["interpolate", ["linear"], ["zoom"], 7, 0.88, 9, 0.3] } });
    add({ id: "r-line", type: "line", source: "regions", "source-layer": "regions",
      paint: { "line-color": "#ffffff", "line-width": ["interpolate", ["linear"], ["zoom"], 2, 0.2, 6, 0.8], "line-opacity": 0.8 } });
    add({ id: "cells", type: "circle", source: "grid", "source-layer": "grid", maxzoom: PTS_ZOOM, filter: dotFilter(),
      // Large dots first, small dots on top, so a dense square never hides its neighbours; squares with no known
      // type go underneath everything.
      layout: { "circle-sort-key": ["case", ["==", ["get", "top"], 4], -1e9, ["-", 0, ["get", "n"]]] },
      paint: { "circle-radius": dotRadius(), "circle-color": dotColor(), "circle-opacity": 0.88,
        "circle-stroke-width": ["interpolate", ["linear"], ["zoom"], 5, 0, 7, 0.6], "circle-stroke-color": "#ffffff" } });
    add({ id: "pts", type: "circle", source: "points", "source-layer": "schools", minzoom: PTS_ZOOM, filter: ptsFilter(),
      layout: { "circle-sort-key": ["+", ["case", APPROX_POINT, 0, 2], ["case", ["==", ["get", "c"], 4], 0, 1]] },
      paint: { "circle-color": ["case", APPROX_POINT, "rgba(0,0,0,0)", POINT_TYPE_COL],   // locality rings are hollow
        // A locality ring grows with the square root of its school count, so its area tracks the number.
        "circle-radius": ["interpolate", ["linear"], ["zoom"],
          8, ["case", APPROX_POINT, ["min", 22, ["+", 3, ["*", 0.7, ["sqrt", ["get", "ap"]]]]], 1.8],
          11, ["case", APPROX_POINT, ["min", 30, ["+", 4, ["*", 1, ["sqrt", ["get", "ap"]]]]], 3.2],
          14, ["case", APPROX_POINT, ["min", 40, ["+", 6, ["*", 1.4, ["sqrt", ["get", "ap"]]]]], 5.5]],
        "circle-stroke-color": ["case", APPROX_POINT, POINT_TYPE_COL, "#ffffff"],
        "circle-stroke-width": ["interpolate", ["linear"], ["zoom"], 9, ["case", APPROX_POINT, 2, 0], 11, ["case", APPROX_POINT, 2.5, 0.8]] } });
    add({ id: "hover-a", type: "line", source: "countries", filter: ["==", ["get", "iso"], ""], paint: { "line-color": "#111", "line-width": 1.6 } });
    add({ id: "hover-r", type: "line", source: "regions", "source-layer": "regions", filter: ["==", ["get", "rid"], ""], paint: { "line-color": "#111", "line-width": 1.6 } });
    add({ id: "hover-b", type: "line", source: "grid", "source-layer": "grid", filter: ["==", ["get", "y"], -9999], paint: { "line-color": "#111", "line-width": 1.6 } });
    add({ id: "sel-line", type: "line", source: "countries", filter: ["==", ["get", "iso"], ""], paint: { "line-color": "#1d1c1a", "line-width": 2 } });
    map.on("mousemove", onMove);
    map.on("mouseout", () => { if (!tip.classList.contains("pinned")) { tip.hidden = true; setHover(null); } });
    map.on("movestart", () => hideTip());
    map.on("moveend", writeHash);
    map.on("click", onClick);
    map.on("error", onMapError);
    let band = -1;
    map.on("zoomend", () => { const b = map.getZoom() >= PTS_ZOOM ? 1 : 0; if (b !== band) { band = b; legend(); } });
    fillAbout();
    coverageSummary();
    apply();
    if (fromHash.country) openCard(fromHash.country);
    document.body.dataset.ready = "1";
  });
}
wire();
wireSearch();
wireCoverage();
init();
