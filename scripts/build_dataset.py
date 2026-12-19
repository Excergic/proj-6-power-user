#!/usr/bin/env python3
"""Build the real 5,000-row input CSV from the public YC company directory.

Source: https://yc-oss.github.io/api/companies/all.json (public, community-maintained
mirror of the Y Combinator company directory). Nothing here is synthetic: rows are taken
in source order, fields are copied as-is, lists are joined with "; ".

Usage: build_dataset.py <all.json> <out.csv> [rows=5000]
"""
import csv
import hashlib
import json
import sys

FIELDS = ["id", "name", "website", "batch", "status", "stage", "industry", "subindustry",
          "team_size", "all_locations", "regions", "isHiring", "one_liner", "tags"]


def main() -> int:
    src, out = sys.argv[1], sys.argv[2]
    n = int(sys.argv[3]) if len(sys.argv) > 3 else 5000
    with open(src, "rb") as fh:
        raw = fh.read()
    companies = json.loads(raw)
    if len(companies) < n:
        print(f"source has only {len(companies)} rows, need {n}", file=sys.stderr)
        return 1
    with open(out, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS)
        w.writeheader()
        for c in companies[:n]:
            row = {}
            for f in FIELDS:
                v = c.get(f)
                if isinstance(v, list):
                    v = "; ".join(str(x) for x in v)
                row[f] = "" if v is None else v
            w.writerow(row)
    print(json.dumps({"source_rows": len(companies), "written_rows": n,
                      "source_sha256": hashlib.sha256(raw).hexdigest(), "out": out}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
