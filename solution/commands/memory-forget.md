---
description: Disable or archive a memory entry by id
argument-hint: "<memory-id>"
---

Safely disable/archive the memory id (does not wipe history files):

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/lib/nsit.py" forget "$ARGUMENTS"
```

Confirm the id and new status to the user.
