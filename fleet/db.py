"""SQLite state for the fleet: tasks, attempts and fallback_log.

The spec's columns are kept exactly; extra columns are additive so the spec's queries still work.
"""
import json
import sqlite3
import time
from contextlib import contextmanager

SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks (
    task_id      TEXT PRIMARY KEY,
    charter      TEXT NOT NULL,
    cli          TEXT,
    account      TEXT,
    status       TEXT NOT NULL,
    started_at   TEXT,
    ended_at     TEXT,
    exit_code    INTEGER,
    -- additive columns
    task         TEXT NOT NULL,
    source       TEXT NOT NULL DEFAULT 'cli',
    input_path   TEXT,
    run_dir      TEXT,
    approval     TEXT NOT NULL DEFAULT 'not_required',
    stdout_bytes INTEGER,
    tokens_in    INTEGER,
    tokens_out   INTEGER,
    wall_ms      INTEGER,
    summary      TEXT,
    worker_pid   INTEGER
);
CREATE TABLE IF NOT EXISTS attempts (
    task_id     TEXT NOT NULL REFERENCES tasks(task_id),
    n           INTEGER NOT NULL,
    cli         TEXT NOT NULL,
    account     TEXT NOT NULL,
    model       TEXT,
    started_at  TEXT,
    ended_at    TEXT,
    exit_code   INTEGER,
    outcome     TEXT NOT NULL,
    reason      TEXT,
    tokens_in   INTEGER,
    tokens_out  INTEGER,
    raw_stdout  TEXT,
    raw_stderr  TEXT,
    PRIMARY KEY (task_id, n)
);
CREATE TABLE IF NOT EXISTS fallback_log (
    ts        TEXT NOT NULL,
    task_id   TEXT NOT NULL REFERENCES tasks(task_id),
    from_cli  TEXT NOT NULL,
    to_cli    TEXT NOT NULL,
    reason    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(status);
CREATE INDEX IF NOT EXISTS idx_fallback_task ON fallback_log(task_id);
"""


def now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime()) + f".{int(time.time() * 1000) % 1000:03d}Z"


class DB:
    def __init__(self, path: str):
        self.path = path
        self.conn = sqlite3.connect(path, timeout=30, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.execute("PRAGMA busy_timeout=30000")
        self.conn.executescript(SCHEMA)
        cols = {r[1] for r in self.conn.execute("PRAGMA table_info(tasks)")}
        if "worker_pid" not in cols:  # migrate a state.db created before this column existed
            try:
                self.conn.execute("ALTER TABLE tasks ADD COLUMN worker_pid INTEGER")
            except sqlite3.OperationalError as e:  # another process migrated first
                if "duplicate column" not in str(e):
                    raise

    @contextmanager
    def tx(self):
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            yield self.conn
            self.conn.execute("COMMIT")
        except BaseException:
            self.conn.execute("ROLLBACK")
            raise

    def create_task(self, task_id, charter, task, source, input_path, run_dir, status, approval):
        with self.tx() as c:
            c.execute(
                "INSERT INTO tasks(task_id, charter, task, source, input_path, run_dir, status, approval)"
                " VALUES (?,?,?,?,?,?,?,?)",
                (task_id, charter, task, source, input_path, run_dir, status, approval))

    def get_task(self, task_id):
        r = self.conn.execute("SELECT * FROM tasks WHERE task_id=?", (task_id,)).fetchone()
        return dict(r) if r else None

    def update_task(self, task_id, **fields):
        if not fields:
            return
        cols = ", ".join(f"{k}=?" for k in fields)
        with self.tx() as c:
            cur = c.execute(f"UPDATE tasks SET {cols} WHERE task_id=?", (*fields.values(), task_id))
            if cur.rowcount != 1:
                raise KeyError(task_id)

    def claim(self, task_id, from_statuses, to_status):
        """Atomically move a task between statuses. Returns True if this caller won the claim."""
        marks = ",".join("?" * len(from_statuses))
        with self.tx() as c:
            cur = c.execute(f"UPDATE tasks SET status=? WHERE task_id=? AND status IN ({marks})",
                            (to_status, task_id, *from_statuses))
            return cur.rowcount == 1

    def next_attempt_n(self, task_id):
        r = self.conn.execute("SELECT COALESCE(MAX(n),0)+1 FROM attempts WHERE task_id=?", (task_id,)).fetchone()
        return r[0]

    def add_attempt(self, **a):
        cols = ",".join(a)
        with self.tx() as c:
            c.execute(f"INSERT INTO attempts({cols}) VALUES ({','.join('?' * len(a))})", tuple(a.values()))

    def log_fallback(self, task_id, from_cli, to_cli, reason):
        with self.tx() as c:
            c.execute("INSERT INTO fallback_log(ts, task_id, from_cli, to_cli, reason) VALUES (?,?,?,?,?)",
                      (now(), task_id, from_cli, to_cli, reason[:500]))

    def fallbacks(self, task_id):
        return [dict(r) for r in self.conn.execute(
            "SELECT * FROM fallback_log WHERE task_id=? ORDER BY rowid", (task_id,))]

    def attempts(self, task_id):
        return [dict(r) for r in self.conn.execute(
            "SELECT * FROM attempts WHERE task_id=? ORDER BY n", (task_id,))]

    def tasks_by_status(self, status):
        return [dict(r) for r in self.conn.execute(
            "SELECT * FROM tasks WHERE status=? ORDER BY rowid", (status,))]

    def reap(self):
        """Close `running`/`pending` tasks whose recorded worker process no longer exists."""
        import os
        reaped = []
        for t in self.tasks_by_status("running") + self.tasks_by_status("pending"):
            pid, dead = t.get("worker_pid"), False
            if pid:
                try:
                    os.kill(pid, 0)
                except ProcessLookupError:
                    dead = True
                except PermissionError:
                    dead = False
            if dead and self.claim(t["task_id"], (t["status"],), "failed"):
                self.update_task(t["task_id"], exit_code=30, ended_at=now(),
                                 summary='{"note": "reaped: worker process died before finishing"}')
                reaped.append(t["task_id"])
        return reaped

    def dump(self, task_id):
        return json.dumps({"task": self.get_task(task_id), "attempts": self.attempts(task_id),
                           "fallbacks": self.fallbacks(task_id)}, indent=1)
