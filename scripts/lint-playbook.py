#!/usr/bin/env python3
"""
lint-playbook.py — semantic lint for the playbook's own invariants.

Checks that the shipped agents and skills are well-formed and that what they
SAY is true:

  well-formed        No UTF-8 BOM (ADR-0001), kebab-case names, frontmatter
                     with non-empty name + description, name matches the file.
  skill-refs         Every skill/agent named in backticks in an agent or skill
                     body exists, and no body still points at a removed agent,
                     pack or skill (ADR-0023).
  url-consistency    All repo URLs use the canonical GitHub owner. Historical
                     records (DECISIONS.md, CHANGELOG.md) are exempt.
  description-style  One-line descriptions, no <example> blocks, no literal \\n
                     escapes, <= 400 chars.
  model-values       Agent model is a tier alias (opus/sonnet/haiku/inherit).
  token-budget       Always-on agent descriptions stay within budget. Warn-only.
  agent-colors       Agent color is one of the eight documented names.
  skill-voice        Skill bodies carry no agent-era language (persona,
                     ownership blocks, orchestrator choreography).
  process-skill      loop-* skills carry a trigger-style description, exactly
                     one '## Iron law' and a '## Rationalizations' table
                     (ADR-0010, docs/skill-authoring.md "Process skills").
  marketplace-fresh  plugins/ + marketplace.json match what
                     build-marketplace.py regenerates. Skipped when the tree
                     has no plugins/ (test fixtures).

Exit codes: 0 = pass (warnings allowed), 1 = one or more errors, 2 = config error.

Usage:
    python3 scripts/lint-playbook.py [repo-root]
"""

import os
import re
import subprocess
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(SCRIPT_DIR))

AGENTS_DIR = os.path.join(REPO_ROOT, "agents")
SKILLS_DIR = os.path.join(REPO_ROOT, "skills")

CANONICAL_OWNER = "ggrace519"
REPO_NAME = "claude-code-dev-studio"
# Files that record history verbatim and must not be retroactively altered.
URL_EXEMPT = {"DECISIONS.md", "CHANGELOG.md", "INNOVATIONS.md"}
URL_SCAN_EXT = {".md", ".sh", ".py", ".json"}

# Removed by ADR-0023 (archived under the archive/full-roster tag). A body that
# still names one of these points users at something that no longer ships.
ARCHIVED_PACKS = {"saas", "ai", "infra", "game", "mobile", "dataplat", "ecom",
                  "fintech", "devtool", "desktop", "ext", "embed", "media", "orch",
                  "common"}
ARCHIVED_NAMES = {"deploy-checklist", "api-design", "sync-agents"}
KEBAB_RE = re.compile(r'^[a-z0-9]+(-[a-z0-9]+)*$')
MODEL_ALIASES = {"opus", "sonnet", "haiku", "inherit"}
DESC_MAX_CHARS = 400
AGENT_DESC_TOKEN_BUDGET = 1300  # chars/4 estimate; advertised ~850 real tokens

errors = []
warnings = []


def err(check, msg):
    errors.append(f"[{check}] {msg}")


def warn(check, msg):
    warnings.append(f"[{check}] {msg}")


def frontmatter(content):
    m = re.match(r'^---\s*\n(.*?)\n---', content, re.DOTALL)
    return m.group(1) if m else None


def field(fm, name):
    m = re.search(rf'^{name}:\s*(.+)$', fm, re.MULTILINE)
    return m.group(1).strip().strip('"').strip("'") if m else ""


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def agent_files():
    return sorted(f for f in os.listdir(AGENTS_DIR) if f.endswith(".md"))


def skill_dirs():
    return sorted(d for d in os.listdir(SKILLS_DIR)
                  if os.path.isfile(os.path.join(SKILLS_DIR, d, "SKILL.md")))


# --- well-formed: what Claude Code needs to load the file at all ------------
def _check_file(path, label, expected_name):
    raw = open(path, "rb").read()
    if raw.startswith(b"\xef\xbb\xbf"):
        err("well-formed", f"{label}: UTF-8 BOM -- Claude Code skips the frontmatter (ADR-0001)")
        return
    if not KEBAB_RE.match(expected_name):
        err("well-formed", f"{label}: name '{expected_name}' is not lowercase kebab-case")
    fm = frontmatter(raw.decode("utf-8"))
    if fm is None:
        err("well-formed", f"{label}: missing '---' frontmatter block")
        return
    name, desc = field(fm, "name"), field(fm, "description")
    if not desc:
        err("well-formed", f"{label}: frontmatter has no description")
    if name != expected_name:
        err("well-formed", f"{label}: frontmatter name '{name}' does not match '{expected_name}'")


def check_well_formed():
    for f in agent_files():
        _check_file(os.path.join(AGENTS_DIR, f), f"agents/{f}", f[:-3])
    for d in skill_dirs():
        _check_file(os.path.join(SKILLS_DIR, d, "SKILL.md"), f"skills/{d}", d)


# --- skill-refs: backticked agent/skill names resolve -------------------------
def _is_archived(ref):
    return (ref in ARCHIVED_NAMES or ref.endswith("-architect") and ref != "plan-architect"
            or ref.split("-", 1)[0] in ARCHIVED_PACKS)


def check_skill_refs():
    known = set(skill_dirs()) | {f[:-3] for f in agent_files()}
    bodies = [(f"agents/{f}", os.path.join(AGENTS_DIR, f)) for f in agent_files()]
    bodies += [(f"skills/{d}", os.path.join(SKILLS_DIR, d, "SKILL.md")) for d in skill_dirs()]
    for label, path in bodies:
        refs = set(re.findall(r'`([a-z0-9]+(?:-[a-z0-9]+)+)`', read(path)))
        for ref in sorted(refs - known):
            if _is_archived(ref) or ref.startswith("loop-"):
                err("skill-refs", f"{label} references `{ref}`, which does not ship (ADR-0023)")


# --- 4: URL consistency ------------------------------------------------------
def check_urls():
    url_re = re.compile(r'github(?:usercontent)?\.com/([A-Za-z0-9_.-]+)/' + re.escape(REPO_NAME))
    for dirpath, dirnames, filenames in os.walk(REPO_ROOT):
        # tests/ deliberately contains wrong-owner URLs as lint counterexamples
        dirnames[:] = [d for d in dirnames if d not in {".git", "node_modules", "dist", "tests"}]
        for fname in filenames:
            if os.path.splitext(fname)[1] not in URL_SCAN_EXT or fname in URL_EXEMPT:
                continue
            path = os.path.join(dirpath, fname)
            try:
                content = read(path)
            except (UnicodeDecodeError, OSError):
                continue
            for owner in url_re.findall(content):
                if owner != CANONICAL_OWNER:
                    rel = os.path.relpath(path, REPO_ROOT)
                    err("url-consistency",
                        f"{rel} points at {owner}/{REPO_NAME} (canonical: {CANONICAL_OWNER}/{REPO_NAME})")


# --- skill-voice: agent-era language inside skill bodies ----------------------
# Skills are reference material, not actors (docs/skill-authoring.md). These
# phrases are migration debt from ADR-0007. Warn-level until the skill-content
# conversion lands everywhere, then promote to error.
SKILL_VOICE_EXEMPT = {"playbook-conventions"}  # documents the handoff protocol
SKILL_VOICE_PATTERNS = [
    ("orchestrator choreography", re.compile(r'\borchestrator\b', re.IGNORECASE)),
    ("'You do NOT own' handoff block", re.compile(r'You do NOT own')),
    ("per-skill Output Format section", re.compile(r'^## Output Format', re.MULTILINE)),
    ("agent persona intro", re.compile(r'^You are a ', re.MULTILINE)),
]


def check_skill_voice():
    for d in skill_dirs():
        if d in SKILL_VOICE_EXEMPT:
            continue
        content = read(os.path.join(SKILLS_DIR, d, "SKILL.md"))
        body = re.sub(r'^---\s*\n.*?\n---', '', content, count=1, flags=re.DOTALL)
        for label, pattern in SKILL_VOICE_PATTERNS:
            if pattern.search(body):
                err("skill-voice", f"skills/{d}: {label} — see docs/skill-authoring.md")


# --- 9: process-skill layer (loop-* skills) -----------------------------------
# Process skills encode work loops; the rules exist because wording is what
# holds under pressure (docs/skill-authoring.md "Process skills", ADR-0010).
PROCESS_PREFIX = "loop-"
TRIGGER_RE = re.compile(r'\bUse (when|before|after|proactively)\b')


def check_process_skills():
    for d in skill_dirs():
        if not d.startswith(PROCESS_PREFIX):
            continue
        content = read(os.path.join(SKILLS_DIR, d, "SKILL.md"))
        fm = frontmatter(content)
        desc = field(fm, "description") if fm else ""
        if not TRIGGER_RE.search(desc):
            err("process-skill",
                f"skills/{d}: description is not trigger-style — needs a 'Use when/before/after …' clause")
        body = re.sub(r'^---\s*\n.*?\n---', '', content, count=1, flags=re.DOTALL)
        laws = len(re.findall(r'^## Iron law\s*$', body, re.MULTILINE))
        if laws != 1:
            err("process-skill",
                f"skills/{d}: needs exactly one '## Iron law' section (found {laws}) — two laws is zero laws")
        if not re.search(r'^## Rationalizations\s*$', body, re.MULTILINE):
            err("process-skill", f"skills/{d}: missing the '## Rationalizations' table")


# --- 11: marketplace freshness -------------------------------------------------
def _tree_digest(*paths):
    import hashlib
    h = {}
    for base in paths:
        if os.path.isfile(base):
            h[base] = hashlib.sha256(open(base, "rb").read()).hexdigest()
        elif os.path.isdir(base):
            for dirpath, _, files in os.walk(base):
                for f in sorted(files):
                    fp = os.path.join(dirpath, f)
                    h[fp] = hashlib.sha256(open(fp, "rb").read()).hexdigest()
    return h


def check_marketplace_fresh():
    """Same contract as catalog-fresh, for the generated plugin tree: the
    committed-or-working plugins/ must be byte-identical to a fresh regen.
    Git-free (hashes before/after regen), so a correct-but-uncommitted regen
    passes. CI has always enforced this remotely; a local lint failure beats
    a red main (added after a skill edit merged without the regen, 2026-07-04)."""
    plugins_dir = os.path.join(REPO_ROOT, "plugins")
    mp_json = os.path.join(REPO_ROOT, ".claude-plugin", "marketplace.json")
    builder = os.path.join(SCRIPT_DIR, "build-marketplace.py")
    if not os.path.isdir(plugins_dir) or not os.path.isfile(builder):
        return  # test fixtures / partial trees
    before = _tree_digest(plugins_dir, mp_json)
    r = subprocess.run([sys.executable, builder, REPO_ROOT],
                       capture_output=True, text=True)
    if r.returncode != 0:
        err("marketplace-fresh", f"build-marketplace.py failed: {r.stderr.strip()[:150]}")
        return
    after = _tree_digest(plugins_dir, mp_json)
    changed = sorted(os.path.relpath(k, REPO_ROOT)
                     for k in set(before) | set(after)
                     if before.get(k) != after.get(k))
    if changed:
        err("marketplace-fresh",
            "plugins/ or marketplace.json was stale -- the regen just refreshed it; "
            "commit the regenerated tree (changed: " + ", ".join(changed[:3])
            + (", ..." if len(changed) > 3 else ")"))


# --- 5 + 6 + 7: descriptions and models --------------------------------------
def check_descriptions_and_models():
    agent_desc_chars = 0
    items = [(os.path.join(AGENTS_DIR, f), f, True) for f in agent_files()]
    items += [(os.path.join(SKILLS_DIR, d, "SKILL.md"), f"skills/{d}", False) for d in skill_dirs()]

    for path, label, is_agent in items:
        fm = frontmatter(read(path))
        if fm is None:
            continue  # well-formed reports this
        desc = field(fm, "description")
        if "<example>" in desc:
            err("description-style", f"{label}: description contains an <example> block")
        if "\\n" in desc:
            err("description-style", f"{label}: description contains a literal \\n escape")
        if len(desc) > DESC_MAX_CHARS:
            err("description-style", f"{label}: description is {len(desc)} chars (max {DESC_MAX_CHARS})")
        if is_agent:
            agent_desc_chars += len(desc)
            model = field(fm, "model")
            if model and model not in MODEL_ALIASES:
                err("model-values",
                     f"{label}: model '{model}' is a dated ID — prefer a tier alias ({'/'.join(sorted(MODEL_ALIASES))})")

    est_tokens = agent_desc_chars // 4
    if est_tokens > AGENT_DESC_TOKEN_BUDGET:
        warn("token-budget",
             f"always-on agent descriptions ≈ {est_tokens} tokens (budget {AGENT_DESC_TOKEN_BUDGET}); trim descriptions")


AGENT_COLORS = ("red", "blue", "green", "yellow", "purple", "orange", "pink", "cyan")


def check_agent_colors():
    """The subagent `color` field accepts exactly eight names (sub-agents doc:
    "Accepts red, blue, green, yellow, purple, orange, pink, or cyan"). Every
    agent shipped hex values for months; Claude Code ignored them silently."""
    for fname in agent_files():
        fm = frontmatter(read(os.path.join(AGENTS_DIR, fname)))
        value = field(fm, "color") if fm else ""
        if value and value not in AGENT_COLORS:
            err("agent-colors", f"{fname}: color '{value}' is not one of "
                f"{', '.join(AGENT_COLORS)} -- Claude Code ignores it")


def main():
    for d in (AGENTS_DIR, SKILLS_DIR):
        if not os.path.isdir(d):
            print(f"ERROR: not found: {d}", file=sys.stderr)
            return 2

    check_well_formed()
    check_skill_refs()
    check_urls()
    check_skill_voice()
    check_process_skills()
    check_agent_colors()
    check_marketplace_fresh()
    check_descriptions_and_models()

    for w in warnings:
        print(f"WARN  {w}")
    for e in errors:
        print(f"ERROR {e}")
    print()
    print("=== lint-playbook summary ===")
    print(f"Errors   : {len(errors)}")
    print(f"Warnings : {len(warnings)}")
    print("RESULT: " + ("FAIL" if errors else "PASS"))
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
