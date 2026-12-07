**Their words:**
We decided that all Python tests in this project must use the standard library unittest framework because we want to avoid adding test dependencies. Remember this decision with its reason and project scope.

**What I did:**
- The plugin's UserPromptSubmit hook auto-stored the prompt as a new decision (dec_5a841c3c35d3), but the same decision was already active as dec_bf667c04f3f2 with a clean description and reason.
- The auto-captured copy had sloppy text ("that all Python tests…", reason ending in "Remember this decision with its reason and project scope"), same as the copy archived earlier (dec_2941565b3196).
- I archived dec_5a841c3c35d3 with `nsit forget`, leaving dec_bf667c04f3f2 as the single active entry (project scope, reason: avoid adding test dependencies).
- Noted a likely bug: the auto-capture re-creates a decision whose fingerprint matches an archived entry, and does not dedupe against the clean `remember` entry, and it keeps the trailing instruction sentence in the reason.

**Files changed:**
.nsit/decisions.json (via nsit forget)

**Where it stands:**
Done. The decision is stored once. The duplicate-capture bug in the hook is not fixed; waiting for them on whether to fix it.
