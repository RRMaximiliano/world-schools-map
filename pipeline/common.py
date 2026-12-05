"""Shared paths, download cache, and the drop log.

Every script in pipeline/ imports from here. Outputs are always overwritten, never appended,
so a rerun from the same raw files gives byte-identical processed files.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
INTERIM = ROOT / "data" / "interim"
PROCESSED = ROOT / "data" / "processed"
LOGS = ROOT / "data" / "logs"
SITE_DATA = ROOT / "site" / "data"
CROSSWALKS = ROOT / "pipeline" / "crosswalks"
for d in (RAW, INTERIM, PROCESSED, LOGS, SITE_DATA):
    d.mkdir(parents=True, exist_ok=True)

MANIFEST = RAW / "manifest.json"
USER_AGENT = "world-schools-map/0.1 (research pipeline; contact via repository)"

# The common schema for school points (Layer B now, Layer C registries later).
# Extra columns after these are allowed per source; these must always be present.
SCHEMA = ["source", "source_id", "country_iso3", "lat", "lon", "level", "mgmt_type_raw", "mgmt_type", "year"]

# Target management classification (UIS/OECD). A source that cannot make the
# government-dependent / independent split maps private schools to private_unspecified.
MGMT_TYPES = [
    "public",
    "private_government_dependent",
    "private_independent",
    "private_unspecified",
    "unknown",
]
PRIVATE_TYPES = {"private_government_dependent", "private_independent", "private_unspecified"}


# --------------------------------------------------------------------------- manifest

def _load_manifest() -> dict:
    if MANIFEST.exists():
        return json.loads(MANIFEST.read_text())
    return {}


def _save_manifest(m: dict) -> None:
    MANIFEST.write_text(json.dumps(dict(sorted(m.items())), indent=2) + "\n")


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def record(path: Path, url: str, note: str = "") -> None:
    m = _load_manifest()
    m[str(path.relative_to(RAW))] = {
        "url": url,
        "retrieved_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "bytes": path.stat().st_size,
        "sha256": sha256(path),
        "note": note,
    }
    _save_manifest(m)


def manifest_entry(rel: str) -> dict:
    return _load_manifest().get(rel, {})


def _ca_bundle(intermediate_url: str) -> str:
    """A CA bundle of certifi's roots plus one intermediate certificate a server fails to send.

    Verification stays on: the intermediate must itself chain to a root certifi trusts. The intermediate is fetched
    from its issuer's published URL (the server certificate's Authority Information Access field) and cached.
    """
    import ssl
    import certifi
    d = RAW / "_certs"
    d.mkdir(parents=True, exist_ok=True)
    der = d / intermediate_url.rsplit("/", 1)[-1]
    if not der.exists():
        r = requests.get(intermediate_url, headers={"User-Agent": USER_AGENT}, timeout=60)
        r.raise_for_status()
        der.write_bytes(r.content)
        record(der, intermediate_url, "TLS intermediate certificate a source server does not send")
    raw = der.read_bytes()
    pem = raw.decode() if raw.startswith(b"-----BEGIN") else ssl.DER_cert_to_PEM_cert(raw)
    bundle = der.with_suffix(".bundle.pem")
    bundle.write_text(Path(certifi.where()).read_text(encoding="utf-8") + "\n" + pem, encoding="utf-8")
    return str(bundle)


def fetch(url: str, dest: Path, *, refresh: bool = False, method: str = "GET", data: dict | None = None,
          headers: dict | None = None, timeout: int = 1800, tries: int = 4, note: str = "",
          extra_ca: str | None = None) -> Path:
    """Download url to dest unless a cached copy exists. Writes atomically, records in the manifest.

    extra_ca: URL of an intermediate certificate the server does not send (an incomplete chain); see _ca_bundle().
    """
    if dest.exists() and not refresh:
        print(f"  cached  {dest.relative_to(ROOT)}")
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    h = {"User-Agent": USER_AGENT, **(headers or {})}
    for attempt in range(1, tries + 1):
        try:
            print(f"  fetch   {url[:110]}{'...' if len(url) > 110 else ''}")
            verify = _ca_bundle(extra_ca) if extra_ca else True
            # Connect within 30 s; the read timeout stays long for big files and slow servers.
            with requests.request(method, url, data=data, headers=h, stream=True, timeout=(30, timeout), verify=verify) as r:
                r.raise_for_status()
                with open(tmp, "wb") as f:
                    for chunk in r.iter_content(1 << 20):
                        f.write(chunk)
            os.replace(tmp, dest)
            record(dest, url, note)
            return dest
        except Exception as e:  # noqa: BLE001 - retry any network failure, then re-raise
            print(f"  attempt {attempt}/{tries} failed: {e}")
            tmp.unlink(missing_ok=True)   # never leave a partial download behind
            if attempt == tries:
                if refresh and dest.exists():
                    # A refresh keeps the previous copy when the source is down, and says so: the run goes on with
                    # last month's file, and refresh_failures.csv (read by tools/refresh_gate.py) lists it.
                    print(f"  STALE   refresh failed; keeping the cached copy of {dest.relative_to(ROOT)}")
                    _log_refresh_failure(dest, url, e)
                    return dest
                raise
            time.sleep(10 * attempt)
    return dest


REFRESH_FAILURES = ROOT / "data" / "logs" / "refresh_failures.csv"


def _log_refresh_failure(dest: Path, url: str, err: Exception, retrieved: str = "") -> None:
    import csv as _csv
    new = not REFRESH_FAILURES.exists()
    REFRESH_FAILURES.parent.mkdir(parents=True, exist_ok=True)
    with open(REFRESH_FAILURES, "a", newline="", encoding="utf-8") as f:
        w = _csv.writer(f, lineterminator="\n")
        if new:
            w.writerow(["file", "url", "error", "cached_retrieved_utc"])
        entry = (manifest_entry(str(dest.relative_to(RAW))) if dest.is_relative_to(RAW) else {}) or {}
        w.writerow([str(dest.relative_to(ROOT)), url[:300], f"{type(err).__name__}: {str(err)[:200]}",
                    entry.get("retrieved_utc", "") or retrieved])


# --------------------------------------------------------------------------- drop log

DROP_FIELDS = ["stage", "source", "record_id", "reason", "detail"]


class DropLog:
    """Collects every dropped, duplicate, merged or unmatched record with its reason.

    One CSV per pipeline stage, overwritten on each run, sorted on (reason, record_id) so it is
    deterministic. `kind` distinguishes records that leave the data (drop) from records that stay
    but are flagged (flag), e.g. a school point with no country match.
    """

    def __init__(self, stage: str, compress: bool = False):
        self.stage = stage
        self.compress = compress   # large logs are written as .csv.gz to stay small in git
        self.rows: list[dict] = []

    def add(self, source: str, record_id: str, reason: str, detail: str = "") -> None:
        self.rows.append({"stage": self.stage, "source": source, "record_id": str(record_id),
                          "reason": reason, "detail": detail})

    def extend(self, rows) -> None:
        for r in rows:
            self.add(*r)

    def write(self) -> Path:
        path = LOGS / f"drops_{self.stage}.csv{'.gz' if self.compress else ''}"
        rows = sorted(self.rows, key=lambda r: (r["reason"], r["source"], r["record_id"], r["detail"]))
        import gzip
        opener = (lambda p: gzip.GzipFile(p, "wb", mtime=0)) if self.compress else None
        with (io.TextIOWrapper(opener(path), encoding="utf-8", newline="") if opener else
              open(path, "w", newline="", encoding="utf-8")) as f:
            w = csv.DictWriter(f, fieldnames=DROP_FIELDS)
            w.writeheader()
            w.writerows(rows)
        counts: dict[str, int] = {}
        for r in rows:
            counts[r["reason"]] = counts.get(r["reason"], 0) + 1
        print(f"  drop log {path.relative_to(ROOT)}: {len(rows)} rows {counts}")
        return path


def write_json(obj, path: Path, *, indent: int | None = 2) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=indent, sort_keys=False,
                  separators=None if indent else (",", ":"))
        if indent:
            f.write("\n")


def read_json(path: Path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)
