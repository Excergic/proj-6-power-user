"""Paths and the ordered CLI fallback chain. Everything is overridable by environment variable."""
import json
import os
import shutil
from dataclasses import dataclass

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# State and run folders live outside the repo (and outside any folder with a CLAUDE.md that
# would leak into the agent's context). Default matches the spec: ~/fleet.
def fleet_home():
    return os.path.expanduser(os.environ.get("FLEET_HOME", "~/fleet"))


def state_db():
    return os.path.join(fleet_home(), "state.db")


def runs_dir():
    return os.path.join(fleet_home(), "runs")


def charters_dir():
    return os.environ.get("FLEET_CHARTERS_DIR", os.path.join(PROJECT_ROOT, "charters"))

STDOUT_CAP = 20480  # bytes; the hard ceiling for anything this wrapper prints

EXIT_OK, EXIT_FALLBACK, EXIT_QUEUED, EXIT_FAILED = 0, 10, 20, 30


@dataclass
class Step:
    name: str          # stable id used in fallback_log, e.g. "claude-primary"
    kind: str          # "claude" | "codex"
    account: str       # "primary" | "secondary" | "codex"
    model: str = ""    # "" means the CLI default
    config_dir: str = ""  # CLAUDE_CONFIG_DIR for a second Claude account
    binary: str = ""

    def unavailable_reason(self):
        if not self.binary:
            return f"{self.kind} CLI not found on PATH"
        if self.account == "secondary" and not (self.config_dir and os.path.isdir(self.config_dir)):
            return "no second Claude account configured (set FLEET_SECONDARY_CLAUDE_CONFIG_DIR)"
        return None


def codex_model():
    """FLEET_CODEX_MODEL, else the top listed model in codex's own models cache for this account.

    Found on this Mac: ~/.codex/config.toml pins a model the signed-in ChatGPT account does not
    offer, so a plain `codex exec` fails with "model is not supported". The cache is what the
    account actually serves.
    """
    if os.environ.get("FLEET_CODEX_MODEL"):
        return os.environ["FLEET_CODEX_MODEL"]
    path = os.path.join(os.path.expanduser(os.environ.get("CODEX_HOME", "~/.codex")), "models_cache.json")
    try:
        models = json.load(open(path)).get("models") or []
        listed = sorted((m for m in models if m.get("visibility") == "list" and m.get("slug")),
                        key=lambda m: m.get("priority", 1e9))
        return listed[0]["slug"] if listed else ""
    except (OSError, ValueError, AttributeError):
        return ""


def chain():
    claude = os.environ.get("FLEET_CLAUDE_BIN") or shutil.which("claude") or ""
    codex = os.environ.get("FLEET_CODEX_BIN") or shutil.which("codex") or ""
    return [
        Step("claude-primary", "claude", "primary", os.environ.get("FLEET_PRIMARY_MODEL", ""), binary=claude),
        Step("claude-secondary", "claude", "secondary", os.environ.get("FLEET_PRIMARY_MODEL", ""),
             config_dir=os.path.expanduser(os.environ.get("FLEET_SECONDARY_CLAUDE_CONFIG_DIR", "")), binary=claude),
        Step("claude-altmodel", "claude", "primary", os.environ.get("FLEET_ALT_MODEL", "sonnet"), binary=claude),
        Step("codex", "codex", "codex", codex_model() if codex else "", binary=codex),
    ]


def ensure_dirs():
    os.makedirs(runs_dir(), exist_ok=True)
    os.chmod(fleet_home(), 0o700)
