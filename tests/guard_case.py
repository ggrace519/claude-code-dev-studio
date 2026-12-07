"""Shared fixture for the ccds-guard hook tests (not collected on its own)."""

import json
import os
import subprocess
import sys
import unittest

from helpers import REPO_ROOT


GUARD_SRC = os.path.join(REPO_ROOT, "plugin-extras", "ccds-guard", "hooks")
GUARD = os.path.join(GUARD_SRC, "pretooluse-guard.py")
CONFIG_WATCH = os.path.join(GUARD_SRC, "configchange-watch.py")


class GuardCase(unittest.TestCase):
    """Behavioral tests for the ccds-guard PreToolUse hook (ADR-0012).
    Source tree — plugins/ is a generated copy of these files."""

    def guard(self, payload, env=None):
        # CCDS_GUARD_UNATTENDED / ADJUDICATOR_CMD neutralized so an operator
        # env running the suite can't flip ask-path tests into adjudication.
        return subprocess.run(
            [sys.executable, GUARD],
            input=payload if isinstance(payload, str) else json.dumps(payload),
            capture_output=True, text=True,
            env={**os.environ, "CCDS_GUARD_DISABLE": "",
                 "CCDS_GUARD_UNATTENDED": "",
                 "CCDS_GUARD_ADJUDICATOR_CMD": "",
                 # never the developer's real ~/.claude/ccds-guard-rules.txt
                 "CCDS_GUARD_USER_RULES": "/nonexistent/ccds-guard-rules.txt",
                 **(env or {})})

    def bash(self, command, env=None):
        return self.guard({"tool_name": "Bash",
                           "tool_input": {"command": command}}, env=env)

    def file(self, tool, path, env=None):
        return self.guard({"tool_name": tool,
                           "tool_input": {"file_path": path}}, env=env)

    def assert_ask(self, r, needle):
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        self.assertEqual(
            out["hookSpecificOutput"]["permissionDecision"], "ask")
        self.assertIn(needle,
                      out["hookSpecificOutput"]["permissionDecisionReason"])

    def assert_deny(self, r, needle):
        self.assertEqual(r.returncode, 2, r.stdout)
        self.assertIn("ccds-guard: BLOCKED", r.stderr)
        self.assertIn(needle, r.stderr)

    def assert_allow(self, r):
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "")
