# Work log entry

## Their words

We found two remaining plugin issues. Please investigate and fix both…
[pasted: SessionStart run-hook.cmd warning; duplicate decision capture; reproduce unittest prompt; tests; no .nsit edits; no commit/push; show diff]
Caution that run-hook.cmd may be another plugin.

## What I did

I traced `run-hook.cmd` to the synced **learn** plugin (not this repo). Hardened our `hooks.json` to `bash "${CLAUDE_PLUGIN_ROOT}/hooks/*.sh"` and documented the foreign warning in README.
I fixed decision dedupe: upsert skips equivalents across all statuses via normalized `decision_equiv_key`, and extraction still strips Remember-meta. Added regression tests. Ran 16/16 tests and ./check (0 FAIL). Did not modify project `.nsit/`, did not commit or push.

## Files changed

- solution/lib/nsit.py
- solution/tests/test_nsit.py
- solution/hooks/hooks.json
- solution/.claude-plugin/plugin.json (1.0.1)
- README.md
- .worklog/* (this entry)

## Where it stands

waiting for them — review diff; then commit/push and reinstall plugin cache so Claude Code loads 1.0.1.
