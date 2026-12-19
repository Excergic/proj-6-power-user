# Checker report

Auditor: fresh adversarial Checker, 19 Dec 2026. Read-only on the repo and on `~/fleet`; no `claude`, `codex`,
`bin/fleet run|approve|drain` executed. Attacks ran in throwaway homes (`$TMPDIR/fh_*`, scratchpad `relayhome`)
with fake CLIs (`FLEET_CLAUDE_BIN`/`FLEET_CODEX_BIN` pointed at shell stubs or `/usr/bin/false`).

## Verdicts

1. **7/7 skills parse; validator fails loudly on broken front matter: PARTIAL.**
   - `bash verify/gate.sh` -> `{"parsed": 7, "errors": 0}` / `RESULT 1: PASS`. The 7 files are fine.
   - But the validator is a home-made YAML subset that accepts front matter a real YAML parser rejects:
     skill with `description: Use when: the user asks ...` -> `validate_skills.py sk --expect 1` printed
     `PARSE OK  colon-skill` / `validator rc=0`, while `yaml.safe_load` printed
     `YAML ERROR: ScannerError mapping values are not allowed here`. See finding 7.
2. **Forced primary failure -> fallback_log row, task completes: CONFIRMED.**
   - gate.sh: `forced fallback rows=1, succeeded with exit 10=1, real primary CLI exit code=1` / `RESULT 2: PASS`.
   - attempts row 1: `claude-primary ... exit_code 1 retryable FORCED FAILURE ... api_error_status=404`; row 2
     `claude-altmodel claude-sonnet-5-5 0 success`. Recorded stderr/stdout in run `raw/` match.
3. **5,000-row task prints < 20 KB, raw data on disk: CONFIRMED.**
   - gate.sh: `input rows (csv reader)=5000  stdout bytes (wc -c of captured stdout)=2654  stdout_bytes in db=2654`;
     `out/shortlist.csv` is 83,033 bytes on disk; `GATE PASS`.
   - `verify/reference_outbound.py` reproduces every README shortlist number (586/586 x5, codex v1 820 kept,
     234 extra). Every wall/token/byte figure in the README table matches `state.db` and `verify/out/*.meta`.
4. **Secret grep 0 matches; no secrets in repo, evidence or history; relay never logs the token: CONFIRMED.**
   - gate.sh: `matches=0`, `secret scan: 0 matches` (x3). `secret_scan.sh --shaped-only . ~/fleet/runs` -> `0 matches`.
   - `git log -p --all` shaped grep: only 3 hits, all the `SHAPED=` pattern definition itself.
   - Live relay with a throwaway token: `grep -rlF "$FLEET_TOKEN" relay.err relay.out $FLEET_HOME` -> `grep rc=1`.
5. **Relay rejects bad tokens, no self-approve, no traversal, parks write actions: PARTIAL.**
   - Live on 127.0.0.1:18787: no token `HTTP 401`, wrong token `HTTP 401`, GET without token `HTTP 401`;
     `../../../etc/passwd` `HTTP 422`; input `../state.db` `HTTP 422`; symlinked `inbox/link.csv -> /etc/hosts`
     `HTTP 422`; body `"status":"pending","approval":"not_required"` on lead-magnet still `awaiting_approval`.
   - Write-action parking is bypassed by ordinary English (finding 2):
     task `"...then sends emails and DMs to each and posting results to our CRM"` on outbound ->
     `{"task_id": "t_20261219T064153_3ccf21fa", "status": "pending"} HTTP 202` (dispatched, no approval).
   - The bot cannot approve via HTTP, but a dispatched Secondmate can flip `state.db` itself (finding 3).

## Findings

1. **high: the outbound gate passes with no real output, invented rows, or a decoy input.**
   `gates/outbound_gate.py:27-76`. Only files named in the manifest are checked; non-CSV outputs auto-pass
   (`:61-63`); the invented-id check runs only if the output has a lower-case `id` column (`:73`); the input is
   `sorted(in/*.csv)[0]` (`:27,46`) and only the staged file is SHA-pinned (`runner.py:284`), so a new
   `in/0decoy.csv` becomes "the input". Repro (fake claude, temp FLEET_HOME, `runner.run`):
   - manifest `{"input_rows":3,"outputs":{"notes.txt":0}}` -> `bypass EXIT 0 succeeded` (no shortlist at all).
   - `shortlist.csv` header `ID,name` with ids 999, 998 -> `invent EXIT 0 succeeded`.
   - write `in/0decoy.csv` + 1 fake row -> `decoy EXIT 0 succeeded`.
   Fix: require the charter's expected outputs (e.g. `shortlist.csv`) by name; fail on any CSV in `out/` not in the
   manifest; match the id column case-insensitively and fail if it is missing when the input has one; pin the
   input by recorded path + SHA (store the staged path in `tasks`) and fail if `in/` gains files.
2. **high: write-verb approval is trivially bypassed.** `fleet/charter.py:13-15` uses `\b(send|email|post|dm|...)\b`,
   so `sends`, `emails`, `emailing`, `DMs`, `posting`, `posted`, `publishing`, `uploads`, `tweets`, `messages`
   all miss. Live repro above (HTTP 202 `pending`, then a real worker was spawned). Also any synonym ("reach out",
   "ping", "notify", "write to the CRM") or a non-English task. Fix: match stems (`send\w*|e-?mail\w*|post\w*|dms?\b|...`)
   at minimum, and better, invert it: relay tasks require approval unless the charter is declared read-only AND
   the charter's tool list cannot write outward (see 3).
3. **high: charter scope and "approval only via local fleet approve" are prompt-level only.**
   `charters/outbound.md:17` allows `Bash(python3:*)` (plus `Write`, `Edit`, `WebFetch`), and the claude steps run
   with no sandbox and cwd `~/fleet/runs/<id>` (`runner.py:253`). `python3 -c ...` can do everything the
   `disallowed_tools` list (`curl`, `rm`, `git`) pretends to block: HTTP POSTs, writes outside the run folder,
   editing `../../state.db` to move `awaiting_approval` tasks to `queued` (a later `fleet drain` runs them, so a
   relay-triggered, non-approval outbound task can approve a parked lead-magnet task), editing the repo gate,
   or reading the keychain token (`security find-generic-password` needs no prompt for items it created).
   Prompt-injection from the up to 25 allowed WebFetch pages is the realistic trigger. Not executed (would need
   the real `claude`). Fix: run the claude steps under a sandbox (Claude Code sandbox settings / `sandbox-exec`
   profile limiting writes to the run dir and network), keep `state.db` and the repo outside writable paths, and
   do not grant `Bash(python3:*)` to a charter that is dispatched without approval. Codex already uses
   `-s workspace-write -C run_dir`, but it loads the user's MCP servers (`attio` CRM in its stderr:
   `MCP server unavailable server_name="attio"`), so a CRM write tool can reach a Secondmate whose charter
   forbids CRM writes; pass `-c mcp_servers={}` or equivalent.
4. **medium: tasks are stranded in `running` forever; two stranded tasks make the relay answer 429 forever.**
   `runner.run` has no try/finally. Any exception after `update_task(status="running")` (`runner.py:227`) leaves
   the row in `running`: e.g. the agent deletes its staged input -> `_sha256(staged)` raises (`:284`). Repro:
   `delinput EXCEPTION FileNotFoundError ... in/input.csv` / `delinput DB status: running`. Same for gate timeout
   (`subprocess.run(..., timeout=300)` raises `TimeoutExpired`, `:174`), a Popen error, Ctrl-C, or the worker being
   killed. Nothing reaps them (`drain` only takes `queued`, `cli.py:90`), and the relay counts `running` +
   `pending` against `FLEET_MAX_RUNNING=2` (`relay.py:136-138`), so the relay rejects every task after two
   strandings. Fix: wrap `run` in try/except that finishes the task as `failed`/`queued`; store a worker PID +
   heartbeat and have `drain` requeue `running` rows whose PID is dead or older than `timeout_s`.
5. **medium: fallback re-runs on a dirty `out/`, so the gate can bless the previous attempt's partial output.**
   `runner.py:178-196, 241-293`: `out/` is never cleared between attempts or on drain. Repro: fake primary writes a
   1-row shortlist + consistent manifest then returns `api_error_status 429`; fake codex writes nothing and exits 0
   -> `partial429 EXIT 10 succeeded codex`, gate PASS on the primary's half-finished files. This is exactly the
   spec's "rate-limited mid-task" case. Fix: move `out/` to `raw/attemptN_out/` before each new attempt (or run
   each attempt in its own `out/`), and have the gate check that outputs are newer than the attempt start.
6. **medium: a stalled or rate-limit-retrying primary never falls back.** `runner.py:91-92` and `:141-142` map a
   timeout to FATAL -> exit 30 with no fallback row. Claude CLI retries 429/529 internally with backoff, so a
   long throttle surfaces as a 1,200 s timeout (`charters/outbound.md:6`), not as a 429 result: the task dies
   instead of hopping. `tests/test_fleet.py:109` (`test_timeout_is_fatal`) locks the behaviour in. Fix: treat a
   timeout whose stderr/partial stream shows retry/rate-limit text as RETRYABLE (with a clean `out/`, see 5), or
   give the primary a shorter budget than the task timeout.
7. **medium: the skill validator does not detect YAML that Claude Code's parser may reject.**
   `fleet/frontmatter.py:14-69` accepts `key: value: more`, `key: text # comment` (keeps the `#`), and unquoted
   values YAML treats specially. Repro in verdict 1. `verify/gate.sh:17` and the tests rely only on this
   validator; only `install_skills.sh` step 6 (CLI init listing) would catch a dropped skill. Fix: parse with a real
   YAML parser (PyYAML is installed here) or reject `: ` and ` #` inside unquoted scalars; keep the CLI listing
   check in gate.sh check 1.
8. **medium: false-positive retry on ordinary task words.** `runner.py:27-32,121-125` matches `quota`,
   `authentication`, `unauthorized`, `429` against the agent's own `result` text. Repro: `_parse_claude` on
   `subtype=error_max_turns, result="...scoring reps by quota attainment"` -> `('retryable', ...)`; same without
   "quota" -> `('fatal', ...)`. In GTM data "quota" is common, so a genuine task failure is re-run on Sonnet
   and Codex (cost, plus finding 5). Fix: only consult `RETRYABLE_TEXT` on stderr and on results whose
   `api_error_status` is set or `subtype` is not an `error_max_turns`/`error_during_execution` task error.
9. **low: exit codes after drain hide the fallback.** `cmd_drain` always returns 0 (`cli.py:95`) even if a drained
   task fails (30) or re-queues (20). A drained task's row is overwritten to `exit_code 0` (`runner.py:231`,
   `fell_back` resets per call) although its `fallback_log` has 4 rows (e.g. `t_20261219T063203_ee6556ca`: DB now
   `succeeded 0, wall_ms 75411, tokens 270133` but `stdout_bytes 1633` is the queued run's figure: one row mixing
   two runs). Fix: return max per-task code from drain; set `fell_back=True` when `fallback_log` already has rows;
   keep per-run history in `attempts` rather than overwriting task totals.
10. **low: README queue row is a different charter.** The table under "Input: data/yc_companies_5000.csv" lists
    "Every step forced to fail ... 1,633 ... queued, then drained" but that run (`queue_path.stdout.json`,
    `t_20261219T063203_ee6556ca`) is the lead-magnet charter, not the 5,000-row task. The other queued task that
    night (`t_20261219T063203_90b03ed7`, outbound) queued because codex genuinely failed on `gpt-6.1-sol` (not
    forced); it is not mentioned. Also `attempts.model` records `default`/`sonnet` for forced attempts that were
    actually sent `fleet-forced-failure` (`runner.py:272`). Fix: relabel the row; log the real model argument.
11. **low: lead-magnet gate misses outward loads.** `gates/lead_magnet_gate.py:32-36` checks only `src`/`href` on 7
    tags. Inline JS (`fetch('https://..')`, `new Image().src=`), CSS `@import url(https://..)` / `url(https://..)`,
    `<object data>`, `<embed src>`, `<meta http-equiv=refresh>` all pass, though the charter forbids trackers.
    Fix: reject any `https?://` or `//host` URL outside `<a href>` anywhere in the file.
12. **low: relay robustness.** Busy check and insert are not atomic (`relay.py:136-146`, two concurrent POSTs can
    exceed the limit); `ThreadingHTTPServer` with no socket timeout lets any unauthenticated client hold a thread
    open forever by sending nothing (matters once tunnelled, as the README suggests); a worker that fails to
    spawn leaves the task `pending` forever (`relay.py:146-147`); `Authorization: bearer ...` (lower-case scheme,
    valid per RFC 7235) is rejected. Fix: do the count+insert in one `BEGIN IMMEDIATE`; set `Handler.timeout = 15`;
    mark the task failed if `Popen` raises; compare the scheme case-insensitively.
13. **low: commit hook is not active in a fresh clone.** `core.hooksPath=.githooks` is local git config only;
    `install_skills.sh` does not set it. The hook's redaction (`.githooks/pre-commit:13`) prints the first 12 chars
    of the matching line, which can include part of a key. Fix: set `git config core.hooksPath .githooks` in the
    installer; print only file:line.

## Not checked

- Real `claude`/`codex` behaviour under the attacks in findings 3, 5, 6 (forbidden to run them): whether
  `Bash(python3:*)` lets `python3 -c` POST or edit `state.db` without a prompt, whether `--allowedTools Write`
  permits paths outside cwd, how long Claude CLI backs off on 429 before failing, and whether codex auto-runs MCP
  tools under `approval_policy="never"`.
- Whether Claude Code itself drops a skill with the YAML in finding 7 (it may have a lenient fallback).
- `install_skills.sh` steps 5-6 (they run `claude`). The installed skills do appear in this session's skill list.
- The README's "138 installed skills" figure: `~/.claude/skills` holds 60 folders; the rest may be plugin skills,
  which I did not count.
- `codex exec` flags (`--ephemeral`, `-c approval_policy`) beyond what the recorded runs show: they were accepted,
  but the forced codex run's stderr still says "This thread is configured to ask a human for approval".
- Shareable artifact for gate point 5: none found in the repo (no URL or walkthrough); that is outside this audit.
