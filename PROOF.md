# Proof

Everything below was produced by real runs of the Claude Code CLI on a 5,000-row CSV of public Y Combinator companies. Raw outputs are in [`verify/out/`](verify/out/); the gate script is [`verify/gate.sh`](verify/gate.sh). Data tables are generated from [`verify/proof_page/`](verify/proof_page/).

## The 5-point gate

| # | Check | Result | Evidence |
|---|---|---|---|
| 1 | 7 of 7 SKILL.md parse with name and description | **PASS** | 7/7 installed SKILL.md parse (strict parser + YAML cross-check); 7/7 listed in the CLI init event |
| 2 | Forced primary failure writes a fallback_log row and the task completes | **PASS** | forced fallback rows=1, succeeded with exit 10=1, real primary CLI exit code=1 |
| 3 | 5,000-row CSV task: stdout under 20 KB, raw data on disk | **PASS** | input rows (csv reader)=5000  stdout bytes (wc -c of captured stdout)=2731  stdout_bytes in db=2731  cap=20480 |
| 4 | Secret grep returns 0 matches | **PASS** | spec grep over 7 skills + 2 charters: matches=0; key-shaped scan over code: 0 |
| 5 | Independent adversarial checker + shareable proof | **PASS** | Fresh checker: claims 2,3,4 confirmed, 1 and 5 partial, 13 findings; all fixed or documented; 33 tests pass |

## Every real run

"Wrong rows" counts company ids that differ from an independent reference script ([`verify/reference_outbound.py`](verify/reference_outbound.py)). Codex rows are from before Codex was removed; the fleet is now Claude Code only.

| Run | Finished on | Exit | Fallback rows | Wall (s) | Tokens in | Bytes returned | Shortlist | Wrong rows |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| Before: one monolithic claude -p | claude | 0 | 0 | 65.0 | 475,863 | 5,534 | 586 | 0 |
| Forced primary failure | claude | 10 | 2 | 39.3 | 327,521 | 2,654 | 586 | 0 |
| Lead magnet via relay, approved | claude | 0 | 0 | 71.8 | 268,851 | 2,388 | n/a | n/a |
| Relay task with "email them", rejected | n/a | n/a | 0 | n/a | n/a | n/a | n/a | n/a |
| Fleet run, primary | claude | 0 | 0 | 56.8 | 475,866 | 2,568 | 586 | 0 |
| Lead magnet, all CLIs forced to fail, drained | claude | 0 | 4 | 75.4 | 270,133 | 1,633 | n/a | n/a |
| Codex model rejected, queued then drained | claude | 0 | 4 | 59.1 | 544,412 | 1,584 | 586 | 0 |
| Codex path, first (Codex, since removed) | codex | 10 | 3 | 60.0 | 79,757 | 1,919 | 820 | 234 |
| Codex path, after charter fix (Codex, since removed) | codex | 10 | 3 | 65.3 | 59,774 | 2,031 | 586 | 0 |
| Codex path, no user config (Codex, since removed) | codex | 10 | 3 | 58.7 | 79,719 | 1,823 | 611 | 25 |
| Sandbox blocked writes (before fix) | claude | 30 | 2 | 56.5 | 282,910 | 2,041 | n/a | n/a |
| Forced primary failure, sandboxed | claude | 10 | 2 | 33.7 | 227,193 | 2,731 | 586 | 0 |
| Codex path, high effort (Codex, since removed) | codex | 10 | 3 | 79.5 | 82,167 | 2,219 | 612 | 26 |
| Claude-only chain, both Claude steps forced to fail, queued then drained | claude | 10 | 3 | 98.2 | 337,515 | 3,263 | 586 | 0 |

## What the independent checker found, and the fix

| # | Finding | Fix | Covered by |
|---|---|---|---|
| 1 | Outbound gate passed a notes-only manifest, an `ID` column, a decoy input | gate needs at least 1 CSV, every CSV in out/ listed, id matched in any case, untraced CSVs only as aggregates of 50 rows or fewer, input passed by the wrapper (`FLEET_GATE_INPUT`) | 4 tests in `CheckerRegressions` |
| 2 | Write-verb regex missed sends/emails/DMs/posting | verbs matched as prefixes, more verbs (reach out, follow up, reply, share, ...); data verbs (drop, remove) left out so real tasks are not parked | `test_write_verbs_catch_inflections` |
| 3 | Scope enforced only by prompt | claude now runs under macOS `sandbox-exec`: writes only to its run folder, its own state and temp; no read or write of `~/fleet` state or other runs, no writes to the repo or to Claude settings, hooks, skills, agents; `--strict-mcp-config` (no MCP servers); codex runs with `--ignore-user-config` (no CRM MCP server) in its workspace-write sandbox | `test_sandbox_blocks_state_db_and_repo_writes` + real sandboxed run t_20261219T064943_d5c71824 |
| 4 | Crash left tasks `running` forever | `run()` always closes the row (failed, exit 30); `worker_pid` recorded; `reap()` closes rows whose worker died (called by relay, drain, list) | `test_crash_never_leaves_task_running_and_reaper_closes_dead_workers` |
| 5 | Fallback reused a dirty `out/` | before each fallback attempt, `out/` moves to `raw/attemptN_discarded_out/` | `test_dirty_out_is_moved_aside_between_attempts` |
| 6 | Timeout was always fatal | timeout with rate-limit/unavailable text on stderr falls back | `test_timeout_during_rate_limit_falls_back` |
| 7 | Validator accepted YAML a real parser rejects | validator cross-checks with `yaml.safe_load` when PyYAML is installed | manual repro in this build log (`description: Use when: ...` now fails) |
| 8 | "quota" in the agent's own answer triggered a retry | availability text matched only on stderr or API-error results | `test_agent_text_mentioning_quota_is_not_a_rate_limit` |
| 9 | drain always exit 0; drained tasks hid earlier fallbacks | drain exits with the highest task code; a drained task with earlier fallback rows exits 10 | code review |
| 10 | README queue row mislabelled, codex failure not mentioned, forced attempts recorded default model | README table rewritten; forced attempts record `fleet-forced-failure` as model | README |
| 11 | Lead-magnet gate missed fetch/url()/@import/embed/refresh | gate scans inline JS and CSS for network loads | real page re-gated: PASS |
| 12 | Relay robustness | 15 s socket timeout, case-insensitive `Bearer`, spawn failure marks the task failed, worker pid stored. Busy check is still not atomic (low; a burst can exceed the limit by a few) | relay tests |
| 13 | Hook inactive in a fresh clone; redaction showed key prefix | `install_skills.sh` sets `core.hooksPath`; hook prints only line numbers | `test_pre_commit_hook_blocks_key` |
| - | Found while fixing: sandbox blocked Claude's writes ("sensitive file") | allow stat (metadata only) on `~/fleet` ancestors | real run t_20261219T064814_537018a3 failed, fixed in d5c71824 |
| - | Found while fixing: two processes migrating state.db at once crashed one | migration tolerates "duplicate column" | real run crash, fixed |

Full checker report: [`verify/out/checker_report.md`](verify/out/checker_report.md). Fix notes: [`verify/out/fixes.md`](verify/out/fixes.md).
