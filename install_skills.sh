#!/usr/bin/env bash
# Install the 7 power-user skills into ~/.claude/skills and prove the real CLI loads them.
#   1. validate front matter of every source skill (fail loudly, copy nothing on error)
#   2. copy the folders (skipping macOS AppleDouble ._* files)
#   3. validate the installed copies
#   4. `claude --version` and the CLI's own skill listing (stream-json init event)
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SRC="$ROOT/skills"
DEST="${CLAUDE_SKILLS_DIR:-$HOME/.claude/skills}"
SKILLS="fleet-dispatch lean-returns charter-guard verify-gate secret-hygiene csv-at-scale lead-magnet-build"
ONLY="$(echo $SKILLS | tr ' ' ',')"

echo "== 0. activate the repo's pre-commit secret hook (hooksPath is per-clone config)"
git -C "$ROOT" config core.hooksPath .githooks && echo "core.hooksPath=$(git -C "$ROOT" config core.hooksPath)"

echo "== 1. validate source skills"
python3 "$ROOT/scripts/validate_skills.py" "$SRC" --expect 7 --only "$ONLY"

echo "== 2. secret scan of source skills"
"$ROOT/scripts/secret_scan.sh" "$SRC"

echo "== 3. install into $DEST"
mkdir -p "$DEST"
for s in $SKILLS; do
  rm -rf "${DEST:?}/$s.tmp"
  rsync -a --exclude '._*' --exclude '.DS_Store' "$SRC/$s/" "$DEST/$s.tmp/"
  rm -rf "${DEST:?}/$s" && mv "$DEST/$s.tmp" "$DEST/$s"
  echo "installed $DEST/$s"
done

echo "== 4. validate installed skills"
python3 "$ROOT/scripts/validate_skills.py" "$DEST" --expect 7 --only "$ONLY"

echo "== 5. claude --version"
claude --version

echo "== 6. skill listing from the CLI's own init event"
python3 - "$SKILLS" <<'PY'
import json, os, signal, subprocess, sys
want = sys.argv[1].split()
# Read only the init event, then stop the CLI before it sends any request to the API.
p = subprocess.Popen(["claude", "-p", "ok", "--output-format", "stream-json", "--verbose", "--max-turns", "1"],
                     stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, start_new_session=True,
                     cwd=os.path.expanduser("~"))
skills = None
for line in p.stdout:
    try:
        ev = json.loads(line)
    except ValueError:
        continue
    if ev.get("type") == "system" and ev.get("subtype") == "init":
        skills = ev.get("skills") or []
        break
os.killpg(p.pid, signal.SIGTERM)
p.wait()
if skills is None:
    print("FAIL: no init event from claude"); sys.exit(1)
missing = [s for s in want if s not in skills]
for s in want:
    print(f"{'LOADED ' if s in skills else 'MISSING'} {s}")
print(json.dumps({"cli_skills_total": len(skills), "ours_loaded": len(want) - len(missing), "ours_expected": len(want)}))
sys.exit(1 if missing else 0)
PY
echo "== install OK: 7/7 skills validated and loaded by the CLI"
