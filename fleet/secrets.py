"""Secrets come from the environment or the macOS login keychain. Never from a file in the repo."""
import os
import secrets as _secrets
import subprocess

SERVICE = "proj6-fleet"


def keychain_get(account: str):
    try:
        p = subprocess.run(["security", "find-generic-password", "-s", SERVICE, "-a", account, "-w"],
                           capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return p.stdout.strip() if p.returncode == 0 and p.stdout.strip() else None


def keychain_set(account: str, value: str):
    p = subprocess.run(["security", "add-generic-password", "-U", "-s", SERVICE, "-a", account, "-w", value],
                       capture_output=True, text=True, timeout=10)
    if p.returncode != 0:
        raise RuntimeError(f"keychain write failed: {p.stderr.strip()}")


def fleet_token():
    """FLEET_TOKEN from env (for tests/CI) or the keychain. Returns (token, source)."""
    tok = os.environ.get("FLEET_TOKEN")
    if tok:
        return tok, "env"
    tok = keychain_get("FLEET_TOKEN")
    return (tok, "keychain") if tok else (None, None)


def new_token() -> str:
    return _secrets.token_urlsafe(32)
