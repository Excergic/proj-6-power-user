#!/usr/bin/env bash
# BEFORE the fleet split: the same task run as one monolithic `claude -p` session, no charter,
# no lean-returns instructions, the raw CLI JSON returned to the caller. Measures tokens, wall time
# and the bytes the caller receives.
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
W="$HOME/fleet/baseline/$(date -u +%Y%m%dT%H%M%S)"
mkdir -p "$W/out"
cp "$ROOT/data/yc_companies_5000.csv" "$W/"
TASK="$(cat "$ROOT/verify/task_outbound.txt") The input CSV is yc_companies_5000.csv in the current folder."
cd "$W"
t0=$(python3 -c 'import time;print(time.time())')
claude -p "$TASK" --output-format json --max-turns 40 \
  --allowedTools "Read,Write,Edit,Glob,Grep,Bash(python3:*),Bash(head:*),Bash(wc:*),Bash(ls:*),Bash(cat:*)" \
  > "$W/stdout.json" 2> "$W/stderr.txt"
code=$?
t1=$(python3 -c 'import time;print(time.time())')
python3 - "$W" "$code" "$t0" "$t1" <<'PY'
import json, os, sys
w, code, t0, t1 = sys.argv[1], int(sys.argv[2]), float(sys.argv[3]), float(sys.argv[4])
r = json.load(open(os.path.join(w, "stdout.json")))
u = r.get("usage") or {}
out = {"mode": "monolithic_before", "dir": w, "exit_code": code, "is_error": r.get("is_error"),
       "wall_ms": int((t1 - t0) * 1000),
       "tokens_in": sum(int(u.get(k) or 0) for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")),
       "tokens_out": int(u.get("output_tokens") or 0), "num_turns": r.get("num_turns"),
       "cost_usd": r.get("total_cost_usd"), "stdout_bytes_to_caller": os.path.getsize(os.path.join(w, "stdout.json")),
       "outputs": sorted(os.listdir(os.path.join(w, "out")))}
print(json.dumps(out, indent=1))
PY
