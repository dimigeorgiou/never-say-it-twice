# Work log

**Their words:** Investigate the automatic decision-capture parsing bug in `solution/lib/nsit.py`. Reproduction: "We decided that all Python tests in this project must use the standard library unittest framework because we want to avoid adding test dependencies. Remember this decision with its reason and project scope." The UserPromptSubmit hook captured a malformed entry: Description began with "that". The instruction "Remember this decision..." was included in the reason. Requirements: find parsing logic; correctly extract decision/reason/project scope; do not treat Remember-this as decision/reason; add regression tests; preserve other formats; run `./solution/tests/run.sh` and `./check`; show diff; do not commit/push; inspect active/archived .nsit duplicates but do not modify `.nsit/`.

**What I did:** Traced bug to `DECISION_PATTERNS` / `extract_from_prompt` (optional `to` only, so `that` stayed in description; `because` group kept trailing Remember-meta). Allowed `to|that`, added `_strip_remember_meta` / `_normalize_decision_parts` / scope helper. Added regression unittest with the exact reproduction. Ran `./solution/tests/run.sh` (14 OK) and `./check` (PASS, worklog commit WARN). Inspected `.nsit` read-only; did not edit store data.

**Files changed:** `solution/lib/nsit.py`, `solution/tests/test_nsit.py`, this worklog.

**Where it stands:** done for code+tests; not committed. Local `.nsit` still has malformed entries the user may want to archive/supersede manually.
