"""fleet: route a chartered task through claude -> fallback chain -> queue.

Exit codes: 0 success, 10 success after fallback, 20 queued, 30 failed.
"""
import argparse
import json
import os
import sys

from . import config, guard, runner
from .charter import CharterError, load, resolve
from .db import DB, now
from .ids import new_task_id


def _db():
    config.ensure_dirs()
    return DB(config.state_db())


def _print(obj, spill_dir=None):
    return guard.emit(obj, spill_dir or config.fleet_home())


def _execute(db, task_id, forced):
    code, summary = runner.run(db, task_id, forced_fail=forced)
    run_dir = db.get_task(task_id)["run_dir"]
    data = guard.render(summary, run_dir)
    db.update_task(task_id, stdout_bytes=len(data))
    sys.stdout.buffer.write(data)
    sys.stdout.buffer.flush()
    return code


def cmd_run(a):
    db = _db()
    forced = tuple(s for s in (a.force_fail or os.environ.get("FLEET_FORCE_FAIL", "")).split(",") if s)
    if a.task_id:  # relay worker / approved task
        t = db.get_task(a.task_id)
        if not t:
            _print({"error": f"unknown task {a.task_id}"})
            return config.EXIT_FAILED
        if not db.claim(a.task_id, ("pending",), "running"):
            _print({"error": f"task {a.task_id} is {t['status']}, not pending"})
            return config.EXIT_FAILED
        return _execute(db, a.task_id, forced)
    if not a.charter or not a.task:
        _print({"error": "--charter and --task are required"})
        return config.EXIT_FAILED
    try:
        cpath = resolve(config.charters_dir(), a.charter)
        load(cpath)
    except CharterError as e:
        _print({"error": str(e)})
        return config.EXIT_FAILED
    inp = os.path.realpath(a.input) if a.input else None
    if inp and not os.path.isfile(inp):
        _print({"error": f"input not found: {a.input}"})
        return config.EXIT_FAILED
    tid = new_task_id()
    db.create_task(tid, cpath, a.task, "cli", inp, None, "running", "local operator")
    db.update_task(tid, started_at=now())
    return _execute(db, tid, forced)


def cmd_approve(a):
    db = _db()
    t = db.get_task(a.task_id)
    if not t or not db.claim(a.task_id, ("awaiting_approval",), "running"):
        _print({"error": f"task {a.task_id} is not awaiting approval",
                "status": t and t["status"]})
        return config.EXIT_FAILED
    db.update_task(a.task_id, approval=f"approved locally at {now()} (was: {t['approval']})")
    return _execute(db, a.task_id, ())


def cmd_reject(a):
    db = _db()
    if not db.claim(a.task_id, ("awaiting_approval",), "rejected"):
        _print({"error": f"task {a.task_id} is not awaiting approval"})
        return config.EXIT_FAILED
    db.update_task(a.task_id, approval=f"rejected at {now()}: {a.reason}", ended_at=now())
    _print({"task_id": a.task_id, "status": "rejected"})
    return 0


def cmd_drain(a):
    db = _db()
    reaped = db.reap()
    results = []
    for t in db.tasks_by_status("queued"):
        if db.claim(t["task_id"], ("queued",), "running"):
            code, s = runner.run(db, t["task_id"])
            db.update_task(t["task_id"], stdout_bytes=len(guard.render(s, config.fleet_home())))
            results.append({"task_id": t["task_id"], "exit_code": code, "status": s["status"]})
    _print({"drained": results, "reaped": reaped})
    codes = [r["exit_code"] for r in results]
    return max(codes) if codes else 0


def cmd_status(a):
    db = _db()
    t = db.get_task(a.task_id)
    if not t:
        _print({"error": "unknown task"})
        return config.EXIT_FAILED
    t.pop("summary", None)
    t["attempts"] = [{k: x[k] for k in ("n", "cli", "model", "exit_code", "outcome", "reason",
                                        "tokens_in", "tokens_out")} for x in db.attempts(a.task_id)]
    t["fallback_log"] = db.fallbacks(a.task_id)
    _print(t)
    return 0


def cmd_list(a):
    db = _db()
    db.reap()
    q = "SELECT task_id, charter, cli, account, status, exit_code, stdout_bytes, wall_ms FROM tasks"
    rows = [dict(r) for r in db.conn.execute(q + " ORDER BY rowid DESC LIMIT ?", (a.limit,))]
    for r in rows:
        r["charter"] = os.path.basename(r["charter"])
    _print({"tasks": rows})
    return 0


def cmd_relay(a):
    from .relay import make_server
    from .secrets import fleet_token
    tok, src = fleet_token()
    config.ensure_dirs()
    srv = make_server(a.host, a.port, tok, config.state_db())
    sys.stderr.write(f"[relay] listening on http://{a.host}:{a.port} (token from {src})\n")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


def cmd_token(a):
    from .secrets import fleet_token, keychain_set, new_token
    if a.action == "init":
        tok, src = fleet_token()
        if tok and not a.rotate:
            _print({"ok": True, "note": f"token already present in {src}; use --rotate to replace"})
            return 0
        keychain_set("FLEET_TOKEN", new_token())
        _print({"ok": True, "stored": "macOS keychain, service proj6-fleet, account FLEET_TOKEN"})
        return 0
    tok, src = fleet_token()
    if not tok:
        _print({"error": "no token; run `fleet token init`"})
        return config.EXIT_FAILED
    sys.stdout.write(tok + "\n")  # explicit request only: paste into Grok Bot's secret store
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(prog="fleet", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="run a chartered task")
    r.add_argument("--charter")
    r.add_argument("--task")
    r.add_argument("--input", help="input file, copied into the run folder")
    r.add_argument("--task-id", help="run an existing pending task (relay worker)")
    r.add_argument("--force-fail", help="comma list of chain steps to fail on purpose, e.g. claude-primary")
    r.set_defaults(fn=cmd_run)
    ap = sub.add_parser("approve", help="approve a parked write action and run it")
    ap.add_argument("task_id")
    ap.set_defaults(fn=cmd_approve)
    rj = sub.add_parser("reject")
    rj.add_argument("task_id")
    rj.add_argument("--reason", required=True)
    rj.set_defaults(fn=cmd_reject)
    sub.add_parser("drain", help="retry queued tasks").set_defaults(fn=cmd_drain)
    st = sub.add_parser("status")
    st.add_argument("task_id")
    st.set_defaults(fn=cmd_status)
    ls = sub.add_parser("list")
    ls.add_argument("--limit", type=int, default=20)
    ls.set_defaults(fn=cmd_list)
    rl = sub.add_parser("relay", help="serve the Grok Bot relay")
    rl.add_argument("--host", default=os.environ.get("FLEET_RELAY_HOST", "127.0.0.1"))
    rl.add_argument("--port", type=int, default=int(os.environ.get("FLEET_RELAY_PORT", "8787")))
    rl.set_defaults(fn=cmd_relay)
    tk = sub.add_parser("token")
    tk.add_argument("action", choices=["init", "print"])
    tk.add_argument("--rotate", action="store_true")
    tk.set_defaults(fn=cmd_token)
    a = p.parse_args(argv)
    try:
        return a.fn(a)
    except guard.StdoutCapExceeded as e:
        sys.stderr.write(f"stdout cap violated: {e}\n")
        return config.EXIT_FAILED


if __name__ == "__main__":
    sys.exit(main())
