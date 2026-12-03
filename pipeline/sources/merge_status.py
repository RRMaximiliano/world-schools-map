"""Merge registry_status lines from a worker report into registry_status.csv (newer check replaces older)."""
import csv
import sys
from pathlib import Path

P = Path(__file__).with_name("registry_status.csv")


def main(path: str) -> None:
    rows = list(csv.reader(open(P, encoding="utf-8")))
    head, body = rows[0], {r[0]: r for r in rows[1:]}
    new = list(csv.reader(open(path, encoding="utf-8")))
    assert new[0] == head, f"header differs: {new[0]}"
    for r in new[1:]:
        assert len(r) == len(head), r
        body[r[0]] = r
    with open(P, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(head)
        w.writerows(body[k] for k in sorted(body))
    print(f"{len(new) - 1} lines merged; {len(body)} countries recorded")


if __name__ == "__main__":
    main(sys.argv[1])
