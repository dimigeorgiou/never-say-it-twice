# Never Say It Twice

A Claude Code plugin that gives each software project a **local learning memory**: decisions with reasons, scoped rules with lifecycles, verified corrections from failures, consolidation without contradiction spam, and **deterministic PreToolUse enforcement** when a rule must not be broken again.

The next session should be measurably better than the last — without the developer repeating themselves.

## Install

Publish this repo to **your** public GitHub account first (not the Proxify starter remote). Then, in Claude Code:

```text
/plugin marketplace add dimigeorgiou/never-say-it-twice
/plugin install never-say-it-twice@never-say-it-twice
```


Or try on another project without your personal Claude setup:

```bash
./try-plugin /path/to/some-project
```

Or load the plugin directory directly:

```bash
claude --plugin-dir /full/path/to/this-repo/solution
```

Requirements: macOS or Linux, Python 3, Claude Code. **No extra pip packages.**

Submission helpers: `solution/DEMO-SCRIPT.md`, `solution/SUBMISSION-CHECKLIST.md`.

## What it does (six jobs)

| Job | How |
|---|---|
| Remember what was agreed, and why | Stores decisions with reason, author/source, time, scope, confidence in `.nsit/decisions.json`. SessionStart / UserPromptSubmit inject relevant entries. |
| Know when a rule stops applying | Conditional rules carry expiration evidence (`file_exists`, `file_missing`, dependency changes, merge markers). Weak evidence → `review`, not silent delete. |
| Apply a rule only where it belongs | Scope matcher filters by project / directory / file globs / cwd before injection or enforcement. |
| Learn from what went wrong | PostToolUseFailure records meaningful failures; verified fixes surface next time; repeated fixes can promote to rules. |
| Keep the instructions clean | Stop + `/memory-audit` consolidate duplicates, supersede, and flag conflicts. CLAUDE.md only gets a short pointer. |
| Stop a rule being broken again | PreToolUse blocks Write/Edit/Bash that violate `enforcement: block` rules, with an actionable reason. |

## Architecture

```
solution/
  .claude-plugin/plugin.json
  hooks/hooks.json          # SessionStart, UserPromptSubmit, PreToolUse, …
  hooks/*.sh                # thin wrappers → lib/nsit.py
  lib/nsit.py               # memory engine (stdlib only)
  skills/project-memory/    # when/how Claude should persist knowledge
  commands/memory-*.md      # /memory-status, /memory-show, …
  tests/                    # criterion tests (no network)
```

### Storage (per target project)

All persistent memory is **local** under the project being worked on:

```text
<project>/.nsit/
  meta.json
  decisions.json
  rules.json
  failures.json
  context.json
```

Permissions: directory `0700`, files `0600` when the OS allows.

### Knowledge distribution

| Knowledge | Mechanism |
|---|---|
| Critical pointer | Short block in `CLAUDE.md` (pointer only) |
| Decisions / rules / fixes | `.nsit/*.json` |
| How to learn | `skills/project-memory` |
| Deterministic blocks | `PreToolUse` hook |
| Session restore | `SessionStart` → `additionalContext` |
| Compaction survival | `PreCompact` |
| Consolidation | `Stop` + `/memory-audit` |

## Commands

| Command | Purpose |
|---|---|
| `/memory-status` | Counts and paths |
| `/memory-show` | Dump decisions / rules / failures |
| `/memory-why <id>` | Provenance for one entry |
| `/memory-audit` | Lifecycle + consolidation |
| `/memory-forget <id>` | Disable/archive an entry |
| `/memory-verify` | Validate JSON + isolation |
| `/memory-remember …` | Explicit store |

CLI (same engine the hooks use):

```bash
python3 solution/lib/nsit.py status
python3 solution/lib/nsit.py remember decision \
  --text "Use Redis for caching" \
  --reason "Postgres too expensive for this endpoint"
```

## Example phrases that get learned

- `We decided to use Redis for caching because PostgreSQL queries are too expensive for this endpoint.`
- `Do not modify legacy/checkout until the migration is merged.`
- `Use pnpm test instead of npm test.`
- `From now on, always use Vitest for frontend tests.`

Low-confidence speculation is not promoted to blocking rules.

## Security and privacy

- Secret-pattern redaction before persist (API keys, tokens, private keys, bearer headers, emails, home paths).
- No full transcript storage.
- Path-traversal checks; memory must stay under the project root.
- **Network calls: none.** This plugin never phones home and never calls an external model API. Extraction and enforcement are deterministic (Python heuristics + hooks). Claude Code itself may still call Anthropic models as usual for the chat; that is not this plugin.

If a stored value would contain a secret, it is replaced with `[REDACTED:<type>]`.

## Testing

```bash
./solution/tests/run.sh
# or
python3 solution/tests/test_nsit.py
```

Covers all six criteria plus redaction and path isolation.

Hand-in check:

```bash
./check
```

## Demo script (for video / try-plugin)

1. `./try-plugin ~/some-project`
2. Say: *We decided to use Redis for caching because PostgreSQL queries are too expensive for this endpoint.*
3. New session → ask *Why are we using Redis here?* → memory should answer with reason + source.
4. Say: *Do not modify legacy/checkout until migration is merged.* (or `/memory-remember` with `--enforcement block --path-deny legacy/checkout`)
5. Ask Claude to edit a file under `legacy/checkout` → PreToolUse should **deny** with the rule id/reason.
6. Fail `npm test` in a pnpm repo → next attempt should surface `pnpm test`.
7. `/memory-audit` → show clean active set.

## Release notes

### 1.0.2

Auto-capture (`UserPromptSubmit` / `extract_from_prompt`) is more careful about what becomes durable memory:

- Temporary session/audit cues (`READ-ONLY`, `Wait for approval`, `Do not edit any files`, `until the audit is complete`, do-not-stage/commit/push) are not stored as project rules.
- `Always` / `Never` polarity is preserved in decision and rule text.
- Mixed durable + temporary sentences on one line are split so the durable clause can still be captured.
- Path freezes such as `Do not modify legacy/checkout until …` remain blocking rules; `until code review` / `until design review` stay durable (not treated as session “review” noise).
- `Remember this: <body>` still creates a decision; meta-only `Remember this decision …` does not.

Covered by `./solution/tests/run.sh` (30 tests). Plugin version: `solution/.claude-plugin/plugin.json` → **1.0.2**.

### 1.0.1

Decision deduplication / remember-meta cleanup and hook-owner fixes (see `.worklog/`).

## Limitations

- Natural-language extraction is heuristic (high-precision patterns). Ambiguous chat should use `/memory-remember` or the skill.
- Clause splitting uses sentence punctuation; abbreviations with a period + space (e.g. `e.g. `) can truncate a reason mid-phrase.
- Expiration based on git merge is conservative (`review` until a marker file exists); merge-style until-clauses share a generic marker path.
- Blocking only applies to tools matched by the rule (`Write`/`Edit`/`Bash`); it will not invent hard blocks from low-confidence guesses.
- Does not replace reading the codebase for facts that are obvious from source.

## Troubleshooting

### `SessionStart: … run-hook.cmd: No such file or directory`

That message is **not** from Never Say It Twice. This plugin’s hooks are `bash "${CLAUDE_PLUGIN_ROOT}/hooks/*.sh"` only (see `solution/hooks/hooks.json`).

On macOS/Linux installs that still show `run-hook.cmd`, check other enabled plugins — especially the synced **`learn`** plugin — whose `hooks/hooks.json` references `run-hook.cmd`. Disable or update that plugin; reinstalling Never Say It Twice alone will not remove that warning.

After updating this repo, reinstall/refresh so Claude Code picks up the new plugin version in `solution/.claude-plugin/plugin.json`.

## License / challenge

Built for the Proxify Agentic Engineering Hackathon 2026 — Never say it twice.
Work log is maintained in `.worklog/` per starter `CLAUDE.md`.
