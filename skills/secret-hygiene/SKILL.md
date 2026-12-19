---
name: secret-hygiene
description: Keep API keys, tokens and passwords out of skills, charters, prompts, logs and commits; read them only from the macOS keychain or an env file outside the repo. Use when wiring any credential, writing config, adding a webhook, or before a commit.
---
# Secret hygiene

## Where secrets live
- macOS login keychain: `security find-generic-password -s proj6-fleet -a FLEET_TOKEN -w`
- Or an env file outside every repo (for example `~/.config/fleet/env`, mode 600), loaded at runtime.
- Never in a skill, a charter, a prompt, a README example, a test fixture or a log line.

## Rules
1. Reference a secret by its variable name only, for example `$FLEET_TOKEN`.
2. Never print a secret to stdout. Print where it came from ("keychain"), not what it is.
3. Logs record request paths and status codes, never request headers.
4. Compare tokens with a constant-time compare.
5. Before every commit, the pre-commit hook scans staged files for key-shaped strings and blocks the commit.
6. If a secret leaks: rotate it first (`fleet token init --rotate`), then clean history.

## Scan by hand
```bash
scripts/secret_scan.sh ~/.claude/skills charters
```
Exit 0 means no key-shaped strings were found.
