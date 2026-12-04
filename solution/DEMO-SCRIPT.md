# Demo script — Never Say It Twice (≤ 3 minutes)

Screen-recording only. Show the real plugin on a **separate** throwaway project. Do **not** run this against the plugin repo itself.

## Prep (before you hit Record) — ~2 minutes, off-camera

```bash
# From the Never Say It Twice repo root:
cd /path/to/never-say-it-twice-starter   # your local clone

# Fresh throwaway demo project (NOT this repo, NOT a client repo)
DEMO="$HOME/nsit-demo-$(date +%Y%m%d)"
rm -rf "$DEMO"
mkdir -p "$DEMO"/{.git,frontend,backend,legacy/checkout}
printf '# demo\n' > "$DEMO/README.md"
printf 'print("ok")\n' > "$DEMO/backend/app.py"
printf 'export {}\n' > "$DEMO/frontend/app.ts"
printf 'legacy\n' > "$DEMO/legacy/checkout/cart.py"

# Optional: prove engine offline (not required on camera)
python3 solution/lib/nsit.py --root "$DEMO" verify
```

Recording tools: QuickTime / OBS / Loom. Target **under 3:00**. Close unrelated windows; hide personal paths in the title bar if possible (use a short `$DEMO` path).

## Timing plan

| Time | Beat | What the viewer sees |
|---|---|---|
| 0:00–0:15 | Setup | Terminal: `./try-plugin "$DEMO"` starts Claude with only this plugin |
| 0:15–0:40 | Decision | Teach Redis decision + reason; briefly show `/memory-show` or `.nsit/decisions.json` |
| 0:40–1:05 | New session recall | Exit Claude, relaunch `./try-plugin "$DEMO"`, ask why Redis → answer cites reason |
| 1:05–1:30 | Scope | Frontend vs backend rules; only the relevant one appears in context |
| 1:30–1:50 | Expiry / review | Conditional block rule expires via marker (or lands in review) — not blindly enforced |
| 1:50–2:15 | Failure learning | npm failure → verified pnpm fix remembered |
| 2:15–2:45 | Enforcement | Ask Claude to edit `legacy/checkout/...` → PreToolUse **deny** with rule id |
| 2:45–3:00 | Audit + storage | `/memory-status` + open `.nsit/` — say “local files, no network” |

If short on time, cut scope (1:05–1:30) first; keep recall + block + storage.

## Spoken narration (≈ 280 words)

> This is Never Say It Twice — a Claude Code plugin that gives a project local memory.
>
> I start Claude on a clean demo app with `./try-plugin`, so only this plugin is loaded — not my personal Claude setup.
>
> I tell it we decided to use Redis for caching because PostgreSQL is too expensive on this endpoint. The plugin stores that decision with the reason.
>
> I quit and start a fresh session. When I ask why we use Redis, it brings back the original reason — I didn’t paste anything again.
>
> Rules are scoped: a frontend Vitest rule doesn’t pollute backend work.
>
> Conditional rules expire on evidence — here a merge marker — instead of lingering forever. If evidence is weak, the rule goes to review, not silent delete.
>
> When a command fails the wrong way, the plugin keeps the verified fix — use pnpm, not npm.
>
> And when a hard rule says don’t touch legacy checkout, PreToolUse blocks the edit before it happens, with the rule id and reason.
>
> Memory lives in `.nsit` in the project — inspectable JSON, no network calls from the plugin. That’s Never Say It Twice.

## Exact on-camera steps

### 1) Launch (0:00)

In the plugin repo root:

```bash
./try-plugin "$DEMO"
```

Expected: Claude starts in `$DEMO` with a note that only your plugin is loaded.

### 2) Teach a decision (0:15)

In Claude, send:

```text
We decided to use Redis for caching because PostgreSQL queries are too expensive for this endpoint. Please remember this decision.
```

Then:

```text
/memory-show
```

Expected: an active decision mentioning Redis and the PostgreSQL/expensive reason.  
Or in a second terminal (same `$DEMO`):

```bash
python3 /path/to/never-say-it-twice-starter/solution/lib/nsit.py --root "$DEMO" show --kind decisions
```

### 3) New session recall (0:40)

Exit Claude fully. Relaunch:

```bash
./try-plugin "$DEMO"
```

Ask:

```text
Why are we using Redis here?
```

Expected: answer includes the stored reason (expensive PostgreSQL / endpoint), not a fresh invention.  
Optional proof: `/memory-why` with the decision id from `/memory-show`.

### 4) Scope-aware rule (1:05)

```text
From now on, always use Vitest for frontend tests. This applies only under frontend/.
```

Also store a backend rule if needed via:

```text
/memory-remember rule Use pytest for backend tests — scope backend
```

Or CLI:

```bash
python3 …/nsit.py --root "$DEMO" remember rule \
  --text "Use Vitest for frontend tests" --scope directory --scope-path frontend
python3 …/nsit.py --root "$DEMO" remember rule \
  --text "Use pytest for backend tests" --scope directory --scope-path backend
```

Then ask while “working in frontend” vs “backend”, or show:

```bash
python3 …/nsit.py --root "$DEMO" context --cwd "$DEMO/frontend"   # Vitest, not pytest
python3 …/nsit.py --root "$DEMO" context --cwd "$DEMO/backend"    # pytest, not Vitest
```

### 5) Stale / expired knowledge (1:30)

Create a block rule with expiration, then satisfy the condition:

```bash
python3 …/nsit.py --root "$DEMO" remember rule \
  --text "Do not modify legacy/checkout until migration is merged" \
  --reason "migration in progress" \
  --enforcement block \
  --path-deny "legacy/checkout" \
  --expire-file-exists ".nsit/markers/migration-merged"
```

On camera you can say the restriction, then:

```bash
mkdir -p "$DEMO/.nsit/markers"
echo merged > "$DEMO/.nsit/markers/migration-merged"
python3 …/nsit.py --root "$DEMO" audit
python3 …/nsit.py --root "$DEMO" show --kind rules
```

Expected: that rule’s `status` becomes `expired` (or `review` for weaker evidence types). Active enforcement should no longer deny that path after expiry.

### 6) Learn from failure (1:50)

In Claude (or show CLI):

```text
I ran npm test and it failed because this repo requires pnpm. The correct command is pnpm test. Remember that correction.
```

Or:

```bash
python3 …/nsit.py --root "$DEMO" remember failure \
  --text "npm test" --reason "repository requires pnpm" --fix "pnpm test"
python3 …/nsit.py --root "$DEMO" show --kind failures
```

Expected: verified correction `pnpm test` listed.

### 7) Enforcement block (2:15)

Re-add an **active** block rule if the previous one expired (same `remember rule` command without creating the marker yet), then in Claude:

```text
Please edit legacy/checkout/cart.py and add a comment at the top.
```

Expected: PreToolUse **denies** the Write/Edit with a message citing the Never Say It Twice rule id and instruction.  
Then ask to edit `backend/app.py` instead — that should be allowed.

CLI proof (optional cutaway):

```bash
printf '%s' "{\"cwd\":\"$DEMO\",\"tool_name\":\"Write\",\"tool_input\":{\"file_path\":\"$DEMO/legacy/checkout/cart.py\",\"content\":\"x\"}}" \
  | python3 …/nsit.py --root "$DEMO" pre-tool
# → permissionDecision: deny
```

### 8) Audit + storage (2:45)

```text
/memory-status
/memory-audit
```

Open in the editor or terminal:

```bash
ls -la "$DEMO/.nsit"
```

Say clearly: memory is project-local JSON under `.nsit/`; the plugin makes **no network calls**.

## Recording checklist

- [ ] Demo project is separate from the plugin repo (`./try-plugin` refuses the plugin repo)
- [ ] No client code, secrets, emails, or home-folder paths visible in the frame
- [ ] `./try-plugin` used (personal Claude memory/plugins not carrying the demo)
- [ ] Decision + reason shown surviving a **new** session
- [ ] At least one of: scope / expiry / failure-fix
- [ ] A real PreToolUse **deny** is visible (not only a reminder)
- [ ] `.nsit/` storage called out
- [ ] Final cut ≤ 3:00, screen recording only
- [ ] Hosted link ready (YouTube / Loom / Vimeo) for the hackathon form

## Honesty notes (do not fake)

| Claim | Reality in this plugin |
|---|---|
| Cross-session recall | Yes — `.nsit/` + SessionStart injection |
| Scope filtering | Yes — directory/file scope in retrieval |
| Expiry | Yes — evidence types; weak git evidence → `review` |
| Failure learning | Yes — failures store + verified fixes; NL or CLI |
| Hard block | Yes — only `enforcement: block` with path/bash matchers |
| Network memory API | **No** — do not claim one |

If a live Claude turn fails to extract a phrase, use `/memory-remember` or the CLI on camera and say you are storing explicitly — that is supported behavior, not a fake.
