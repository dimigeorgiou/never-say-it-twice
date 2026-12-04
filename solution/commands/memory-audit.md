---
description: Audit memory for duplicates, conflicts, and stale rules
---

Run consolidation and lifecycle checks:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/lib/nsit.py" audit
```

Summarize duplicates merged, conflicts moved to review, and expired rules. Do not delete review items without asking the developer.
