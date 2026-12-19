#!/usr/bin/env python3
"""Independent reference for the outbound task, written without looking at any agent's script.

Compares every agent-produced shortlist against this one. The location rule is the only
ambiguous part of the task; the reference reads it as "the company is in the US": the regions
field names the United States, or a location ends in USA / United States, or names a US state.
Usage: reference_outbound.py <input.csv> <run_dir_or_shortlist.csv>...
"""
import csv
import json
import os
import re
import sys

STATES = ("Alabama Alaska Arizona Arkansas California Colorado Connecticut Delaware Florida Georgia "
          "Hawaii Idaho Illinois Indiana Iowa Kansas Kentucky Louisiana Maine Maryland Massachusetts "
          "Michigan Minnesota Mississippi Missouri Montana Nebraska Nevada Ohio Oklahoma Oregon "
          "Pennsylvania Tennessee Texas Utah Vermont Virginia Washington Wisconsin Wyoming").split()
STATES += ["New Hampshire", "New Jersey", "New Mexico", "New York", "North Carolina", "North Dakota",
           "Rhode Island", "South Carolina", "South Dakota", "West Virginia"]
US_RE = re.compile(r"\bUSA\b|United States|\b(" + "|".join(STATES) + r")\b")


def is_us(row):
    if "United States" in row["regions"]:
        return True
    for loc in row["all_locations"].split(";"):
        loc = loc.strip()
        # a two-letter code alone is not enough ("Lagos, LA, Nigeria"); the country must be US
        if re.search(r"(,\s*USA|,\s*United States(?: of America)?)\s*$", loc) or \
                (US_RE.search(loc) and not re.search(r",\s*[A-Z][a-z]+(?: [A-Z][a-z]+)*\s*$", loc.replace("USA", ""))):
            return True
    return False


def domain(w):
    d = re.sub(r"^[a-z]+://", "", w.strip().lower())
    d = d.split("/")[0].split("?")[0]
    return d[4:] if d.startswith("www.") else d


def reference(path):
    rows = list(csv.DictReader(open(path, encoding="utf-8")))
    kept, seen = [], set()
    for r in rows:
        if r["status"] != "Active" or r["industry"] not in ("B2B", "Fintech"):
            continue
        try:
            ts = int(r["team_size"])
        except ValueError:
            continue
        if not 10 <= ts <= 200 or not is_us(r):
            continue
        d = domain(r["website"])
        if not d or d in seen:
            continue
        seen.add(d)
        kept.append(r["id"])
    return len(rows), set(kept)


def main():
    n, ref = reference(sys.argv[1])
    out = {"input_rows": n, "reference_kept": len(ref), "runs": []}
    for target in sys.argv[2:]:
        p = target if target.endswith(".csv") else os.path.join(target, "out", "shortlist.csv")
        got = {r["id"] for r in csv.DictReader(open(p, encoding="utf-8"))}
        out["runs"].append({"shortlist": p, "kept": len(got), "agree": len(got & ref),
                            "extra_vs_reference": len(got - ref), "missing_vs_reference": len(ref - got),
                            "match": got == ref})
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
