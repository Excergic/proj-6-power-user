"""Run one task through the ordered fallback chain.

claude -p (primary) -> claude -p (second account, if configured) -> claude -p (alternate model)
-> codex exec (if on PATH) -> queue.

Raw agent output never passes through this process's memory or stdout: each attempt's
stdout/stderr go straight to files under <run_dir>/raw/, and only a parsed, truncated
summary comes back.
"""
import hashlib
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import time

from . import config
from .charter import load as load_charter
from .db import now

# API statuses and text that mean "this CLI/account/model is unavailable right now":
# fall through to the next step, keeping the same task_id.
RETRYABLE_STATUS = {401, 403, 404, 408, 409, 429, 500, 502, 503, 504, 529}
RETRYABLE_TEXT = re.compile(
    r"rate.?limit|\b429\b|overloaded|usage limit|limit reached|quota|too many requests|"
    r"credit balance|unrecognized_model|not_found_error|issue with the selected model|"
    r"ECONNRESET|ETIMEDOUT|ENOTFOUND|EAI_AGAIN|network error|connection (?:refused|reset)|"
    r"socket hang up|service unavailable|bad gateway|not logged in|please run /login|"
    r"authentication|unauthori[sz]ed", re.I)

PREVIEW_CHARS = 1500
FORCED_FAIL_MODEL = "fleet-forced-failure"


class Outcome:
    SUCCESS, RETRYABLE, FATAL = "success", "retryable", "fatal"


def _tail(path, n=4000):
    try:
        with open(path, "rb") as fh:
            fh.seek(0, os.SEEK_END)
            size = fh.tell()
            fh.seek(max(0, size - n))
            return fh.read().decode("utf-8", "replace")
    except OSError:
        return ""


def _exec(cmd, cwd, out_path, err_path, timeout_s, env=None):
    """Run cmd with stdout/stderr streamed to files. Returns (exit_code, timed_out, wall_ms)."""
    t0 = time.monotonic()
    with open(out_path, "wb") as out, open(err_path, "wb") as err:
        proc = subprocess.Popen(cmd, cwd=cwd, stdout=out, stderr=err, stdin=subprocess.DEVNULL,
                                env=env, start_new_session=True)
        try:
            code = proc.wait(timeout=timeout_s)
            timed_out = False
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGTERM)
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()
            code, timed_out = proc.returncode, True
    return code, timed_out, int((time.monotonic() - t0) * 1000)


def sandbox_profile(run_dir, config_dir=None):
    """macOS Seatbelt profile: the CLI may write only to its run folder, its own state and temp.

    It cannot write ~/fleet/state.db (so it cannot release a parked task), the repo's gates, other
    runs, or Claude settings, hooks, skills and agents (so it cannot grant itself more power).
    It also cannot read other runs or the state database.
    """
    home = os.path.expanduser("~")
    q = lambda p: '"' + os.path.realpath(p).replace("\\", "\\\\").replace('"', '\\"') + '"'  # noqa: E731
    claude_dir = config_dir or os.path.join(home, ".claude")
    writable = [run_dir, claude_dir, os.path.join(home, ".cache"), os.path.join(home, "Library", "Caches"),
                os.path.join(home, ".local", "share", "claude"), os.path.join(home, ".local", "state", "claude"),
                "/private/tmp", "/private/var/folders", "/dev"]
    locked = [os.path.join(claude_dir, x) for x in ("settings.json", "settings.local.json", "skills",
                                                     "agents", "commands", "hooks", "CLAUDE.md", "plugins")]
    rules = ["(version 1)", "(allow default)", "(deny file-write*)",
             "(allow file-write* " + " ".join(f"(subpath {q(w)})" for w in writable) +
             f' (regex #"^{re.escape(os.path.join(home, ".claude.json"))}"))',
             "(deny file-write* " + " ".join(f"(subpath {q(x)})" for x in locked) + ")",
             f"(deny file-read* file-write* (subpath {q(config.fleet_home())}))",
             f"(deny file-write* (subpath {q(config.PROJECT_ROOT)}))",
             # stat() on ancestors stays allowed: Claude Code checks every parent of a path before a
             # write and refuses the write ("sensitive file") when it cannot.
             f"(allow file-read-metadata (subpath {q(config.fleet_home())}))",
             f"(allow file-read* file-write* (subpath {q(run_dir)}))"]
    return "\n".join(rules)


def _sandboxed(cmd, run_dir, config_dir=None):
    if os.environ.get("FLEET_SANDBOX", "1") == "0" or not shutil.which("sandbox-exec"):
        return cmd
    return ["sandbox-exec", "-p", sandbox_profile(run_dir, config_dir)] + cmd


def _claude_cmd(step, charter, prompt, run_dir, forced):
    cmd = [step.binary, "-p", prompt, "--output-format", "json", "--strict-mcp-config",
           "--max-turns", str(charter.max_turns),
           "--append-system-prompt", charter.system_prompt(run_dir),
           "--allowedTools", ",".join(charter.allowed_tools)]
    if charter.disallowed_tools:
        cmd += ["--disallowedTools", ",".join(charter.disallowed_tools)]
    model = FORCED_FAIL_MODEL if forced else step.model
    if model:
        cmd += ["--model", model]
    env = dict(os.environ)
    if step.account == "secondary":
        env["CLAUDE_CONFIG_DIR"] = step.config_dir
    return _sandboxed(cmd, run_dir, step.config_dir or None), env


def _parse_claude(out_path, err_path, code, timed_out):
    """Classify a claude -p run from its real JSON result and stderr."""
    if timed_out:
        # A CLI that stalls while it waits out a rate limit should hop to the next CLI.
        if RETRYABLE_TEXT.search(_tail(err_path, 8000)):
            return Outcome.RETRYABLE, "timeout while rate limited / unavailable (stderr)", {}
        return Outcome.FATAL, "timeout: wall clock limit hit", {}
    raw = _tail(out_path, 200_000).strip()
    result = None
    for line in reversed(raw.splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                result = json.loads(line)
                break
            except json.JSONDecodeError:
                continue
    stderr = _tail(err_path, 4000)
    if result is None:
        reason = f"exit={code}, no JSON result; stderr: {stderr.strip()[:300] or '(empty)'}"
        # The CLI never produced a result: the task did not run, so another CLI may.
        return Outcome.RETRYABLE, reason, {}
    usage = result.get("usage") or {}
    info = {
        "tokens_in": sum(int(usage.get(k) or 0) for k in
                         ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")),
        "tokens_out": int(usage.get("output_tokens") or 0),
        "result": str(result.get("result") or ""),
        "cost_usd": result.get("total_cost_usd"),
        "num_turns": result.get("num_turns"),
        "model": ",".join((result.get("modelUsage") or {}).keys()),
    }
    status = result.get("api_error_status")
    if code == 0 and not result.get("is_error") and result.get("subtype") == "success":
        return Outcome.SUCCESS, "ok", info
    # Match availability text only where the CLI itself speaks (stderr, or an API-error result),
    # never in the agent's own answer: a task that mentions "quota" is not a rate limit.
    text = stderr + (f" {info['result']}" if result.get("terminal_reason") == "api_error" or status else "")
    reason = (f"exit={code} subtype={result.get('subtype')} api_error_status={status} "
              f"terminal_reason={result.get('terminal_reason')}: {info['result'][:200]}")
    if (status in RETRYABLE_STATUS) or RETRYABLE_TEXT.search(text):
        return Outcome.RETRYABLE, reason, info
    return Outcome.FATAL, reason, info


def _codex_cmd(step, charter, prompt, run_dir, last_msg_path):
    # Non-interactive: approvals can never be answered, so commands run inside the
    # workspace-write sandbox (the run folder) and anything needing more access fails.
    # --ignore-user-config: no MCP servers (the user's config wires a CRM) and no pinned model.
    cmd = [step.binary, "exec", "--json", "--skip-git-repo-check", "--ephemeral", "--ignore-user-config",
           "-s", "workspace-write", "-c", 'approval_policy="never"',
           "-c", f'model_reasoning_effort="{os.environ.get("FLEET_CODEX_EFFORT", "high")}"', "-C", run_dir, "-o", last_msg_path]
    if step.model:
        cmd += ["-m", step.model]
    cmd.append(charter.system_prompt(run_dir) + "\n\n# Task\n" + prompt)
    return cmd, dict(os.environ)


def _parse_codex(out_path, err_path, code, timed_out, last_msg_path):
    if timed_out:
        if RETRYABLE_TEXT.search(_tail(err_path, 8000)):
            return Outcome.RETRYABLE, "timeout while rate limited / unavailable (stderr)", {}
        return Outcome.FATAL, "timeout: wall clock limit hit", {}
    tin = tout = 0
    errors = []
    with open(out_path, "rb") as fh:
        for line in fh:
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            if ev.get("type") == "turn.completed":
                u = ev.get("usage") or {}
                tin += int(u.get("input_tokens") or 0)
                tout += int(u.get("output_tokens") or 0)
            elif ev.get("type") in ("error", "turn.failed"):
                errors.append(json.dumps(ev)[:300])
    last = ""
    if os.path.exists(last_msg_path):
        with open(last_msg_path, encoding="utf-8", errors="replace") as fh:
            last = fh.read()
    info = {"tokens_in": tin, "tokens_out": tout, "result": last, "model": "codex"}
    if code == 0 and last.strip() and not errors:
        return Outcome.SUCCESS, "ok", info
    stderr = _tail(err_path, 4000)
    reason = f"exit={code}; {'; '.join(errors)[:300]} {stderr.strip()[:200]}".strip()
    # Any codex-level failure means the task did not complete on this CLI; next stop is the queue.
    return Outcome.RETRYABLE, reason, info


def _run_gate(charter, run_dir, input_path=None):
    cmd = [a.replace("{run_dir}", run_dir) for a in shlex.split(charter.gate)]
    gate_out = os.path.join(run_dir, "raw", "gate.out")
    env = dict(os.environ)
    if input_path:  # the gate compares against the original input, not whatever sits in in/
        env["FLEET_GATE_INPUT"] = input_path
    with open(gate_out, "wb") as fh:
        try:
            p = subprocess.run(cmd, cwd=config.PROJECT_ROOT, stdout=fh, stderr=subprocess.STDOUT,
                               timeout=300, env=env)
        except subprocess.TimeoutExpired:
            return False, "gate timed out after 300 s"
    return p.returncode == 0, _tail(gate_out, 1200).strip()


def prepare_run_dir(task_id, input_path, charter=None):
    run_dir = os.path.join(config.runs_dir(), task_id)
    for sub in ("in", "out", "raw"):
        os.makedirs(os.path.join(run_dir, sub), exist_ok=True)
    if charter:
        # Stage a copy of the gate script so the agent can self-check. The binding gate always
        # runs from the repo copy, so editing the staged copy changes nothing.
        for arg in shlex.split(charter.gate):
            src = os.path.join(config.PROJECT_ROOT, arg)
            if arg.endswith(".py") and os.path.isfile(src):
                dst = os.path.join(run_dir, arg)
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copy2(src, dst)
    staged = None
    if input_path:
        staged = os.path.join(run_dir, "in", os.path.basename(input_path))
        if not os.path.exists(staged):
            shutil.copy2(input_path, staged)
    return run_dir, staged


def build_prompt(task, run_dir, staged_input):
    lines = [task.strip(), ""]
    if staged_input:
        lines.append(f"Input file: {os.path.relpath(staged_input, run_dir)} "
                     f"({os.path.getsize(staged_input):,} bytes). Do not read it whole into context: "
                     "inspect the header and a few rows, then process it with a script.")
    lines.append("Write outputs under out/. Reply with a summary of at most 2,000 characters "
                 "that lists the output files and the key counts.")
    return "\n".join(lines)


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def run(db, task_id, forced_fail=()):
    """Execute a task. Returns (exit_code, summary dict). Never leaves a task in `running`."""
    db.update_task(task_id, worker_pid=os.getpid())
    try:
        return _run(db, task_id, forced_fail)
    except BaseException as e:  # noqa: BLE001 - any crash must still close the task row
        run_dir = (db.get_task(task_id) or {}).get("run_dir") or os.path.join(config.runs_dir(), task_id)
        os.makedirs(os.path.join(run_dir, "raw"), exist_ok=True)
        os.makedirs(os.path.join(run_dir, "out"), exist_ok=True)
        code, summary = _finish(db, task_id, "failed", config.EXIT_FAILED, run_dir, 0, 0, 0, None,
                                f"wrapper error: {type(e).__name__}: {e}")
        if isinstance(e, (KeyboardInterrupt, SystemExit)):
            raise
        return code, summary


def _reset_out(run_dir, n):
    """A failed attempt may leave partial files; the next attempt starts from an empty out/."""
    out = os.path.join(run_dir, "out")
    if os.listdir(out):
        shutil.move(out, os.path.join(run_dir, "raw", f"attempt{n}_discarded_out"))
        os.makedirs(out)


def _run(db, task_id, forced_fail):
    task = db.get_task(task_id)
    charter = load_charter(task["charter"])
    run_dir, staged = prepare_run_dir(task_id, task["input_path"], charter)
    prompt = build_prompt(task["task"], run_dir, staged)
    # The gate checks outputs against the staged input, so pin it: an agent that edits its input
    # to make invented rows "exist" fails the run.
    input_sha = _sha256(task["input_path"]) if task["input_path"] else None
    db.update_task(task_id, status="running", started_at=task["started_at"] or now(), run_dir=run_dir)

    steps = config.chain()
    t0 = time.monotonic()
    fell_back = bool(db.fallbacks(task_id))  # a drained task already fell back once
    tokens_in = tokens_out = 0
    last_reason = ""

    def hop(i, reason):
        nonlocal fell_back
        nxt = steps[i + 1].name if i + 1 < len(steps) else "queue"
        db.log_fallback(task_id, steps[i].name, nxt, reason)
        fell_back = True

    for i, step in enumerate(steps):
        why = step.unavailable_reason()
        if why:
            hop(i, f"skipped: {why}")
            continue
        n = db.next_attempt_n(task_id)
        out_p = os.path.join(run_dir, "raw", f"attempt{n}_{step.name}.stdout")
        err_p = os.path.join(run_dir, "raw", f"attempt{n}_{step.name}.stderr")
        forced = step.name in forced_fail
        if n > 1:
            _reset_out(run_dir, n - 1)
        started = now()
        if step.kind == "claude":
            cmd, env = _claude_cmd(step, charter, prompt, run_dir, forced)
            code, to, _ = _exec(cmd, run_dir, out_p, err_p, charter.timeout_s, env)
            outcome, reason, info = _parse_claude(out_p, err_p, code, to)
        else:
            last_p = os.path.join(run_dir, "raw", f"attempt{n}_codex_last.txt")
            cmd, env = _codex_cmd(step, charter, prompt, run_dir, last_p)
            if forced:
                i_m = cmd.index("-m") if "-m" in cmd else None
                if i_m is not None:
                    cmd[i_m + 1] = FORCED_FAIL_MODEL
                else:
                    cmd = cmd[:2] + ["-m", FORCED_FAIL_MODEL] + cmd[2:]
            code, to, _ = _exec(cmd, run_dir, out_p, err_p, charter.timeout_s, env)
            outcome, reason, info = _parse_codex(out_p, err_p, code, to, last_p)
        if forced:
            reason = f"FORCED FAILURE ({FORCED_FAIL_MODEL}); " + reason
        tokens_in += info.get("tokens_in", 0)
        tokens_out += info.get("tokens_out", 0)
        db.update_task(task_id, cli=step.kind, account=step.account)
        db.add_attempt(task_id=task_id, n=n, cli=step.name, account=step.account,
                       model=(FORCED_FAIL_MODEL if forced else (info.get("model") or step.model or "cli-default")), started_at=started,
                       ended_at=now(), exit_code=code, outcome=outcome, reason=reason[:500],
                       tokens_in=info.get("tokens_in"), tokens_out=info.get("tokens_out"),
                       raw_stdout=out_p, raw_stderr=err_p)
        last_reason = reason
        if outcome == Outcome.RETRYABLE:
            hop(i, reason)
            continue
        wall = int((time.monotonic() - t0) * 1000)
        if outcome == Outcome.FATAL:
            return _finish(db, task_id, "failed", config.EXIT_FAILED, run_dir, wall, tokens_in, tokens_out,
                           step, f"task failed on {step.name}: {reason}")
        if input_sha and _sha256(staged) != input_sha:
            return _finish(db, task_id, "failed", config.EXIT_FAILED, run_dir, wall, tokens_in, tokens_out,
                           step, "staged input was modified during the run; outputs not trusted")
        ok, gate_tail = _run_gate(charter, run_dir, task["input_path"])
        if not ok:
            return _finish(db, task_id, "failed", config.EXIT_FAILED, run_dir, wall, tokens_in, tokens_out,
                           step, f"verification gate FAILED: {gate_tail}", info.get("result"))
        code = config.EXIT_FALLBACK if fell_back else config.EXIT_OK
        return _finish(db, task_id, "succeeded", code, run_dir, wall, tokens_in, tokens_out, step,
                       f"gate passed: {gate_tail[-300:]}", info.get("result"), info.get("cost_usd"))

    wall = int((time.monotonic() - t0) * 1000)
    return _finish(db, task_id, "queued", config.EXIT_QUEUED, run_dir, wall, tokens_in, tokens_out, None,
                   f"every CLI in the chain failed; queued for `fleet drain`. last: {last_reason}")


def _finish(db, task_id, status, code, run_dir, wall, tin, tout, step, note, result=None, cost=None):
    result = result or ""
    result_path = os.path.join(run_dir, "raw", "result.txt")
    with open(result_path, "w", encoding="utf-8") as fh:
        fh.write(result)
    summary = {
        "task_id": task_id, "status": status, "exit_code": code,
        "cli": step.name if step else None,
        "fallbacks": [f"{f['from_cli']} -> {f['to_cli']}: {f['reason'][:160]}" for f in db.fallbacks(task_id)],
        "note": note[:600],
        "result_preview": result[:PREVIEW_CHARS] + ("…[truncated, full text in result_path]" if len(result) > PREVIEW_CHARS else ""),
        "result_path": result_path,
        "outputs": sorted(os.path.join(run_dir, "out", f) for f in os.listdir(os.path.join(run_dir, "out"))
                          if not f.startswith("._"))[:25],
        "tokens_in": tin, "tokens_out": tout, "wall_ms": wall, "cost_usd": cost,
    }
    if code == config.EXIT_FALLBACK and step is not None:
        summary["review"] = (f"completed on fallback {step.name}; it passed the structural gate, but a "
                             "different model can read a rule differently. Spot check before use.")
    db.update_task(task_id, status=status, exit_code=code, ended_at=now(), wall_ms=wall,
                   tokens_in=tin, tokens_out=tout, summary=json.dumps(summary)[:4000])
    return code, summary
