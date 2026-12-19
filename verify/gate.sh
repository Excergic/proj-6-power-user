#!/usr/bin/env bash
# Proof-of-greatness gate. Every check reads a primary source (files on disk, the real CLI,
# ~/fleet/state.db) and prints the raw evidence. Exit 0 only if checks 1-4 pass.
# Check 5 (independent checker + shareable artifact) is reported from verify/out/checker_report.md.
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DB="${FLEET_HOME:-$HOME/fleet}/state.db"
SK="$HOME/.claude/skills"
OURS="fleet-dispatch lean-returns charter-guard verify-gate secret-hygiene csv-at-scale lead-magnet-build"
RUN_OUT="$ROOT/verify/out/forced_fail_run.stdout.json"
fail=0
pass() { echo "RESULT $1: PASS"; }
bad()  { echo "RESULT $1: FAIL - $2"; fail=1; }

echo "================ 1. 7 of 7 SKILL.md present and parse (installed copies)"
for s in $OURS; do ls -l "$SK/$s/SKILL.md" | awk "{\$3=\"\"; print}"; done
if python3 "$ROOT/scripts/validate_skills.py" "$SK" --expect 7 --only "$(echo $OURS | tr ' ' ',')"; then pass 1; else bad 1 "validator"; fi

echo; echo "================ 2. forced primary failure -> fallback_log row, task completes"
TID="$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["task_id"])' "$RUN_OUT")"
echo "task_id=$TID"
sqlite3 -header -column "$DB" "SELECT task_id, cli, account, status, exit_code, stdout_bytes, wall_ms, tokens_in, tokens_out FROM tasks WHERE task_id='$TID';"
sqlite3 -header -column "$DB" "SELECT n, cli, model, exit_code, outcome, substr(reason,1,110) AS reason FROM attempts WHERE task_id='$TID' ORDER BY n;"
sqlite3 -header -column "$DB" "SELECT ts, from_cli, to_cli, substr(reason,1,110) AS reason FROM fallback_log WHERE task_id='$TID' ORDER BY rowid;"
forced_rows=$(sqlite3 "$DB" "SELECT COUNT(*) FROM fallback_log WHERE task_id='$TID' AND from_cli='claude-primary' AND reason LIKE 'FORCED FAILURE%';")
done_ok=$(sqlite3 "$DB" "SELECT COUNT(*) FROM tasks WHERE task_id='$TID' AND status='succeeded' AND exit_code=10;")
primary_exit=$(sqlite3 "$DB" "SELECT exit_code FROM attempts WHERE task_id='$TID' AND cli='claude-primary';")
echo "forced fallback rows=$forced_rows, succeeded with exit 10=$done_ok, real primary CLI exit code=$primary_exit"
if [ "$forced_rows" -ge 1 ] && [ "$done_ok" = 1 ] && [ "$primary_exit" != 0 ]; then pass 2; else bad 2 "see rows above"; fi

echo; echo "================ 3. real 5,000-row CSV task: stdout < 20 KB, raw data on disk"
RUN_DIR=$(sqlite3 "$DB" "SELECT run_dir FROM tasks WHERE task_id='$TID';")
in_rows=$(python3 -c 'import csv,sys,glob;f=[p for p in glob.glob(sys.argv[1]+"/in/*.csv") if "/._" not in p][0];print(sum(1 for _ in csv.DictReader(open(f))))' "$RUN_DIR")
bytes=$(wc -c < "$RUN_OUT" | tr -d ' ')
db_bytes=$(sqlite3 "$DB" "SELECT stdout_bytes FROM tasks WHERE task_id='$TID';")
echo "input rows (csv reader)=$in_rows  stdout bytes (wc -c of captured stdout)=$bytes  stdout_bytes in db=$db_bytes  cap=20480"
echo "raw data on disk:"; ls -l "$RUN_DIR/out" | awk "{\$3=\"\"; print}" | grep -v ' \._'; du -sh "$RUN_DIR/raw"
echo "gate output:"; cat "$RUN_DIR/raw/gate.out"
if [ "$in_rows" = 5000 ] && [ "$bytes" -lt 20480 ] && grep -q '^GATE PASS' "$RUN_DIR/raw/gate.out"; then pass 3; else bad 3 "rows/bytes/gate"; fi

echo; echo "================ 4. secret grep (spec pattern, exactly as written)"
DIRS=""; for s in $OURS; do DIRS="$DIRS $SK/$s"; done
echo "\$ grep -rE 'sk-|xai-|Bearer [A-Za-z0-9]' <7 installed skills> $ROOT/charters"
hits=$(grep -rE --exclude='._*' 'sk-|xai-|Bearer [A-Za-z0-9]' $DIRS "$ROOT/charters" | wc -l | tr -d ' ')
grep -rnE --exclude='._*' 'sk-|xai-|Bearer [A-Za-z0-9]' $DIRS "$ROOT/charters"
echo "matches=$hits"
echo "key-shaped scan over skills, charters AND code:"
"$ROOT/scripts/secret_scan.sh" $DIRS "$ROOT/charters"; s1=$?
"$ROOT/scripts/secret_scan.sh" --shaped-only "$ROOT/fleet" "$ROOT/scripts" "$ROOT/gates" "$ROOT/tests" "$ROOT/verify" "$ROOT/README.md"; s2=$?
scan=$(( s1 + s2 ))
echo "whole ~/.claude/skills tree (53+ skills this project does not own), for the record:"
echo "  spec pattern lines: $(grep -rE --exclude='._*' 'sk-|xai-|Bearer [A-Za-z0-9]' "$SK" | wc -l | tr -d ' ') (words such as task-, mask-, desk-, and doc examples like 'Bearer at_test')"
"$ROOT/scripts/secret_scan.sh" --shaped-only "$SK" | tail -1
if [ "$hits" = 0 ] && [ "$scan" = 0 ]; then pass 4; else bad 4 "secret pattern matched"; fi

echo; echo "================ 5. independent checker + shareable artifact"
if [ -f "$ROOT/verify/out/checker_report.md" ]; then sed -n '1,25p' "$ROOT/verify/out/checker_report.md"; echo "..."; else echo "no checker report yet"; fi
[ -f "$ROOT/verify/out/fixes.md" ] && { echo "--- fixes for the checker's findings:"; cat "$ROOT/verify/out/fixes.md"; }
[ -f "$ROOT/verify/out/artifact_url.txt" ] && echo "shareable proof page: $(cat "$ROOT/verify/out/artifact_url.txt")"

echo; echo "================ test suite"
(cd "$ROOT" && python3 -W ignore -m unittest discover -s tests 2>&1 | tail -3)
exit $fail
