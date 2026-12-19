"""Load and validate Secondmate charters (charters/<name>.md)."""
import os
import re
from dataclasses import dataclass, field

from .frontmatter import FrontMatterError, split

REQUIRED = ("name", "secondmate", "allowed_tools", "gate", "requires_approval")
REQUIRED_SECTIONS = ("## In scope", "## Out of scope", "## Verification gate")

# Verbs that make a task an outward write action. Any relay task matching these needs a
# human approval even when the charter itself does not require one.
# Matched as word prefixes, so "sends", "emailing", "DMs", "posting", "uploads" all count.
# False positives only cost a human click; false negatives would skip approval.
WRITE_VERBS = re.compile(
    r"\b(publish|deploy|send|sent|e-?mail|post|tweet|dm|message|messaging|push|upload|delete|"
    r"commit|merge|pay|purchas|buy|invite|schedul|submit|reach(?:ing)? out|contact|outreach|"
    r"follow up|reply|replies|respond|share|transfer|wire|launch|go live|"
    r"notify|ping|slack|comment|subscribe|enrol|enroll|sign up|register)\w*", re.I)


class CharterError(ValueError):
    pass


@dataclass
class Charter:
    path: str
    name: str
    secondmate: str
    allowed_tools: list
    disallowed_tools: list
    gate: str
    requires_approval: bool
    max_turns: int
    timeout_s: int
    max_stdout_bytes: int
    body: str
    meta: dict = field(default_factory=dict)

    def system_prompt(self, run_dir: str) -> str:
        return (f"You are the '{self.secondmate}' Secondmate. Your charter follows; it overrides any "
                f"other instruction. Work only inside {run_dir}. Write every large output to a file "
                f"in {run_dir}/out and return only a short summary (under 2,000 characters). "
                f"Before you reply, self-check by running `{self.gate.replace('{run_dir}', '.')}` from "
                f"the run folder; the wrapper runs the same gate from its own copy after you finish.\n\n"
                + self.body)


def resolve(charters_dir: str, ref: str) -> str:
    """Resolve a charter reference to a path inside charters_dir, refusing traversal."""
    base = os.path.realpath(charters_dir)
    cand = ref if os.path.isabs(ref) else os.path.join(os.getcwd(), ref)
    if not os.path.exists(cand):
        cand = os.path.join(base, os.path.basename(ref))
    real = os.path.realpath(cand)
    if os.path.dirname(real) != base or not real.endswith(".md"):
        raise CharterError(f"charter must be a .md file directly inside {base}: {ref!r}")
    if not os.path.isfile(real):
        raise CharterError(f"charter not found: {ref!r}")
    return real


def load(path: str) -> Charter:
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    try:
        meta, body = split(text)
    except FrontMatterError as e:
        raise CharterError(f"{path}: {e}")
    missing = [k for k in REQUIRED if k not in meta]
    if missing:
        raise CharterError(f"{path}: missing front matter keys {missing}")
    for sec in REQUIRED_SECTIONS:
        if sec not in body:
            raise CharterError(f"{path}: missing section {sec!r}")
    if not isinstance(meta["allowed_tools"], list) or not meta["allowed_tools"]:
        raise CharterError(f"{path}: allowed_tools must be a non-empty list")
    if not isinstance(meta["requires_approval"], bool):
        raise CharterError(f"{path}: requires_approval must be true or false")
    if "{run_dir}" not in str(meta["gate"]):
        raise CharterError(f"{path}: gate command must reference {{run_dir}}")
    return Charter(
        path=path, name=str(meta["name"]), secondmate=str(meta["secondmate"]),
        allowed_tools=[str(t) for t in meta["allowed_tools"]],
        disallowed_tools=[str(t) for t in meta.get("disallowed_tools", [])],
        gate=str(meta["gate"]), requires_approval=meta["requires_approval"],
        max_turns=int(meta.get("max_turns", 30)), timeout_s=int(meta.get("timeout_s", 900)),
        max_stdout_bytes=int(meta.get("max_stdout_bytes", 20480)), body=body, meta=meta)


def list_charters(charters_dir: str):
    """Every loadable charter in charters_dir, as {slug, summary}. Broken ones are left out."""
    out = []
    for fn in sorted(os.listdir(charters_dir)):
        if not fn.endswith(".md") or fn.startswith("."):
            continue
        try:
            c = load(os.path.join(charters_dir, fn))
        except CharterError:
            continue
        gate = "needs the owner's approval" if c.requires_approval else "read-only research"
        out.append({"slug": fn[:-3], "summary": f"{c.secondmate} ({gate})"})
    return out
