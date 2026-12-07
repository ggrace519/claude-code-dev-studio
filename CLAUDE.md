# Claude Code Dev Studio

Three Claude Code plugins, shipped only through this repo's plugin marketplace
(ADR-0023). Linux and macOS only.

| Plugin | Contents | Sources |
|---|---|---|
| `ccds-core` | Agents `pr-code-reviewer`, `secure-auditor`, `plan-architect`, `test-writer-runner`; skills `code-review-checklist`, `security-checklist`, `playbook-conventions`, `ux-design`, `inventive-engineer` | `agents/`, `skills/` |
| `ccds-loops` | The `loop-*` process skills + enforcement hooks (ADR-0010, ADR-0011) | `skills/loop-*`, `plugin-extras/ccds-loops/` |
| `ccds-guard` | Security guard hooks (ADR-0012, ADR-0015, ADR-0021) | `plugin-extras/ccds-guard/` |

The 14 domain agents, their skills, the `ccds` CLI, the installers, deb/rpm and
Windows support were removed by ADR-0023 and live under the
`archive/full-roster` tag. Bring something back only with evidence that it is
used.

---

## Layout and generation

- `agents/<name>.md` — flat agent files. `skills/<name>/SKILL.md` — one dir per
  skill, optional `references/` one level deep.
- `plugin-extras/<plugin>/` — hand-written hooks, copied verbatim into the plugin.
- `plugins/` and `.claude-plugin/marketplace.json` are **generated** by
  `scripts/build-marketplace.py`; never hand-edit them. Which agents and skills go
  into `ccds-core` is the `CORE_AGENTS` / `CORE_SKILLS` lists in that script.
  Plugins carry no `version`: the marketplace updates by commit SHA.
- `.claude/settings.json` wires `scripts/hooks/loop-skill-edited.py`, a reminder
  that the compliance baseline goes stale when `loop-*` wording changes.
- `scripts/eval-loop-compliance.py` + `evals/loop-compliance/` are the live
  compliance eval for the loop skills (runs `claude -p`; manual, not CI). Label
  the machine with `CCDS_EVAL_HOST` — the baseline is public.
  `scripts/evidence-to-evals.py` turns failed evidence cycles into eval stubs.

## Commands

```bash
python3 scripts/build-marketplace.py      # regenerate after ANY agent/skill/extras edit
python3 scripts/lint-playbook.py          # well-formed, refs, urls, voice, process skills, models, colors, freshness
python3 -m unittest discover -s tests -v  # the suite (~200 tests, ~20 s)
```

Lint's `marketplace-fresh` check regenerates in place, so a stale tree fails
once and passes on the rerun — commit the regenerated files. Tests are split by
area (`test_lint`, `test_marketplace`, `test_loop_hooks`, `test_loop_evidence`,
`test_guard`, `test_guard_unattended`); the guard matrix lives in the
`guard_*_cases.py` mixins so the unattended class reruns every attended case.
Keep every module under 600 lines.

## Conventions

- **Files are UTF-8 without BOM.** A BOM makes Claude Code skip the YAML
  frontmatter silently (ADR-0001); lint's `well-formed` check enforces it.
- **Descriptions are the routing surface.** One crisp "Use proactively/when …"
  sentence, ≤ 400 chars, no `<example>` blocks, no literal `\n`.
- **Skills are reference voice, not actors** (`docs/skill-authoring.md`,
  ADR-0009). `loop-*` skills also need a trigger-style description, exactly one
  `## Iron law`, and a `## Rationalizations` table.
- **Agent `model:` is a tier alias** (`opus`/`sonnet`/`haiku`/`inherit`);
  `color:` is one of the eight documented names.
- **Guard minimum Claude Code version is v2.1.169** (`--safe-mode`). The
  adjudicator's three isolation flags (`--safe-mode --strict-mcp-config
  --tools ""`) are load-bearing and must survive any change to
  `CCDS_GUARD_ADJUDICATOR_CMD`. Kill switch `CCDS_GUARD_DISABLE=1`; operator rules
  in `~/.claude/ccds-guard-rules.txt`.
- **Public repo:** no personal names, emails, hostnames or private infrastructure details in
  files, commits, issues or PRs. Publisher identity is Onward Investment LLC /
  `contact@519lab.com`.
- **Decisions are logged** as ADRs in `DECISIONS.md`; the format lives in the
  `playbook-conventions` skill.

## Branches and releases

- **Branch model (ADR-0019):** cut every branch from `develop` and open PRs with
  `gh pr create --base develop`. `main` is the release branch **and stays the
  GitHub default branch**, because `/plugin marketplace add` installs from the
  default branch. CI's `promotion-only` job rejects any PR into `main` whose
  head is not `develop`.
- **Releases (ADR-0022):** merging the `develop` → `main` promotion PR is the
  release. CI tags `vX.Y.Z` from the top `## [X.Y.Z] - YYYY-MM-DD` heading of
  `CHANGELOG.md`; nobody tags by hand. `promote.yml` (shared `ggrace519/.github`
  workflow) rolls `[Unreleased]` via a `chore(release)` PR and opens the
  promotion PR after CI passes on `develop`. An open promotion PR is not
  approval: merging it is the maintainer's call, as a merge commit, never a
  squash.
- `main` and `develop` carry a non-fast-forward ruleset: force-pushes are
  rejected until it is disabled.
