#!/usr/bin/env python3
"""Validate SKILL.md front matter. Fails loudly (exit 1) on the first class of error.

Usage: validate_skills.py <skills_dir> [--expect N] [--only name1,name2,...]
Rules: front matter opens and closes with '---'; `name` and `description` present;
name is lowercase letters, digits and hyphens, at most 64 chars, equal to the folder name;
description is 1..1024 chars; no angle brackets in either. AppleDouble `._*` entries are skipped.
"""
import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from fleet.frontmatter import FrontMatterError, split  # noqa: E402

NAME_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


def validate_one(folder):
    path = os.path.join(folder, "SKILL.md")
    errs = []
    if not os.path.isfile(path):
        return None, [f"{path}: SKILL.md missing"]
    try:
        meta, body = split(open(path, encoding="utf-8").read())
    except (FrontMatterError, UnicodeDecodeError) as e:
        return None, [f"{path}: {e}"]
    # Cross-check with a real YAML parser when one is installed: Claude Code parses front matter as
    # YAML, so text our strict subset accepts but YAML rejects (e.g. an unquoted ": ") must fail.
    try:
        import yaml
    except ImportError:
        yaml = None
    if yaml is not None:
        text = open(path, encoding="utf-8").read().lstrip("\ufeff")
        block = text.split("\n---", 1)[0][3:] if text.startswith("---") else ""
        try:
            ymeta = yaml.safe_load(block) or {}
            if not isinstance(ymeta, dict):
                errs.append(f"{path}: YAML front matter is not a mapping")
            elif ymeta.get("name") != meta.get("name") or ymeta.get("description") != meta.get("description"):
                errs.append(f"{path}: YAML parser reads name/description differently from the strict parser")
        except yaml.YAMLError as e:
            errs.append(f"{path}: YAML parser rejects front matter: {str(e).splitlines()[0]}")
    name, desc = meta.get("name"), meta.get("description")
    if not isinstance(name, str) or not name:
        errs.append(f"{path}: missing 'name'")
    elif not NAME_RE.match(name) or len(name) > 64:
        errs.append(f"{path}: name {name!r} must be lowercase-hyphenated, <= 64 chars")
    elif name != os.path.basename(folder):
        errs.append(f"{path}: name {name!r} != folder {os.path.basename(folder)!r}")
    if not isinstance(desc, str) or not desc.strip():
        errs.append(f"{path}: missing 'description'")
    elif len(desc) > 1024:
        errs.append(f"{path}: description is {len(desc)} chars (> 1024)")
    for k, v in (("name", name), ("description", desc)):
        if isinstance(v, str) and re.search(r"[<>]", v):
            errs.append(f"{path}: {k} contains angle brackets")
    if len(body.strip()) < 200:
        errs.append(f"{path}: body is under 200 chars; a skill needs real instructions")
    return {"name": name, "description_chars": len(desc or ""), "body_chars": len(body)}, errs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("skills_dir")
    ap.add_argument("--expect", type=int)
    ap.add_argument("--only")
    a = ap.parse_args()
    only = set(a.only.split(",")) if a.only else None
    folders = sorted(os.path.join(a.skills_dir, d) for d in os.listdir(a.skills_dir)
                     if not d.startswith((".", "_")) and os.path.isdir(os.path.join(a.skills_dir, d))
                     and (only is None or d in only))
    ok, all_errs = [], []
    for f in folders:
        info, errs = validate_one(f)
        all_errs += errs
        if not errs:
            ok.append(info)
            print(f"PARSE OK  {info['name']:<20} description={info['description_chars']} chars body={info['body_chars']} chars")
    for e in all_errs:
        print(f"PARSE ERR {e}", file=sys.stderr)
    if only:
        for name in sorted(only - {os.path.basename(f) for f in folders}):
            all_errs.append(f"{name}: folder not found")
            print(f"PARSE ERR {name}: folder not found in {a.skills_dir}", file=sys.stderr)
    print(json.dumps({"parsed": len(ok), "errors": len(all_errs)}))
    if all_errs or (a.expect is not None and len(ok) != a.expect):
        print(f"FAIL: {len(ok)} parsed, expected {a.expect}, {len(all_errs)} errors", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
