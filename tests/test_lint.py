"""lint-playbook.py: each check fails on a minimal broken library and the
real tree passes. Fixtures are built in a temp dir, one agent + two skills."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from helpers import BUILD_MARKETPLACE, LINT_PLAYBOOK, REPO_ROOT, read, run, write

AGENT_TMPL = """---
name: pr-code-reviewer
model: sonnet
description: Pull request review specialist. Use proactively when a diff is ready for review.
---

# PR Code Reviewer

Pull `code-review-checklist`.
{extra}
"""

SKILL_TMPL = """---
name: {name}
description: {description}
---

# {name}

{body}
"""

LOOP_SKILL_BODY = """## Iron law

**No completion claim without fresh evidence.**

## Rationalizations

| Excuse | Reality |
|---|---|
| "It compiled" | Stubs compile |
"""


class LintFixture(unittest.TestCase):

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="ccds-test-")
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        write(self.agent_path(), AGENT_TMPL.format(extra=""))
        self.write_skill("code-review-checklist",
                         "Review reference. Use proactively when reviewing a diff.",
                         "Seven dimensions.")
        self.write_skill("playbook-conventions", "Shared output structure and ADR format.",
                         "Lead with a summary. Return to the orchestrator when handing off.")

    def agent_path(self):
        return os.path.join(self.root, "agents", "pr-code-reviewer.md")

    def skill_path(self, name):
        return os.path.join(self.root, "skills", name, "SKILL.md")

    def write_skill(self, name, description, body):
        write(self.skill_path(name),
              SKILL_TMPL.format(name=name, description=description, body=body))

    def lint(self):
        return run(LINT_PLAYBOOK, self.root)

    def assert_fails(self, check, needle=None):
        r = self.lint()
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn(f"[{check}]", r.stdout)
        if needle:
            self.assertIn(needle, r.stdout)


class TestWellFormed(LintFixture):

    def test_clean_fixture_passes(self):
        r = self.lint()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("RESULT: PASS", r.stdout)

    def test_bom_fails(self):
        """ADR-0001: a BOM makes Claude Code skip the frontmatter silently."""
        with open(self.agent_path(), "rb") as f:
            raw = f.read()
        with open(self.agent_path(), "wb") as f:
            f.write(b"\xef\xbb\xbf" + raw)
        self.assert_fails("well-formed", "BOM")

    def test_name_mismatch_fails(self):
        write(self.agent_path(),
              AGENT_TMPL.format(extra="").replace("name: pr-code-reviewer", "name: reviewer"))
        self.assert_fails("well-formed", "does not match")

    def test_missing_description_fails(self):
        self.write_skill("code-review-checklist", "", "Body.")
        self.assert_fails("well-formed", "no description")

    def test_missing_frontmatter_fails(self):
        write(self.skill_path("code-review-checklist"), "# no frontmatter\n")
        self.assert_fails("well-formed", "frontmatter")


class TestReferences(LintFixture):

    def test_missing_loop_skill_reference_fails(self):
        write(self.agent_path(), AGENT_TMPL.format(extra="Also pull `loop-ghost`."))
        self.assert_fails("skill-refs", "loop-ghost")

    def test_archived_agent_reference_fails(self):
        """ADR-0023: pointing users at an agent that no longer ships."""
        write(self.agent_path(), AGENT_TMPL.format(extra="Escalate to `saas-architect`."))
        self.assert_fails("skill-refs", "saas-architect")

    def test_archived_skill_reference_in_a_skill_fails(self):
        self.write_skill("code-review-checklist", "Review reference.",
                         "Related: `common-privacy`, `deploy-checklist`.")
        r = self.lint()
        self.assertIn("common-privacy", r.stdout)
        self.assertIn("deploy-checklist", r.stdout)

    def test_plan_architect_is_not_archived(self):
        write(os.path.join(self.root, "agents", "plan-architect.md"),
              AGENT_TMPL.format(extra="").replace("pr-code-reviewer", "plan-architect"))
        write(self.agent_path(), AGENT_TMPL.format(extra="Hand off to `plan-architect`."))
        r = self.lint()
        self.assertEqual(r.returncode, 0, r.stdout)

    def test_wrong_repo_owner_fails(self):
        self.write_skill("code-review-checklist", "Review reference.",
                         "Install from https://github.com/wrong-owner/claude-code-dev-studio.")
        self.assert_fails("url-consistency")


class TestFrontmatterValues(LintFixture):

    def test_hex_agent_color_fails(self):
        """`color:` accepts eight names only; Claude Code ignores hex silently."""
        write(self.agent_path(),
              AGENT_TMPL.format(extra="").replace("\nname: ", '\ncolor: "#1a56db"\nname: ', 1))
        self.assert_fails("agent-colors", "#1a56db")

    def test_dated_model_fails(self):
        write(self.agent_path(),
              AGENT_TMPL.format(extra="").replace("model: sonnet", "model: claude-opus-4-7"))
        self.assert_fails("model-values")

    def test_multiline_escape_in_description_fails(self):
        self.write_skill("code-review-checklist", "First line.\\nSecond line.", "Body.")
        self.assert_fails("description-style")


class TestSkillVoice(LintFixture):

    def test_agent_era_language_fails(self):
        self.write_skill("code-review-checklist", "Review reference.",
                         "You do NOT own billing topology.")
        self.assert_fails("skill-voice")

    def test_playbook_conventions_exempt(self):
        # The fixture's playbook-conventions body names the orchestrator on purpose.
        self.assertNotIn("skills/playbook-conventions: ", self.lint().stdout)


class TestProcessSkills(LintFixture):

    def write_loop_skill(self, description, body=LOOP_SKILL_BODY):
        self.write_skill("loop-verify", description, body)

    def test_compliant_process_skill_passes(self):
        self.write_loop_skill("Evidence gate. Use before claiming any task complete.")
        r = self.lint()
        self.assertEqual(r.returncode, 0, r.stdout)

    def test_missing_iron_law_fails(self):
        self.write_loop_skill("Evidence gate. Use before claiming any task complete.",
                              body="## Rationalizations\n\n| Excuse | Reality |\n|---|---|\n")
        self.assert_fails("process-skill", "Iron law")

    def test_missing_rationalizations_fails(self):
        self.write_loop_skill("Evidence gate. Use before claiming any task complete.",
                              body="## Iron law\n\n**No claims without evidence.**\n")
        self.assert_fails("process-skill", "Rationalizations")

    def test_untriggered_description_fails(self):
        self.write_loop_skill("Explains how to verify work with evidence.")
        self.assert_fails("process-skill", "trigger-style")

    def test_non_loop_skill_not_held_to_process_rules(self):
        r = self.lint()
        self.assertNotIn("process-skill", r.stdout)


class TestRealTree(unittest.TestCase):

    def test_repository_passes(self):
        r = run(LINT_PLAYBOOK, REPO_ROOT)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


class TestMarketplaceFreshLint(unittest.TestCase):
    """A stale generated plugin copy is a local lint error, not just a CI
    failure (added after a skill edit merged red, 2026-07-04)."""

    STALE_TARGET = os.path.join(REPO_ROOT, "plugins", "ccds-loops",
                                "skills", "loop-verify", "SKILL.md")

    def tearDown(self):
        # Restore by REGENERATING, never `git checkout -- plugins`: checkout
        # restores HEAD and silently reverts a correct-but-uncommitted regen.
        subprocess.run([sys.executable, BUILD_MARKETPLACE, REPO_ROOT],
                       capture_output=True)

    def test_stale_plugin_copy_fails_then_selfheals(self):
        with open(self.STALE_TARGET, "a", encoding="utf-8") as f:
            f.write("<!-- stale-probe -->\n")
        r = run(LINT_PLAYBOOK, REPO_ROOT)
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("marketplace-fresh", r.stdout)
        # the check regenerates in place: a second run must pass
        r2 = run(LINT_PLAYBOOK, REPO_ROOT)
        self.assertEqual(r2.returncode, 0, r2.stdout)
        self.assertNotIn("stale-probe", read(self.STALE_TARGET))
