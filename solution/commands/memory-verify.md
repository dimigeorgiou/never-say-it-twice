---
description: Validate .nsit memory files and project isolation
---

Validate memory integrity:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/lib/nsit.py" verify
```

Report ok/problems. If corrupt, say which file failed schema/JSON parse.
