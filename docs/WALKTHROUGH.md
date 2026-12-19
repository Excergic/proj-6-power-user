# Walkthrough: how the fleet works, file by file

This is the plain-language tour. Read it top to bottom once and you will know what every file is
for. If you only have five minutes, read sections 1 and 2.

## 1. The idea in one paragraph

You have recurring jobs (find leads in a big CSV, build a lead-magnet page). Instead of one huge
Claude chat that does everything, each kind of job gets its own **Secondmate**: a Claude run with a
written job description (a **charter**), its own folder, and a **gate** script that checks the work
before anyone calls it done. One wrapper command, `fleet run`, starts the job, tries a backup if
Claude fails, records everything in a small database, and only ever prints a short summary.
**Grok Bot** can send jobs from your phone through a **relay**, but it can never approve anything
that sends, posts or publishes. Only you can, on your Mac.

## 2. One task, end to end

This is what happened for the real Grok Bot task `t_20261219T140413_a0c19e08`:

```
You, in Grok Bot: "use fleet_submit_task ... input yc_companies_5000.csv ..."
  │
  ▼
Grok Bot calls the "fleet" connector  ──►  https://<ngrok address>/mcp
  │                                          (scripts/online.sh started ngrok and the relay)
  ▼
fleet/relay.py on your Mac (127.0.0.1:8787)
  1. Checks the Bearer token. Wrong or missing: 401, stop.
  2. fleet/mcp.py turns the MCP message into a normal task request.
  3. Validates it: known charter, task text, approval flag, input file in ~/fleet/inbox.
  4. Does the job need approval? (charter says so, or the request says so, or the task text has
     a write word like send, post, email). Yes: park it as awaiting_approval and stop.
     You release it later with `bin/fleet approve <id>`.
  5. No: writes a row in ~/fleet/state.db and starts a background worker. Replies with the task_id.
  │
  ▼
fleet/runner.py (the worker, same code `fleet run` uses)
  1. Makes ~/fleet/runs/<task_id>/ with in/ (a copy of the CSV), out/ (results), raw/ (logs).
  2. Builds the prompt: charter text + your task + where the input is.
  3. Runs `claude -p` inside a macOS sandbox: it can only write inside that run folder.
  4. Reads Claude's JSON result. If Claude itself failed (rate limit, outage, bad model),
     it tries the next step in the chain and writes a fallback_log row:
        claude-primary  ->  claude-secondary (skipped: no 2nd account)  ->  claude-altmodel (Sonnet)  ->  queue
  5. Runs the charter's gate script on out/. Gate fails: task failed (exit 30).
  6. Saves status, exit code, tokens, time and a short summary in state.db.
  │
  ▼
Grok Bot calls fleet_task_status and gets the short summary (under 20 KB, this one was 2,262 bytes).
The full files stay on your Mac in ~/fleet/runs/<task_id>/out/.
```

**Exit codes** (same for `fleet run` and in the database):

| Code | Meaning |
|---|---|
| 0 | Done on the first try, and the gate passed |
| 10 | Done after a fallback, and the gate passed |
| 20 | Every step in the chain failed, so the task waits in the queue. `bin/fleet drain` retries it later |
| 30 | Failed for good: bad charter, gate failed, or a crash |

## 3. Folder map

```
proj-6-power-user/
├── bin/fleet              the command you type
├── fleet/                 the Python package behind it (standard library only)
├── charters/              one job description per Secondmate
├── gates/                 one checker script per Secondmate
├── skills/                7 Claude Code skills, copied into ~/.claude/skills by the installer
├── scripts/               helpers: online.sh, secret scan, skill validator, dataset builder
├── tests/                 39 automated tests + real recorded Claude output
├── verify/                the 5-point proof gate, baseline run, reference script, raw evidence
├── docs/                  this walkthrough
├── .githooks/pre-commit   blocks commits that contain anything key-shaped
├── install_skills.sh      one-time setup
├── README.md / PROOF.md   overview and evidence
```

Outside the repo (never committed): `~/fleet/` holds `state.db`, `runs/`, `inbox/`, `online/`
(relay and tunnel logs), and the token lives in the macOS keychain.

## 4. Every file

### Entry point

| File | What it does | Why it exists |
|---|---|---|
| `bin/fleet` | A 7-line shell script that runs `python3 -m fleet` with the repo on the path, even if you symlink it somewhere else. | So you can type `bin/fleet run ...` from anywhere. |

### `fleet/`, the engine

| File | What it does | Why it exists |
|---|---|---|
| `__init__.py`, `__main__.py` | Mark the folder as a package and make `python3 -m fleet` call the CLI. | Python plumbing. |
| `cli.py` | All subcommands: `run`, `approve`, `reject`, `drain`, `status`, `list`, `relay`, `token init/print`. Each one does a little work and prints through the stdout guard. | The one front door. You and the relay both come in here. |
| `config.py` | Where things live (`~/fleet`, state.db, runs, charters), the 20,480-byte stdout cap, the exit codes, the **fallback chain**, and the inbox file list. | One place to change paths, models and limits. Set `FLEET_ALT_MODEL` or `FLEET_SECONDARY_CLAUDE_CONFIG_DIR` to change the chain. |
| `runner.py` | The heart. Prepares the run folder, builds the prompt, runs `claude -p` in a sandbox, decides if a failure is worth retrying on the next step, writes attempts and fallback rows, runs the gate, and finishes the task. Also holds the forced-failure switch the proof gate uses. | This is "fleet run". Everything else feeds it or reads what it wrote. |
| `db.py` | Opens `~/fleet/state.db` (SQLite, WAL mode so the relay and workers can share it) and creates three tables: **tasks** (one row per job), **attempts** (one row per try on a step), **fallback_log** (one row each time it moved down the chain). Also has `reap()`, which closes tasks whose worker process died. | The memory of the fleet. `bin/fleet status <id>` reads it. |
| `charter.py` | Loads a charter file, checks its front matter (name, Secondmate, tools, gate, approval rule), builds the system prompt, refuses paths that try to escape `charters/`, and holds `WRITE_VERBS`: the list of words (send, post, email, publish, deploy...) that force approval. | Keeps every job inside its written scope, and is how write actions get caught. |
| `frontmatter.py` | A small, strict parser for the `---` block at the top of charters and skills. | No YAML library needed, and it rejects malformed files instead of guessing. |
| `guard.py` | The only way the wrapper prints. If output would be 20 KB or more, it saves the full text to a file and prints a short pointer instead, and it asserts the size. | Keeps whoever called the fleet (you, an agent, Grok Bot) from being flooded. |
| `relay.py` | The small web server Grok Bot talks to. `POST /task` and `POST /mcp` file work, `GET /task/<id>` reads status, and `GET /health` needs no token. It checks the token with a timing-safe compare, parks write actions, limits body size and paths, and refuses outbound tasks that have no input file. | The bridge from the cloud to your Mac, with your rules built in. |
| `mcp.py` | Lets the relay speak MCP, the protocol Grok Bot's custom connectors use. It offers two tools, `fleet_submit_task` and `fleet_task_status`, and deliberately has **no approve tool**. | So Grok Bot can use the fleet as a normal connector. |
| `secrets.py` | Reads and writes the relay token in the macOS keychain (service `proj6-fleet`), or takes it from the `FLEET_TOKEN` env var for tests. | Keeps the token out of every file. |
| `ids.py` | Makes task ids like `t_20261219T140413_a0c19e08`, which are a timestamp plus random hex. | Ids sort by time and never collide. |

### `charters/`, the Secondmates

| File | What it does |
|---|---|
| `outbound.md` | **Outbound Research and Scraping.** Read-only, so it needs no approval, but it does need an input file. It lists what is in scope (filter, dedupe and score CSVs with scripts) and out of scope (contacting anyone, inventing rows). It includes "matching rules that bite", such as not treating a bare two-letter code as a US state, and requires an `out/manifest.json` with real counts. |
| `lead-magnet.md` | **Web and Lead-Magnet Builds.** It produces one self-contained HTML page with an unwired form. It always needs your approval, because a page is something that goes out. |

To add a Secondmate, add a charter here and a gate in `gates/`. The relay and the MCP tool list
pick it up automatically.

### `gates/`, the checkers

| File | What it checks |
|---|---|
| `outbound_gate.py` | The manifest exists and its row counts match the real files. The input row count matches the actual CSV, which is pinned by a SHA-256 so the agent cannot swap it. Every CSV in `out/` is listed. Every output row traces back to a real input id. Small aggregate tables are the only exception. |
| `lead_magnet_gate.py` | It checks that the HTML page loads nothing from the network (no external scripts, fonts or fetches, even hidden inside inline code), has a capture form, and that the form's action is `#` or empty, so it sends nothing. |

The wrapper runs the gate from the repo copy, not from the run folder, so an agent cannot edit
its own checker.

### `skills/`, the 7 Claude Code skills

They are installed into `~/.claude/skills`, so any Claude Code session on your Mac can use them.

| Skill | When Claude uses it |
|---|---|
| `fleet-dispatch` | To route a recurring job to the right Secondmate through `fleet run`. |
| `charter-guard` | At the start of a chartered job, to stay in scope and hand back anything outside it. |
| `lean-returns` | Whenever output could be large: write it to disk and return a summary under 20 KB. |
| `csv-at-scale` | For big CSVs: inspect the header, then process with a script instead of reading rows into chat. |
| `verify-gate` | Before saying anything is done: run the gate and read the raw result. |
| `secret-hygiene` | When wiring any credential: keychain or an env file outside the repo, never in files. |
| `lead-magnet-build` | To build a static lead-magnet page the way the gate expects. |

### `scripts/`

| File | What it does |
|---|---|
| `online.sh` | `up` starts the relay and an ngrok tunnel and prints the connector URL. `status` shows both, and `down` stops both. Logs go to `~/fleet/online/`. |
| `secret_scan.sh` | It greps for key-shaped strings, such as `sk-...`, `xai-...`, GitHub tokens, AWS keys, long Bearer values and private keys. The proof gate and the installer both use it. |
| `validate_skills.py` | It checks that every `SKILL.md` has valid front matter with a name and description, and cross-checks against a YAML parser. |
| `build_dataset.py` | It rebuilt the real 5,000-row test CSV from the public YC company directory. |

### Setup and safety

| File | What it does |
|---|---|
| `install_skills.sh` | It turns on the pre-commit hook, validates the skills, runs the secret scan, copies the skills into `~/.claude/skills`, and confirms Claude Code actually loads all 7. |
| `.githooks/pre-commit` | It blocks a commit if any staged file has a key-shaped string. Skills and charters also get the stricter literal pattern from the spec. It prints line numbers, never the value. |
| `.gitignore` | It keeps out the database, raw data, run folders, the inbox, `.env` files and macOS clutter. |

### `tests/`

| File | What it covers |
|---|---|
| `test_fleet.py` | 39 tests: front matter, skill validation, charters, parsing real Claude output, the stdout cap, and the live relay over HTTP (auth, approval parking, MCP handshake and tools, missing input). They also cover the secret scan and hook, both gates, and a regression test for each issue the independent checker found. Run them with `python3 -m unittest discover -s tests -v`. |
| `recorded/` | Real `claude -p` output captured on your Mac, one success and one 404 for an unknown model. The parser tests read these, so nothing is mocked. |

### `verify/`, the proof

| File | What it does |
|---|---|
| `gate.sh` | It runs the 5-point proof gate: (1) 7 of 7 skills parse and load, (2) a forced primary failure writes a fallback row and the task still completes, (3) a real 5,000-row job keeps stdout under 20 KB, (4) the secret grep finds 0 matches, and (5) the independent checker's report and the fixes are printed. Then it runs the tests. |
| `baseline_monolithic.sh` | It ran the same job as one plain Claude session, as the "before" picture: 475,863 tokens, 65 s and 5,534 bytes returned. |
| `reference_outbound.py` | An independent script that computes the correct shortlist without any AI. Every outbound run is compared against it. |
| `task_outbound.txt`, `task_lead_magnet.txt` | The exact task texts used in the proof runs. |
| `proof_page/` | The data and HTML behind the dashboard version of PROOF.md. |
| `out/` | Raw evidence from every proof run: stdout, stderr, meta, reference comparisons, `checker_report.md` (the independent audit), `fixes.md` (what was fixed) and `gate_run.txt` (the last full gate). The `codex_*` files are from before Codex was removed. |

## 5. Commands you will actually use

```
bin/fleet run --charter charters/outbound.md --task "..." --input ~/fleet/inbox/file.csv
bin/fleet list                     # recent tasks
bin/fleet status <task_id>         # one task, with attempts and fallbacks
bin/fleet approve <task_id>        # release a parked write action
bin/fleet reject <task_id> --reason "..."
bin/fleet drain                    # retry queued tasks
scripts/online.sh up | status | down
bash verify/gate.sh                # rerun the whole proof
```

## 6. Where to start reading the code

1. `charters/outbound.md`: what a job looks like.
2. `fleet/runner.py`, the `_run` function: the whole fallback loop in one place.
3. `fleet/relay.py`, the `submit` function: every rule a remote request has to pass.
4. `gates/outbound_gate.py`: how "done" is proven.
