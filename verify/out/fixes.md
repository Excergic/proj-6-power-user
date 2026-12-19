| # | Checker finding | Fix | Covered by |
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

Still open, on purpose: a sandboxed agent can still reach the network (the outbound charter needs web
lookups) and could read the relay token from the login keychain through `security`; that token only
submits tasks, and anything that writes outward still waits for a human `fleet approve`.
