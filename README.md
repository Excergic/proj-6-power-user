# Project 06: Power-user agent fleet (Claude Code + Grok Bot relay)

**Results at a glance:** 5 of 5 gate checks pass. A forced primary failure falls back and still finishes. The largest reply on a 5,000-row CSV job was 3,263 bytes (cap 20,480). The secret scan finds 0 matches across the tree and the full git history. See [PROOF.md](PROOF.md). New here? Start with the plain-language [walkthrough](docs/WALKTHROUGH.md).

One Mac, one Claude Code subscription (Claude Code only, no Codex), and Grok Bot as the
remote trigger. Recurring GTM jobs run as chartered **Secondmates** behind one wrapper:

```
Grok Bot ──POST /task (Bearer FLEET_TOKEN)──► relay (127.0.0.1:8787)
                                               │  write action? ──► awaiting_approval ──► human: fleet approve <id>
                                               ▼
fleet run --charter charters/<x>.md --task "..." [--input file.csv]
   1. claude -p                (primary account, default model)
   2. claude -p                (second account: skipped until FLEET_SECONDARY_CLAUDE_CONFIG_DIR is set)
   3. claude -p --model sonnet (alternate model, same account)
   4. queue                    (fleet drain retries with the same task_id)
   ▼
charter verification gate (gates/*.py, run from the repo copy) ──► ~/fleet/state.db
```

Exit codes: `0` success, `10` success after fallback, `20` queued, `30` failed (task error or gate fail).

## Layout

| Path | What it is |
|---|---|
| `bin/fleet`, `fleet/` | the wrapper (Python 3 standard library only) |
| `fleet/runner.py` | ordered fallback, real exit code and stderr classification, gate, input pinning |
| `fleet/guard.py` | lean-returns guard: stdout is asserted under 20,480 bytes; larger output is spilled to disk |
| `fleet/relay.py` | Grok Bot relay: bearer token (constant-time compare), approval parking, body and path limits |
| `fleet/mcp.py` | The same relay as an MCP server for Grok Bot's custom connector (submit and status tools only) |
| `scripts/online.sh` | Puts the relay online through an ngrok tunnel, or takes it offline |
| `fleet/db.py` | `~/fleet/state.db`: `tasks`, `attempts`, `fallback_log` (spec columns kept, extras additive) |
| `charters/outbound.md` | Secondmate 1: Outbound Research and Scraping |
| `charters/lead-magnet.md` | Secondmate 2: Web and Lead-Magnet Builds (always needs approval from the relay) |
| `gates/` | each charter's verification gate |
| `skills/` (7) | the core power-user skills, installed by `./install_skills.sh` |
| `scripts/secret_scan.sh`, `.githooks/pre-commit` | secret scan and the commit blocker |
| `verify/gate.sh` | the 5-point proof gate; `verify/out/` holds raw evidence from the real runs |

State and run folders live in `~/fleet` (outside the repo, and outside `/Volumes/ssd/Projects`,
whose `CLAUDE.md` would otherwise leak into every Secondmate's context).

## The 7 skills

`fleet-dispatch`, `lean-returns`, `charter-guard`, `verify-gate`, `secret-hygiene`,
`csv-at-scale`, `lead-magnet-build`. `./install_skills.sh` validates front matter (fails loudly,
copies nothing on error), secret-scans, installs into `~/.claude/skills`, re-validates, prints
`claude --version`, then reads the CLI's own `system/init` event and checks all 7 names are in its
`skills` list (it stops the CLI before any API request is sent).

## Use

```bash
./install_skills.sh
bin/fleet token init                      # stores FLEET_TOKEN in the macOS keychain
bin/fleet run --charter charters/outbound.md --task "$(cat verify/task_outbound.txt)" --input data/yc_companies_5000.csv
bin/fleet run ... --force-fail claude-primary   # prove fallback: the real CLI is sent a model that does not exist
bin/fleet relay                           # serve Grok Bot on 127.0.0.1:8787
bin/fleet approve <task_id> | bin/fleet reject <task_id> --reason "..."
bin/fleet drain | bin/fleet status <task_id> | bin/fleet list
python3 -m unittest discover -s tests -v
verify/gate.sh
```

### Connecting Grok Bot

Grok Bot runs in the cloud and cannot reach `127.0.0.1`, so the relay goes online through an ngrok
HTTPS tunnel. The relay also speaks MCP at `POST /mcp` (Streamable HTTP, JSON responses), so Grok Bot
can add it as a custom connector with two tools: `fleet_submit_task` and `fleet_task_status`. There
is deliberately no approve tool: write actions still wait for `bin/fleet approve <id>` on the Mac.

```
scripts/online.sh up        # relay on 127.0.0.1:8787 + ngrok tunnel; prints the connector URL
scripts/online.sh status
scripts/online.sh down
```

In Grok Bot: add a custom connector, type remote HTTPS, Server URL `<tunnel URL>/mcp`, and an HTTP
header `Authorization` = `Bearer <token>` (get the token with `bin/fleet token print`, paste it only
into Grok Bot's secret field). Without the header every call gets 401.

## Results from the real runs (19 Dec 2026, this Mac)

Input: `data/yc_companies_5000.csv`, 5,000 real rows from the public YC directory
(`yc-oss.github.io/api/companies/all.json`, 6,422 rows, first 5,000 kept; `scripts/build_dataset.py`).
Correctness is judged by `verify/reference_outbound.py`, an independent implementation of the rule
(586 companies). Every number below is in `~/fleet/state.db` and `verify/out/`.

| Run (outbound, 5,000 rows) | Finished on | Exit | Wall | Tokens in / out | Bytes to caller | vs reference |
|---|---|---|---|---|---|---|
| Before: one monolithic `claude -p` | claude (Opus) | 0 | 65.0 s | 475,863 / 6,952 | 5,534 | 586/586 exact |
| After: `fleet run`, primary | claude-primary (Opus) | 0 | 56.8 s | 475,866 / 6,044 | 2,568 | 586/586 exact |
| Forced primary failure | claude-altmodel (Sonnet) | 10 | 39.3 s | 327,521 / 4,897 | 2,654 | 586/586 exact |
| Forced primary failure, sandboxed (final build) | claude-altmodel (Sonnet) | 10 | 33.7 s | 227,193 / 4,307 | 2,731 | 586/586 exact |
| Both Claude steps forced to fail (Claude-only chain) | none, queued | 20 | 5 s | 0 / 0 | 1,176 | drained on claude-primary: 586/586 exact |

Other paths: a lead-magnet task with every CLI forced to fail exited 20 and was drained to exit 0.
A lead-magnet task sent through the relay was parked, approved locally with `fleet approve`, built, and
passed its gate. A relay task containing "email them" was parked and rejected.

What the numbers say, plainly:
- The fleet split does **not** cut the tokens the work needs (475,863 vs 475,866). It moves them out
  of the orchestrating session: the caller gets a 2.6 KB summary instead of doing 476K tokens of work
  in its own context, and the bytes it receives drop from 5,534 to 2,568.
- Most input tokens are cache reads of the system prompt (many installed skills plus tools, about
  50K tokens a turn). Trimming installed skills is the next real saving.
- **Claude runs matched the reference every time (6 of 6).** Codex was tried as a fourth step during the
  build and matched only 1 time out of 4 (each wrong run passed the structural gate with a silent
  location bug), and the owner chose Claude Code only, so Codex is no longer in the chain. A gate proves
  counts and provenance (no invented rows), not that a model read a rule correctly, so every exit-10
  summary still carries a `review` line.

## Proof page

The gate, every real run and every checker finding are in **[PROOF.md](PROOF.md)**, generated from the data files in `verify/proof_page/` (the same data behind the interactive dashboard version of the page).

## Independent checker and what was fixed

A fresh adversarial checker audited the build (`verify/out/checker_report.md`): claims 2, 3 and 4
were CONFIRMED, claims 1 and 5 PARTIAL, and it reported 13 findings. Each fix is in `verify/out/fixes.md` with the test that
now covers it (33 tests).

## Findings from raw sources that changed the spec

- **The spec's secret grep matches ordinary words.** `sk-` matches `task-`, `risk-`, `desk-`. The gate
  runs the literal pattern over the 7 skills and both charters (0 matches, kept that way on purpose)
  and adds a key-shaped scan (`scripts/secret_scan.sh`) over code too. Over the whole
  `~/.claude/skills` tree the literal pattern hits skills this project does not own.
- **Codex was removed.** Its configured model (`gpt-6.1-sol` in `~/.codex/config.toml`) is rejected by the
  signed-in ChatGPT account, and its runs were the least accurate. The chain is Claude Code only.
- **macOS AppleDouble files (`._*`) on the external SSD show up as commands.** Claude Code lists
  `._handoff`, `._setup-brain` and `._startwork` because `/Volumes/ssd/Projects/.claude/commands/`
  holds `._handoff.md` and friends (resource-fork files the SSD's filesystem creates).
  The installer, scanner, validator and hook all skip `._*`.
- **No second Claude account.** Step 2 of the chain is logged as `skipped` in `fallback_log` on every
  fallback, so the chain is honest about what it tried.
- **Agents can tamper with their own check.** The gate stays in the repo (the run folder gets a copy
  for self-checks only), and the staged input is SHA-256 pinned, so editing it fails the run.
