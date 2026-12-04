---
description: Manually store a decision, rule, or verified correction
argument-hint: "decision|rule|failure — text (and optional because …)"
---

Parse `$ARGUMENTS` and store high-confidence memory only.

Examples the user might pass:

- `decision Use Redis for caching because Postgres is too slow for this endpoint`
- `rule Do not modify legacy/checkout until migration is merged`
- `failure npm test — use pnpm test`

Then run the matching CLI, for example:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/lib/nsit.py" remember decision --text "…" --reason "…"
```

For blocking path rules, also set `--enforcement block --path-deny <path>`.
Redact secrets. Confirm the stored id to the user.
