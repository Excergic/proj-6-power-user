"""Strict front matter parser shared by skills and charters.

Supports the subset we write: `key: scalar`, `key: [a, b]`, and block lists (`key:` then `  - item`).
Anything else raises FrontMatterError with a line number, so a broken file fails loudly
instead of being silently ignored.
"""
import re


class FrontMatterError(ValueError):
    pass


_KEY = re.compile(r"^([A-Za-z_][A-Za-z0-9_-]*):(?:\s+(.*))?$")


def _scalar(v: str):
    v = v.strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
        return v[1:-1]
    low = v.lower()
    if low in ("true", "yes"):
        return True
    if low in ("false", "no"):
        return False
    if re.fullmatch(r"-?\d+", v):
        return int(v)
    return v


def split(text: str):
    """Return (meta: dict, body: str). Raises FrontMatterError."""
    if text.startswith("\ufeff"):
        text = text[1:]
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        raise FrontMatterError("line 1: file must start with '---'")
    try:
        end = next(i for i in range(1, len(lines)) if lines[i].strip() == "---")
    except StopIteration:
        raise FrontMatterError("no closing '---' for front matter")
    meta, cur_list_key = {}, None
    for i in range(1, end):
        ln = lines[i]
        if not ln.strip() or ln.lstrip().startswith("#"):
            continue
        if ln.startswith((" ", "\t")):
            item = ln.strip()
            if cur_list_key is None or not item.startswith("- "):
                raise FrontMatterError(f"line {i + 1}: unexpected indented line: {ln!r}")
            meta[cur_list_key].append(_scalar(item[2:]))
            continue
        m = _KEY.match(ln)
        if not m:
            raise FrontMatterError(f"line {i + 1}: not a 'key: value' line: {ln!r}")
        key, val = m.group(1), m.group(2)
        if key in meta:
            raise FrontMatterError(f"line {i + 1}: duplicate key {key!r}")
        cur_list_key = None
        if val is None or val.strip() == "":
            meta[key] = []
            cur_list_key = key
        elif val.strip().startswith("["):
            inner = val.strip()
            if not inner.endswith("]"):
                raise FrontMatterError(f"line {i + 1}: unterminated list")
            meta[key] = [_scalar(x) for x in inner[1:-1].split(",") if x.strip()]
        else:
            meta[key] = _scalar(val)
    body = "\n".join(lines[end + 1:]).lstrip("\n")
    return meta, body
