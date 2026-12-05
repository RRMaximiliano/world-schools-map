"""Decide whether a refreshed build may be published, by comparing it with the build committed in git.

    uv run python tools/refresh_gate.py [--base HEAD] [--report data/logs/refresh_report.md]

A refresh is a new data vintage, so counts are expected to move a little. The gate refuses to publish when they move
more than a source update plausibly explains, which usually means a source failed, changed format or was cut short:

  - the world total changes by more than 3%;
  - a country with at least 1,000 schools loses more than 15% of them, or its share of schools with a known type
    falls by more than 15 points;
  - a register with at least 500 schools loses more than 20% of them, or disappears (a type-only register counts the
    OpenStreetMap schools it typed). A smaller register that disappears is listed as a warning.

It writes a Markdown report either way (the biggest changes, every failed check, and the sources whose download failed
and whose previous copy was used) and exits 1 when a check fails. Exit 0 means the build may be published.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORLD_PCT, COUNTRY_MIN, COUNTRY_LOSS, KNOWN_PTS, REG_MIN, REG_LOSS = 3.0, 1000, 0.15, 15.0, 500, 0.20


def from_git(base: str, rel: str) -> str:
    return subprocess.run(["git", "-C", str(ROOT), "show", f"{base}:{rel}"], check=True, capture_output=True,
                          text=True).stdout


def by_country(text: str) -> dict:
    return {r["iso"]: (int(r["n"]), int(r["known"])) for r in csv.DictReader(io.StringIO(text))}


def by_register(stats: dict) -> dict:
    """Schools each register adds, or for a type-only register the OpenStreetMap schools it typed."""
    def n(v):
        kind = v["meta"].get("kind")
        if kind == "type_only":
            return v.get("n_osm_typed", 0)
        if kind == "approximate":   # schools placed, not rows read: a boundary change that breaks matching shows here
            return v.get("n_register_added", 0)
        return v["build"]["n_schools"]
    return {k: n(v) for k, v in stats["sources"].items()}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="HEAD")
    ap.add_argument("--report", default=str(ROOT / "data" / "logs" / "refresh_report.md"))
    a = ap.parse_args()

    old_c = by_country(from_git(a.base, "data/processed/osm_by_country.csv"))
    new_c = by_country((ROOT / "data/processed/osm_by_country.csv").read_text())
    old_r = by_register(json.loads(from_git(a.base, "data/processed/stats_registers.json")))
    new_r = by_register(json.loads((ROOT / "data/processed/stats_registers.json").read_text()))

    fails, lines = [], []
    old_n, new_n = sum(n for n, _ in old_c.values()), sum(n for n, _ in new_c.values())
    world = 100 * (new_n - old_n) / old_n
    lines.append(f"World: {old_n:,} schools before, {new_n:,} after ({world:+.2f}%).")
    if abs(world) > WORLD_PCT:
        fails.append(f"world total changed by {world:+.2f}% (limit {WORLD_PCT}%)")

    rows = []
    for iso in sorted(set(old_c) | set(new_c)):
        (n0, k0), (n1, k1) = old_c.get(iso, (0, 0)), new_c.get(iso, (0, 0))
        s0, s1 = (100 * k0 / n0 if n0 else 0), (100 * k1 / n1 if n1 else 0)
        rows.append((iso, n0, n1, s0, s1))
        if n0 >= COUNTRY_MIN and n1 < n0 * (1 - COUNTRY_LOSS):
            fails.append(f"{iso}: schools fell from {n0:,} to {n1:,}")
        if n0 >= COUNTRY_MIN and s1 < s0 - KNOWN_PTS:
            fails.append(f"{iso}: known type fell from {s0:.1f}% to {s1:.1f}%")
    warns = []
    for src in sorted(set(old_r) | set(new_r)):
        n0, n1 = old_r.get(src, 0), new_r.get(src)
        if n1 is None and n0 >= REG_MIN:
            fails.append(f"register {src} is missing ({n0:,} schools before)")
        elif n1 is None and n0:
            warns.append(f"register {src} is missing ({n0:,} schools before, under the {REG_MIN:,} limit)")
        elif n0 >= REG_MIN and n1 is not None and n1 < n0 * (1 - REG_LOSS):
            fails.append(f"register {src}: schools fell from {n0:,} to {n1:,}")

    lines += ["", "## Failed checks", ""] + ([f"- {f}" for f in fails] or ["None."])
    lines += ["", "## Warnings", ""] + ([f"- {w}" for w in warns] or ["None."])
    rows = sorted((r for r in rows if r[1] != r[2] or abs(r[3] - r[4]) >= 0.05), key=lambda r: (-abs(r[2] - r[1]), r[0]))
    lines += ["", "## Largest changes by country", "", "| Country | Before | After | Known before | Known after |",
              "|---|---:|---:|---:|---:|"]
    lines += [f"| {i or 'no country'} | {n0:,} | {n1:,} | {s0:.1f}% | {s1:.1f}% |" for i, n0, n1, s0, s1 in rows[:25]]
    if not rows:
        lines.append("| no change | | | | |")
    stale = ROOT / "data/logs/refresh_failures.csv"
    lines += ["", "## Sources whose download failed (previous copy used)", ""]
    if stale.exists():
        lines += [f"- `{r['file']}`: {r['error']} (copy from {r['cached_retrieved_utc'] or 'unknown date'})"
                  for r in csv.DictReader(stale.open(encoding="utf-8"))]
    else:
        lines.append("None.")
    verdict = "FAIL: not published" if fails else "PASS: may be published"
    report = "\n".join([f"# Refresh gate: {verdict}", ""] + lines) + "\n"
    Path(a.report).parent.mkdir(parents=True, exist_ok=True)
    Path(a.report).write_text(report, encoding="utf-8")
    print(report)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
