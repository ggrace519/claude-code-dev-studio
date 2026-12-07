"""ccds-loops hooks: session/stop gates, risk guard, handoff writer, edit tripwire."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from helpers import SCRIPTS, HOOKS_SRC, write, read


@unittest.skipUnless(shutil.which("bash")
                     and os.path.isdir(HOOKS_SRC),
                     "hook scripts are bash (POSIX shells only)")
class TestLoopHooks(unittest.TestCase):
    """Behavioral tests for the ccds-loops hook scripts (source tree —
    plugins/ is a generated copy of these)."""

    def setUp(self):
        self.proj = tempfile.mkdtemp(prefix="ccds-hooks-test-")
        self.addCleanup(shutil.rmtree, self.proj, ignore_errors=True)
        os.makedirs(os.path.join(self.proj, ".claude"))

    def hook(self, script):
        return subprocess.run(
            ["bash", os.path.join(HOOKS_SRC, script)],
            input="{}", capture_output=True, text=True,
            env={**os.environ, "CLAUDE_PROJECT_DIR": self.proj})

    def set_gate(self, line):
        write(os.path.join(self.proj, ".claude", "loop-gate.cmd"), line + "\n")

    def test_session_start_points_at_handoff_when_present(self):
        # ADR-0011: the "continue step reads handoff.md on boot" wiring lives in
        # this hook, not the compliance-measured skill body.
        write(os.path.join(self.proj, ".claude", "handoff.md"), "# snapshot\n")
        r = self.hook("session-start.sh")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(".claude/handoff.md", r.stdout)

    def test_session_start_silent_on_handoff_when_absent(self):
        r = self.hook("session-start.sh")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("handoff.md", r.stdout)

    def test_session_start_emits_loop_index(self):
        r = self.hook("session-start.sh")
        self.assertEqual(r.returncode, 0, r.stderr)
        for name in ("loop-verify", "loop-debug", "loop-review", "loop-parallel",
                     "loop-long-horizon", "loop-compound"):
            self.assertIn(name, r.stdout)

    def test_stop_gate_noop_without_gate_file(self):
        self.assertEqual(self.hook("stop-gate.sh").returncode, 0)

    def test_stop_gate_blocks_on_failing_check(self):
        self.set_gate("echo boom >&2; exit 3")
        r = self.hook("stop-gate.sh")
        self.assertEqual(r.returncode, 2)
        self.assertIn("loop-gate: check failed (exit 3)", r.stderr)
        self.assertIn("boom", r.stderr)

    def test_stop_gate_allows_on_passing_check(self):
        self.set_gate("true")
        self.assertEqual(self.hook("stop-gate.sh").returncode, 0)

    def test_stop_gate_runs_first_line_only(self):
        canary = os.path.join(self.proj, "canary")
        write(os.path.join(self.proj, ".claude", "loop-gate.cmd"),
              f"true\ntouch {canary}\n")
        r = self.hook("stop-gate.sh")
        self.assertEqual(r.returncode, 0)
        self.assertFalse(os.path.exists(canary), "second line must not run")


EVIDENCE_GATE = os.path.join(HOOKS_SRC, "stop-evidence-gate.py")


@unittest.skipUnless(os.path.isfile(EVIDENCE_GATE),
                     "stop-evidence-gate.py not on this branch yet")
class TestEvidenceGate(unittest.TestCase):
    """The delivery gate (Primitive 1): a Stop hook that blocks turn-end unless
    the open cycle has an evidence artifact carrying a PASS/FAIL verdict.

    Opt-in: disarmed (exit 0) with no cycle marker; armed by .claude/loop-cycle
    or CCDS_LOOP_CYCLE. python3 hook, so this runs wherever python3 does."""

    def setUp(self):
        self.proj = tempfile.mkdtemp(prefix="ccds-evidence-test-")
        self.addCleanup(shutil.rmtree, self.proj, ignore_errors=True)
        os.makedirs(os.path.join(self.proj, ".claude"))

    def gate(self, cycle_env=None):
        env = {k: v for k, v in os.environ.items() if k != "CCDS_LOOP_CYCLE"}
        env["CLAUDE_PROJECT_DIR"] = self.proj
        if cycle_env is not None:
            env["CCDS_LOOP_CYCLE"] = cycle_env
        return subprocess.run([sys.executable, EVIDENCE_GATE],
                              input="{}", capture_output=True, text=True, env=env)

    def arm_marker(self, cycle_id):
        write(os.path.join(self.proj, ".claude", "loop-cycle"), cycle_id + "\n")

    def write_evidence(self, cycle_id, **fields):
        payload = {"cycle_id": cycle_id, "verdict": "PASS", "task": "t",
                   "proof": {"cmd": "pytest", "count": "42/42"}, "agent": "x"}
        payload.update(fields)
        write(os.path.join(self.proj, ".claude", "evidence", cycle_id + ".json"),
              json.dumps(payload))

    def test_disarmed_is_noop(self):
        # No marker, no env -> gate must not block an ad-hoc session.
        self.assertEqual(self.gate().returncode, 0)

    def test_armed_without_evidence_blocks(self):
        self.arm_marker("cyc-1")
        r = self.gate()
        self.assertEqual(r.returncode, 2)
        self.assertIn("no evidence artifact", r.stderr)
        self.assertIn("cyc-1", r.stderr)

    def test_valid_pass_verdict_allows(self):
        self.arm_marker("cyc-1")
        self.write_evidence("cyc-1", verdict="PASS")
        r = self.gate()
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_fail_verdict_also_allows(self):
        # Honest FAIL is compliance; blocking it would teach the model to omit.
        self.arm_marker("cyc-1")
        self.write_evidence("cyc-1", verdict="FAIL")
        self.assertEqual(self.gate().returncode, 0)

    def test_missing_verdict_field_blocks(self):
        self.arm_marker("cyc-1")
        self.write_evidence("cyc-1", verdict=None)
        r = self.gate()
        self.assertEqual(r.returncode, 2)
        self.assertIn("valid\nverdict".replace("\n", " "), r.stderr.replace("\n", " "))

    def test_bogus_verdict_value_blocks(self):
        self.arm_marker("cyc-1")
        self.write_evidence("cyc-1", verdict="DONE")
        self.assertEqual(self.gate().returncode, 2)

    def test_malformed_json_blocks(self):
        self.arm_marker("cyc-1")
        write(os.path.join(self.proj, ".claude", "evidence", "cyc-1.json"),
              "{not json")
        r = self.gate()
        self.assertEqual(r.returncode, 2)
        self.assertIn("invalid JSON", r.stderr)

    def test_stale_cycle_id_mismatch_blocks(self):
        # Evidence file for cyc-1 must not satisfy an open cycle of cyc-2.
        self.arm_marker("cyc-2")
        self.write_evidence("cyc-1", verdict="PASS")  # wrong file name AND id
        write(os.path.join(self.proj, ".claude", "evidence", "cyc-2.json"),
              json.dumps({"cycle_id": "cyc-1", "verdict": "PASS"}))
        r = self.gate()
        self.assertEqual(r.returncode, 2)
        self.assertIn("does not match", r.stderr)

    def test_env_var_arms_the_gate(self):
        # CCDS_LOOP_CYCLE arms even with no marker file.
        r = self.gate(cycle_env="cyc-env")
        self.assertEqual(r.returncode, 2)
        self.assertIn("cyc-env", r.stderr)

    def test_env_var_overrides_marker(self):
        self.arm_marker("cyc-marker")
        self.write_evidence("cyc-env", verdict="PASS")
        r = self.gate(cycle_env="cyc-env")
        self.assertEqual(r.returncode, 0, r.stderr)


RISK_GUARD = os.path.join(HOOKS_SRC, "pretooluse-risk-guard.py")


@unittest.skipUnless(os.path.isfile(RISK_GUARD),
                     "pretooluse-risk-guard.py not on this branch yet")
class TestRiskGuard(unittest.TestCase):
    """Primitive 2: PreToolUse Bash guard. Deny-list hit -> exit 2 (block);
    fleet-SSH loop -> exit 1 (non-blocking WARN); benign -> exit 0. Runs the
    real hook against the real shipped risk-deny-list.txt."""

    def guard(self, command, tool_name="Bash"):
        payload = {"tool_name": tool_name, "tool_input": {"command": command}}
        return subprocess.run([sys.executable, RISK_GUARD],
                              input=json.dumps(payload),
                              capture_output=True, text=True)

    # --- deny-list: every mandated pattern must block (exit 2) ---
    DENY = [
        "rm -rf /",
        "rm -rf /*",
        "sudo rm -fr  /  ",
        "rm -rf *",
        "mkfs.ext4 /dev/sda1",
        "dd if=/dev/zero of=/dev/sda bs=1M",
        ":(){ :|:& };:",
        'psql -c "DROP DATABASE prod"',
        "DROP TABLE users",
        "TRUNCATE TABLE sessions",
        'psql -c "TRUNCATE users;"',
        "zpool destroy tank",
    ]

    def test_denylist_patterns_block(self):
        for cmd in self.DENY:
            r = self.guard(cmd)
            self.assertEqual(r.returncode, 2, "should BLOCK: %r\n%s" % (cmd, r.stderr))
            self.assertIn("BLOCKED", r.stderr)

    # --- benign commands must pass untouched (exit 0) ---
    ALLOW = [
        "ls -la",
        "git status",
        "rm -rf ./build",
        "rm -rf /tmp/mycache",
        "dd if=/dev/zero of=./disk.img bs=1M count=100",
        "truncate -s 0 app.log",
        "ssh web1 uptime",
        "grep -rf patterns.txt src/",
        'psql -h localhost -c "SELECT * FROM users"',
    ]

    def test_benign_commands_allowed(self):
        for cmd in self.ALLOW:
            r = self.guard(cmd)
            self.assertEqual(r.returncode, 0, "should ALLOW: %r\n%s" % (cmd, r.stderr))

    # --- fleet SSH loops: non-blocking WARN (exit 1) ---
    def test_fleet_ssh_loop_warns_nonblocking(self):
        r = self.guard("for h in web1 web2 web3; do ssh $h uptime; done")
        self.assertEqual(r.returncode, 1)
        self.assertIn("WARN", r.stderr)

    def test_parallel_ssh_warns(self):
        r = self.guard("parallel-ssh -h hosts.txt uptime")
        self.assertEqual(r.returncode, 1)

    # --- robustness: never block on our own failure / non-Bash / empty ---
    def test_deny_beats_warn_when_both_match(self):
        # a fleet loop that also drops a table must BLOCK, not merely warn
        r = self.guard("for h in db1 db2; do ssh $h 'psql -c \"DROP TABLE t\"'; done")
        self.assertEqual(r.returncode, 2, r.stderr)

    def test_non_bash_tool_is_inert(self):
        r = self.guard("rm -rf /", tool_name="Read")
        self.assertEqual(r.returncode, 0)

    def test_empty_command_allowed(self):
        r = self.guard("   ")
        self.assertEqual(r.returncode, 0)

    def test_malformed_stdin_fails_open(self):
        r = subprocess.run([sys.executable, RISK_GUARD],
                           input="not json", capture_output=True, text=True)
        self.assertEqual(r.returncode, 0)


HANDOFF_HOOK = os.path.join(HOOKS_SRC, "precompact-handoff.py")


@unittest.skipUnless(os.path.isfile(HANDOFF_HOOK),
                     "precompact-handoff.py not on this branch yet")
class TestHandoffWriter(unittest.TestCase):
    """Primitive 3: PreCompact hook snapshots operational state to
    .claude/handoff.md so a compacted/fresh context can rebuild bearings."""

    def setUp(self):
        self.proj = tempfile.mkdtemp(prefix="ccds-handoff-test-")
        self.addCleanup(shutil.rmtree, self.proj, ignore_errors=True)
        os.makedirs(os.path.join(self.proj, ".claude"))

    def run_hook(self, trigger="auto", cycle_env=None):
        env = {k: v for k, v in os.environ.items() if k != "CCDS_LOOP_CYCLE"}
        env["CLAUDE_PROJECT_DIR"] = self.proj
        if cycle_env is not None:
            env["CCDS_LOOP_CYCLE"] = cycle_env
        return subprocess.run(
            [sys.executable, HANDOFF_HOOK],
            input=json.dumps({"trigger": trigger, "cwd": self.proj}),
            capture_output=True, text=True, env=env)

    def handoff(self):
        return read(os.path.join(self.proj, ".claude", "handoff.md"))

    def git(self, *args):
        subprocess.run(["git", *args], cwd=self.proj,
                       capture_output=True, text=True, check=True)

    def init_repo(self):
        self.git("init", "-q")
        self.git("config", "user.email", "t@t.t")
        self.git("config", "user.name", "t")
        write(os.path.join(self.proj, "a.txt"), "one\n")
        self.git("add", "a.txt")
        self.git("commit", "-q", "-m", "first commit")

    def add_evidence(self, cycle_id, verdict, task):
        write(os.path.join(self.proj, ".claude", "evidence", cycle_id + ".json"),
              json.dumps({"cycle_id": cycle_id, "verdict": verdict,
                          "task": task, "proof": {}, "agent": "x",
                          "ts": "2026-07-06T10:00:00"}))

    def test_writes_handoff_always_exit_0(self):
        r = self.run_hook()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(os.path.isfile(os.path.join(self.proj, ".claude", "handoff.md")))

    def test_records_cycle_and_trigger(self):
        self.run_hook(trigger="manual", cycle_env="ship-auth")
        h = self.handoff()
        self.assertIn("ship-auth", h)
        self.assertIn("compaction trigger: manual", h)

    def test_lists_recent_evidence_with_verdicts(self):
        self.add_evidence("cyc-1", "PASS", "wire the gate")
        self.add_evidence("cyc-2", "FAIL", "flaky smoke")
        self.run_hook()
        h = self.handoff()
        self.assertIn("cyc-1", h)
        self.assertIn("PASS", h)
        self.assertIn("cyc-2", h)
        self.assertIn("FAIL", h)
        self.assertIn("wire the gate", h)

    def test_captures_git_state(self):
        self.init_repo()
        # an uncommitted change so status --short is non-empty
        write(os.path.join(self.proj, "b.txt"), "two\n")
        self.run_hook()
        h = self.handoff()
        self.assertIn("first commit", h)          # last-5 commits
        self.assertIn("b.txt", h)                 # git status --short

    def test_non_git_dir_is_noted_not_fatal(self):
        r = self.run_hook()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("not a git repo", self.handoff())

    def test_overwrites_prior_snapshot(self):
        self.run_hook(cycle_env="cyc-old")
        self.run_hook(cycle_env="cyc-new")
        h = self.handoff()
        self.assertIn("cyc-new", h)
        self.assertNotIn("cyc-old", h)


LOOP_EDIT_HOOK = os.path.join(SCRIPTS, "hooks", "loop-skill-edited.py")


@unittest.skipUnless(os.path.isfile(LOOP_EDIT_HOOK),
                     "loop-skill-edited.py not on this branch yet")
class TestLoopSkillEditedHook(unittest.TestCase):
    """PostToolUse tripwire: reminds that the live compliance baseline goes
    stale when loop-* wording changes. Tripwire, not gate: always exit 0."""

    def hook(self, stdin_text):
        return subprocess.run([sys.executable, LOOP_EDIT_HOOK],
                              input=stdin_text, capture_output=True, text=True)

    def test_fires_on_loop_skill_edit(self):
        r = self.hook(json.dumps(
            {"tool_input": {"file_path": "/x/skills/loop-verify/SKILL.md"}}))
        self.assertEqual(r.returncode, 0)
        out = json.loads(r.stdout)
        self.assertIn("eval-loop-compliance.py",
                      out["hookSpecificOutput"]["additionalContext"])

    def test_fires_on_scenario_edit_windows_path(self):
        r = self.hook(json.dumps(
            {"tool_input": {"file_path": "D:\\r\\evals\\loop-compliance\\scenarios.json"}}))
        self.assertIn("additionalContext", r.stdout)

    def test_silent_on_non_loop_edit(self):
        r = self.hook(json.dumps(
            {"tool_input": {"file_path": "/x/skills/saas-billing/SKILL.md"}}))
        self.assertEqual((r.returncode, r.stdout), (0, ""))

    def test_silent_on_loop_reference_edit(self):
        # References are NOT injected by the compliance eval — editing one is not
        # a baseline change, so the tripwire must stay quiet (WATCHED = */SKILL.md).
        r = self.hook(json.dumps({"tool_input": {"file_path":
            "/x/skills/loop-long-horizon/references/state-files.md"}}))
        self.assertEqual((r.returncode, r.stdout), (0, ""))

    def test_silent_on_malformed_input(self):
        r = self.hook("not json at all")
        self.assertEqual((r.returncode, r.stdout), (0, ""))
