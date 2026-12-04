---
description: Display stored decisions, rules, and corrections
argument-hint: "[decisions|rules|failures]"
---

Show project memory. If `$ARGUMENTS` is `decisions`, `rules`, or `failures`, pass `--kind $ARGUMENTS`; otherwise show all.

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/lib/nsit.py" show --kind ${ARGUMENTS:-all}
```

Present a readable summary: id, status, scope, reason/enforcement. Do not invent entries.
