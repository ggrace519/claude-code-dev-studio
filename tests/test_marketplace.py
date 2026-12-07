"""build-marketplace.py: the generated three-plugin marketplace tree."""

import json
import os
import unittest

from helpers import REPO_ROOT, BUILD_MARKETPLACE, read, run


class TestBuildMarketplace(unittest.TestCase):
    """Runs the marketplace generator against the real repo tree (read-only
    inputs; output goes to the checked-in plugins/ dir, which the test
    regenerates and asserts is git-clean elsewhere — here we assert shape)."""

    def test_generates_valid_marketplace(self):
        # No --version: the committed tree is unversioned (git-commit-driven),
        # so a bare regen must reproduce it byte-for-byte (this is what the
        # marketplace-freshness CI job asserts).
        r = run(BUILD_MARKETPLACE, REPO_ROOT)
        self.assertEqual(r.returncode, 0, r.stderr)
        m = json.loads(read(os.path.join(REPO_ROOT, ".claude-plugin", "marketplace.json")))
        self.assertEqual(m["name"], "ccds")
        self.assertEqual(sorted(p["name"] for p in m["plugins"]),
                         ["ccds-core", "ccds-guard", "ccds-loops"])
        for p in m["plugins"]:
            self.assertNotIn("version", p, "default tree must be unversioned")
            pdir = os.path.join(REPO_ROOT, p["source"].lstrip("./"))
            manifest = json.loads(read(os.path.join(pdir, ".claude-plugin", "plugin.json")))
            self.assertNotIn("version", manifest, p["name"])

    def test_core_plugin_ships_the_kept_roster(self):
        """ADR-0023: four agents and the skills they pull, nothing else."""
        r = run(BUILD_MARKETPLACE, REPO_ROOT)
        self.assertEqual(r.returncode, 0, r.stderr)
        pdir = os.path.join(REPO_ROOT, "plugins", "ccds-core")
        self.assertEqual(sorted(os.listdir(os.path.join(pdir, "agents"))),
                         ["plan-architect.md", "pr-code-reviewer.md",
                          "secure-auditor.md", "test-writer-runner.md"])
        self.assertEqual(sorted(os.listdir(os.path.join(pdir, "skills"))),
                         ["code-review-checklist", "inventive-engineer",
                          "playbook-conventions", "security-checklist", "ux-design"])

    def test_loops_plugin_is_skills_only_workflow_pack(self):
        r = run(BUILD_MARKETPLACE, REPO_ROOT)
        self.assertEqual(r.returncode, 0, r.stderr)
        m = json.loads(read(os.path.join(REPO_ROOT, ".claude-plugin", "marketplace.json")))
        loops = next(p for p in m["plugins"] if p["name"] == "ccds-loops")
        self.assertEqual(loops["category"], "workflow")
        pdir = os.path.join(REPO_ROOT, "plugins", "ccds-loops")
        self.assertFalse(os.path.isdir(os.path.join(pdir, "agents")),
                         "loop pack is skills-only (ADR-0010)")
        shipped = sorted(os.listdir(os.path.join(pdir, "skills")))
        self.assertEqual(shipped, ["loop-compound", "loop-debug", "loop-long-horizon",
                                   "loop-parallel", "loop-review", "loop-verify"])

    def test_loops_plugin_ships_hooks(self):
        r = run(BUILD_MARKETPLACE, REPO_ROOT)
        self.assertEqual(r.returncode, 0, r.stderr)
        hooks_dir = os.path.join(REPO_ROOT, "plugins", "ccds-loops", "hooks")
        hooks = json.loads(read(os.path.join(hooks_dir, "hooks.json")))
        # Enforcement layer (ADR-0011) added PreToolUse/PostToolUse/PreCompact
        # alongside the original SessionStart/Stop.
        self.assertEqual(
            sorted(hooks["hooks"].keys()),
            ["PostToolUse", "PreCompact", "PreToolUse", "SessionStart", "Stop"])
        for script in ("session-start.sh", "stop-gate.sh",
                       "stop-evidence-gate.py", "pretooluse-risk-guard.py",
                       "risk-deny-list.txt", "precompact-handoff.py",
                       "posttooluse-evidence-log.py", "agent-evidence.sql"):
            self.assertTrue(os.path.isfile(os.path.join(hooks_dir, script)), script)

    def test_guard_plugin_ships_hooks_only(self):
        # ADR-0012: ccds-guard is hooks-only (no agents/skills) with the
        # security category; the generator's self-check must accept it.
        r = run(BUILD_MARKETPLACE, REPO_ROOT)
        self.assertEqual(r.returncode, 0, r.stderr)
        m = json.loads(read(os.path.join(REPO_ROOT, ".claude-plugin", "marketplace.json")))
        guard = next(p for p in m["plugins"] if p["name"] == "ccds-guard")
        self.assertEqual(guard["category"], "security")
        pdir = os.path.join(REPO_ROOT, "plugins", "ccds-guard")
        self.assertFalse(os.path.isdir(os.path.join(pdir, "agents")))
        self.assertFalse(os.path.isdir(os.path.join(pdir, "skills")))
        hooks = json.loads(read(os.path.join(pdir, "hooks", "hooks.json")))
        self.assertEqual(sorted(hooks["hooks"].keys()),
                         ["ConfigChange", "PreToolUse"])
        for f in ("pretooluse-guard.py", "configchange-watch.py",
                  "guard-rules.txt"):
            self.assertTrue(os.path.isfile(os.path.join(pdir, "hooks", f)), f)

    def test_explicit_version_pins_plugins(self):
        try:
            r = run(BUILD_MARKETPLACE, REPO_ROOT, "--version", "0.0.0-test")
            self.assertEqual(r.returncode, 0, r.stderr)
            m = json.loads(read(os.path.join(REPO_ROOT, ".claude-plugin", "marketplace.json")))
            self.assertEqual(m["metadata"]["version"], "0.0.0-test")
            self.assertTrue(all(p["version"] == "0.0.0-test" for p in m["plugins"]))
        finally:
            # Restore by regenerating unversioned, never `git checkout`: that
            # restores HEAD and reverts a correct-but-uncommitted regen.
            run(BUILD_MARKETPLACE, REPO_ROOT)
