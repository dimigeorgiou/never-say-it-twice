# Submission checklist — Never Say It Twice

Fresh verification date: 2026-12-04 (local).  
Statuses: `PASS` | `FAIL` | `NEEDS-MANUAL-ACTION`.

## Automated / repo evidence

| Requirement | Status | Evidence |
|---|---|---|
| Plugin lives in `solution/` | PASS | hooks, lib, commands, skills, tests present |
| Plugin manifest valid | PASS | `claude plugin validate solution` → Validation passed |
| `./solution/tests/run.sh` | PASS | Fresh run: 12/12 OK |
| `./check` | PASS | Fresh run: All good (0 FAIL). WARN cleared after committing pending `.worklog/` |
| README replaced (not challenge brief) | PASS | Title `# Never Say It Twice`; explains install, storage, hooks |
| README states where data is written | PASS | `<project>/.nsit/` documented |
| README explains network calls | PASS | Explicit: plugin network calls = none |
| Work-log instructions preserved in `CLAUDE.md` | PASS | `<work-log>` block intact |
| `.worklog/` entries exist | PASS | Multiple dated entries |
| No secrets in tracked files | PASS | `./check` secrets scan PASS; unpushed diff scan found no token patterns |
| macOS/Linux, plain code | PASS | Bash hooks + Python 3 stdlib |
| `./try-plugin` present and documented | PASS | Executable; usage `./try-plugin <project>` |
| Six criteria addressed in design/docs/tests | PASS | Tests + README mapping |
| No force-push / rebase / squash of starter history | PASS | Linear commits on top of starter |
| Demo script prepared | PASS | `solution/DEMO-SCRIPT.md` |
| Demo video recorded ≤ 3 min | NEEDS-MANUAL-ACTION | You record and host the link |
| Public repo with your entry pushed | NEEDS-MANUAL-ACTION | See Publishing blocker below |
| Install from fresh checkout / marketplace | NEEDS-MANUAL-ACTION | Works after your public fork URL exists |
| Hackathon app submission form filled | NEEDS-MANUAL-ACTION | Repo URL + video link |

## Packaging notes

| Item | Status | Notes |
|---|---|---|
| `.claude-plugin/marketplace.json` owner | PASS / review | `owner.name` = `dimitriosgeorgiou` (GitHub login may be `jimmyg1997` — confirm when creating the public repo) |
| Plugin `author.name` | PASS | Descriptive; not required to match GitHub |
| Fresh install command | PASS (template) | `/plugin marketplace add <owner>/<repo>` then `/plugin install never-say-it-twice@never-say-it-twice` |
| Unrelated Rosetta / personal Cursor config in repo | PASS | Not present in plugin tree |
| `tmp/` local artifacts | PASS | Untracked; do not commit |

## Publishing blocker (critical)

| Check | Status | Detail |
|---|---|---|
| `origin` is your intended public fork | FAIL → blocked push | `origin` = `https://github.com/proxify-hackathons/never-say-it-twice-starter` (Proxify starter, public). Pushing would target the challenge org, not your entry. |
| Branch state | PASS (local) | `main`, **3 commits ahead** of `origin/main` (plus any docs/worklog commits from this submission prep) |
| Secrets in unpushed commits | PASS | No secret patterns in `origin/main..HEAD` diff |

### What you must configure before publish

1. Create **your** public GitHub repository (fork of the starter **or** new public repo that contains this history).
2. Point git at that repo, for example:
   ```bash
   gh repo create <your-github-user>/never-say-it-twice --public --source=. --remote=submission
   # OR: fork in the browser, then:
   git remote rename origin upstream
   git remote add origin https://github.com/<your-github-user>/never-say-it-twice.git
   ```
3. Verify: `git remote -v` shows **your** owner/repo for the push remote.
4. Then: `git push -u origin main` (normal push only — no force).
5. Confirm install:
   ```text
   /plugin marketplace add <your-github-user>/<your-repo>
   /plugin install never-say-it-twice@never-say-it-twice
   ```

**Do not** `git push` to `proxify-hackathons/never-say-it-twice-starter`.

## Claimed vs fresh results

| Claim | Fresh result | Match? |
|---|---|---|
| 12/12 tests | 12/12 OK | Yes |
| `./check` All good | 0 FAIL (worklog commit WARN until pending entry committed) | Yes after committing worklog |
| 3 commits ahead | Confirmed vs `origin/main` before prep docs | Yes |
| Not yet pushed | Still true; push blocked pending your fork | Yes |
| Plugin valid | `claude plugin validate` passed | Yes |
