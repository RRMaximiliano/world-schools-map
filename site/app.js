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
const S = { view: "schools", dsel: "top", showunk: true, level: "prm", amode: "value", minyear: 0, dots: false,
  bmode: "share", pdef: "priv", minknown: 5 };
const LEVEL = { pre: "pre-primary", prm: "primary", sec: "secondary" };

/* ---------- colours ---------- */
const SEA = "#f4f1ea", LAND = "#e6dfd1";
// School types: 0 public, 1 private, 2 religious, 3 community/NGO, 4 unknown (same codes as the tiles).
const TYPE_COL = ["#3b5ba9", "#c8364f", "#e39b1b", "#2e8b57", "#a89e8e"];
const TYPE_LAB = ["Public", "Private", "Religious operator", "Community or NGO", "Type unknown"];
const TYPE_KEY = ["public", "private", "religious", "community_ngo", "unknown"];
const SEL = {  // dot-map selections: property counted, colour, label, point categories at zoom 8+
  top: { col: null, lab: "Most common tagged type", cats: null },
  n: { prop: "n", col: "#1f1d2b", lab: "All mapped schools", cats: null },
  pub: { prop: "pub", col: TYPE_COL[0], lab: "Public schools", cats: [0] },
  priv: { prop: "priv", col: "#8e2a6b", lab: "Schools with a non-state operator", cats: [1, 2, 3] },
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
const NODATA = "#d9d5cd", OLD = "#ebe8e2", NOTYPE = "#c4beb3", FEW = "#e7e3db";

const $ = (s) => document.querySelector(s);
const fmt = (n) => Number(n).toLocaleString("en-GB");
const pct = (x, d = 1) => (x == null ? "no data" : `${Number(x).toFixed(d)}%`);
const esc = (t) => String(t).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
let META = null, COUNTRIES = null, NAMES = {}, map;

function step(input, colors, breaks) {
  const e = ["step", input, colors[0]];
  breaks.forEach((b, i) => e.push(b, colors[i + 1]));
  return e;
}

/* ---------- dot map expressions ---------- */
function selValue() {
  if (S.dsel === "top") return ["get", "n"];
  if (S.dsel === "unk") return ["-", ["get", "n"], ["get", "known"]];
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
  return cats ? ["in", ["get", "c"], ["literal", cats]] : ["has", "c"];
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
    <div class="ticks">${ticks.map((t) => `<span>${t}</span>`).join("")}</div><div class="extra">${extra}</div>`;
}
const sw = (c, label, style = "") => `<div class="row"><i style="background:${c};${style}"></i>${label}</div>`;
const dotRow = (c, label) => `<div class="row"><i class="dot" style="background:${c}"></i>${label}</div>`;
const typeCount = (i) => (META ? ` <span class="n">(${fmt(META.points[TYPE_KEY[i]])})</span>` : "");
function schoolsLegend(z) {
  if (z >= PTS_ZOOM) {
    const cats = ptsCats() || [0, 1, 2, 3, 4];
    return `<div class="lt">Each dot is one mapped school</div>` + cats.map((i) => dotRow(TYPE_COL[i], TYPE_LAB[i] + typeCount(i))).join("");
  }
  const h = S.dsel === "top"
    ? `<div class="lt">Most common tagged type in the square</div>` +
      [0, 1, 2, 3].map((i) => dotRow(TYPE_COL[i], TYPE_LAB[i] + typeCount(i))).join("") +
      (S.showunk ? dotRow(TYPE_COL[4], "No school has a tagged type" + typeCount(4)) : "")
    : `<div class="lt">${SEL[S.dsel].lab}</div>` + dotRow(SEL[S.dsel].col, "A 0.25° square with at least one such school");
  return h + `<p class="cap">Each dot is a 0.25° square, sized by the number of mapped schools. Counts in brackets
    are schools. Zoom past level ${PTS_ZOOM} to see every school. © OpenStreetMap contributors, ODbL. Dot-map design
    after Tristan Hotham's <i>Faith on the map</i>.</p>`;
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
    if (S.dots) h += `<div style="margin-top:10px">${schoolsLegend(z)}</div>`;
  } else {
    if (S.bmode === "share") {
      const what = S.pdef === "priv" ? "non-state operator" : "operator:type = private";
      h = ramp(RAMP_B, ["0", ...BRK_PCT, "100%"], `Schools with a ${what}, as a % of mapped schools with a known type`) +
        sw(FEW, `Fewer than ${S.minknown} schools of known type`) + sw(NOTYPE, "No school has a known type");
    } else if (S.bmode === "coverage") {
      h = ramp(RAMP_COV, ["0", ...BRK_COV, "100%"], "Share of mapped schools with a known operator type (%)");
    } else {
      h = ramp(RAMP_DEN, ["", ...BRK_DEN.map(fmt), ""], "Mapped schools per 1,000 km²",
        `<span class="note">Squares are 1° at world view, 0.25° when zoomed in.</span>`);
    }
    if (z >= PTS_ZOOM) h += `<div style="margin-top:10px">${schoolsLegend(z)}</div>`;
  }
  $("#legend").innerHTML = h;
}

/* ---------- state -> map ---------- */
const vis = (id, on) => map.setLayoutProperty(id, "visibility", on ? "visible" : "none");
function apply() {
  if (!map || !map.getLayer("cells")) return;
  const v = S.view;
  ["a-fill", "a-hatch", "a-line"].forEach((id) => vis(id, v === "enrol"));
  ["b-fill", "b-line"].forEach((id) => vis(id, v === "share"));
  vis("cells", v === "schools" || (v === "enrol" && S.dots));
  vis("pts", v !== "enrol" || S.dots);
  map.setPaintProperty("a-fill", "fill-color", aColor());
  map.setFilter("a-hatch", ["all", ["has", `${S.level}_pv`], [">=", ["get", `${S.level}_y`], S.minyear]]);
  map.setPaintProperty("b-fill", "fill-color", bColor());
  map.setFilter("cells", dotFilter());
  map.setPaintProperty("cells", "circle-color", dotColor());
  map.setPaintProperty("cells", "circle-radius", dotRadius());
  map.setFilter("pts", ptsFilter());
  for (const k of ["schools", "enrol", "share"]) {
    $(`#ctl-${k}`).hidden = v !== k;
    $(`#tab-${k}`).setAttribute("aria-selected", v === k);
  }
  $("#b-share-opts").hidden = S.bmode !== "share";
  $("#showunk-row").hidden = S.dsel !== "top";
  if (META) {
    const L = META.layer_a[S.level], b = L.drawn_latest_year_bins;
    $("#a-years").innerHTML = `The latest year varies by country, from <b>${L.drawn_latest_year_min} to ${L.drawn_latest_year_max}</b>, with a median of ${L.drawn_latest_year_median}. ` +
      `${b["2020+"] || 0} of ${L.n_units_drawn_on_map} countries and territories have a value for 2020 or later.`;
  }
  legend();
  hideTip();
}

/* ---------- tooltips ---------- */
const tip = $("#tip");
const row = (k, v, cur = false) => `<div class="r${cur ? " cur" : ""}"><span>${k}</span><span>${v}</span></div>`;
function hideTip() { tip.hidden = true; if (map && map.getLayer("hover-a")) setHover(null); }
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
  if (pv != null) h += `<div class="warn">The previous value was ${pct(pv)} in ${p[`${S.level}_py`]}. A jump this large usually comes from a change in how schools are classified, not a change in schooling.</div>`;
  if (p[`${S.level}_y`] != null && p[`${S.level}_y`] < S.minyear) h += `<div class="warn">This value is older than the year filter.</div>`;
  if (p.osm_n != null) {
    h += `<hr><div class="note">OpenStreetMap</div>` + row("Mapped schools", fmt(p.osm_n)) +
      row("Per 100,000 people", p.osm_per100k != null ? p.osm_per100k.toFixed(1) : "no data") +
      row("Known operator type", `${fmt(p.osm_known)} (${pct(100 * p.osm_known / p.osm_n, 0)})`);
  }
  return h;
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
    row("Mapped schools", fmt(p.n), cur("n")) +
    row(lab(0, "Public"), fmt(g("pub")), cur("pub")) + row(lab(1, "Private"), fmt(g("privn")), cur("privn")) +
    row(lab(2, "Religious operator"), fmt(g("rel")), cur("rel")) + row(lab(3, "Community or NGO"), fmt(g("com")), cur("com")) +
    row(lab(4, "Type unknown"), fmt(p.n - k), cur("unk"));
  h += k > 0 ? `<div class="note" style="margin-top:4px">Most common tagged type: <b>${TYPE_LAB[p.top]}</b>.${k < 5 ? ` Only ${k} ${k === 1 ? "school here is" : "schools here are"} tagged.` : ""}</div>`
    : `<div class="warn">No school here has an operator type tag.</div>`;
  return h;
}
function bTip(p) {
  const k = p.known, n = p.n, g = (key) => p[key] || 0;
  let h = `<b class="t">${esc(NAMES[p.iso] || "Square")}</b><div class="note">${p.res === "1" ? "1°" : "0.25°"} square ${cellName(p)}</div>` +
    row("Mapped schools", fmt(n), S.bmode === "count") +
    row("Per 1,000 km²", (1000 * n / p.km2).toFixed(1)) +
    row("Known operator type", `${fmt(k)} (${pct(100 * k / n, 0)})`, S.bmode === "coverage");
  if (k > 0) {
    h += `<hr>` + row("Public", fmt(g("pub"))) +
      row("Non-state operator, all", `${fmt(g("priv"))} (${pct(100 * g("priv") / k, 0)} of known)`, S.bmode === "share" && S.pdef === "priv") +
      row("&nbsp;&nbsp;of which private", `${fmt(g("privn"))} (${pct(100 * g("privn") / k, 0)} of known)`, S.bmode === "share" && S.pdef === "privn") +
      row("&nbsp;&nbsp;religious", fmt(g("rel"))) + row("&nbsp;&nbsp;community or NGO", fmt(g("com")));
    if (k < S.minknown && S.bmode === "share") h += `<div class="warn">Too few schools of known type to show a share.</div>`;
  }
  if (k === 0) h += `<div class="warn">No mapped school here has an operator type.</div>`;
  else if (k / n < 0.25) h += `<div class="warn">Most mapped schools here have no operator type, so the share describes the few that do.</div>`;
  return h;
}
const LV = { pre_primary: "pre-primary", primary: "primary", secondary: "secondary", multiple: "several levels" };
function ptTip(p) {
  return `<b class="t">${p.nm ? esc(p.nm) : "<i>No name</i>"}</b>` +
    `<div class="row-cat"><i class="dot" style="background:${TYPE_COL[p.c]}"></i>${TYPE_LAB[p.c]}</div>` +
    row("operator:type", p.op ? `<code>${esc(p.op)}</code>` : "not tagged") +
    (p.lv ? row("Level", LV[p.lv] || p.lv) : "") +
    row("OpenStreetMap", esc(p.id)) + `<div class="note">Click to open in OpenStreetMap.</div>`;
}
function setHover(f, kind) {
  map.setFilter("hover-a", ["==", ["get", "iso"], kind === "a" ? f.properties.iso : ""]);
  const p = kind === "b" ? f.properties : null;
  map.setFilter("hover-b", p ? ["all", ["==", ["geometry-type"], "Polygon"], ["==", ["get", "y"], p.y], ["==", ["get", "x"], p.x], ["==", ["get", "res"], p.res]] : ["==", ["get", "y"], -9999]);
}
const near = (e, layers, b = 4) => map.queryRenderedFeatures([[e.point.x - b, e.point.y - b], [e.point.x + b, e.point.y + b]], { layers });
function show(e, html, cursor = "default") { tip.innerHTML = html; tip.hidden = false; place(e); map.getCanvas().style.cursor = cursor; }
function onMove(e) {
  const z = map.getZoom();
  if (z >= PTS_ZOOM && map.getLayoutProperty("pts", "visibility") !== "none") {
    const pt = near(e, ["pts"])[0];
    if (pt) { setHover(null); return show(e, ptTip(pt.properties), "pointer"); }
  }
  if (z < PTS_ZOOM && map.getLayoutProperty("cells", "visibility") !== "none") {
    const fs = near(e, ["cells"], 2).sort((a, b) => b.properties.n - a.properties.n);  // largest dot under the pointer
    if (fs[0]) {
      let h = cellTip(fs[0].properties);
      if (S.view === "enrol") { const c = map.queryRenderedFeatures(e.point, { layers: ["a-fill"] })[0]; if (c) h = aTip(c.properties) + "<hr>" + h; }
      setHover(null); return show(e, h);
    }
  }
  const layer = S.view === "enrol" ? "a-fill" : S.view === "share" ? "b-fill" : null;
  const f = layer && map.queryRenderedFeatures(e.point, { layers: [layer] })[0];
  if (!f) { tip.hidden = true; setHover(null); map.getCanvas().style.cursor = ""; return; }
  setHover(f, S.view === "enrol" ? "a" : "b");
  show(e, S.view === "enrol" ? aTip(f.properties) : bTip(f.properties));
}
function onClick(e) {
  if (map.getZoom() < PTS_ZOOM || map.getLayoutProperty("pts", "visibility") === "none") return;
  const pt = near(e, ["pts"])[0];
  if (pt) window.open(`https://www.openstreetmap.org/${pt.properties.id}`, "_blank", "noopener");
}

/* ---------- controls ---------- */
function seg(id, key) {
  $(id).addEventListener("click", (e) => {
    const b = e.target.closest("button"); if (!b) return;
    S[key] = b.dataset.v;
    $(id).querySelectorAll("button").forEach((x) => x.classList.toggle("on", x === b));
    apply();
  });
}
function wire() {
  document.querySelectorAll(".tabs button").forEach((b) => b.addEventListener("click", () => { S.view = b.dataset.view; apply(); }));
  seg("#dsel", "dsel"); seg("#level", "level"); seg("#amode", "amode"); seg("#bmode", "bmode");
  $("#showunk").addEventListener("change", (e) => { S.showunk = e.target.checked; apply(); });
  $("#dots").addEventListener("change", (e) => { S.dots = e.target.checked; apply(); });
  $("#minyear").addEventListener("change", (e) => { S.minyear = +e.target.value; apply(); });
  $("#pdef").addEventListener("change", (e) => { S.pdef = e.target.value; apply(); });
  $("#minknown").addEventListener("change", (e) => { S.minknown = +e.target.value; apply(); });
  $("#about-btn").addEventListener("click", () => $("#about").showModal());
  $("#regions").addEventListener("click", (e) => {
    const b = e.target.closest("button"); if (!b || !map) return;
    const [w, s_, ea, n] = b.dataset.b.split(",").map(Number);
    map.fitBounds([[w, s_], [ea, n]], { duration: 900 });
  });
  $("#cities").addEventListener("click", (e) => {
    const b = e.target.closest("button"); if (!b || !map) return;
    map.flyTo({ center: b.dataset.city.split(",").map(Number), zoom: 11, duration: 1800 });
  });
}

/* ---------- About panel numbers come from the build, never typed in ---------- */
function fillAbout() {
  const m = META, s = m.schools;
  const set = (k, v) => document.querySelectorAll(`[data-m="${k}"]`).forEach((el) => (el.textContent = v));
  set("known", pct(100 * s.share_known_type)); set("n", fmt(s.n_schools_deduplicated));
  set("radius", s.dedup_radius_m); set("dups", fmt(s.n_duplicates_within_osm));
  set("split", fmt((s.by_mgmt_type.private_government_dependent || 0) + (s.by_mgmt_type.private_independent || 0)));
  set("uis", m.built_from.uis_release); set("osm", m.built_from.osm_snapshot);
  const byIso = {}; COUNTRIES.features.forEach((f) => (byIso[f.properties.iso] ||= f.properties));
  document.querySelectorAll("[data-c]").forEach((el) => {
    const [iso, lv] = el.dataset.c.split(":"), p = byIso[iso] || {};
    el.textContent = p[`${lv}_v`] != null ? `${pct(p[`${lv}_v`])} in ${p[`${lv}_y`]}` : "no value";
  });
  $("#density tbody").innerHTML = m.by_region.map((r) => `<tr><td>${r.region}</td><td>${fmt(r.n_schools)}</td><td>${r.schools_per_100k.toFixed(1)}</td><td>${pct(100 * r.share_known, 0)}</td></tr>`).join("");
  const L = m.layer_a;
  $("#about-years").textContent = ["pre", "prm", "sec"].map((k) =>
    `${L[k].name} has values for ${L[k].n_units_drawn_on_map} countries and territories, with latest years from ${L[k].drawn_latest_year_min} to ${L[k].drawn_latest_year_max} and a median of ${L[k].drawn_latest_year_median}.`).join(" ");
  $("#b-cov").innerHTML = `<b>${pct(100 * s.share_known_type)}</b> of the ${fmt(s.n_schools_deduplicated)} mapped schools have a known operator type, in the OpenStreetMap snapshot of ${m.built_from.osm_snapshot}.`;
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
  const protocol = new pmtiles.Protocol();
  maplibregl.addProtocol("pmtiles", protocol.tile);
  const [style, meta, countries] = await Promise.all([
    baseStyle(), fetch("data/meta.json").then((r) => r.json()), fetch("data/countries.geojson").then((r) => r.json())]);
  META = meta; COUNTRIES = countries;
  countries.features.forEach((f) => (NAMES[f.properties.iso] ||= f.properties.name));
  map = new maplibregl.Map({ container: "map", style, center: [5, 20], zoom: innerWidth < 640 ? 0.6 : 1.35, minZoom: 0.4, maxZoom: 14,
    attributionControl: { compact: true }, dragRotate: false, pitchWithRotate: false });
  map.touchZoomRotate.disableRotation();
  if (innerWidth >= 640) map.setPadding({ left: 380, top: 0, right: 0, bottom: 0 });
  window.wsm = { map, S, apply };  // for tools/screenshot.mjs and console debugging
  map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "bottom-right");
  map.on("load", () => {
    const layers = map.getStyle().layers;
    const firstSymbol = (layers.find((l) => l.type === "symbol") || {}).id;
    const afterSea = layers[1] && layers[1].id;  // the first street-map layer (hidden below DETAIL_ZOOM)
    map.addImage("hatch", hatch(), { pixelRatio: 2 });
    map.addSource("countries", { type: "geojson", data: countries,
      attribution: 'Enrolment: <a href="https://uis.unesco.org">UNESCO UIS</a> (CC BY-SA 3.0 IGO) · Boundaries: Natural Earth' });
    const osm = 'Schools © <a href="https://www.openstreetmap.org/copyright">OpenStreetMap contributors</a> (ODbL)';
    map.addSource("grid", { type: "vector", url: "pmtiles://" + new URL("data/schools_grid.pmtiles", location.href).href, attribution: osm });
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
    add({ id: "cells", type: "circle", source: "grid", "source-layer": "grid", maxzoom: PTS_ZOOM, filter: dotFilter(),
      layout: { "circle-sort-key": ["case", ["==", ["get", "top"], 4], 0, ["get", "known"]] },
      paint: { "circle-radius": dotRadius(), "circle-color": dotColor(), "circle-opacity": 0.88,
        "circle-stroke-width": ["interpolate", ["linear"], ["zoom"], 5, 0, 7, 0.6], "circle-stroke-color": "#ffffff" } });
    add({ id: "pts", type: "circle", source: "points", "source-layer": "schools", minzoom: PTS_ZOOM, filter: ptsFilter(),
      layout: { "circle-sort-key": ["case", ["==", ["get", "c"], 4], 0, 1] },
      paint: { "circle-color": ["match", ["get", "c"], 0, TYPE_COL[0], 1, TYPE_COL[1], 2, TYPE_COL[2], 3, TYPE_COL[3], TYPE_COL[4]],
        "circle-radius": ["interpolate", ["linear"], ["zoom"], 8, 1.8, 11, 3.2, 14, 5.5],
        "circle-stroke-color": "#ffffff", "circle-stroke-width": ["interpolate", ["linear"], ["zoom"], 9, 0, 11, 0.8] } });
    add({ id: "hover-a", type: "line", source: "countries", filter: ["==", ["get", "iso"], ""], paint: { "line-color": "#111", "line-width": 1.6 } });
    add({ id: "hover-b", type: "line", source: "grid", "source-layer": "grid", filter: ["==", ["get", "y"], -9999], paint: { "line-color": "#111", "line-width": 1.6 } });
    map.on("mousemove", onMove);
    map.on("mouseout", () => { tip.hidden = true; setHover(null); });
    map.on("movestart", () => (tip.hidden = true));
    map.on("click", onClick);
    let band = -1;
    map.on("zoomend", () => { const b = map.getZoom() >= PTS_ZOOM ? 1 : 0; if (b !== band) { band = b; legend(); } });
    fillAbout();
    apply();
    document.body.dataset.ready = "1";
  });
}
wire();
init();
