/* Schools on the map: MapLibre GL JS + PMTiles, no server needed. */
"use strict";

const BASE_STYLE = "https://tiles.openfreemap.org/styles/positron";
const S = { layer: "a", level: "prm", amode: "value", minyear: 0, bmode: "share", pdef: "priv", minknown: 5, dots: true, dsel: "n" };
const PTS_ZOOM = 8;  // individual schools from this zoom
const LEVEL = { pre: "pre-primary", prm: "primary", sec: "secondary" };

// Layer A (students): blue-green. Layer B (mapped schools): magenta. Different hues on purpose.
const BRK_PCT = [5, 10, 20, 30, 50, 75];
const RAMP_A = ["#f2f8d0", "#c7e9b4", "#7fcdbb", "#41b6c4", "#1d91c0", "#225ea8", "#0c2c84"];
const RAMP_B = ["#fde7ef", "#fbc2d4", "#f78fb3", "#ec5f9a", "#cf2c84", "#a10f6f", "#6a0560"];
const YEAR_BRK = [2010, 2015, 2020, 2022];
const RAMP_YEAR = ["#c2492f", "#ec9a54", "#f3d77a", "#a5d48e", "#2f8f5b"];
const YEAR_LAB = ["before 2010", "2010–2014", "2015–2019", "2020–2021", "2022 or later"];
const BRK_COV = [5, 25, 50, 75];
const RAMP_COV = ["#d9d1c3", "#cfe3df", "#8ec5bc", "#3f9a8f", "#0d5f58"];
const BRK_DEN = [1, 5, 20, 50, 200, 1000];
const RAMP_DEN = ["#fff6d5", "#fde39a", "#fbbf5c", "#f2913a", "#d9622b", "#a63a1f", "#6b1f12"];
const NODATA = "#d9d5cd", OLD = "#ebe8e2", NOTYPE = "#c4beb3", FEW = "#e7e3db";
// Mapped-schools overlay (Hotham-style): one colour per selection, darker where a square has more schools.
const DOT_COL = { n: "#1f1d2b", pub: "#1f5fa8", priv: "#b3175e", privn: "#b3175e", rel: "#c27c00", com: "#23805a", unk: "#5f5a53" };
const DSEL_LAB = { n: "schools", pub: "public schools", priv: "schools with a non-state operator", privn: "private schools",
  rel: "schools with a religious operator", com: "community or NGO schools", unk: "schools of unknown type" };
// Individual schools: c = 0 public, 1 private, 2 religious, 3 community/NGO, 4 unknown.
const CAT_COL = ["#1f5fa8", "#d1206f", "#e09500", "#23805a", "#9a948b"];
const CAT_LAB = ["Public", "Private", "Religious operator", "Community or NGO", "Type unknown"];
const DSEL_CATS = { n: null, pub: [0], priv: [1, 2, 3], privn: [1], rel: [2], com: [3], unk: [4] };

const $ = (s) => document.querySelector(s);
const fmt = (n) => Number(n).toLocaleString("en-GB");
const pct = (x, d = 1) => (x == null ? "–" : `${Number(x).toFixed(d)}%`);
let META = null, COUNTRIES = null, NAMES = {}, map;

function step(input, colors, breaks) {
  const e = ["step", input, colors[0]];
  breaks.forEach((b, i) => e.push(b, colors[i + 1]));
  return e;
}

/* ---------- paint expressions ---------- */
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

function dotValue() {
  return S.dsel === "unk" ? ["-", ["get", "n"], ["get", "known"]] : ["coalesce", ["get", S.dsel], 0];
}
// Opacity rises with the log of the count, as in Hotham's places-of-worship layer.
function dotOpacity() {
  return ["+", 0.14, ["*", 0.84, ["min", 1, ["/", ["ln", ["+", 1, dotValue()]], Math.log(S.dsel === "n" ? 300 : 80)]]]];
}
function ptsFilter() {
  const cats = DSEL_CATS[S.layer === "a" ? S.dsel : "n"];
  return cats ? ["in", ["get", "c"], ["literal", cats]] : ["has", "c"];
}

/* ---------- legend ---------- */
function ramp(colors, ticks, title, extra = "") {
  return `<div class="lt">${title}</div><div class="ramp">${colors.map((c) => `<i style="background:${c}"></i>`).join("")}</div>
    <div class="ticks">${ticks.map((t) => `<span>${t}</span>`).join("")}</div><div class="extra">${extra}</div>`;
}
const sw = (c, label, style = "") => `<div class="row"><i style="background:${c};${style}"></i>${label}</div>`;
function legend() {
  let h = "";
  if (S.layer === "a") {
    if (S.amode === "year") {
      h = `<div class="lt">Year of the latest ${LEVEL[S.level]} value</div>` +
        RAMP_YEAR.map((c, i) => sw(c, YEAR_LAB[i])).reverse().join("");
    } else {
      h = ramp(RAMP_A, ["0", ...BRK_PCT, "100%"], `Students in private institutions, ${LEVEL[S.level]} (%)`);
    }
    h += sw(NODATA, "No UIS value") + (S.minyear ? sw(OLD, `Latest value older than ${S.minyear}`) : "") +
      sw("repeating-linear-gradient(45deg,#333 0 1.5px,transparent 1.5px 5px)", "Latest value ≥20 points from the previous one (likely reclassification)");
  } else if (S.bmode === "share") {
    const what = S.pdef === "priv" ? "non-state operator" : "operator:type = private";
    h = ramp(RAMP_B, ["0", ...BRK_PCT, "100%"], `Mapped schools with a ${what}, % of schools with known type`) +
      sw(FEW, `Fewer than ${S.minknown} schools of known type`) + sw(NOTYPE, "No school has a known type");
  } else if (S.bmode === "coverage") {
    h = ramp(RAMP_COV, ["0", ...BRK_COV, "100%"], "Tag coverage: mapped schools with a known operator type (%)");
  } else {
    h = ramp(RAMP_DEN, ["", ...BRK_DEN.map(fmt), ""], "Mapped schools per 1,000 km²",
      `<span class="note">Squares are 1° at world view, 0.25° when zoomed in.</span>`);
  }
  const z = map ? map.getZoom() : 0;
  if (S.layer === "a" && S.dots && z < PTS_ZOOM) {
    const c = DOT_COL[S.dsel];
    h += `<div class="lt" style="margin-top:10px">Mapped ${DSEL_LAB[S.dsel]} per 0.25° square</div>` +
      `<div class="row"><i style="background:${c};opacity:.2"></i>a few <i style="background:${c};opacity:.55;margin-left:8px"></i>some <i style="background:${c};margin-left:8px"></i>many</div>`;
  }
  if ((S.layer === "b" || S.dots) && z >= PTS_ZOOM) {
    const show = DSEL_CATS[S.layer === "a" ? S.dsel : "n"] || [0, 1, 2, 3, 4];
    h += `<div class="lt" style="margin-top:10px">Each dot is one mapped school</div>` +
      show.map((i) => `<div class="row"><i class="dot" style="background:${CAT_COL[i]}"></i>${CAT_LAB[i]}</div>`).join("");
  } else if (S.layer === "b" || S.dots) {
    h += `<div class="note" style="margin-top:6px">Zoom in past level ${PTS_ZOOM} (or pick a city below) to see each school.</div>`;
  }
  $("#legend").innerHTML = h;
}

/* ---------- state -> map ---------- */
function apply() {
  if (!map || !map.getLayer("a-fill")) return;
  const a = S.layer === "a";
  for (const id of ["a-fill", "a-hatch", "a-line"]) map.setLayoutProperty(id, "visibility", a ? "visible" : "none");
  for (const id of ["b-fill", "b-line", "borders"]) map.setLayoutProperty(id, "visibility", a ? "none" : "visible");
  for (const id of ["o-dots", "o-sq"]) map.setLayoutProperty(id, "visibility", a && S.dots ? "visible" : "none");
  map.setLayoutProperty("pts", "visibility", !a || S.dots ? "visible" : "none");
  for (const id of ["o-dots", "o-sq"]) map.setFilter(id, ["all", ["==", ["get", "res"], "025"], [">", dotValue(), 0],
    ["==", ["geometry-type"], id === "o-dots" ? "Point" : "Polygon"]]);
  map.setPaintProperty("o-dots", "circle-color", DOT_COL[S.dsel]);
  map.setPaintProperty("o-dots", "circle-opacity", dotOpacity());
  map.setPaintProperty("o-sq", "fill-color", DOT_COL[S.dsel]);
  map.setPaintProperty("o-sq", "fill-opacity", dotOpacity());
  map.setFilter("pts", ptsFilter());
  $("#dsel").disabled = !S.dots;
  map.setPaintProperty("a-fill", "fill-color", aColor());
  map.setFilter("a-hatch", ["all", ["has", `${S.level}_pv`], [">=", ["get", `${S.level}_y`], S.minyear]]);
  map.setPaintProperty("b-fill", "fill-color", bColor());
  $("#ctl-a").hidden = !a;
  $("#ctl-b").hidden = a;
  $("#b-share-opts").hidden = S.bmode !== "share";
  $("#tab-a").setAttribute("aria-selected", a);
  $("#tab-b").setAttribute("aria-selected", !a);
  if (META) {
    const L = META.layer_a[S.level], b = L.drawn_latest_year_bins;
    $("#a-years").innerHTML = `Latest year varies by country: <b>${L.drawn_latest_year_min}–${L.drawn_latest_year_max}</b>, median ${L.drawn_latest_year_median}. ` +
      `${b["2020+"] || 0} of ${L.n_units_drawn_on_map} countries and territories have a value for 2020 or later.`;
  }
  legend();
  hideTip();
}

/* ---------- tooltips ---------- */
const tip = $("#tip");
function hideTip() { tip.hidden = true; map && map.getSource("countries") && setHover(null); }
function place(e) {
  const pad = 14, r = tip.getBoundingClientRect();
  let x = e.originalEvent.clientX + pad, y = e.originalEvent.clientY + pad;
  if (x + r.width > innerWidth - 8) x = e.originalEvent.clientX - r.width - pad;
  if (y + r.height > innerHeight - 8) y = e.originalEvent.clientY - r.height - pad;
  tip.style.left = `${Math.max(8, x)}px`; tip.style.top = `${Math.max(8, y)}px`;
}
const row = (k, v, cur = false) => `<div class="r${cur ? " cur" : ""}"><span>${k}</span><span>${v}</span></div>`;
function flagText(f) {
  return { UIS_EST: " (UIS estimate)", NAT_EST: " (national estimate)", NIL: " (nil)", NA: " (not applicable: no private sector reported)" }[f] || "";
}
function aTip(p) {
  let h = `<b class="t">${p.name}</b><div class="note">Students in private institutions</div>`;
  for (const lv of ["pre", "prm", "sec"]) {
    const v = p[`${lv}_v`];
    h += row(LEVEL[lv][0].toUpperCase() + LEVEL[lv].slice(1), v == null ? "no data" : `${pct(v)} in ${p[`${lv}_y`]}${flagText(p[`${lv}_f`])}`, lv === S.level);
  }
  const pv = p[`${S.level}_pv`];
  if (pv != null) h += `<div class="warn">Previous value: ${pct(pv)} in ${p[`${S.level}_py`]}. A jump this large usually reflects a change in how schools are classified, not in schooling.</div>`;
  if (p[`${S.level}_y`] != null && p[`${S.level}_y`] < S.minyear) h += `<div class="warn">Older than the year filter.</div>`;
  if (p.osm_n != null) {
    h += `<hr><div class="note">OpenStreetMap, for comparison of coverage</div>` +
      row("Mapped schools", fmt(p.osm_n)) +
      row("Per 100,000 people", p.osm_per100k != null ? p.osm_per100k.toFixed(1) : "–") +
      row("Known operator type", `${fmt(p.osm_known)} (${pct(100 * p.osm_known / p.osm_n, 0)})`);
  }
  return h;
}
function cellName(p) {
  const d = p.res === "1" ? 1 : 0.25;
  const la = (v) => `${Math.abs(v).toFixed(2)}°${v >= 0 ? "N" : "S"}`, lo = (v) => `${Math.abs(v).toFixed(2)}°${v >= 0 ? "E" : "W"}`;
  return `${la(p.y * d)}–${la((p.y + 1) * d)}, ${lo(p.x * d)}–${lo((p.x + 1) * d)}`;
}
function bTip(p) {
  const k = p.known, n = p.n, g = (key) => p[key] || 0;
  let h = `<b class="t">${NAMES[p.iso] || "Square"}</b><div class="note">${p.res === "1" ? "1°" : "0.25°"} square ${cellName(p)}</div>` +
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
function esc(t) { return String(t).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c])); }
const LV = { pre_primary: "pre-primary", primary: "primary", secondary: "secondary", multiple: "several levels" };
function ptTip(p) {
  return `<b class="t">${p.nm ? esc(p.nm) : "<i>No name</i>"}</b>` +
    `<div class="row-cat"><i class="dot" style="background:${CAT_COL[p.c]}"></i>${CAT_LAB[p.c]}</div>` +
    row("operator:type", p.op ? `<code>${esc(p.op)}</code>` : "not tagged") +
    (p.lv ? row("Level", LV[p.lv] || p.lv) : "") +
    row("OpenStreetMap", esc(p.id)) + `<div class="note">Click to open in OpenStreetMap.</div>`;
}
function cellTip(p) {
  const g = (k) => p[k] || 0, k = p.known;
  return `<hr><div class="note">Mapped schools in this 0.25° square (OpenStreetMap)</div>` + row("All", fmt(p.n), S.dsel === "n") +
    row("Public", fmt(g("pub")), S.dsel === "pub") + row("Non-state operator", fmt(g("priv")), S.dsel === "priv") +
    row("&nbsp;&nbsp;private", fmt(g("privn")), S.dsel === "privn") + row("&nbsp;&nbsp;religious", fmt(g("rel")), S.dsel === "rel") +
    row("&nbsp;&nbsp;community or NGO", fmt(g("com")), S.dsel === "com") + row("Type unknown", fmt(p.n - k), S.dsel === "unk");
}
// The overlay dot under the cursor: the 0.25-degree cell that contains the pointer, found among nearby rendered dots.
function overlayCell(e) {
  const y = Math.floor(e.lngLat.lat * 4), x = Math.floor(e.lngLat.wrap().lng * 4), b = 6;
  const fs = map.queryRenderedFeatures([[e.point.x - b, e.point.y - b], [e.point.x + b, e.point.y + b]], { layers: ["o-dots", "o-sq"] });
  return fs.find((f) => f.properties.y === y && f.properties.x === x);
}
function setHover(f) {
  if (!map.getLayer("hover-a")) return;
  map.setFilter("hover-a", ["==", ["get", "iso"], f && S.layer === "a" ? f.properties.iso : ""]);
  const p = f && S.layer === "b" ? f.properties : null;
  map.setFilter("hover-b", p ? ["all", ["==", ["get", "y"], p.y], ["==", ["get", "x"], p.x], ["==", ["get", "res"], p.res]] : ["==", ["get", "y"], -9999]);
}
function onMove(e) {
  const b = 5;
  const pt = map.getLayoutProperty("pts", "visibility") !== "none" && map.getZoom() >= PTS_ZOOM &&
    map.queryRenderedFeatures([[e.point.x - b, e.point.y - b], [e.point.x + b, e.point.y + b]], { layers: ["pts"] })[0];
  if (pt) {
    map.getCanvas().style.cursor = "pointer";
    tip.innerHTML = ptTip(pt.properties); tip.hidden = false; place(e); setHover(null); return;
  }
  const layer = S.layer === "a" ? "a-fill" : "b-fill";
  const f = map.queryRenderedFeatures(e.point, { layers: [layer] })[0];
  if (!f) { tip.hidden = true; setHover(null); map.getCanvas().style.cursor = ""; return; }
  map.getCanvas().style.cursor = "default";
  let h = S.layer === "a" ? aTip(f.properties) : bTip(f.properties);
  if (S.layer === "a" && S.dots && map.getZoom() < PTS_ZOOM) { const c = overlayCell(e); if (c) h += cellTip(c.properties); }
  tip.innerHTML = h; tip.hidden = false; place(e); setHover(f);
}
function onClick(e) {
  if (map.getZoom() < PTS_ZOOM || map.getLayoutProperty("pts", "visibility") === "none") return;
  const b = 5, pt = map.queryRenderedFeatures([[e.point.x - b, e.point.y - b], [e.point.x + b, e.point.y + b]], { layers: ["pts"] })[0];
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
  document.querySelectorAll(".tabs button").forEach((b) => b.addEventListener("click", () => { S.layer = b.dataset.layer; apply(); }));
  seg("#level", "level"); seg("#amode", "amode"); seg("#bmode", "bmode");
  $("#minyear").addEventListener("change", (e) => { S.minyear = +e.target.value; apply(); });
  $("#pdef").addEventListener("change", (e) => { S.pdef = e.target.value; apply(); });
  $("#minknown").addEventListener("change", (e) => { S.minknown = +e.target.value; apply(); });
  $("#about-btn").addEventListener("click", () => $("#about").showModal());
  $("#dots").addEventListener("change", (e) => { S.dots = e.target.checked; apply(); });
  $("#dsel").addEventListener("change", (e) => { S.dsel = e.target.value; apply(); });
  $("#regions").addEventListener("click", (e) => {
    const b = e.target.closest("button"); if (!b || !map) return;
    const [w, s_, ea, n] = b.dataset.b.split(",").map(Number);
    map.fitBounds([[w, s_], [ea, n]], { duration: 900 });
  });
  $("#cities").addEventListener("click", (e) => {
    const b = e.target.closest("button"); if (!b || !map) return;
    map.flyTo({ center: b.dataset.c.split(",").map(Number), zoom: 11, duration: 1800 });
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
  const tb = $("#density tbody");
  tb.innerHTML = m.by_region.map((r) => `<tr><td>${r.region}</td><td>${fmt(r.n_schools)}</td><td>${r.schools_per_100k.toFixed(1)}</td><td>${pct(100 * r.share_known, 0)}</td></tr>`).join("");
  const L = m.layer_a;
  $("#about-years").textContent = ["pre", "prm", "sec"].map((k) =>
    `${L[k].name}: ${L[k].n_units_drawn_on_map} countries and territories, latest years ${L[k].drawn_latest_year_min}–${L[k].drawn_latest_year_max} (median ${L[k].drawn_latest_year_median})`).join("; ") + ".";
  $("#b-cov").innerHTML = `Operator type known for <b>${pct(100 * s.share_known_type)}</b> of ${fmt(s.n_schools_deduplicated)} mapped schools (OpenStreetMap, ${m.built_from.osm_snapshot}).`;
}

/* ---------- map ---------- */
function hatch() {
  const n = 8, d = new Uint8Array(n * n * 4);
  for (let y = 0; y < n; y++) for (let x = 0; x < n; x++) {
    if ((x + y) % n < 1.5) { const i = 4 * (y * n + x); d[i] = d[i + 1] = d[i + 2] = 30; d[i + 3] = 200; }
  }
  return { width: n, height: n, data: d };
}
async function baseStyle() {
  try {
    const r = await fetch(BASE_STYLE); if (!r.ok) throw new Error(r.status);
    return await r.json();
  } catch (err) {
    console.warn("Base map unavailable, using a plain background", err);
    return { version: 8, sources: {}, layers: [{ id: "bg", type: "background", paint: { "background-color": "#e8eef2" } }] };
  }
}
async function init() {
  const protocol = new pmtiles.Protocol();
  maplibregl.addProtocol("pmtiles", protocol.tile);
  const [style, meta, countries] = await Promise.all([
    baseStyle(), fetch("data/meta.json").then((r) => r.json()), fetch("data/countries.geojson").then((r) => r.json())]);
  META = meta; COUNTRIES = countries;
  countries.features.forEach((f) => (NAMES[f.properties.iso] ||= f.properties.name));
  map = new maplibregl.Map({ container: "map", style, center: [5, 20], zoom: innerWidth < 640 ? 0.6 : 1.35, minZoom: 0.4, maxZoom: 12,
    attributionControl: { compact: true }, dragRotate: false, pitchWithRotate: false });
  map.touchZoomRotate.disableRotation();
  if (innerWidth >= 640) map.setPadding({ left: 360, top: 0, right: 0, bottom: 0 });
  window.wsm = { map, S, apply };  // for tools/screenshot.mjs and console debugging
  map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "bottom-right");
  map.on("load", () => {
    const firstSymbol = (map.getStyle().layers.find((l) => l.type === "symbol") || {}).id;
    map.addImage("hatch", hatch(), { pixelRatio: 2 });
    map.addSource("countries", { type: "geojson", data: countries,
      attribution: 'Enrolment: <a href="https://uis.unesco.org">UNESCO UIS</a> (CC BY-SA 3.0 IGO) · Boundaries: Natural Earth' });
    map.addSource("grid", { type: "vector", url: "pmtiles://" + new URL("data/schools_grid.pmtiles", location.href).href,
      attribution: 'Schools © <a href="https://www.openstreetmap.org/copyright">OpenStreetMap contributors</a> (ODbL)' });
    const add = (l) => map.addLayer(l, firstSymbol);
    add({ id: "a-fill", type: "fill", source: "countries",
      paint: { "fill-color": aColor(), "fill-opacity": ["interpolate", ["linear"], ["zoom"], 6, 0.9, 9, 0.4] } });
    add({ id: "a-hatch", type: "fill", source: "countries", paint: { "fill-pattern": "hatch", "fill-opacity": 0.6 } });
    add({ id: "a-line", type: "line", source: "countries", paint: { "line-color": "#ffffff", "line-width": 0.5 } });
    map.addSource("points", { type: "vector", url: "pmtiles://" + new URL("data/schools_points.pmtiles", location.href).href,
      attribution: 'Schools © <a href="https://www.openstreetmap.org/copyright">OpenStreetMap contributors</a> (ODbL)' });
    add({ id: "b-fill", type: "fill", source: "grid", "source-layer": "grid", filter: ["==", ["geometry-type"], "Polygon"],
      paint: { "fill-color": bColor(), "fill-opacity": ["interpolate", ["linear"], ["zoom"], 7, 0.88, 9, 0.3] } });
    add({ id: "b-line", type: "line", source: "grid", "source-layer": "grid", minzoom: 6, paint: { "line-color": "#ffffff", "line-width": 0.4, "line-opacity": 0.7 } });
    add({ id: "borders", type: "line", source: "countries", paint: { "line-color": "#6d6a64", "line-width": 0.6, "line-opacity": 0.7 } });
    // Mapped-schools overlay: cell-centre dots at zoom 0-3, 0.25-degree squares at 4-7, individual schools from 8.
    add({ id: "o-dots", type: "circle", source: "grid", "source-layer": "grid", maxzoom: 4,
      paint: { "circle-radius": ["interpolate", ["linear"], ["zoom"], 0, 0.9, 2, 1.6, 4, 2.6], "circle-color": DOT_COL.n,
        "circle-opacity": dotOpacity(), "circle-stroke-width": 0 } });
    add({ id: "o-sq", type: "fill", source: "grid", "source-layer": "grid", minzoom: 4, maxzoom: PTS_ZOOM,
      paint: { "fill-color": DOT_COL.n, "fill-opacity": dotOpacity() } });
    add({ id: "pts", type: "circle", source: "points", "source-layer": "schools", minzoom: PTS_ZOOM,
      layout: { "circle-sort-key": ["case", ["==", ["get", "c"], 4], 0, 1] },
      paint: { "circle-color": ["match", ["get", "c"], 0, CAT_COL[0], 1, CAT_COL[1], 2, CAT_COL[2], 3, CAT_COL[3], CAT_COL[4]],
        "circle-radius": ["interpolate", ["linear"], ["zoom"], 8, 1.8, 11, 3.2, 14, 5.5],
        "circle-stroke-color": "#ffffff", "circle-stroke-width": ["interpolate", ["linear"], ["zoom"], 9, 0, 11, 0.8] } });
    add({ id: "hover-a", type: "line", source: "countries", filter: ["==", ["get", "iso"], ""], paint: { "line-color": "#111", "line-width": 1.6 } });
    add({ id: "hover-b", type: "line", source: "grid", "source-layer": "grid", filter: ["==", ["get", "y"], -9999], paint: { "line-color": "#111", "line-width": 1.6 } });
    map.on("mousemove", onMove);
    map.on("mouseout", () => { tip.hidden = true; setHover(null); });
    map.on("movestart", () => (tip.hidden = true));
    map.on("click", onClick);
    let wasPts = false;
    map.on("zoomend", () => { const p = map.getZoom() >= PTS_ZOOM; if (p !== wasPts) { wasPts = p; legend(); } });
    fillAbout();
    apply();
    document.body.dataset.ready = "1";
  });
}
wire();
init();
