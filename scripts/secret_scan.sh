#!/usr/bin/env bash
# Secret scan. Runs two passes over the given paths and exits 1 on any hit.
#   pass 1: the spec's literal pattern, exactly as written
#   pass 2: key-shaped patterns (Anthropic, OpenAI, xAI, GitHub, AWS, Slack, bearer, private keys)
# The spec pattern is meant for skills and charters (prose). In code it matches ordinary
# identifiers such as `--task-id`, so code is scanned with --shaped-only.
# AppleDouble ._* files, .git and __pycache__ are skipped.
# Usage: secret_scan.sh [--shaped-only] <path>...
set -uo pipefail
SHAPED_ONLY=0
if [ "${1:-}" = "--shaped-only" ]; then SHAPED_ONLY=1; shift; fi
[ $# -gt 0 ] || { echo "usage: $0 [--shaped-only] <path>..." >&2; exit 2; }
SPEC='sk-|xai-|Bearer [A-Za-z0-9]'
SHAPED='sk-(ant-|proj-)?[A-Za-z0-9_-]{20,}|xai-[A-Za-z0-9]{20,}|gh[pousr]_[A-Za-z0-9]{30,}|AKIA[0-9A-Z]{16}|xox[baprs]-[A-Za-z0-9-]{10,}|Bearer [A-Za-z0-9._~+/-]{20,}|-----BEGIN [A-Z ]*PRIVATE KEY-----'
EXCL=(--exclude='._*' --exclude-dir=.git --exclude-dir=__pycache__)
hits=0
if [ $SHAPED_ONLY -eq 0 ]; then
  echo "pass 1 (spec):   grep -rE '$SPEC' $*"
  if grep -rnE "${EXCL[@]}" "$SPEC" "$@"; then hits=1; fi
fi
echo "pass 2 (shaped): grep -rE '<key-shaped patterns>' $*"
if grep -rnE "${EXCL[@]}" "$SHAPED" "$@"; then hits=1; fi
if [ $hits -eq 0 ]; then echo "secret scan: 0 matches"; else echo "secret scan: MATCHES FOUND" >&2; fi
exit $hits
