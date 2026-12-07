# Claude Code Dev Studio

Three Claude Code plugins for disciplined agentic development, shipped through
a plugin marketplace:

| Plugin | What it adds |
|---|---|
| `ccds-core` | 4 agents — `pr-code-reviewer`, `secure-auditor`, `plan-architect`, `test-writer-runner` — and the skills they pull: `code-review-checklist`, `security-checklist`, `playbook-conventions`, `ux-design`, `inventive-engineer` |
| `ccds-loops` | The `loop-*` agent-loop process skills (verify, debug, review, parallel, long-horizon, compound) and the hooks that enforce them (ADR-0010, ADR-0011) |
| `ccds-guard` | A zero-config security guard: blocks secret-file access and dangerous commands, asks before package installs and config self-edits (ADR-0012) |

Until v0.19 this repo also shipped 14 domain agents, ~85 domain skills, a
`ccds` CLI, Windows and deb/rpm installers. None of it was in use, so ADR-0023
removed it. The full tree is preserved under the `archive/full-roster` tag.

## Install

```
/plugin marketplace add ggrace519/claude-code-dev-studio
/plugin install ccds-core@ccds
/plugin install ccds-loops@ccds
/plugin install ccds-guard@ccds
```

Update later with `/plugin marketplace update ccds`. Linux and macOS only; the
hooks need `python3` and `bash` on `PATH`.

## The guard

The guard stops model mistakes and casual prompt injection. It is a backstop
on top of Claude Code's permission modes, not a sandbox: never run with
permissions bypassed (`--dangerously-skip-permissions`) outside an isolated
container, guard or no guard.

- **Kill switch:** `CCDS_GUARD_DISABLE=1`.
- **Your own rules:** `~/.claude/ccds-guard-rules.txt` takes the same five rule
  categories as the shipped table and loads after it (ADR-0021). The usual
  entry is `allow-path: (^|/)\.claude/credentials/`, which declares key files
  your own skills are meant to read. The file is tamper-watched like settings,
  and its `deny-path` lines beat any shipped exemption.
- **Source code is never a secret:** `src/credentials/foo.ts` is a module, not
  a key, and is exempt from the secret scan.

**Unattended sessions (ADR-0015).** A hook "ask" forces a prompt even in
bypassPermissions mode, which would stall an unattended loop forever. In any
auto-accept permission mode, or with `CCDS_GUARD_UNATTENDED=1`, the guard's
ask-gates go to a fresh-context LLM adjudicator instead. ALLOW proceeds, and
the verdict is kept in the transcript as a system message; anything else, including adjudicator failure or timeout, becomes a deny
the session can route around. Override the judge with
`CCDS_GUARD_ADJUDICATOR_CMD` (default: headless
`claude -p --model haiku --safe-mode --strict-mcp-config --tools ""`) and
`CCDS_GUARD_ADJUDICATOR_TIMEOUT` (seconds, default 45). Hard denies and writes
to session-safety configuration (`.claude/settings.json`, hooks, plugins,
pre-commit config) never reach the judge: they deny outright when unattended.
If you replace the command, keep all three isolation flags — each closes a
different leak of context the code under judgment could have written.

## Requirements

- **Claude Code v2.1.169 or newer** — the release that added `--safe-mode`,
  which the guard's unattended adjudicator needs (ADR-0015). On an older CLI
  every unattended ask becomes a deny, and the deny message says why.
- `python3` and `bash` on `PATH`.

## Developing

```bash
python3 scripts/build-marketplace.py      # regenerate .claude-plugin/ + plugins/
python3 scripts/lint-playbook.py          # invariants: well-formed, refs, voice, freshness
python3 -m unittest discover -s tests -v  # the suite
```

Sources live in `agents/`, `skills/` and `plugin-extras/<plugin>/`; `plugins/`
is generated, never hand-edited. Contributions branch from `develop` and PRs
target it; `main` is release-only and stays the default branch because
`/plugin marketplace add` installs from the default branch (ADR-0019).
Merging the promotion PR is the release (ADR-0022). See `CONTRIBUTING.md`.

## License

**PolyForm Noncommercial 1.0.0** — see [`LICENSE`](./LICENSE).

- **Free for noncommercial use**: personal projects, research, education,
  public-interest organizations, hobby work, and nonprofits.
- **Commercial use requires a separate license.** Contact contact@519lab.com.

Copyright 2026 Onward Investment LLC. All rights reserved.
