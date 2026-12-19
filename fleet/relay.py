"""Grok Bot -> fleet relay.

POST /task        Authorization: Bearer <FLEET_TOKEN>, body {charter, task, approval_required[, input]}
GET  /task/<id>   lean status for a task
GET  /health      liveness, no auth

Any write action (charter requires approval, body asks for approval, or the task text contains
an outward write verb) is parked as awaiting_approval. Only a human at this Mac can release it
with `fleet approve <task_id>`: the relay token cannot approve, so the bot cannot approve itself.
"""
import hmac
import json
import os
import re
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import config
from .charter import WRITE_VERBS, CharterError, load, resolve
from .db import DB
from .ids import new_task_id

MAX_BODY = 64 * 1024
MAX_TASK_CHARS = 8000
ID_RE = re.compile(r"^t_[0-9]{8}T[0-9]{6}_[0-9a-f]{8}$")


def approval_needed(charter, body_flag, task_text):
    reasons = []
    if charter.requires_approval:
        reasons.append("charter requires approval")
    if body_flag:
        reasons.append("request asked for approval")
    m = WRITE_VERBS.search(task_text)
    if m:
        reasons.append(f"write verb in task: {m.group(0)!r}")
    return reasons


def spawn_worker(task_id):
    log = os.path.join(config.runs_dir(), f"{task_id}.worker.log")
    with open(log, "ab") as fh:
        p = subprocess.Popen([sys.executable, "-m", "fleet", "run", "--task-id", task_id],
                             cwd=config.PROJECT_ROOT, stdout=fh, stderr=subprocess.STDOUT,
                             stdin=subprocess.DEVNULL, start_new_session=True)
    return p.pid


class Handler(BaseHTTPRequestHandler):
    server_version = "fleet-relay/1"
    timeout = 15  # seconds per socket read; a slow client cannot pin a thread
    token = None
    db_path = None
    spawn = staticmethod(spawn_worker)

    def log_message(self, fmt, *args):  # never log headers (they carry the token)
        sys.stderr.write(f"[relay] {self.address_string()} {fmt % args}\n")

    def _send(self, code, obj, extra=None):
        data = (json.dumps(obj) + "\n").encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _authed(self):
        scheme, _, cred = self.headers.get("Authorization", "").partition(" ")
        if scheme.lower() != "bearer" or not cred.strip():
            return False
        return hmac.compare_digest(cred.strip().encode(), self.token.encode())

    def _deny(self):
        self._send(401, {"error": "missing or invalid bearer token"}, {"WWW-Authenticate": "Bearer"})

    def do_GET(self):
        if self.path == "/health":
            return self._send(200, {"ok": True})
        if not self._authed():
            return self._deny()
        m = re.fullmatch(r"/task/([^/]+)", self.path)
        if not m or not ID_RE.match(m.group(1)):
            return self._send(404, {"error": "not found"})
        db = DB(self.db_path)
        t = db.get_task(m.group(1))
        if not t:
            return self._send(404, {"error": "unknown task"})
        keep = ("task_id", "status", "approval", "exit_code", "cli", "account", "started_at", "ended_at")
        out = {k: t[k] for k in keep}
        out["fallbacks"] = [f"{f['from_cli']} -> {f['to_cli']}" for f in db.fallbacks(t["task_id"])]
        try:
            out["result_preview"] = json.loads(t["summary"] or "{}").get("result_preview", "")[:1500]
        except ValueError:
            out["result_preview"] = ""
        return self._send(200, out)

    def do_POST(self):
        if self.path != "/task":
            return self._send(404, {"error": "not found"})
        if not self._authed():
            return self._deny()
        try:
            n = int(self.headers.get("Content-Length", ""))
        except ValueError:
            return self._send(411, {"error": "Content-Length required"})
        if n <= 0 or n > MAX_BODY:
            return self._send(413, {"error": f"body must be 1..{MAX_BODY} bytes"})
        try:
            body = json.loads(self.rfile.read(n))
        except ValueError:
            return self._send(400, {"error": "body is not JSON"})
        if not isinstance(body, dict):
            return self._send(400, {"error": "body must be a JSON object"})
        charter_ref, task = body.get("charter"), body.get("task")
        flag = body.get("approval_required")
        if not isinstance(charter_ref, str) or not isinstance(task, str) or not task.strip():
            return self._send(422, {"error": "charter and task must be non-empty strings"})
        if not isinstance(flag, bool):
            return self._send(422, {"error": "approval_required must be true or false"})
        if len(task) > MAX_TASK_CHARS:
            return self._send(422, {"error": f"task longer than {MAX_TASK_CHARS} characters"})
        input_path = None
        if body.get("input") is not None:
            inbox = os.path.realpath(os.path.join(config.fleet_home(), "inbox"))
            cand = os.path.realpath(os.path.join(inbox, str(body["input"])))
            if os.path.dirname(cand) != inbox or not os.path.isfile(cand):
                return self._send(422, {"error": "input must name a file directly inside ~/fleet/inbox"})
            input_path = cand
        try:
            cpath = resolve(config.charters_dir(), charter_ref)
            charter = load(cpath)
        except CharterError as e:
            return self._send(422, {"error": str(e)})
        db = DB(self.db_path)
        db.reap()
        running = len(db.tasks_by_status("running")) + len(db.tasks_by_status("pending"))
        if running >= int(os.environ.get("FLEET_MAX_RUNNING", "2")):
            return self._send(429, {"error": "fleet busy, retry later"}, {"Retry-After": "60"})
        reasons = approval_needed(charter, flag, task)
        tid = new_task_id()
        if reasons:
            db.create_task(tid, cpath, task, "relay", input_path, None, "awaiting_approval",
                           "required: " + "; ".join(reasons))
            return self._send(202, {"task_id": tid, "status": "awaiting_approval", "why": reasons,
                                    "next": f"a human runs `fleet approve {tid}` on the fleet Mac"})
        db.create_task(tid, cpath, task, "relay", input_path, None, "pending", "not_required")
        try:
            pid = self.spawn(tid)
            if isinstance(pid, int):
                db.update_task(tid, worker_pid=pid)
        except OSError as e:
            db.update_task(tid, status="failed", exit_code=30, summary=json.dumps({"note": f"spawn failed: {e}"}))
            return self._send(500, {"task_id": tid, "error": "could not start worker"})
        return self._send(202, {"task_id": tid, "status": "pending"})

    do_PUT = do_DELETE = do_PATCH = lambda self: self._send(405, {"error": "method not allowed"})


def make_server(host, port, token, db_path, spawn=None):
    if not token or len(token) < 32:
        raise SystemExit("relay refuses to start: FLEET_TOKEN missing or shorter than 32 chars "
                         "(run `fleet token init`)")
    handler = type("BoundHandler", (Handler,), {"token": token, "db_path": db_path})
    if spawn:
        handler.spawn = staticmethod(spawn)
    return ThreadingHTTPServer((host, port), handler)
