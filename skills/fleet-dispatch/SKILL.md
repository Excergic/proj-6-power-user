---
name: fleet-dispatch
description: Route a recurring GTM job to the right Secondmate through the fleet wrapper (claude primary, then a second account or alternate model, then queue). Use when a job fits the outbound research or lead-magnet charter, when the main session should stay lean, or when Claude is rate limited.
---
# Fleet dispatch

The fleet wrapper runs one chartered job in its own CLI session and returns a short JSON summary.
Use it instead of doing bulk work in the main session.

## When to dispatch
- The job matches a charter in `charters/` (outbound research and scraping, or web and lead-magnet builds).
- The input is large (a CSV over a few hundred rows, a site crawl) and would bloat this session.
- The main CLI is rate limited: the wrapper falls back on its own.

## How
```bash
fleet run --charter charters/outbound.md --task "<one clear job, with the fit rule>" --input <file>
```
- Pick the charter by job, not by convenience. If no charter fits, do not dispatch: say so.
- Write the task as one paragraph: the goal, the rule, the output files wanted.
- Pass large inputs with `--input`; never paste rows into `--task`.

## Read the result by exit code
| Exit | Meaning | Next step |
|---|---|---|
| 0 | done on the primary CLI, gate passed | read `outputs` from the summary |
| 10 | done after a fallback, gate passed | check `fallbacks` to see which CLI failed and why |
| 20 | every CLI failed, job queued | run `fleet drain` later; nothing is lost |
| 30 | job failed or the gate failed | read `note`, fix the task, run again |

`fleet status <task_id>` shows every attempt and every `fallback_log` row.
Writes that leave the machine (publish, send, post) always wait for `fleet approve <task_id>`.
