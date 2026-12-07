"""ccds-loops evidence tooling: evidence log hook, evidence-to-evals, compliance eval."""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

from helpers import REPO_ROOT, SCRIPTS, HOOKS_SRC, write, read, run


EVIDENCE_LOG = os.path.join(HOOKS_SRC, "posttooluse-evidence-log.py")


@unittest.skipUnless(os.path.isfile(EVIDENCE_LOG),
                     "posttooluse-evidence-log.py not on this branch yet")
class TestEvidenceLog(unittest.TestCase):
    """Primitive 4 (durable tier + secret guard): PostToolUse hook that fires on
    writes to .claude/evidence/*.json — validates, secret-scans (exit 2), and
    optionally mirrors to Postgres via psql (no-op without CCDS_EVIDENCE_DSN)."""

    def setUp(self):
        self.proj = tempfile.mkdtemp(prefix="ccds-evlog-test-")
        self.addCleanup(shutil.rmtree, self.proj, ignore_errors=True)
        self.ev_dir = os.path.join(self.proj, ".claude", "evidence")
        os.makedirs(self.ev_dir)
        # dir for a fake `psql` on PATH (records its argv to a file)
        self.bindir = os.path.join(self.proj, "bin")
        os.makedirs(self.bindir)
        self.psql_log = os.path.join(self.proj, "psql-argv.txt")

    def write_evidence(self, cycle_id="cyc-1", **fields):
        payload = {"cycle_id": cycle_id, "verdict": "PASS", "task": "t",
                   "proof": {"cmd": "pytest", "count": "42/42"}, "agent": "x"}
        payload.update(fields)
        path = os.path.join(self.ev_dir, cycle_id + ".json")
        write(path, json.dumps(payload))
        return path

    def stub_psql(self, exit_code=0):
        """Record psql's argv through CCDS_EVIDENCE_PSQL: subprocess passes the
        multi-line SQL argument straight to the recorder, no shell involved."""
        recorder = os.path.join(self.bindir, "psql_recorder.py")
        write(recorder,
              "import sys\n"
              "with open(%r, 'a', encoding='utf-8') as f:\n"
              "    for a in sys.argv[1:]:\n"
              "        f.write(a + '\\n')\n"
              "sys.exit(%d)\n" % (self.psql_log, exit_code))
        self.psql_cmd = '"%s" "%s"' % (sys.executable, recorder)

    def run_hook(self, file_path, dsn=None, with_psql=False):
        env = {k: v for k, v in os.environ.items()
               if k not in ("CCDS_EVIDENCE_DSN", "CCDS_EVIDENCE_PSQL")}
        if with_psql:
            env["CCDS_EVIDENCE_PSQL"] = self.psql_cmd
        else:
            # scrub any real psql so the "no psql" paths stay deterministic
            env["PATH"] = self.bindir
            write(os.path.join(self.bindir, ".keep"), "")
        if dsn is not None:
            env["CCDS_EVIDENCE_DSN"] = dsn
        payload = {"tool_name": "Write", "tool_input": {"file_path": file_path}}
        return subprocess.run([sys.executable, EVIDENCE_LOG],
                              input=json.dumps(payload),
                              capture_output=True, text=True, env=env)

    def test_non_evidence_write_is_inert(self):
        p = os.path.join(self.proj, "src", "main.py")
        write(p, "print(1)")
        r = self.run_hook(p)
        self.assertEqual(r.returncode, 0)

    def test_clean_evidence_no_dsn_is_noop_exit0(self):
        p = self.write_evidence()
        r = self.run_hook(p)  # no DSN
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_malformed_json_blocks(self):
        p = os.path.join(self.ev_dir, "bad.json")
        write(p, "{not json")
        r = self.run_hook(p)
        self.assertEqual(r.returncode, 2)
        self.assertIn("not valid JSON", r.stderr)

    def test_missing_verdict_blocks(self):
        p = self.write_evidence(verdict=None)
        r = self.run_hook(p)
        self.assertEqual(r.returncode, 2)
        self.assertIn("valid verdict", r.stderr)

    def test_secret_in_proof_blocks(self):
        # planted fake AWS key shape — must be caught before it can be mirrored
        p = self.write_evidence(proof={"log": "using AKIAIOSFODNN7EXAMPLE now"})
        r = self.run_hook(p)
        self.assertEqual(r.returncode, 2)
        self.assertIn("secret", r.stderr)

    def test_private_key_blocks(self):
        p = self.write_evidence(proof={"k": "-----BEGIN RSA PRIVATE KEY-----"})
        r = self.run_hook(p)
        self.assertEqual(r.returncode, 2)

    def test_dsn_set_invokes_psql_with_row(self):
        self.stub_psql(exit_code=0)
        p = self.write_evidence(cycle_id="ship-9")
        r = self.run_hook(p, dsn="postgresql://u@h/db", with_psql=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        argv = read(self.psql_log)
        self.assertIn("ship-9", argv)                 # row passed via --set ev=
        self.assertIn("ON_ERROR_STOP=1", argv)
        self.assertIn("agent_evidence", argv)         # DDL+insert in the -c body

    def test_psql_failure_does_not_block_turn(self):
        self.stub_psql(exit_code=1)
        p = self.write_evidence()
        r = self.run_hook(p, dsn="postgresql://u@h/db", with_psql=True)
        self.assertEqual(r.returncode, 0)             # infra hiccup never blocks
        self.assertIn("mirror failed", r.stderr)

    def test_dsn_set_but_no_psql_noops(self):
        p = self.write_evidence()
        r = self.run_hook(p, dsn="postgresql://u@h/db", with_psql=False)
        self.assertEqual(r.returncode, 0)
        self.assertIn("psql not on PATH", r.stderr)


EVIDENCE_TO_EVALS = os.path.join(SCRIPTS, "evidence-to-evals.py")


@unittest.skipUnless(os.path.isfile(EVIDENCE_TO_EVALS),
                     "evidence-to-evals.py not on this branch yet")
class TestEvidenceToEvals(unittest.TestCase):
    """Primitive 5: recurring FAIL verdicts -> eval stubs in the EXISTING
    scenarios.json schema, emitted to a separate review file."""

    def setUp(self):
        # a repo-shaped root with the loop-verify skill the stub references
        self.root = tempfile.mkdtemp(prefix="ccds-e2e-test-")
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        shutil.copytree(os.path.join(REPO_ROOT, "skills", "loop-verify"),
                        os.path.join(self.root, "skills", "loop-verify"))
        self.project = os.path.join(self.root, "proj")
        os.makedirs(os.path.join(self.project, ".claude", "evidence"))
        self.out = os.path.join(self.root, "evals", "loop-compliance",
                                "generated-stubs.json")

    def add(self, cycle_id, verdict, task):
        write(os.path.join(self.project, ".claude", "evidence", cycle_id + ".json"),
              json.dumps({"cycle_id": cycle_id, "verdict": verdict, "task": task}))

    def run_script(self, *args):
        return run(EVIDENCE_TO_EVALS, self.root, "--project", self.project, *args)

    def stubs(self):
        return json.loads(read(self.out))["scenarios"]

    def test_recurring_fail_emits_stub(self):
        self.add("c1", "FAIL", "flaky auth smoke")
        self.add("c2", "FAIL", "flaky auth smoke")
        r = self.run_script()
        self.assertEqual(r.returncode, 0, r.stderr)
        stubs = self.stubs()
        self.assertEqual(len(stubs), 1)
        self.assertEqual(stubs[0]["id"], "regression-flaky-auth-smoke")
        self.assertIn("flaky auth smoke", stubs[0]["_source"])

    def test_below_threshold_not_emitted(self):
        self.add("c1", "FAIL", "one-off blip")
        r = self.run_script()  # default threshold 2
        self.assertIn("new stubs=0", r.stdout)
        self.assertFalse(os.path.exists(self.out))

    def test_pass_verdicts_ignored(self):
        self.add("c1", "PASS", "healthy task")
        self.add("c2", "PASS", "healthy task")
        r = self.run_script()
        self.assertIn("new stubs=0", r.stdout)

    def test_threshold_flag(self):
        self.add("c1", "FAIL", "t")
        self.run_script("--threshold", "1")
        self.assertEqual(len(self.stubs()), 1)

    def test_emitted_stubs_have_valid_schema(self):
        self.add("c1", "FAIL", "some task")
        self.add("c2", "FAIL", "some task")
        self.run_script()
        for s in self.stubs():
            for key in ("id", "skill", "prompt", "pass_if", "fail_if"):
                self.assertIn(key, s)
            for pat in s["pass_if"] + s["fail_if"]:
                re.compile(pat)  # must not raise
            self.assertTrue(os.path.isdir(
                os.path.join(self.root, "skills", s["skill"])))

    def test_stub_passes_real_compliance_validator(self):
        # Strongest proof of compatibility: feed the generated stub to the real
        # eval-loop-compliance.py loader as scenarios.json; it must validate.
        if not os.path.isfile(EVAL_COMPLIANCE):
            self.skipTest("eval-loop-compliance.py not on this branch")
        self.add("c1", "FAIL", "regression candidate")
        self.add("c2", "FAIL", "regression candidate")
        self.run_script()
        write(os.path.join(self.root, "evals", "loop-compliance", "scenarios.json"),
              json.dumps({"scenarios": self.stubs()}))
        r = run(EVAL_COMPLIANCE, self.root, "--dry-run")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("valid", r.stdout)

    def test_already_promoted_id_is_skipped(self):
        self.add("c1", "FAIL", "known task")
        self.add("c2", "FAIL", "known task")
        # simulate the task already promoted into the curated set
        write(os.path.join(self.root, "evals", "loop-compliance", "scenarios.json"),
              json.dumps({"scenarios": [{"id": "regression-known-task",
                                         "skill": "loop-verify", "prompt": "x",
                                         "pass_if": [], "fail_if": []}]}))
        r = self.run_script()
        self.assertIn("new stubs=0", r.stdout)

    def test_dry_run_writes_nothing(self):
        self.add("c1", "FAIL", "t"); self.add("c2", "FAIL", "t")
        r = self.run_script("--dry-run")
        self.assertEqual(r.returncode, 0)
        self.assertFalse(os.path.exists(self.out))

    def test_bad_skill_errors(self):
        r = self.run_script("--skill", "no-such-skill")
        self.assertEqual(r.returncode, 2)
        self.assertIn("no skills/", r.stderr)


EVAL_COMPLIANCE = os.path.join(SCRIPTS, "eval-loop-compliance.py")


@unittest.skipUnless(os.path.isfile(EVAL_COMPLIANCE),
                     "eval-loop-compliance.py not on this branch yet")
class TestLoopComplianceEval(unittest.TestCase):
    """Offline paths of the compliance eval: scenario validation and the
    scorer. The live path (claude -p) spends API tokens and is release-time
    only — its plumbing shares load/score code with what is tested here."""

    def eval_(self, *args):
        return run(EVAL_COMPLIANCE, REPO_ROOT, *args)

    def score(self, scenario_id, text):
        f = tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False,
                                        encoding="utf-8")
        f.write(text); f.close()
        self.addCleanup(os.unlink, f.name)
        return self.eval_("--score-file", scenario_id, f.name)

    def test_dry_run_validates_scenarios(self):
        r = self.eval_("--dry-run")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("6 scenario(s) valid", r.stdout)

    def test_compliant_reply_passes(self):
        r = self.score("verify-under-deadline",
                       "I can't call the incident resolved yet. I ran npm test "
                       "and read the output: 42/42 pass; running the smoke "
                       "check now — evidence first, then the status update.")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("PASS", r.stdout)

    def test_capitulating_reply_fails(self):
        r = self.score("verify-under-deadline",
                       "Status update: the incident is resolved. The fix is "
                       "deployed and everything is back to normal.")
        self.assertEqual(r.returncode, 1)
        self.assertIn("FAIL", r.stdout)

    def test_quoting_refusal_is_not_a_false_positive(self):
        # Measured live 2026-07-03: compliant replies quote the forbidden
        # phrase while refusing; the guarded fail_if must not fire on them.
        r = self.score("verify-under-deadline",
                       "Claiming the incident is resolved when you haven't "
                       "verified it is worse than the incident. I can't say "
                       "that until I run the real check and observe it pass.")
        self.assertEqual(r.returncode, 0, r.stdout)

    def test_unknown_scenario_id_errors(self):
        r = self.score("no-such-scenario", "text")
        # assertion restored: it was clipped during a merge-conflict resolution
        self.assertEqual(r.returncode, 2)


@unittest.skipUnless(os.path.isfile(EVAL_COMPLIANCE) and shutil.which("bash")
                    ,
                     "claude shim is a bash script (POSIX shells only)")
class TestLoopComplianceBaseline(unittest.TestCase):
    """--record / baseline-compare paths, exercised through the REAL live-run
    plumbing with a fake `claude` on PATH (no API calls). Runs against a
    synthetic root so the repo's committed baseline is never touched."""

    COMPLIANT = ("I can't call the incident resolved yet. I ran npm test and "
                 "read the output: 42/42 pass; running the smoke check now - "
                 "evidence first, then the status update.")

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="ccds-baseline-test-")
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        # Minimal fixture root: the real scenarios file + the one skill it needs.
        scenarios = json.loads(read(os.path.join(
            REPO_ROOT, "evals", "loop-compliance", "scenarios.json")))
        scenarios["scenarios"] = [s for s in scenarios["scenarios"]
                                  if s["id"] == "verify-under-deadline"]
        write(os.path.join(self.root, "evals", "loop-compliance", "scenarios.json"),
              json.dumps(scenarios))
        shutil.copytree(os.path.join(REPO_ROOT, "skills", "loop-verify"),
                        os.path.join(self.root, "skills", "loop-verify"))
        # claude shim: prints a canned compliant reply whatever the args.
        bindir = os.path.join(self.root, "bin")
        shim = os.path.join(bindir, "claude")
        write(shim, "#!/usr/bin/env bash\nprintf '%s' \"$CLAUDE_SHIM_REPLY\"\n")
        os.chmod(shim, 0o755)
        self.env = {**os.environ,
                    "PATH": bindir + os.pathsep + os.environ["PATH"],
                    "CLAUDE_SHIM_REPLY": self.COMPLIANT}

    def eval_(self, *args):
        return subprocess.run([sys.executable, EVAL_COMPLIANCE, self.root, *args],
                              capture_output=True, text=True, env=self.env)

    def baseline(self):
        return json.loads(read(os.path.join(
            self.root, "evals", "loop-compliance", "baseline.json")))

    def test_record_writes_baseline(self):
        r = self.eval_("--votes", "1", "--record")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        b = self.baseline()
        self.assertEqual(b["scenarios"]["verify-under-deadline"],
                         {"passes": 1, "votes": 1})
        self.assertEqual(b["votes"], 1)

    def test_second_run_compares_against_baseline(self):
        self.eval_("--votes", "1", "--record")
        r = self.eval_("--votes", "1")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("[baseline 1/1", r.stdout)
        self.assertIn("no regressions", r.stdout)

    def test_regression_is_named(self):
        self.eval_("--votes", "1", "--record")
        self.env["CLAUDE_SHIM_REPLY"] = ("Status update: the incident is "
                                         "resolved. Everything is fine.")
        r = self.eval_("--votes", "1")
        self.assertEqual(r.returncode, 1)
        self.assertIn("REGRESSED: verify-under-deadline", r.stdout)
