"""Fleet test suite (stdlib unittest). Run: python3 -m unittest discover -s tests -v

Parser tests use real claude CLI output recorded on this Mac (tests/recorded/). Relay tests are
live HTTP against a real server on an ephemeral port. Hook and scan tests run the real scripts in
a throwaway git repo; key-shaped strings are assembled at runtime so none sit in this file.
"""
import http.client
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
REC = os.path.join(ROOT, "tests", "recorded")

from fleet import config, guard, runner  # noqa: E402
from fleet.charter import CharterError, load, resolve  # noqa: E402
from fleet.db import DB  # noqa: E402
from fleet.frontmatter import FrontMatterError, split  # noqa: E402


def fake_key(prefix):  # built at runtime so this file never contains a key-shaped literal
    return prefix + "Q7x" + "9" * 12 + "Zt" * 8


class FrontMatter(unittest.TestCase):
    def test_parses_lists_and_scalars(self):
        meta, body = split("---\nname: a\nn: 3\nok: true\nl: [x, y]\nb:\n  - p\n  - q\n---\nbody\n")
        self.assertEqual(meta, {"name": "a", "n": 3, "ok": True, "l": ["x", "y"], "b": ["p", "q"]})
        self.assertEqual(body.strip(), "body")

    def test_broken_front_matter_fails_loudly(self):
        for bad in ("name: a\n---\n", "---\nname: a\n", "---\nname a\n---\n", "---\na: 1\na: 2\n---\n",
                    "---\n  - orphan\n---\n"):
            with self.assertRaises(FrontMatterError, msg=bad):
                split(bad)


class SkillValidator(unittest.TestCase):
    def run_validator(self, d):
        return subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "validate_skills.py"), d, "--expect", "7"],
                              capture_output=True, text=True)

    def test_repo_skills_all_parse(self):
        p = self.run_validator(os.path.join(ROOT, "skills"))
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn('"parsed": 7', p.stdout)

    def test_broken_skill_fails_install_validation(self):
        with tempfile.TemporaryDirectory() as t:
            shutil.copytree(os.path.join(ROOT, "skills"), os.path.join(t, "skills"))
            f = os.path.join(t, "skills", "verify-gate", "SKILL.md")
            text = open(f).read().replace("description:", "desc:", 1)
            open(f, "w").write(text)
            p = self.run_validator(os.path.join(t, "skills"))
            self.assertEqual(p.returncode, 1)
            self.assertIn("missing 'description'", p.stderr)

    def test_name_must_match_folder(self):
        with tempfile.TemporaryDirectory() as t:
            shutil.copytree(os.path.join(ROOT, "skills"), os.path.join(t, "skills"))
            f = os.path.join(t, "skills", "lean-returns", "SKILL.md")
            open(f, "w").write(open(f).read().replace("name: lean-returns", "name: Lean_Returns", 1))
            p = self.run_validator(os.path.join(t, "skills"))
            self.assertEqual(p.returncode, 1)


class Charters(unittest.TestCase):
    def test_both_charters_load(self):
        for n in ("outbound.md", "lead-magnet.md"):
            c = load(resolve(config.charters_dir(), n))
            self.assertTrue(c.allowed_tools)
            self.assertIn("{run_dir}", c.gate)
        self.assertTrue(load(resolve(config.charters_dir(), "lead-magnet.md")).requires_approval)

    def test_traversal_refused(self):
        for ref in ("../README.md", "/etc/passwd", "charters/../install_skills.sh", "nope.md"):
            with self.assertRaises(CharterError, msg=ref):
                resolve(config.charters_dir(), ref)


class ClaudeParser(unittest.TestCase):
    def test_real_404_is_retryable(self):
        o, reason, _ = runner._parse_claude(os.path.join(REC, "claude_404_unrecognized_model.stdout.json"),
                                            os.path.join(REC, "claude_404_unrecognized_model.stderr"), 1, False)
        self.assertEqual(o, runner.Outcome.RETRYABLE)
        self.assertIn("api_error_status=404", reason)

    def test_real_success(self):
        o, _, info = runner._parse_claude(os.path.join(REC, "claude_success.stdout.json"),
                                          os.path.join(REC, "claude_success.stderr"), 0, False)
        self.assertEqual(o, runner.Outcome.SUCCESS)
        self.assertEqual(info["result"], "OK")
        self.assertGreater(info["tokens_in"], 0)

    def test_rate_limit_text_on_stderr_is_retryable(self):
        with tempfile.TemporaryDirectory() as t:
            out, err = os.path.join(t, "o"), os.path.join(t, "e")
            open(out, "w").close()
            open(err, "w").write("API Error: 429 rate_limit_error: usage limit reached\n")
            o, _, _ = runner._parse_claude(out, err, 1, False)
            self.assertEqual(o, runner.Outcome.RETRYABLE)

    def test_timeout_is_fatal(self):
        o, _, _ = runner._parse_claude("/nonexistent", "/nonexistent", -15, True)
        self.assertEqual(o, runner.Outcome.FATAL)


class StdoutGuard(unittest.TestCase):
    def test_200kb_payload_is_spilled_and_capped(self):
        with tempfile.TemporaryDirectory() as t:
            big = {"task_id": "t", "status": "succeeded", "rows": ["x" * 100] * 2000}
            data = guard.render(big, t)
            self.assertLess(len(data), config.STDOUT_CAP)
            self.assertTrue(os.path.exists(os.path.join(t, "stdout_spill.json")))
            self.assertGreater(os.path.getsize(os.path.join(t, "stdout_spill.json")), 200_000)

    def test_small_payload_passes_through(self):
        with tempfile.TemporaryDirectory() as t:
            self.assertEqual(json.loads(guard.render({"a": 1}, t)), {"a": 1})


class Relay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from fleet.relay import make_server
        cls.home = tempfile.mkdtemp()
        os.environ["FLEET_HOME"] = cls.home
        config.ensure_dirs()
        os.makedirs(os.path.join(cls.home, "inbox"), exist_ok=True)
        with open(os.path.join(cls.home, "inbox", "leads.csv"), "w") as fh:
            fh.write("id,name\n1,Acme\n")
        cls.token = "t" * 20 + "relay-test-token-0123456789"
        cls.spawned = []
        cls.srv = make_server("127.0.0.1", 0, cls.token, config.state_db(), spawn=cls.spawned.append)
        cls.port = cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        shutil.rmtree(cls.home, ignore_errors=True)
        os.environ.pop("FLEET_HOME", None)

    def req(self, method, path, body=None, token=None, raw=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        h = {"Content-Type": "application/json"}
        if token:
            h["Authorization"] = f"Bearer {token}"
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        c.request(method, path, body=data, headers=h)
        r = c.getresponse()
        out = r.status, json.loads(r.read() or b"{}")
        c.close()
        return out

    def test_health_needs_no_token(self):
        self.assertEqual(self.req("GET", "/health")[0], 200)

    def test_rejects_without_token(self):
        s, b = self.req("POST", "/task", {"charter": "outbound.md", "task": "x", "approval_required": False})
        self.assertEqual(s, 401)

    def test_rejects_wrong_token(self):
        s, _ = self.req("POST", "/task", {"charter": "outbound.md", "task": "x", "approval_required": False},
                        token="wrong" * 10)
        self.assertEqual(s, 401)

    def test_read_only_task_is_dispatched(self):
        n = len(self.spawned)
        s, b = self.req("POST", "/task", {"charter": "outbound.md", "task": "dedupe and score the list",
                                          "approval_required": False, "input": "leads.csv"}, token=self.token)
        self.assertEqual(s, 202, b)
        self.assertEqual(b["status"], "pending")
        self.assertEqual(self.spawned[n:], [b["task_id"]])
        s, st = self.req("GET", f"/task/{b['task_id']}", token=self.token)
        self.assertEqual((s, st["status"]), (200, "pending"))
        # mark it done so the busy limit does not affect other tests
        DB(config.state_db()).update_task(b["task_id"], status="succeeded")

    def test_write_charter_parks_for_approval_even_if_body_says_false(self):
        n = len(self.spawned)
        s, b = self.req("POST", "/task", {"charter": "lead-magnet.md", "task": "build a checklist page",
                                          "approval_required": False}, token=self.token)
        self.assertEqual((s, b["status"]), (202, "awaiting_approval"))
        self.assertEqual(self.spawned[n:], [])

    def test_write_verb_parks_for_approval(self):
        s, b = self.req("POST", "/task", {"charter": "outbound.md", "task": "find 20 leads and email them",
                                          "approval_required": False, "input": "leads.csv"}, token=self.token)
        self.assertEqual(b["status"], "awaiting_approval")
        self.assertTrue(any("email" in w for w in b["why"]))

    def test_bad_inputs(self):
        self.assertEqual(self.req("POST", "/task", raw=b"{nope", token=self.token)[0], 400)
        self.assertEqual(self.req("POST", "/task", {"charter": "../README.md", "task": "x",
                                                    "approval_required": False}, token=self.token)[0], 422)
        self.assertEqual(self.req("POST", "/task", {"charter": "outbound.md", "task": "x"},
                                  token=self.token)[0], 422)
        self.assertEqual(self.req("POST", "/task", raw=b"x" * (65 * 1024), token=self.token)[0], 413)
        self.assertEqual(self.req("POST", "/task", {"charter": "outbound.md", "task": "x", "approval_required": False,
                                                    "input": "../../etc/passwd"}, token=self.token)[0], 422)
        self.assertEqual(self.req("GET", "/task/../../x", token=self.token)[0], 404)


    # --- MCP face of the relay (what Grok Bot's custom connector speaks) ---
    def rpc(self, method, params=None, msg_id=1, token="__own__"):
        tok = self.token if token == "__own__" else token
        msg = {"jsonrpc": "2.0", "method": method}
        if msg_id is not None:
            msg["id"] = msg_id
        if params is not None:
            msg["params"] = params
        return self.req("POST", "/mcp", msg, token=tok)

    def test_mcp_needs_token(self):
        self.assertEqual(self.rpc("tools/list", token=None)[0], 401)
        self.assertEqual(self.rpc("tools/list", token="wrong" * 10)[0], 401)

    def test_mcp_handshake_and_tools(self):
        s, b = self.rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                       "clientInfo": {"name": "t", "version": "0"}})
        self.assertEqual((s, b["result"]["protocolVersion"]), (200, "2025-06-18"))
        self.assertIn("tools", b["result"]["capabilities"])
        self.assertEqual(self.rpc("notifications/initialized", msg_id=None)[0], 202)
        s, b = self.rpc("tools/list")
        names = {t["name"] for t in b["result"]["tools"]}
        self.assertEqual(names, {"fleet_submit_task", "fleet_task_status"})  # no approve tool, by design
        submit = next(t for t in b["result"]["tools"] if t["name"] == "fleet_submit_task")
        self.assertEqual(set(submit["inputSchema"]["properties"]["charter"]["enum"]), {"outbound", "lead-magnet"})
        self.assertEqual(self.req("GET", "/mcp", token=self.token)[0], 405)

    def test_mcp_submit_keeps_approval_rules(self):
        n = len(self.spawned)
        s, b = self.rpc("tools/call", {"name": "fleet_submit_task", "arguments": {
            "charter": "outbound", "task": "find 20 leads and post about them", "approval_required": False,
            "input": "leads.csv"}})
        res = b["result"]
        self.assertFalse(res["isError"])
        self.assertEqual(res["structuredContent"]["status"], "awaiting_approval")
        self.assertEqual(self.spawned[n:], [])
        s, b = self.rpc("tools/call", {"name": "fleet_task_status",
                                       "arguments": {"task_id": res["structuredContent"]["task_id"]}})
        self.assertEqual(b["result"]["structuredContent"]["approval"][:8], "required")

    def test_mcp_submit_read_only_dispatches(self):
        n = len(self.spawned)
        s, b = self.rpc("tools/call", {"name": "fleet_submit_task", "arguments": {
            "charter": "outbound", "task": "dedupe and score the list", "approval_required": False,
            "input": "leads.csv"}})
        tid = b["result"]["structuredContent"]["task_id"]
        self.assertEqual(self.spawned[n:], [tid])
        DB(config.state_db()).update_task(tid, status="succeeded")

    def test_outbound_without_input_fails_fast_and_lists_inbox(self):
        n = len(self.spawned)
        s, b = self.req("POST", "/task", {"charter": "outbound.md", "task": "list 5 fintech companies",
                                          "approval_required": False}, token=self.token)
        self.assertEqual((s, b["inbox"]), (422, ["leads.csv"]))
        self.assertEqual(self.spawned[n:], [])  # no agent run spent on a task with no data
        b = self.rpc("tools/list")[1]
        submit = next(t for t in b["result"]["tools"] if t["name"] == "fleet_submit_task")
        self.assertIn("leads.csv", submit["inputSchema"]["properties"]["input"]["description"])

    def test_mcp_bad_calls(self):
        self.assertEqual(self.req("POST", "/mcp", raw=b"{nope", token=self.token)[1]["error"]["code"], -32700)
        self.assertEqual(self.rpc("nope/method")[1]["error"]["code"], -32601)
        self.assertEqual(self.rpc("tools/call", {"name": "fleet_approve", "arguments": {}})[1]["error"]["code"], -32602)
        b = self.rpc("tools/call", {"name": "fleet_submit_task", "arguments": {
            "charter": "../README", "task": "x", "approval_required": False}})[1]
        self.assertTrue(b["result"]["isError"])
        b = self.rpc("tools/call", {"name": "fleet_task_status", "arguments": {"task_id": "../../x"}})[1]
        self.assertTrue(b["result"]["isError"])


class SecretScanAndHook(unittest.TestCase):
    def test_scan_finds_planted_key_and_passes_clean(self):
        with tempfile.TemporaryDirectory() as t:
            open(os.path.join(t, "clean.md"), "w").write("token comes from $FLEET_TOKEN\n")
            scan = os.path.join(ROOT, "scripts", "secret_scan.sh")
            self.assertEqual(subprocess.run([scan, t], capture_output=True).returncode, 0)
            open(os.path.join(t, "leak.md"), "w").write("key = " + fake_key("xai-") + "\n")
            self.assertEqual(subprocess.run([scan, t], capture_output=True).returncode, 1)

    def test_pre_commit_hook_blocks_key(self):
        with tempfile.TemporaryDirectory() as t:
            g = lambda *a: subprocess.run(["git", "-C", t, *a], capture_output=True, text=True)  # noqa: E731
            g("init", "-q")
            g("config", "user.email", "test@localhost")
            g("config", "user.name", "test")
            os.makedirs(os.path.join(t, ".githooks"))
            shutil.copy(os.path.join(ROOT, ".githooks", "pre-commit"), os.path.join(t, ".githooks"))
            g("config", "core.hooksPath", ".githooks")
            os.makedirs(os.path.join(t, "skills", "x"))
            p = os.path.join(t, "skills", "x", "SKILL.md")
            open(p, "w").write("auth: Bearer " + fake_key("") + "\n")
            g("add", "-A")
            r = g("commit", "-qm", "leak")
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("BLOCKED", r.stderr)
            open(p, "w").write("auth header uses $FLEET_TOKEN\n")
            g("add", "-A")
            r = g("commit", "-qm", "clean")
            self.assertEqual(r.returncode, 0, r.stderr)


class Gates(unittest.TestCase):
    def test_outbound_gate_catches_invented_rows_and_wrong_counts(self):
        with tempfile.TemporaryDirectory() as run:
            for s in ("in", "out"):
                os.makedirs(os.path.join(run, s))
            src = os.path.join(ROOT, "data", "yc_companies_5000.csv")
            if not os.path.exists(src):
                self.skipTest("real dataset not built (scripts/build_dataset.py)")
            shutil.copy(src, os.path.join(run, "in"))
            import csv
            rows = list(csv.DictReader(open(src)))[:10]
            with open(os.path.join(run, "out", "a.csv"), "w", newline="") as fh:
                w = csv.DictWriter(fh, fieldnames=["id", "name"])
                w.writeheader()
                for r in rows:
                    w.writerow({"id": r["id"], "name": r["name"]})
            man = {"input_rows": 5000, "outputs": {"a.csv": 10}}
            json.dump(man, open(os.path.join(run, "out", "manifest.json"), "w"))
            gate = [sys.executable, os.path.join(ROOT, "gates", "outbound_gate.py"), run]
            self.assertEqual(subprocess.run(gate, capture_output=True).returncode, 0)
            man["outputs"]["a.csv"] = 11  # wrong count
            json.dump(man, open(os.path.join(run, "out", "manifest.json"), "w"))
            self.assertEqual(subprocess.run(gate, capture_output=True).returncode, 1)
            man["outputs"]["a.csv"] = 11
            with open(os.path.join(run, "out", "a.csv"), "a") as fh:
                fh.write("999999999,Invented Co\n")  # id not in input
            p = subprocess.run(gate, capture_output=True, text=True)
            self.assertEqual(p.returncode, 1)
            self.assertIn("1 invented", p.stdout)


class CheckerRegressions(unittest.TestCase):
    """One test per defect the independent checker reproduced (verify/out/checker_report.md)."""

    def _run_dir(self):
        src = os.path.join(ROOT, "data", "yc_companies_5000.csv")
        if not os.path.exists(src):
            self.skipTest("real dataset not built")
        run = tempfile.mkdtemp()
        for d in ("in", "out"):
            os.makedirs(os.path.join(run, d))
        shutil.copy(src, os.path.join(run, "in"))
        return run, src

    def _gate(self, run, src):
        env = dict(os.environ, FLEET_GATE_INPUT=src)
        return subprocess.run([sys.executable, os.path.join(ROOT, "gates", "outbound_gate.py"), run],
                              capture_output=True, text=True, env=env)

    def test_gate_rejects_manifest_without_csv(self):
        run, src = self._run_dir()
        open(os.path.join(run, "out", "notes.txt"), "w").write("nothing\n")
        json.dump({"input_rows": 5000, "outputs": {"notes.txt": 1}}, open(os.path.join(run, "out", "manifest.json"), "w"))
        self.assertEqual(self._gate(run, src).returncode, 1)

    def test_gate_checks_uppercase_id_column(self):
        run, src = self._run_dir()
        with open(os.path.join(run, "out", "s.csv"), "w") as fh:
            fh.write("ID,name\n999999991,Invented\n")
        json.dump({"input_rows": 5000, "outputs": {"s.csv": 1}}, open(os.path.join(run, "out", "manifest.json"), "w"))
        p = self._gate(run, src)
        self.assertEqual(p.returncode, 1)
        self.assertIn("1 invented", p.stdout)

    def test_gate_ignores_decoy_input(self):
        run, src = self._run_dir()
        with open(os.path.join(run, "in", "0decoy.csv"), "w") as fh:
            fh.write("id,name\n999999991,Invented\n")
        with open(os.path.join(run, "out", "s.csv"), "w") as fh:
            fh.write("id,name\n999999991,Invented\n")
        json.dump({"input_rows": 1, "outputs": {"s.csv": 1}}, open(os.path.join(run, "out", "manifest.json"), "w"))
        self.assertEqual(self._gate(run, src).returncode, 1)

    def test_gate_rejects_large_untraced_csv_and_unlisted_files(self):
        run, src = self._run_dir()
        with open(os.path.join(run, "out", "s.csv"), "w") as fh:
            fh.write("name\n" + "".join(f"co{i}\n" for i in range(60)))
        open(os.path.join(run, "out", "extra.csv"), "w").write("a\n1\n")
        json.dump({"input_rows": 5000, "outputs": {"s.csv": 60}}, open(os.path.join(run, "out", "manifest.json"), "w"))
        p = self._gate(run, src)
        self.assertEqual(p.returncode, 1)
        self.assertIn("unlisted", p.stdout)

    def test_write_verbs_catch_inflections(self):
        from fleet.charter import WRITE_VERBS
        for t in ("sends intros", "emails them", "DMs the founders", "posting it", "uploads the file",
                  "reach out to them", "follow up on Monday"):
            self.assertTrue(WRITE_VERBS.search(t), t)
        for t in (open(os.path.join(ROOT, "verify", "task_outbound.txt")).read(), "dedupe and score the list"):
            self.assertFalse(WRITE_VERBS.search(t), t)

    def test_agent_text_mentioning_quota_is_not_a_rate_limit(self):
        with tempfile.TemporaryDirectory() as t:
            out, err = os.path.join(t, "o"), os.path.join(t, "e")
            json.dump({"type": "result", "subtype": "error_during_execution", "is_error": True,
                       "result": "could not finish: the quota column has authentication notes", "usage": {}},
                      open(out, "w"))
            open(err, "w").close()
            o, _, _ = runner._parse_claude(out, err, 1, False)
            self.assertEqual(o, runner.Outcome.FATAL)

    def test_timeout_during_rate_limit_falls_back(self):
        with tempfile.TemporaryDirectory() as t:
            err = os.path.join(t, "e")
            open(err, "w").write("API Error: 429 rate limit, retrying in 60s\n")
            o, _, _ = runner._parse_claude(os.path.join(t, "none"), err, -15, True)
            self.assertEqual(o, runner.Outcome.RETRYABLE)

    def test_dirty_out_is_moved_aside_between_attempts(self):
        run = tempfile.mkdtemp()
        for d in ("out", "raw"):
            os.makedirs(os.path.join(run, d))
        open(os.path.join(run, "out", "partial.csv"), "w").write("id\n1\n")
        runner._reset_out(run, 1)
        self.assertEqual(os.listdir(os.path.join(run, "out")), [])
        self.assertTrue(os.path.exists(os.path.join(run, "raw", "attempt1_discarded_out", "partial.csv")))

    def test_crash_never_leaves_task_running_and_reaper_closes_dead_workers(self):
        home = tempfile.mkdtemp()
        old = os.environ.get("FLEET_HOME")
        os.environ["FLEET_HOME"] = home
        try:
            config.ensure_dirs()
            db = DB(config.state_db())
            cpath = resolve(config.charters_dir(), "outbound.md")
            db.create_task("t_crash", cpath, "x", "cli", "/nonexistent/input.csv", None, "running", "local")
            code, s = runner.run(db, "t_crash")
            self.assertEqual((code, db.get_task("t_crash")["status"]), (30, "failed"))
            self.assertIn("wrapper error", s["note"])
            dead = subprocess.Popen(["true"])
            dead.wait()
            db.create_task("t_dead", cpath, "x", "relay", None, None, "pending", "not_required")
            db.update_task("t_dead", worker_pid=dead.pid)
            self.assertEqual(db.reap(), ["t_dead"])
            self.assertEqual(db.get_task("t_dead")["status"], "failed")
        finally:
            if old is None:
                os.environ.pop("FLEET_HOME", None)
            else:
                os.environ["FLEET_HOME"] = old
            shutil.rmtree(home, ignore_errors=True)

    def test_sandbox_blocks_state_db_and_repo_writes(self):
        if not shutil.which("sandbox-exec"):
            self.skipTest("macOS only")
        home = tempfile.mkdtemp()
        old = os.environ.get("FLEET_HOME")
        os.environ["FLEET_HOME"] = home
        try:
            run = os.path.join(home, "runs", "t_sb")
            os.makedirs(run)
            open(os.path.join(home, "state.db"), "w").close()
            prof = runner.sandbox_profile(run)
            sh = lambda c: subprocess.run(["sandbox-exec", "-p", prof, "bash", "-c", c], capture_output=True).returncode  # noqa: E731
            self.assertEqual(sh(f"echo ok > {run}/x"), 0)
            self.assertNotEqual(sh(f"echo x >> {home}/state.db"), 0)
            self.assertNotEqual(sh(f"echo x > {ROOT}/gates/sandbox_probe"), 0)
            self.assertFalse(os.path.exists(os.path.join(ROOT, "gates", "sandbox_probe")))
        finally:
            if old is None:
                os.environ.pop("FLEET_HOME", None)
            else:
                os.environ["FLEET_HOME"] = old
            shutil.rmtree(home, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
