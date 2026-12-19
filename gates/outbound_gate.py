#!/usr/bin/env python3
"""Verification gate for the Outbound Research Secondmate. Exit 0 = pass. Prints one line per check."""
import csv
import json
import os
import sys

csv.field_size_limit(10 * 1024 * 1024)


def count_rows(path):
    with open(path, newline="", encoding="utf-8") as fh:
        r = csv.reader(fh)
        header = next(r, None)
        rows = list(r)
    return header, rows


def main(run_dir):
    fails = []

    def check(ok, msg):
        print(("PASS " if ok else "FAIL ") + msg)
        if not ok:
            fails.append(msg)

    inputs = [f for f in sorted(os.listdir(os.path.join(run_dir, "in")))
              if f.endswith(".csv") and not f.startswith("._")]
    man_path = os.path.join(run_dir, "out", "manifest.json")
    check(os.path.isfile(man_path), "out/manifest.json exists")
    if fails:
        return 1
    try:
        man = json.load(open(man_path, encoding="utf-8"))
    except ValueError as e:
        check(False, f"manifest.json parses ({e})")
        return 1
    check(isinstance(man.get("input_rows"), int), "manifest.input_rows is an integer")
    outputs = man.get("outputs")
    check(isinstance(outputs, dict) and len(outputs) > 0, "manifest.outputs is a non-empty map")
    if fails:
        return 1

    in_ids, in_rows = None, None
    if inputs:
        header, rows = count_rows(os.path.join(run_dir, "in", inputs[0]))
        in_rows = len(rows)
        check(man["input_rows"] == in_rows, f"input_rows {man['input_rows']} == real input rows {in_rows}")
        if header and "id" in header:
            idx = header.index("id")
            in_ids = {r[idx] for r in rows if len(r) > idx}

    for name, claimed in outputs.items():
        path = os.path.realpath(os.path.join(run_dir, "out", name))
        if not path.startswith(os.path.realpath(os.path.join(run_dir, "out")) + os.sep):
            check(False, f"{name}: output path stays inside out/")
            continue
        if not os.path.isfile(path):
            check(False, f"{name}: file exists")
            continue
        if not name.endswith(".csv"):
            check(True, f"{name}: non-CSV output present")
            continue
        try:
            header, rows = count_rows(path)
        except (csv.Error, UnicodeDecodeError) as e:
            check(False, f"{name}: parses as CSV ({e})")
            continue
        check(bool(header), f"{name}: has a header")
        check(claimed == len(rows), f"{name}: manifest claims {claimed}, file has {len(rows)} rows")
        if in_rows is not None:
            check(len(rows) <= in_rows, f"{name}: {len(rows)} rows <= {in_rows} input rows")
        if in_ids is not None and header and "id" in header:
            idx = header.index("id")
            bad = [r[idx] for r in rows if len(r) > idx and r[idx] not in in_ids]
            check(not bad, f"{name}: all ids exist in input ({len(bad)} invented)")
    print("GATE " + ("PASS" if not fails else f"FAIL ({len(fails)} checks)"))
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
