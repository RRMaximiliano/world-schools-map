"""Rebuild everything: downloads (cached in data/raw/), processing, tiles, site data and checks.

    uv run python pipeline/run_all.py            # use cached raw downloads where present
    uv run python pipeline/run_all.py --refresh  # re-download every source first
"""
from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
STEPS = ["01_download.py", "02_countries.py", "03_schools.py", "03b_registers.py", "04_grid.py", "04b_points.py", "04c_regions.py", "05_site.py", "06_checks.py", "07_export.py"]


def main() -> None:
    if "--refresh" in sys.argv:   # a fresh list of sources whose refresh failed (see common.fetch)
        (HERE.parent / "data" / "logs" / "refresh_failures.csv").unlink(missing_ok=True)
    for step in STEPS:
        args = [sys.executable, str(HERE / step)]
        if step in ("01_download.py", "03b_registers.py") and "--refresh" in sys.argv:
            args.append("--refresh")
        print(f"== {step}", flush=True)
        t = time.time()
        subprocess.run(args, check=True)
        print(f"   {step} done in {time.time() - t:.0f}s", flush=True)


if __name__ == "__main__":
    main()
