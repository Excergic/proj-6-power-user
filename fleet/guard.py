"""Lean-tool-returns guard: the only path by which the wrapper writes to stdout.

Anything bigger than the cap is spilled to a file and replaced by a pointer, and the final
byte count is asserted, so a caller (an agent, Grok Bot, a shell) never receives 20 KB or more.
"""
import json
import os
import sys

from .config import STDOUT_CAP


class StdoutCapExceeded(AssertionError):
    pass


def render(obj, spill_dir, cap=STDOUT_CAP):
    text = json.dumps(obj, indent=1, ensure_ascii=False) + "\n"
    data = text.encode("utf-8")
    if len(data) >= cap:
        os.makedirs(spill_dir, exist_ok=True)
        spill = os.path.join(spill_dir, "stdout_spill.json")
        with open(spill, "wb") as fh:
            fh.write(data)
        slim = {k: obj.get(k) for k in ("task_id", "status", "exit_code", "cli") if isinstance(obj, dict)}
        slim["note"] = f"output was {len(data):,} bytes, over the {cap:,} byte cap; full output in {spill}"
        data = (json.dumps(slim, indent=1) + "\n").encode("utf-8")
    if len(data) >= cap:  # cannot happen with the slim form; asserted so a regression fails loudly
        raise StdoutCapExceeded(f"stdout {len(data)} >= cap {cap}")
    return data


def emit(obj, spill_dir, cap=STDOUT_CAP):
    data = render(obj, spill_dir, cap)
    sys.stdout.buffer.write(data)
    sys.stdout.buffer.flush()
    return len(data)
