#!/usr/bin/env python3
"""Never Say It Twice — local-first project memory engine.

Pure Python 3 stdlib. No network calls. Project memory lives in <project>/.nsit/.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import tempfile
import time
import uuid
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

SCHEMA_VERSION = 1
MEMORY_DIRNAME = ".nsit"
MAX_CONTEXT_CHARS = 9000
LOCK_TIMEOUT_S = 5.0

# ---------------------------------------------------------------------------
# Secrets / redaction
# ---------------------------------------------------------------------------

SECRET_PATTERNS: List[Tuple[str, re.Pattern[str]]] = [
    ("API_KEY", re.compile(r"sk-(?:ant-)?[A-Za-z0-9_-]{20,}")),
    ("GITHUB_TOKEN", re.compile(r"(?:ghp|gho|ghs|ghu|ghr)_[A-Za-z0-9]{30,}")),
    ("GITHUB_PAT", re.compile(r"github_pat_[A-Za-z0-9_]{30,}")),
    ("NPM_TOKEN", re.compile(r"npm_[A-Za-z0-9]{30,}")),
    ("AWS_KEY", re.compile(r"AKIA[0-9A-Z]{16}")),
    ("SLACK_TOKEN", re.compile(r"xox[abprs]-[A-Za-z0-9-]{10,}")),
    ("PRIVATE_KEY", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("BEARER", re.compile(r"[Bb]earer\s+[A-Za-z0-9._~+/-]{20,}")),
    ("BASIC_URL", re.compile(r"[a-z][a-z0-9+.-]*://[^/\s:@]+:[^/\s@]+@")),
    ("ENV_ASSIGN", re.compile(r"(?i)\b(?:api[_-]?key|secret|password|token|passwd)\s*[=:]\s*\S+")),
    ("EMAIL", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")),
]


def redact_text(text: str) -> str:
    out = text
    for label, pat in SECRET_PATTERNS:
        out = pat.sub(f"[REDACTED:{label}]", out)
    # Personal home paths
    home = os.path.expanduser("~")
    if home and len(home) > 3 and home in out:
        out = out.replace(home, "[REDACTED:HOME]")
    out = re.sub(r"/Users/[^/\s]+", "[REDACTED:USER_PATH]", out)
    out = re.sub(r"/home/[^/\s]+", "[REDACTED:USER_PATH]", out)
    return out


def contains_secret(text: str) -> bool:
    for _, pat in SECRET_PATTERNS:
        if pat.search(text):
            return True
    return False


# ---------------------------------------------------------------------------
# Paths / locking / atomic IO
# ---------------------------------------------------------------------------


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def find_project_root(start: Optional[str] = None) -> Path:
    """Walk up for git root or .nsit; fall back to cwd."""
    cur = Path(start or os.getcwd()).resolve()
    for candidate in [cur, *cur.parents]:
        if (candidate / ".git").exists() or (candidate / MEMORY_DIRNAME).exists():
            return candidate
        if len(candidate.parts) <= 1:
            break
    return cur


def memory_dir(project_root: Path) -> Path:
    return project_root / MEMORY_DIRNAME


@contextmanager
def file_lock(lock_path: Path, timeout: float = LOCK_TIMEOUT_S):
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    start = time.time()
    fd = None
    while True:
        try:
            fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, str(os.getpid()).encode())
            break
        except FileExistsError:
            if time.time() - start > timeout:
                # Stale lock recovery: if older than 30s, steal
                try:
                    age = time.time() - lock_path.stat().st_mtime
                    if age > 30:
                        lock_path.unlink(missing_ok=True)
                        continue
                except OSError:
                    pass
                raise TimeoutError(f"Could not acquire lock {lock_path}")
            time.sleep(0.05)
    try:
        yield
    finally:
        if fd is not None:
            os.close(fd)
        try:
            lock_path.unlink(missing_ok=True)
        except OSError:
            pass


def atomic_write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".tmp-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False, sort_keys=True)
            f.write("\n")
        os.replace(tmp, path)
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def read_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        with path.open("r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError):
        return default


def safe_resolve_under(root: Path, path_str: str) -> Optional[Path]:
    """Resolve path; return None if outside project root or unsafe."""
    if not path_str:
        return None
    try:
        p = Path(path_str)
        if not p.is_absolute():
            p = (root / p).resolve()
        else:
            p = p.resolve()
        root_res = root.resolve()
        if root_res == p or root_res in p.parents:
            return p
        return None
    except (OSError, ValueError):
        return None


# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def content_fingerprint(text: str) -> str:
    norm = re.sub(r"\s+", " ", text.strip().lower())
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:16]


@dataclass
class Decision:
    id: str
    description: str
    reason: str = ""
    author: str = "developer"
    source: str = "conversation"
    created_at: str = field(default_factory=utc_now)
    project_id: str = ""
    paths: List[str] = field(default_factory=list)
    scope: str = "project"  # project|directory|task|file
    scope_path: str = ""
    confidence: str = "high"  # high|medium|low
    status: str = "active"  # active|superseded|archived
    evidence: str = ""
    kind: str = "explicit"  # explicit|inferred
    fingerprint: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "Decision":
        known = {f.name for f in cls.__dataclass_fields__.values()}  # type: ignore[attr-defined]
        return cls(**{k: v for k, v in d.items() if k in known})


@dataclass
class Rule:
    id: str
    instruction: str
    reason: str = ""
    category: str = "permanent"  # permanent|temporary|conditional|directory|task|experimental|deprecated
    scope: str = "project"
    scope_path: str = ""
    created_at: str = field(default_factory=utc_now)
    source: str = "conversation"
    status: str = "active"  # active|review|superseded|expired|disabled
    expiration: Optional[Dict[str, Any]] = None
    evidence: List[str] = field(default_factory=list)
    enforcement: str = "remind"  # remind|block
    violation_count: int = 0
    file_globs: List[str] = field(default_factory=list)
    tool_match: List[str] = field(default_factory=list)  # Write|Edit|Bash
    bash_deny_substrings: List[str] = field(default_factory=list)
    path_deny_substrings: List[str] = field(default_factory=list)
    supersedes: List[str] = field(default_factory=list)
    fingerprint: str = ""
    confidence: str = "high"

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "Rule":
        known = {f.name for f in cls.__dataclass_fields__.values()}  # type: ignore[attr-defined]
        return cls(**{k: v for k, v in d.items() if k in known})


@dataclass
class Failure:
    id: str
    what_failed: str
    why: str = ""
    fix: str = ""
    context: str = ""
    verified: bool = False
    created_at: str = field(default_factory=utc_now)
    status: str = "active"
    fingerprint: str = ""
    hit_count: int = 1

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "Failure":
        known = {f.name for f in cls.__dataclass_fields__.values()}  # type: ignore[attr-defined]
        return cls(**{k: v for k, v in d.items() if k in known})


# ---------------------------------------------------------------------------
# Store
# ---------------------------------------------------------------------------


class MemoryStore:
    def __init__(self, project_root: Path):
        self.root = project_root.resolve()
        self.dir = memory_dir(self.root)
        self.meta_path = self.dir / "meta.json"
        self.decisions_path = self.dir / "decisions.json"
        self.rules_path = self.dir / "rules.json"
        self.failures_path = self.dir / "failures.json"
        self.context_path = self.dir / "context.json"
        self.lock_path = self.dir / ".lock"

    def ensure(self) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(self.dir, 0o700)
        except OSError:
            pass
        if not self.meta_path.exists():
            atomic_write_json(
                self.meta_path,
                {
                    "schema_version": SCHEMA_VERSION,
                    "created_at": utc_now(),
                    "project_root": str(self.root),
                    "project_id": content_fingerprint(str(self.root)),
                },
            )
        for path, default in [
            (self.decisions_path, {"items": []}),
            (self.rules_path, {"items": []}),
            (self.failures_path, {"items": []}),
            (self.context_path, {"facts": [], "updated_at": utc_now()}),
        ]:
            if not path.exists():
                atomic_write_json(path, default)

    def project_id(self) -> str:
        meta = read_json(self.meta_path, {})
        return meta.get("project_id") or content_fingerprint(str(self.root))

    def load_decisions(self) -> List[Decision]:
        data = read_json(self.decisions_path, {"items": []})
        return [Decision.from_dict(x) for x in data.get("items", [])]

    def load_rules(self) -> List[Rule]:
        data = read_json(self.rules_path, {"items": []})
        return [Rule.from_dict(x) for x in data.get("items", [])]

    def load_failures(self) -> List[Failure]:
        data = read_json(self.failures_path, {"items": []})
        return [Failure.from_dict(x) for x in data.get("items", [])]

    def save_decisions(self, items: List[Decision]) -> None:
        atomic_write_json(self.decisions_path, {"items": [d.to_dict() for d in items]})

    def save_rules(self, items: List[Rule]) -> None:
        atomic_write_json(self.rules_path, {"items": [r.to_dict() for r in items]})

    def save_failures(self, items: List[Failure]) -> None:
        atomic_write_json(self.failures_path, {"items": [f.to_dict() for f in items]})

    def with_lock(self):
        self.ensure()
        return file_lock(self.lock_path)


# ---------------------------------------------------------------------------
# Scope matching
# ---------------------------------------------------------------------------


def path_matches_scope(
    cwd: Path,
    project_root: Path,
    scope: str,
    scope_path: str,
    file_globs: Optional[List[str]] = None,
    target_path: Optional[str] = None,
) -> bool:
    if scope in ("", "project"):
        return True
    rel_cwd = ""
    try:
        rel_cwd = str(cwd.resolve().relative_to(project_root.resolve()))
    except ValueError:
        rel_cwd = ""

    target_rel = ""
    if target_path:
        tp = safe_resolve_under(project_root, target_path)
        if tp is not None:
            try:
                target_rel = str(tp.relative_to(project_root.resolve()))
            except ValueError:
                target_rel = ""

    check = target_rel or rel_cwd
    if scope == "directory" and scope_path:
        sp = scope_path.strip("/").replace("\\", "/")
        c = check.replace("\\", "/")
        return c == sp or c.startswith(sp + "/") or rel_cwd.replace("\\", "/").startswith(sp)
    if scope == "file" and scope_path:
        return check.replace("\\", "/") == scope_path.strip("/").replace("\\", "/")
    if file_globs:
        import fnmatch

        name = Path(check).name if check else ""
        full = check.replace("\\", "/")
        for g in file_globs:
            if fnmatch.fnmatch(full, g) or fnmatch.fnmatch(name, g):
                return True
        # If globs exist and none matched, out of scope
        return False
    if scope == "task":
        # Task scope is soft: include unless clearly unrelated path prefix given
        return True
    return True


def classify_area(path_str: str) -> str:
    p = path_str.replace("\\", "/").lower()
    if any(x in p for x in ("/frontend", "/web", "/ui", "/client", ".tsx", ".jsx", ".vue", ".css")):
        return "frontend"
    if any(x in p for x in ("/backend", "/server", "/api", ".py", ".go", ".rs", "/services")):
        return "backend"
    return "general"


# ---------------------------------------------------------------------------
# Lifecycle / expiration
# ---------------------------------------------------------------------------


def evaluate_expiration(rule: Rule, project_root: Path) -> Tuple[str, str]:
    """Return (status, note). status in active|expired|review."""
    exp = rule.expiration or {}
    if not exp:
        return rule.status if rule.status != "expired" else "expired", ""

    kind = exp.get("type") or exp.get("kind") or ""
    # until_file_exists / until_file_missing
    if kind == "file_exists":
        path = exp.get("path", "")
        p = safe_resolve_under(project_root, path)
        if p is not None and p.exists():
            return "expired", f"file exists: {path}"
        return "active", ""
    if kind == "file_missing":
        path = exp.get("path", "")
        p = safe_resolve_under(project_root, path)
        if p is None or not p.exists():
            return "expired", f"file missing: {path}"
        return "active", ""
    if kind == "git_branch_merged":
        # Evidence-based soft check: look for marker file or git log mention
        marker = exp.get("marker_path")
        if marker:
            p = safe_resolve_under(project_root, marker)
            if p is not None and p.exists():
                return "expired", f"merge marker present: {marker}"
        branch = exp.get("branch", "")
        if branch and (project_root / ".git").exists():
            # Soft: if MERGE_HEAD gone and branch ref gone, mark review not silent expire
            ref = project_root / ".git" / "refs" / "heads" / branch
            if not ref.exists():
                return "review", f"branch ref gone for {branch}; confirm before retire"
        return "active", ""
    if kind == "dependency_present":
        dep = exp.get("dependency", "")
        pkg = project_root / "package.json"
        if dep and pkg.exists():
            text = pkg.read_text(encoding="utf-8", errors="replace")
            if dep in text:
                return "expired", f"dependency present: {dep}"
        return "active", ""
    if kind == "dependency_absent":
        dep = exp.get("dependency", "")
        pkg = project_root / "package.json"
        if dep and pkg.exists():
            text = pkg.read_text(encoding="utf-8", errors="replace")
            if dep not in text:
                return "expired", f"dependency absent: {dep}"
        py = project_root / "pyproject.toml"
        if dep and py.exists():
            text = py.read_text(encoding="utf-8", errors="replace")
            if dep not in text:
                return "expired", f"dependency absent: {dep}"
        return "active", ""
    if kind == "until_date":
        until = exp.get("date", "")
        if until and utc_now()[:10] > until[:10]:
            return "expired", f"past date {until}"
        return "active", ""
    if kind == "manual_review":
        return "review", "marked for manual review"
    return "active", ""


def refresh_rule_statuses(store: MemoryStore) -> List[str]:
    notes: List[str] = []
    with store.with_lock():
        rules = store.load_rules()
        changed = False
        for r in rules:
            if r.status in ("superseded", "disabled", "expired"):
                continue
            new_status, note = evaluate_expiration(r, store.root)
            if new_status != r.status and new_status in ("expired", "review", "active"):
                r.status = new_status
                changed = True
                if note:
                    notes.append(f"{r.id}: {note}")
        if changed:
            store.save_rules(rules)
    return notes


# ---------------------------------------------------------------------------
# Consolidation
# ---------------------------------------------------------------------------


def consolidate(store: MemoryStore) -> Dict[str, Any]:
    report = {"duplicates_merged": 0, "conflicts_resolved": 0, "superseded": 0}
    with store.with_lock():
        # Decisions
        decisions = store.load_decisions()
        by_fp: Dict[str, Decision] = {}
        kept: List[Decision] = []
        for d in decisions:
            fp = d.fingerprint or content_fingerprint(d.description)
            d.fingerprint = fp
            if fp in by_fp and d.status == "active" and by_fp[fp].status == "active":
                # Keep richer reason
                existing = by_fp[fp]
                if len(d.reason) > len(existing.reason):
                    existing.status = "superseded"
                    by_fp[fp] = d
                    report["duplicates_merged"] += 1
                else:
                    d.status = "superseded"
                    report["duplicates_merged"] += 1
            else:
                by_fp[fp] = d
            kept.append(d)
        store.save_decisions(kept)

        # Rules
        rules = store.load_rules()
        active = [r for r in rules if r.status == "active"]
        # Supersedes links
        for r in active:
            for sid in r.supersedes:
                for o in rules:
                    if o.id == sid and o.status == "active":
                        o.status = "superseded"
                        report["superseded"] += 1
        # Fingerprint duplicates
        seen: Dict[str, Rule] = {}
        for r in rules:
            fp = r.fingerprint or content_fingerprint(r.instruction)
            r.fingerprint = fp
            if r.status != "active":
                continue
            if fp in seen:
                older = seen[fp]
                # Prefer block enforcement and newer
                if r.enforcement == "block" and older.enforcement != "block":
                    older.status = "superseded"
                    seen[fp] = r
                else:
                    r.status = "superseded"
                report["duplicates_merged"] += 1
            else:
                seen[fp] = r
        # Conflict: opposite instructions (simple negation heuristic)
        act = [r for r in rules if r.status == "active"]
        for i, a in enumerate(act):
            for b in act[i + 1 :]:
                if _instructions_conflict(a.instruction, b.instruction):
                    # Prefer higher confidence / block / newer
                    loser = _prefer_rule(a, b)
                    loser.status = "review"
                    report["conflicts_resolved"] += 1
        store.save_rules(rules)

        # Failures fingerprint merge
        fails = store.load_failures()
        fmap: Dict[str, Failure] = {}
        out: List[Failure] = []
        for f in fails:
            fp = f.fingerprint or content_fingerprint(f.what_failed + "|" + f.fix)
            f.fingerprint = fp
            if fp in fmap:
                fmap[fp].hit_count += f.hit_count
                if f.verified:
                    fmap[fp].verified = True
                    if f.fix:
                        fmap[fp].fix = f.fix
                report["duplicates_merged"] += 1
            else:
                fmap[fp] = f
                out.append(f)
        store.save_failures(list(fmap.values()))
    return report


def _instructions_conflict(a: str, b: str) -> bool:
    na = a.strip().lower()
    nb = b.strip().lower()
    if na == nb:
        return False
    # "use X" vs "do not use X" / "never use X"
    for x, y in ((na, nb), (nb, na)):
        m = re.match(r"(?:always |please )?(?:use|prefer)\s+(.+)", x)
        if m:
            target = m.group(1).strip(" .")
            if re.search(rf"(?:do not|don't|never|avoid)\s+use\s+{re.escape(target)}", y):
                return True
    return False


def _prefer_rule(a: Rule, b: Rule) -> Rule:
    """Return the rule that should be demoted."""
    score = lambda r: (
        2 if r.enforcement == "block" else 0,
        2 if r.confidence == "high" else 1 if r.confidence == "medium" else 0,
        r.created_at,
    )
    return b if score(a) >= score(b) else a


# ---------------------------------------------------------------------------
# Extraction from natural language
# ---------------------------------------------------------------------------

DECISION_PATTERNS = [
    # Optional "to" / "that" after decided|agreed (e.g. "We decided that …").
    re.compile(
        r"(?i)\b(?:we\s+)?(?:decided|agreed)\s+(?:(?:to|that)\s+)?(.+?)(?:\s+because\s+(.+))?$"
    ),
    re.compile(r"(?i)^remember(?:\s+this)?[:\s]+(.+)$"),
    # Capture polarity inside the body so "always"/"never" are not dropped.
    re.compile(r"(?i)\bfrom now on[,:]?\s+((?:always\s+|never\s+)?.+)$"),
    re.compile(r"(?i)\b(?:please\s+)?((?:always|never)\s+.+)$"),
]

# Meta follow-ups that ask the agent to store memory — not part of the decision/reason.
_REMEMBER_META_RE = re.compile(
    r"(?is)(?:^|[.!?]\s*|;|,)\s*remember\s+this(?:\s+decision)?\b.*$"
)
_LEADING_THAT_RE = re.compile(r"(?i)^that\s+")
_DECIDED_PREFIX_RE = re.compile(r"(?i)^(?:we\s+)?(?:decided|agreed)\s+(?:(?:to|that)\s+)?")

# Session/audit constraints that must not become durable project memory.
# Note: do NOT treat bare "review" / "code review" as ephemeral — those are
# common durable project gates (e.g. until code review is merged).
_EPHEMERAL_CUE_RE = re.compile(
    r"(?i)("
    r"\bduring this (?:audit|session|investigation|review|turn)\b|"
    r"\bin this session\b|"
    r"\bfor (?:this|the) (?:audit|session|task|investigation|prompt)\b|"
    r"\bfor (?:this|the) review\b|"
    r"\bread[- ]only\b|"
    r"\bwait for (?:my )?approval\b|"
    r"\bdo not (?:stage|commit|push)\b|"
    r"\bnever (?:stage|commit|push)\b|"
    r"\buntil (?:the |this )?(?:audit|session|investigation)"
    r"(?:\s+is)?\s+(?:complete|done|finished)\b|"
    r"\buntil the audit\b|"
    r"\bnever make changes\b"
    r")"
)
_BARE_RESTRICT_TARGET_RE = re.compile(
    r"(?i)^(?:any\s+)?files?\b|"
    r"^memory\b|"
    r"^\.nsit\b|"
    r"^git(?:\s+state)?\b|"
    r"^anything\b|"
    r"^changes\b|"
    r"^application files?\b"
)
_PATHISH_RE = re.compile(r"(?:[\w.-]+/)+[\w.-]+")
_USE_FOR_RULE_RE = re.compile(r"(?i)\buse\s+(\S+)\s+for\s+(.+)$")


def _strip_remember_meta(text: str) -> str:
    """Remove trailing 'Remember this…' instructions from decision/reason text."""
    cleaned = _REMEMBER_META_RE.sub("", text or "").strip()
    return cleaned.strip(" .;,\"'")


def _normalize_decision_parts(desc: str, reason: str) -> tuple[str, str]:
    """Clean extracted decision description + reason without inventing content."""
    desc = _strip_remember_meta(desc)
    reason = _strip_remember_meta(reason)
    desc = _LEADING_THAT_RE.sub("", desc).strip().rstrip(" .")
    reason = reason.strip().rstrip(" .")
    # Capitalize first letter for readability when we stripped a leading "that".
    if desc and desc[0].islower():
        desc = desc[0].upper() + desc[1:]
    return desc, reason


def _infer_decision_scope(desc: str, reason: str, evidence: str) -> str:
    """Map explicit project-scope wording to Decision.scope (default project)."""
    blob = f"{desc} {reason} {evidence}".lower()
    if re.search(r"\bin this project\b|\bproject scope\b|\bproject-wide\b", blob):
        return "project"
    return "project"


def decision_equiv_key(description: str, reason: str = "") -> str:
    """Stable equivalence key after stripping remember-meta / leading 'that'."""
    desc, _ = _normalize_decision_parts(description or "", reason or "")
    return content_fingerprint(desc) if desc else ""


def _is_example_or_quoted_demo(line: str) -> bool:
    """True for demonstration lines (Say: …) or a fully quoted example string."""
    s = (line or "").strip()
    if not s:
        return False
    if re.match(r"(?i)^say\s*:", s):
        return True
    if len(s) >= 2 and s[0] == s[-1] and s[0] in "\"'":
        return True
    return False


def _split_instruction_clauses(line: str) -> List[str]:
    """Split mixed durable/temporary sentences so one cue cannot veto the other."""
    s = (line or "").strip()
    if not s:
        return []
    parts = re.split(r"(?<=[.!?])\s+|\s*;\s+", s)
    return [p.strip() for p in parts if p.strip()]


def _until_is_ephemeral(until: str) -> bool:
    """True only for session/audit-scoped until clauses — not code/design review."""
    u = (until or "").strip().lower()
    if not u:
        return False
    # Durable project gates that happen to contain the word "review".
    if re.search(r"\b(?:code|design|peer|pr|pull[-\s]?request)\s+review\b", u):
        return False
    if re.search(r"\b(?:the |this )?(?:audit|session|investigation)\b", u):
        return True
    if re.search(r"\bthis (?:task|prompt)\b", u):
        return True
    return False


def _is_ephemeral_constraint(clause: str) -> bool:
    """True for temporary session/audit constraints — do not persist as memory."""
    s = (clause or "").strip()
    if not s:
        return False
    if _EPHEMERAL_CUE_RE.search(s):
        return True
    m = re.search(
        r"(?i)\bdo not\s+(?:modify|change|edit|touch)\s+(.+?)(?:\s+until\s+(.+))?$",
        s,
    )
    if m:
        target = (m.group(1) or "").strip().rstrip(".")
        until = (m.group(2) or "").strip() if m.lastindex and m.lastindex >= 2 else ""
        if _until_is_ephemeral(until):
            return True
        if not until and _BARE_RESTRICT_TARGET_RE.search(target):
            if not _PATHISH_RE.search(target):
                return True
    return False


RULE_PATTERNS = [
    re.compile(r"(?i)\bdo not\s+(?:modify|change|edit|touch)\s+(.+?)(?:\s+until\s+(.+))?$"),
    re.compile(r"(?i)\bleave\s+(.+?)\s+alone\s+until\s+(.+)$"),
    re.compile(r"(?i)\bnever\s+(?:run|use|commit|push)\s+(.+)$"),
    _USE_FOR_RULE_RE,
]

CORRECTION_PATTERNS = [
    re.compile(r"(?i)\b(?:no[,.]?\s+)?(?:use|run|prefer)\s+(.+?)\s+(?:instead(?:\s+of\s+(.+))?)$"),
    re.compile(r"(?i)\b(?:actually|correction)[:\s]+(.+)$"),
    re.compile(r"(?i)\bthe\s+(?:right|correct)\s+(?:command|way)\s+is\s+(.+)$"),
]


def _extract_from_clause(
    clause: str, project_id: str, found: Dict[str, List[Any]]
) -> None:
    """Extract decisions/rules/failures from one clause (not a whole mixed line)."""
    if _is_example_or_quoted_demo(clause):
        return
    # Meta-only "Remember this decision …" — keep "Remember this: <body>".
    if re.match(r"(?i)^remember\s+this\s+decision\b", clause.strip()):
        return
    ephemeral = _is_ephemeral_constraint(clause)
    low = clause.lower()
    # Suppress duplicate use-X-for-Y when a decision already covers this clause.
    skip_use_for_rule = False
    captured_decision = False

    if not ephemeral:
        for pat in DECISION_PATTERNS:
            m = pat.search(clause)
            if m:
                desc = (m.group(1) or "").strip().rstrip(".")
                reason = ""
                if m.lastindex and m.lastindex >= 2 and m.group(2):
                    reason = m.group(2).strip().rstrip(".")
                if not reason and " because " in low:
                    parts = re.split(r"(?i)\sbecause\s+", clause, maxsplit=1)
                    if len(parts) == 2:
                        desc = _DECIDED_PREFIX_RE.sub("", parts[0]).strip()
                        reason = parts[1].strip().rstrip(".")
                desc, reason = _normalize_decision_parts(desc, reason)
                if len(desc) < 8:
                    continue
                if re.match(r"(?i)^remember\b", desc):
                    continue
                conf = "high"
                if low.startswith("maybe") or "might" in low or "perhaps" in low:
                    conf = "low"
                evidence = clause[:400]
                d = Decision(
                    id=new_id("dec"),
                    description=desc,
                    reason=reason,
                    author="developer",
                    source="user_prompt",
                    project_id=project_id,
                    scope=_infer_decision_scope(desc, reason, evidence),
                    confidence=conf,
                    kind="explicit",
                    evidence=evidence,
                    fingerprint=content_fingerprint(desc),
                )
                found["decisions"].append(d)
                captured_decision = True
                skip_use_for_rule = True
                if re.search(r"(?i)\b(from now on|always|never)\b", clause):
                    enf = "remind"
                    path_deny: List[str] = []
                    bash_deny: List[str] = []
                    tool_match: List[str] = []
                    if re.search(r"(?i)\bnever\b", clause):
                        for tok in re.findall(r"[`'\"]([^`'\"]+)[`'\"]", clause):
                            if "/" in tok or tok.endswith((".py", ".ts", ".js", ".go")):
                                path_deny.append(tok)
                                tool_match = ["Write", "Edit"]
                                enf = "block"
                    r = Rule(
                        id=new_id("rule"),
                        instruction=desc,
                        reason=reason or "explicit developer instruction",
                        category="permanent",
                        source="user_prompt",
                        enforcement=enf,
                        path_deny_substrings=path_deny,
                        bash_deny_substrings=bash_deny,
                        tool_match=tool_match,
                        evidence=[clause[:400]],
                        fingerprint=content_fingerprint(desc),
                        confidence=conf,
                    )
                    found["rules"].append(r)
                break

    if not ephemeral:
        for pat in RULE_PATTERNS:
            m = pat.search(clause)
            if m:
                # use-X-for-Y duplicates decided/always clauses; never suppress path-deny.
                if skip_use_for_rule and pat is _USE_FOR_RULE_RE:
                    continue
                # use-for pattern's group(2) is the purpose phrase, not an until-clause.
                if pat is _USE_FOR_RULE_RE:
                    if captured_decision:
                        continue
                    instruction = clause.strip().rstrip(".")
                    r = Rule(
                        id=new_id("rule"),
                        instruction=instruction,
                        reason="explicit restriction",
                        category="permanent",
                        source="user_prompt",
                        enforcement="remind",
                        path_deny_substrings=[],
                        tool_match=[],
                        evidence=[clause[:400]],
                        fingerprint=content_fingerprint(instruction),
                        confidence="high",
                    )
                    found["rules"].append(r)
                    break
                target = (m.group(1) or "").strip().rstrip(".")
                until = (m.group(2) if m.lastindex and m.lastindex >= 2 else "") or ""
                until = until.strip().rstrip(".")
                if _until_is_ephemeral(until):
                    continue
                if not until and _BARE_RESTRICT_TARGET_RE.search(target):
                    if not _PATHISH_RE.search(target):
                        continue
                instruction = clause.strip().rstrip(".")
                expiration = None
                category = "permanent"
                if until:
                    category = "conditional"
                    if re.search(r"(?i)merg", until):
                        expiration = {
                            "type": "git_branch_merged",
                            "branch": "",
                            "marker_path": ".nsit/markers/migration-merged",
                            "condition_text": until,
                        }
                    elif re.search(r"(?i)exist|creat|add", until):
                        expiration = {
                            "type": "file_exists",
                            "path": target.split()[0],
                            "condition_text": until,
                        }
                    else:
                        expiration = {"type": "manual_review", "condition_text": until}

                path_deny: List[str] = []
                tool_match = ["Write", "Edit"]
                for tok in re.findall(r"(?:[\w.-]+/)+[\w.-]+", target):
                    path_deny.append(tok)
                for tok in re.findall(r"[`'\"]([^`'\"]+)[`'\"]", clause):
                    path_deny.append(tok)

                r = Rule(
                    id=new_id("rule"),
                    instruction=instruction,
                    reason=f"until: {until}" if until else "explicit restriction",
                    category=category,
                    scope="directory" if path_deny else "project",
                    scope_path=path_deny[0] if path_deny else "",
                    expiration=expiration,
                    enforcement=(
                        "block"
                        if path_deny or re.search(r"(?i)\bdo not\b|\bnever\b|\bleave\b", clause)
                        else "remind"
                    ),
                    path_deny_substrings=path_deny,
                    tool_match=tool_match if path_deny else [],
                    evidence=[clause[:400]],
                    fingerprint=content_fingerprint(instruction),
                    confidence="high",
                )
                found["rules"].append(r)
                break

    if not _is_example_or_quoted_demo(clause):
        for pat in CORRECTION_PATTERNS:
            m = pat.search(clause)
            if m:
                fix = (m.group(1) or "").strip().rstrip(".")
                wrong = (
                    (m.group(2) if m.lastindex and m.lastindex >= 2 and m.group(2) else "")
                    or ""
                )
                f = Failure(
                    id=new_id("fail"),
                    what_failed=wrong or "incorrect approach",
                    why="developer correction",
                    fix=fix,
                    context="user_prompt",
                    verified=True,
                    fingerprint=content_fingerprint((wrong or "") + "|" + fix),
                )
                found["failures"].append(f)
                break


def extract_from_prompt(prompt: str, project_id: str) -> Dict[str, List[Any]]:
    """Heuristic high-confidence extraction. Never invent authors/reasons."""
    text = redact_text(prompt.strip())
    found: Dict[str, List[Any]] = {"decisions": [], "rules": [], "failures": []}
    if not text or contains_secret(prompt) and "[REDACTED" not in text:
        # still allow redacted
        pass

    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    # Prefer line-level candidates. Joining a multiline audit prompt into one
    # blob falsely matched temporary "do not edit…" lines as durable rules.
    if len(lines) <= 1:
        candidates = lines if lines else [text]
    else:
        candidates = lines

    for line in candidates:
        if _is_example_or_quoted_demo(line):
            continue
        for clause in _split_instruction_clauses(line):
            _extract_from_clause(clause, project_id, found)

    return found


# ---------------------------------------------------------------------------
# Enforcement
# ---------------------------------------------------------------------------


def enforce_pre_tool(store: MemoryStore, payload: Dict[str, Any]) -> Dict[str, Any]:
    """Return hook JSON for PreToolUse."""
    refresh_rule_statuses(store)
    tool = payload.get("tool_name") or ""
    tin = payload.get("tool_input") or {}
    cwd = Path(payload.get("cwd") or store.root)

    file_path = tin.get("file_path") or tin.get("path") or ""
    command = tin.get("command") or ""

    rules = [r for r in store.load_rules() if r.status == "active" and r.enforcement == "block"]
    for rule in rules:
        if rule.tool_match and tool not in rule.tool_match and not any(
            re.fullmatch(tm, tool) for tm in rule.tool_match
        ):
            # If tool_match set, must match
            if tool not in ("Write", "Edit", "Bash"):
                continue
            if tool not in rule.tool_match:
                continue

        if not path_matches_scope(
            cwd,
            store.root,
            rule.scope,
            rule.scope_path,
            rule.file_globs,
            file_path or None,
        ):
            continue

        blocked = False
        reason_bits = []

        if tool in ("Write", "Edit", "MultiEdit") and rule.path_deny_substrings:
            fp = file_path.replace("\\", "/")
            for sub in rule.path_deny_substrings:
                sub_n = sub.strip().strip("/").replace("\\", "/")
                if sub_n and sub_n in fp:
                    blocked = True
                    reason_bits.append(f"path matches protected pattern '{sub_n}'")
                    break

        if tool == "Bash" and rule.bash_deny_substrings:
            for sub in rule.bash_deny_substrings:
                if sub and sub in command:
                    blocked = True
                    reason_bits.append(f"command contains prohibited pattern '{sub}'")
                    break

        # Generic: instruction mentions do not modify X and file is under X
        if tool in ("Write", "Edit", "MultiEdit") and file_path and not blocked:
            for sub in rule.path_deny_substrings:
                if sub and sub in file_path:
                    blocked = True
                    reason_bits.append(f"violates rule path scope '{sub}'")

        if blocked:
            # Track violation
            with store.with_lock():
                rules2 = store.load_rules()
                for r in rules2:
                    if r.id == rule.id:
                        r.violation_count += 1
                store.save_rules(rules2)

            msg = (
                f"Blocked by Never Say It Twice rule {rule.id}: {rule.instruction}. "
                f"{'; '.join(reason_bits)}. Reason stored: {rule.reason or 'n/a'}. "
                f"To override, disable the rule via /memory-forget {rule.id} or set enforcement to remind."
            )
            return {
                "hookSpecificOutput": {
                    "hookEventName": "PreToolUse",
                    "permissionDecision": "deny",
                    "permissionDecisionReason": msg,
                },
                "systemMessage": msg,
            }

    # Soft: surface relevant verified fixes for failing patterns in bash
    extras = []
    if tool == "Bash" and command:
        for f in store.load_failures():
            if f.status != "active" or not f.verified or not f.fix:
                continue
            if f.what_failed and f.what_failed.lower() in command.lower():
                extras.append(f"Known fix: {f.fix} (because {f.why or f.what_failed})")
    if extras:
        return {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "allow",
                "additionalContext": "\n".join(extras)[:2000],
            }
        }

    return {}


# ---------------------------------------------------------------------------
# Retrieval / context injection
# ---------------------------------------------------------------------------


def relevant_memory(
    store: MemoryStore,
    cwd: Path,
    target_path: Optional[str] = None,
    query: str = "",
    limit: int = 12,
) -> str:
    refresh_rule_statuses(store)
    lines: List[str] = []
    lines.append("# Never Say It Twice — project memory")
    lines.append(f"Project: {store.root.name} | memory: {store.dir}")
    lines.append("Use this memory. Prefer stored decisions/rules over guessing. Do not invent provenance.")
    lines.append("")

    decisions = [
        d
        for d in store.load_decisions()
        if d.status == "active"
        and path_matches_scope(cwd, store.root, d.scope, d.scope_path, None, target_path)
    ]
    rules = [
        r
        for r in store.load_rules()
        if r.status == "active"
        and path_matches_scope(cwd, store.root, r.scope, r.scope_path, r.file_globs, target_path)
    ]
    fails = [f for f in store.load_failures() if f.status == "active" and f.verified]

    # Optional query filter
    q = query.lower().strip()

    def score_text(*parts: str) -> int:
        if not q:
            return 1
        blob = " ".join(parts).lower()
        return sum(1 for tok in q.split() if tok in blob)

    decisions.sort(key=lambda d: score_text(d.description, d.reason), reverse=True)
    rules.sort(key=lambda r: score_text(r.instruction, r.reason), reverse=True)

    if decisions:
        lines.append("## Decisions (active)")
        for d in decisions[:limit]:
            why = f" Because: {d.reason}." if d.reason else ""
            lines.append(
                f"- [{d.id}] {d.description}.{why} "
                f"(source={d.source}, author={d.author}, when={d.created_at}, confidence={d.confidence})"
            )
        lines.append("")

    if rules:
        lines.append("## Rules (active)")
        for r in rules[:limit]:
            enf = f" enforcement={r.enforcement}"
            exp = ""
            if r.expiration:
                exp = f" expires_when={json.dumps(r.expiration, ensure_ascii=False)}"
            scope = f" scope={r.scope}:{r.scope_path}" if r.scope_path else f" scope={r.scope}"
            lines.append(
                f"- [{r.id}] {r.instruction} "
                f"(reason={r.reason or 'n/a'},{scope},{enf},{exp}, status={r.status})"
            )
        lines.append("")

    review = [r for r in store.load_rules() if r.status == "review"]
    if review:
        lines.append("## Rules needing review (do not enforce; ask developer)")
        for r in review[:5]:
            lines.append(f"- [{r.id}] {r.instruction}")
        lines.append("")

    if fails:
        lines.append("## Verified corrections")
        for f in fails[:limit]:
            lines.append(
                f"- [{f.id}] Failed: {f.what_failed}. Fix: {f.fix}. "
                f"Why: {f.why or 'n/a'}. hits={f.hit_count}"
            )
        lines.append("")

    lines.append(
        "When the developer states a decision, correction, or lasting rule, "
        "persist it with the memory skill or by phrasing it clearly "
        "('We decided… because…', 'Do not modify X until…', 'Use Y instead of Z')."
    )

    text = "\n".join(lines)
    if len(text) > MAX_CONTEXT_CHARS:
        text = text[: MAX_CONTEXT_CHARS - 20] + "\n…[truncated]"
    return text


# ---------------------------------------------------------------------------
# Persist helpers
# ---------------------------------------------------------------------------


def upsert_extracted(store: MemoryStore, extracted: Dict[str, List[Any]]) -> Dict[str, int]:
    counts = {"decisions": 0, "rules": 0, "failures": 0}
    with store.with_lock():
        if extracted.get("decisions"):
            decisions = store.load_decisions()
            # Match against ALL statuses (active/archived/superseded) using
            # stored fingerprints AND normalized equivalence keys so a dirty
            # archived entry blocks recreating the cleaned form.
            known: set[str] = set()
            for existing in decisions:
                if existing.fingerprint:
                    known.add(existing.fingerprint)
                key = decision_equiv_key(existing.description, existing.reason)
                if key:
                    known.add(key)
            for d in extracted["decisions"]:
                assert isinstance(d, Decision)
                if d.confidence == "low":
                    continue
                desc, reason = _normalize_decision_parts(d.description, d.reason)
                d.description, d.reason = desc, reason
                d.fingerprint = content_fingerprint(desc) if desc else d.fingerprint
                keys = {k for k in (d.fingerprint, decision_equiv_key(desc, reason)) if k}
                if keys & known:
                    continue
                d.project_id = store.project_id()
                decisions.append(d)
                known |= keys
                counts["decisions"] += 1
            store.save_decisions(decisions)

        if extracted.get("rules"):
            rules = store.load_rules()
            # Dedup across statuses; still allow upgrading active remind→block.
            known_rules: set[str] = {
                r.fingerprint for r in rules if r.fingerprint
            }
            for r in extracted["rules"]:
                assert isinstance(r, Rule)
                if r.confidence == "low":
                    continue
                if r.fingerprint in known_rules:
                    for existing in rules:
                        if existing.fingerprint == r.fingerprint and existing.status == "active":
                            if r.enforcement == "block" and existing.enforcement != "block":
                                existing.enforcement = "block"
                                existing.path_deny_substrings = list(
                                    dict.fromkeys(existing.path_deny_substrings + r.path_deny_substrings)
                                )
                                existing.tool_match = list(dict.fromkeys(existing.tool_match + r.tool_match))
                                counts["rules"] += 1
                    continue
                rules.append(r)
                if r.fingerprint:
                    known_rules.add(r.fingerprint)
                counts["rules"] += 1
            store.save_rules(rules)

        if extracted.get("failures"):
            fails = store.load_failures()
            fmap = {f.fingerprint: f for f in fails}
            for f in extracted["failures"]:
                assert isinstance(f, Failure)
                if f.fingerprint in fmap:
                    fmap[f.fingerprint].hit_count += 1
                    if f.verified:
                        fmap[f.fingerprint].verified = True
                    if f.fix:
                        fmap[f.fingerprint].fix = f.fix
                    counts["failures"] += 1
                else:
                    fails.append(f)
                    fmap[f.fingerprint] = f
                    counts["failures"] += 1
            store.save_failures(fails)
    return counts


def record_tool_failure(store: MemoryStore, payload: Dict[str, Any]) -> Optional[str]:
    tool = payload.get("tool_name") or ""
    tin = payload.get("tool_input") or {}
    err = payload.get("error") or payload.get("tool_result") or ""
    if isinstance(err, dict):
        err = json.dumps(err)[:800]
    err_s = redact_text(str(err)[:800])
    cmd = redact_text(str(tin.get("command") or tin.get("file_path") or tool)[:300])

    # Skip noise
    if not err_s or len(err_s) < 8:
        return None
    noise = ("permission denied", "user rejected", "aborted", "cancelled")
    if any(n in err_s.lower() for n in noise):
        return None

    what = f"{tool}: {cmd}" if cmd else tool
    # Heuristic fix suggestions for common cases
    fix = ""
    why = err_s[:240]
    low = (cmd + " " + err_s).lower()
    if "npm" in low and ("pnpm" in low or "use pnpm" in low):
        fix = "use pnpm instead of npm"
        why = "repository expects pnpm"
    elif "yarn" in low and "pnpm" in low:
        fix = "use pnpm"
    elif "poetry" in low and "pip" in cmd.lower():
        fix = "use poetry run / poetry install"

    f = Failure(
        id=new_id("fail"),
        what_failed=what,
        why=why,
        fix=fix,
        context=tool,
        verified=bool(fix),
        fingerprint=content_fingerprint(what + "|" + fix),
    )
    upsert_extracted(store, {"decisions": [], "rules": [], "failures": [f]})
    return f.id


def promote_repeated_failures(store: MemoryStore, threshold: int = 2) -> List[str]:
    """Turn repeated verified failures into remind rules."""
    created = []
    with store.with_lock():
        fails = store.load_failures()
        rules = store.load_rules()
        rfps = {r.fingerprint for r in rules}
        for f in fails:
            if f.hit_count >= threshold and f.verified and f.fix:
                instr = f"When encountering '{f.what_failed}', use: {f.fix}"
                fp = content_fingerprint(instr)
                if fp in rfps:
                    continue
                r = Rule(
                    id=new_id("rule"),
                    instruction=instr,
                    reason=f.why or "repeated verified failure",
                    category="permanent",
                    source="failure_promotion",
                    enforcement="remind",
                    evidence=[f.id],
                    fingerprint=fp,
                    confidence="medium",
                )
                rules.append(r)
                rfps.add(fp)
                created.append(r.id)
        if created:
            store.save_rules(rules)
    return created


# ---------------------------------------------------------------------------
# Pointer maintenance for CLAUDE.md (concise)
# ---------------------------------------------------------------------------

POINTER_BLOCK_START = "<!-- nsit:memory-pointer:start -->"
POINTER_BLOCK_END = "<!-- nsit:memory-pointer:end -->"


def update_claude_md_pointer(store: MemoryStore) -> bool:
    """Keep a short pointer in CLAUDE.md; never dump full memory."""
    claude = store.root / "CLAUDE.md"
    n_dec = len([d for d in store.load_decisions() if d.status == "active"])
    n_rules = len([r for r in store.load_rules() if r.status == "active"])
    n_fail = len([f for f in store.load_failures() if f.status == "active" and f.verified])
    if n_dec + n_rules + n_fail == 0:
        return False

    block = "\n".join(
        [
            POINTER_BLOCK_START,
            "## Project memory (Never Say It Twice)",
            f"Active memory lives in `{MEMORY_DIRNAME}/` "
            f"({n_dec} decisions, {n_rules} rules, {n_fail} verified corrections).",
            "SessionStart loads scoped entries. Prefer `/memory-show` and `/memory-why`. "
            "Do not paste secrets into memory.",
            POINTER_BLOCK_END,
            "",
        ]
    )

    if claude.exists():
        text = claude.read_text(encoding="utf-8", errors="replace")
        if POINTER_BLOCK_START in text and POINTER_BLOCK_END in text:
            text = re.sub(
                re.escape(POINTER_BLOCK_START) + r".*?" + re.escape(POINTER_BLOCK_END),
                block.strip(),
                text,
                flags=re.DOTALL,
            )
        else:
            text = text.rstrip() + "\n\n" + block
    else:
        text = "# Project\n\n" + block

    # Keep CLAUDE.md reasonably short: if huge, still only replace pointer
    tmp = claude.with_suffix(".md.nsit-tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, claude)
    return True


# ---------------------------------------------------------------------------
# Hook handlers
# ---------------------------------------------------------------------------


def read_stdin_json() -> Dict[str, Any]:
    raw = sys.stdin.read()
    if not raw.strip():
        return {}
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return {"_raw": raw}


def emit(obj: Dict[str, Any]) -> None:
    if not obj:
        return
    sys.stdout.write(json.dumps(obj, ensure_ascii=False))
    sys.stdout.write("\n")


def handle_session_start(payload: Dict[str, Any]) -> None:
    cwd = payload.get("cwd") or os.getcwd()
    root = find_project_root(cwd)
    store = MemoryStore(root)
    store.ensure()
    refresh_rule_statuses(store)
    consolidate(store)
    ctx = relevant_memory(store, Path(cwd))
    emit(
        {
            "hookSpecificOutput": {
                "hookEventName": "SessionStart",
                "additionalContext": ctx,
            }
        }
    )


def handle_user_prompt(payload: Dict[str, Any]) -> None:
    cwd = payload.get("cwd") or os.getcwd()
    root = find_project_root(cwd)
    store = MemoryStore(root)
    store.ensure()
    prompt = payload.get("user_prompt") or payload.get("prompt") or ""
    extracted = extract_from_prompt(prompt, store.project_id())
    counts = upsert_extracted(store, extracted)
    # Always inject relevant memory for the prompt (scoped + query)
    ctx = relevant_memory(store, Path(cwd), query=prompt[:200])
    note = ""
    if sum(counts.values()):
        note = (
            f"\n\n[nsit] Stored from this prompt: "
            f"{counts['decisions']} decision(s), {counts['rules']} rule(s), "
            f"{counts['failures']} correction(s)."
        )
        update_claude_md_pointer(store)
    emit(
        {
            "hookSpecificOutput": {
                "hookEventName": "UserPromptSubmit",
                "additionalContext": (ctx + note)[:MAX_CONTEXT_CHARS],
            }
        }
    )


def handle_pre_tool(payload: Dict[str, Any]) -> None:
    cwd = payload.get("cwd") or os.getcwd()
    root = find_project_root(cwd)
    store = MemoryStore(root)
    store.ensure()
    result = enforce_pre_tool(store, payload)
    emit(result)


def handle_post_tool(payload: Dict[str, Any]) -> None:
    # Observe successful bash that looks like a verified fix for known failure
    cwd = payload.get("cwd") or os.getcwd()
    root = find_project_root(cwd)
    store = MemoryStore(root)
    store.ensure()
    tool = payload.get("tool_name") or ""
    tin = payload.get("tool_input") or {}
    if tool != "Bash":
        return
    cmd = str(tin.get("command") or "")
    # Mark matching failure fixes verified when command equals stored fix
    with store.with_lock():
        fails = store.load_failures()
        changed = False
        for f in fails:
            if f.fix and f.fix.lower() in cmd.lower():
                if not f.verified:
                    f.verified = True
                    changed = True
                f.hit_count += 0  # no-op keep
        if changed:
            store.save_failures(fails)
    promote_repeated_failures(store)


def handle_post_tool_failure(payload: Dict[str, Any]) -> None:
    cwd = payload.get("cwd") or os.getcwd()
    root = find_project_root(cwd)
    store = MemoryStore(root)
    store.ensure()
    fid = record_tool_failure(store, payload)
    # Inject known fixes if any
    ctx_bits = []
    if fid:
        ctx_bits.append(f"Recorded failure {fid} in project memory (unverified until a fix is confirmed).")
    cmd = str((payload.get("tool_input") or {}).get("command") or "")
    for f in store.load_failures():
        if f.verified and f.fix and f.what_failed and f.what_failed.lower().split(":")[0] in cmd.lower():
            ctx_bits.append(f"Known fix from memory [{f.id}]: {f.fix}")
    if ctx_bits:
        emit(
            {
                "hookSpecificOutput": {
                    "hookEventName": "PostToolUseFailure",
                    "additionalContext": "\n".join(ctx_bits),
                }
            }
        )


def handle_pre_compact(payload: Dict[str, Any]) -> None:
    cwd = payload.get("cwd") or os.getcwd()
    root = find_project_root(cwd)
    store = MemoryStore(root)
    store.ensure()
    ctx = relevant_memory(store, Path(cwd), limit=8)
    emit(
        {
            "hookSpecificOutput": {
                "hookEventName": "PreCompact",
                "additionalContext": "Preserve the following project memory across compaction:\n" + ctx,
            }
        }
    )


def handle_stop(payload: Dict[str, Any]) -> None:
    """Consolidate memory as a Stop side effect without continuing the turn.

    Claude Code Stop hooks: omit ``decision`` to allow stop. Returning
    ``hookSpecificOutput.additionalContext`` (or ``decision: "block"`` / exit 2)
    continues the conversation so Claude can act — which re-fires Stop and can
    loop. See https://code.claude.com/docs/en/hooks (Stop decision control).
    """
    cwd = payload.get("cwd") or os.getcwd()
    root = find_project_root(cwd)
    store = MemoryStore(root)
    store.ensure()
    # Side effects only — never emit continue/block feedback on Stop.
    consolidate(store)
    promote_repeated_failures(store)
    update_claude_md_pointer(store)
    # Intentionally no stdout JSON: empty output lets Claude stop.


# ---------------------------------------------------------------------------
# CLI commands for slash commands / tests
# ---------------------------------------------------------------------------


def cmd_status(root: Path) -> int:
    store = MemoryStore(root)
    store.ensure()
    refresh_rule_statuses(store)
    d = store.load_decisions()
    r = store.load_rules()
    f = store.load_failures()
    print(
        json.dumps(
            {
                "project_root": str(store.root),
                "memory_dir": str(store.dir),
                "decisions_active": sum(1 for x in d if x.status == "active"),
                "rules_active": sum(1 for x in r if x.status == "active"),
                "rules_review": sum(1 for x in r if x.status == "review"),
                "rules_expired": sum(1 for x in r if x.status == "expired"),
                "failures_verified": sum(1 for x in f if x.verified and x.status == "active"),
                "failures_total": len(f),
            },
            indent=2,
        )
    )
    return 0


def cmd_show(root: Path, kind: str = "all") -> int:
    store = MemoryStore(root)
    store.ensure()
    out: Dict[str, Any] = {}
    if kind in ("all", "decisions"):
        out["decisions"] = [d.to_dict() for d in store.load_decisions()]
    if kind in ("all", "rules"):
        out["rules"] = [r.to_dict() for r in store.load_rules()]
    if kind in ("all", "failures"):
        out["failures"] = [f.to_dict() for f in store.load_failures()]
    print(json.dumps(out, indent=2, ensure_ascii=False))
    return 0


def cmd_why(root: Path, mem_id: str) -> int:
    store = MemoryStore(root)
    store.ensure()
    for d in store.load_decisions():
        if d.id == mem_id or mem_id in d.description:
            print(
                json.dumps(
                    {
                        "type": "decision",
                        "id": d.id,
                        "description": d.description,
                        "reason": d.reason,
                        "source": d.source,
                        "author": d.author,
                        "created_at": d.created_at,
                        "scope": d.scope,
                        "evidence": d.evidence,
                        "status": d.status,
                    },
                    indent=2,
                )
            )
            return 0
    for r in store.load_rules():
        if r.id == mem_id or mem_id.lower() in r.instruction.lower():
            print(
                json.dumps(
                    {
                        "type": "rule",
                        "id": r.id,
                        "instruction": r.instruction,
                        "reason": r.reason,
                        "source": r.source,
                        "created_at": r.created_at,
                        "scope": r.scope,
                        "scope_path": r.scope_path,
                        "enforcement": r.enforcement,
                        "expiration": r.expiration,
                        "status": r.status,
                        "evidence": r.evidence,
                        "violation_count": r.violation_count,
                    },
                    indent=2,
                )
            )
            return 0
    for f in store.load_failures():
        if f.id == mem_id:
            print(json.dumps({"type": "failure", **f.to_dict()}, indent=2))
            return 0
    print(json.dumps({"error": "not found", "id": mem_id}))
    return 1


def cmd_audit(root: Path) -> int:
    store = MemoryStore(root)
    store.ensure()
    notes = refresh_rule_statuses(store)
    report = consolidate(store)
    conflicts = [r.to_dict() for r in store.load_rules() if r.status == "review"]
    expired = [r.to_dict() for r in store.load_rules() if r.status == "expired"]
    print(
        json.dumps(
            {"lifecycle_notes": notes, "consolidation": report, "review": conflicts, "expired": expired},
            indent=2,
        )
    )
    return 0


def cmd_forget(root: Path, mem_id: str) -> int:
    store = MemoryStore(root)
    store.ensure()
    with store.with_lock():
        found = False
        decisions = store.load_decisions()
        for d in decisions:
            if d.id == mem_id:
                d.status = "archived"
                found = True
        store.save_decisions(decisions)
        rules = store.load_rules()
        for r in rules:
            if r.id == mem_id:
                r.status = "disabled"
                found = True
        store.save_rules(rules)
        fails = store.load_failures()
        for f in fails:
            if f.id == mem_id:
                f.status = "archived"
                found = True
        store.save_failures(fails)
    print(json.dumps({"forgotten": found, "id": mem_id}))
    return 0 if found else 1


def cmd_verify(root: Path) -> int:
    store = MemoryStore(root)
    store.ensure()
    ok = True
    problems = []
    for path in (store.meta_path, store.decisions_path, store.rules_path, store.failures_path):
        if not path.exists():
            problems.append(f"missing {path.name}")
            ok = False
            continue
        try:
            json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            problems.append(f"corrupt {path.name}")
            ok = False
    # Path traversal / symlink sanity: memory dir must stay under root
    try:
        store.dir.resolve().relative_to(store.root.resolve())
    except ValueError:
        problems.append("memory dir escapes project root")
        ok = False
    print(json.dumps({"ok": ok, "problems": problems, "memory_dir": str(store.dir)}, indent=2))
    return 0 if ok else 1


def cmd_remember(root: Path, args: argparse.Namespace) -> int:
    store = MemoryStore(root)
    store.ensure()
    kind = args.kind
    if kind == "decision":
        d = Decision(
            id=new_id("dec"),
            description=redact_text(args.text),
            reason=redact_text(args.reason or ""),
            author=args.author or "developer",
            source="command",
            project_id=store.project_id(),
            scope=args.scope or "project",
            scope_path=args.scope_path or "",
            confidence="high",
            kind="explicit",
            evidence="cli remember",
            fingerprint=content_fingerprint(args.text),
        )
        upsert_extracted(store, {"decisions": [d], "rules": [], "failures": []})
        print(json.dumps({"stored": d.to_dict()}, indent=2))
    elif kind == "rule":
        expiration = None
        if args.expire_file_exists:
            expiration = {"type": "file_exists", "path": args.expire_file_exists}
        r = Rule(
            id=new_id("rule"),
            instruction=redact_text(args.text),
            reason=redact_text(args.reason or ""),
            category=args.category or "permanent",
            scope=args.scope or "project",
            scope_path=args.scope_path or "",
            enforcement=args.enforcement or "remind",
            path_deny_substrings=(args.path_deny or "").split(",") if args.path_deny else [],
            bash_deny_substrings=(args.bash_deny or "").split(",") if args.bash_deny else [],
            tool_match=(args.tools or "Write,Edit").split(",") if args.enforcement == "block" else [],
            expiration=expiration,
            fingerprint=content_fingerprint(args.text),
            evidence=["cli remember"],
        )
        # Clean empty path entries
        r.path_deny_substrings = [p for p in r.path_deny_substrings if p]
        r.bash_deny_substrings = [p for p in r.bash_deny_substrings if p]
        upsert_extracted(store, {"decisions": [], "rules": [r], "failures": []})
        print(json.dumps({"stored": r.to_dict()}, indent=2))
    elif kind == "failure":
        f = Failure(
            id=new_id("fail"),
            what_failed=redact_text(args.text),
            why=redact_text(args.reason or ""),
            fix=redact_text(args.fix or ""),
            verified=bool(args.fix),
            fingerprint=content_fingerprint(args.text + "|" + (args.fix or "")),
        )
        upsert_extracted(store, {"decisions": [], "rules": [], "failures": [f]})
        print(json.dumps({"stored": f.to_dict()}, indent=2))
    else:
        print(json.dumps({"error": "kind must be decision|rule|failure"}))
        return 2
    update_claude_md_pointer(store)
    return 0


def cmd_context(root: Path, cwd: str) -> int:
    store = MemoryStore(root)
    store.ensure()
    print(relevant_memory(store, Path(cwd or root)))
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="nsit", description="Never Say It Twice memory engine")
    p.add_argument("--root", default="", help="Project root (default: auto-detect)")
    sub = p.add_subparsers(dest="cmd", required=True)

    for name in (
        "session-start",
        "user-prompt",
        "pre-tool",
        "post-tool",
        "post-tool-failure",
        "pre-compact",
        "stop",
    ):
        sub.add_parser(name)

    sub.add_parser("status")
    show = sub.add_parser("show")
    show.add_argument("--kind", default="all", choices=["all", "decisions", "rules", "failures"])
    why = sub.add_parser("why")
    why.add_argument("id")
    sub.add_parser("audit")
    forget = sub.add_parser("forget")
    forget.add_argument("id")
    sub.add_parser("verify")
    ctx = sub.add_parser("context")
    ctx.add_argument("--cwd", default="")

    rem = sub.add_parser("remember")
    rem.add_argument("kind", choices=["decision", "rule", "failure"])
    rem.add_argument("--text", required=True)
    rem.add_argument("--reason", default="")
    rem.add_argument("--author", default="developer")
    rem.add_argument("--scope", default="project")
    rem.add_argument("--scope-path", default="")
    rem.add_argument("--category", default="permanent")
    rem.add_argument("--enforcement", default="remind", choices=["remind", "block"])
    rem.add_argument("--path-deny", default="")
    rem.add_argument("--bash-deny", default="")
    rem.add_argument("--tools", default="Write,Edit")
    rem.add_argument("--expire-file-exists", default="")
    rem.add_argument("--fix", default="")
    return p


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    root = Path(args.root).resolve() if args.root else find_project_root()

    hook_cmds = {
        "session-start": handle_session_start,
        "user-prompt": handle_user_prompt,
        "pre-tool": handle_pre_tool,
        "post-tool": handle_post_tool,
        "post-tool-failure": handle_post_tool_failure,
        "pre-compact": handle_pre_compact,
        "stop": handle_stop,
    }
    if args.cmd in hook_cmds:
        payload = read_stdin_json()
        if not payload.get("cwd"):
            payload["cwd"] = str(root)
        try:
            hook_cmds[args.cmd](payload)
        except Exception as exc:  # fail open for non-enforcement hooks
            if args.cmd == "pre-tool":
                # Fail closed only for parse errors on enforce? Prefer fail open with message
                emit(
                    {
                        "hookSpecificOutput": {
                            "hookEventName": "PreToolUse",
                            "permissionDecision": "allow",
                            "additionalContext": f"[nsit] enforcement error (allowed): {exc}",
                        }
                    }
                )
            else:
                print(f"[nsit] hook error: {exc}", file=sys.stderr)
        return 0

    if args.cmd == "status":
        return cmd_status(root)
    if args.cmd == "show":
        return cmd_show(root, args.kind)
    if args.cmd == "why":
        return cmd_why(root, args.id)
    if args.cmd == "audit":
        return cmd_audit(root)
    if args.cmd == "forget":
        return cmd_forget(root, args.id)
    if args.cmd == "verify":
        return cmd_verify(root)
    if args.cmd == "context":
        return cmd_context(root, args.cwd)
    if args.cmd == "remember":
        return cmd_remember(root, args)
    return 2


if __name__ == "__main__":
    sys.exit(main())
