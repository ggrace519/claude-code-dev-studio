# Claude Code Dev Studio

Three plugins that make Claude Code check its own work, get it reviewed, and
stay away from your secrets. They work with any language or framework.

| Plugin | What it does |
|---|---|
| [`ccds-core`](#ccds-core) | Four agents that plan, review, audit and test, with the skills they use |
| [`ccds-loops`](#ccds-loops) | Process skills for verifying, debugging, reviewing and long runs, with hooks that enforce them |
| [`ccds-guard`](#ccds-guard) | Blocks secret-file access and dangerous commands, with no setup |

Free for noncommercial use; see [License](#license).

## Install

Run these inside Claude Code. Each plugin works on its own, so install only the
ones you want:

```
/plugin marketplace add ggrace519/claude-code-dev-studio
/plugin install ccds-core@ccds
/plugin install ccds-loops@ccds
/plugin install ccds-guard@ccds
```

Start a new session afterwards. Update later with
`/plugin marketplace update ccds`.

**Requirements:**

- Linux or macOS, with `python3` and `bash` on `PATH`.
- Claude Code v2.1.169 or newer. The guard's unattended mode needs
  `--safe-mode`, which that release added (ADR-0015). On an older CLI every
  unattended ask becomes a deny, and the deny message says why.

## ccds-core

Claude picks an agent when the work calls for it, or you can ask for one by
name: "have `secure-auditor` look at the login code".

| Agent | Use it for |
|---|---|
| `plan-architect` | Component boundaries, data flow and other structural decisions |
| `pr-code-reviewer` | Reviewing a diff or pull request before it merges |
| `secure-auditor` | Auditing code that handles auth, secrets, files or untrusted input |
| `test-writer-runner` | Writing tests and running them |

| Skill | What it covers |
|---|---|
| `code-review-checklist` | Seven review dimensions and comment severity labels |
| `security-checklist` | OWASP Top 10, secrets hygiene and severity rating |
| `ux-design` | Forms, layouts, navigation and other user-facing work |
| `inventive-engineer` | Surveying a codebase, proposing improvements and building the best ones |
| `playbook-conventions` | The output and decision-record formats the agents share |

## ccds-loops

| Skill | When it applies |
|---|---|
| `loop-verify` | Before calling anything done: run the real check first |
| `loop-debug` | A bug with no proven cause: no fix until there is one |
| `loop-review` | Before a merge: a reviewer that did not write the code |
| `loop-parallel` | Work that splits into three or more independent pieces |
| `loop-long-horizon` | Work that will outlive one context window |
| `loop-compound` | After a correction or repeated mistake: write the lesson down |

Installing the plugin also turns on hooks:

- **Reminder:** every session starts with a short version of the list above.
- **Risk guard:** a small set of irreversible commands is blocked, such as
  wiping the filesystem root, reformatting a disk or dropping a database. It
  matches text, so a command that only mentions one is blocked too.
- **Handoff:** before the context is compacted, the state of the work is saved
  to `.claude/handoff.md`.

Two more hooks do nothing until you opt in, per project:

- **Stop gate:** put one command in `.claude/loop-gate.cmd`, such as `npm test`.
  While it fails, Claude is sent back to work instead of ending its turn.
- **Evidence gate:** put a cycle id in `.claude/loop-cycle`. Claude is then sent
  back until `.claude/evidence/<id>.json` records a PASS or FAIL.

Delete the file to turn either one off.

## ccds-guard

| | What it covers |
|---|---|
| **Blocks** | Secret files (`.env`, private keys, credential stores), force-pushes, piping a download into a shell, turning off TLS checks, `chmod 777` |
| **Asks first** | Installing a new package; editing Claude Code's own settings, hooks or plugins |
| **Warns** | Settings that change in the middle of a session |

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
the verdict is kept in the transcript as a system message; anything else,
including adjudicator failure or timeout, becomes a deny the session can route
around. Override the judge with
`CCDS_GUARD_ADJUDICATOR_CMD` (default: headless
`claude -p --model haiku --safe-mode --strict-mcp-config --tools ""`) and
`CCDS_GUARD_ADJUDICATOR_TIMEOUT` (seconds, default 45). Hard denies and writes
to session-safety configuration (`.claude/settings.json`, hooks, plugins,
pre-commit config) never reach the judge: they deny outright when unattended.
If you replace the command, keep all three isolation flags — each closes a
different leak of context the code under judgment could have written.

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

Versions before 0.20 also shipped 14 domain agents, about 85 skills, a CLI and
installers. A usage audit found none of them in use, so they were removed
(ADR-0023); the `archive/full-roster` tag keeps the full tree.

## License

**PolyForm Noncommercial 1.0.0** — see [`LICENSE`](./LICENSE).

- **Free for noncommercial use**: personal projects, research, education,
  public-interest organizations, hobby work, and nonprofits.
- **Commercial use requires a separate license.** Contact contact@519lab.com.

Copyright 2026 Onward Investment LLC. All rights reserved.
