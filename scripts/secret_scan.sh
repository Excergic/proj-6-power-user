#!/usr/bin/env bash
# Secret scan. Runs two passes over the given paths and exits 1 on any hit.
#   pass 1: the spec's literal pattern, exactly as written
#   pass 2: key-shaped patterns (Anthropic, OpenAI, xAI, GitHub, AWS, Slack, bearer, private keys)
# AppleDouble ._* files and .git are skipped. Usage: secret_scan.sh <path>...
set -uo pipefail
[ $# -gt 0 ] || { echo "usage: $0 <path>..." >&2; exit 2; }
SPEC='sk-|xai-|Bearer [A-Za-z0-9]'
SHAPED='sk-(ant-|proj-)?[A-Za-z0-9_-]{20,}|xai-[A-Za-z0-9]{20,}|gh[pousr]_[A-Za-z0-9]{30,}|AKIA[0-9A-Z]{16}|xox[baprs]-[A-Za-z0-9-]{10,}|Bearer [A-Za-z0-9._~+/-]{20,}|-----BEGIN [A-Z ]*PRIVATE KEY-----'
EXCL=(--exclude='._*' --exclude-dir=.git)
hits=0
echo "pass 1 (spec):   grep -rE '$SPEC' $*"
if grep -rnE "${EXCL[@]}" "$SPEC" "$@"; then hits=1; fi
echo "pass 2 (shaped): grep -rE '<key-shaped patterns>' $*"
if grep -rnE "${EXCL[@]}" "$SHAPED" "$@"; then hits=1; fi
if [ $hits -eq 0 ]; then echo "secret scan: 0 matches"; else echo "secret scan: MATCHES FOUND" >&2; fi
exit $hits
