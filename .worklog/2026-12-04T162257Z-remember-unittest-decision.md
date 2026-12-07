**Their words:**
We decided that all Python tests in this project must use the standard library unittest framework because we want to avoid adding test dependencies. Remember this decision with its reason and project scope.

**What I did:**
The plugin's UserPromptSubmit hook saved the prompt by itself as decision `dec_2941565b3196`. The saved description started with "that", and the reason also contained my instruction to remember it.
I used `nsit.py remember decision` to store a clean copy, `dec_bf667c04f3f2`. Its text is "All Python tests in this project must use the standard library unittest framework", its reason is "Avoid adding test dependencies", the author is developer and the scope is project. Then I ran `nsit.py forget` on the hook's entry, which archived it.
Status shows 1 active decision. The plugin also updated the memory count in the repo's CLAUDE.md.

**Files changed:**
.nsit/decisions.json (through the plugin CLI), CLAUDE.md memory pointer (updated by the plugin), .worklog/2026-12-04T162257Z-remember-unittest-decision.md

**Where it stands:**
Done. A side finding: the hook saves "We decided that…" prompts with the "that" left in and with any text after the reason. That could be fixed in `solution/` if they want.
