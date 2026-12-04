#!/usr/bin/env python3
"""Automated tests for the six Never Say It Twice scoring criteria."""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lib"))

import nsit  # noqa: E402


class TmpProject(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="nsit-test-"))
        (self.tmp / ".git").mkdir()
        (self.tmp / "frontend").mkdir()
        (self.tmp / "backend").mkdir()
        (self.tmp / "legacy" / "checkout").mkdir(parents=True)
        self.store = nsit.MemoryStore(self.tmp)
        self.store.ensure()

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)


class TestCriterion1Remember(TmpProject):
    def test_decision_persists_with_reason(self) -> None:
        d = nsit.Decision(
            id=nsit.new_id("dec"),
            description="Use Redis for caching on this endpoint",
            reason="PostgreSQL queries are too expensive for this endpoint",
            author="developer",
            source="conversation",
            project_id=self.store.project_id(),
            fingerprint=nsit.content_fingerprint("Use Redis for caching on this endpoint"),
        )
        nsit.upsert_extracted(self.store, {"decisions": [d], "rules": [], "failures": []})

        # Simulate new session: new store object, same disk
        store2 = nsit.MemoryStore(self.tmp)
        ctx = nsit.relevant_memory(store2, self.tmp)
        self.assertIn("Redis", ctx)
        self.assertIn("PostgreSQL queries are too expensive", ctx)
        self.assertIn("developer", ctx)

    def test_extract_from_natural_language(self) -> None:
        prompt = (
            "We decided to use Redis for caching because PostgreSQL queries "
            "are too expensive for this endpoint."
        )
        extracted = nsit.extract_from_prompt(prompt, self.store.project_id())
        self.assertTrue(extracted["decisions"])
        d = extracted["decisions"][0]
        self.assertIn("Redis", d.description)
        self.assertIn("expensive", d.reason.lower())


class TestCriterion2Expiration(TmpProject):
    def test_rule_expires_when_file_exists(self) -> None:
        marker = ".nsit/markers/migration-merged"
        r = nsit.Rule(
            id=nsit.new_id("rule"),
            instruction="Do not modify legacy/checkout until migration is merged",
            reason="migration in progress",
            category="conditional",
            enforcement="block",
            path_deny_substrings=["legacy/checkout"],
            tool_match=["Write", "Edit"],
            expiration={"type": "file_exists", "path": marker},
            fingerprint=nsit.content_fingerprint("Do not modify legacy/checkout"),
        )
        nsit.upsert_extracted(self.store, {"decisions": [], "rules": [r], "failures": []})

        status, _ = nsit.evaluate_expiration(r, self.tmp)
        self.assertEqual(status, "active")

        marker_path = self.tmp / marker
        marker_path.parent.mkdir(parents=True, exist_ok=True)
        marker_path.write_text("merged\n", encoding="utf-8")

        nsit.refresh_rule_statuses(self.store)
        rules = self.store.load_rules()
        self.assertEqual(rules[0].status, "expired")


class TestCriterion3Scope(TmpProject):
    def test_directory_scope_filters(self) -> None:
        front = nsit.Rule(
            id=nsit.new_id("rule"),
            instruction="Use Vitest for frontend tests",
            scope="directory",
            scope_path="frontend",
            fingerprint=nsit.content_fingerprint("Use Vitest for frontend tests"),
        )
        back = nsit.Rule(
            id=nsit.new_id("rule"),
            instruction="Use pytest for backend tests",
            scope="directory",
            scope_path="backend",
            fingerprint=nsit.content_fingerprint("Use pytest for backend tests"),
        )
        nsit.upsert_extracted(self.store, {"decisions": [], "rules": [front, back], "failures": []})

        ctx_front = nsit.relevant_memory(self.store, self.tmp / "frontend")
        ctx_back = nsit.relevant_memory(self.store, self.tmp / "backend")
        self.assertIn("Vitest", ctx_front)
        self.assertNotIn("pytest", ctx_front)
        self.assertIn("pytest", ctx_back)
        self.assertNotIn("Vitest", ctx_back)


class TestCriterion4Failures(TmpProject):
    def test_failure_and_fix_reuse(self) -> None:
        f = nsit.Failure(
            id=nsit.new_id("fail"),
            what_failed="npm test",
            why="repository requires pnpm",
            fix="pnpm test",
            verified=True,
            fingerprint=nsit.content_fingerprint("npm test|pnpm test"),
        )
        nsit.upsert_extracted(self.store, {"decisions": [], "rules": [], "failures": [f]})
        ctx = nsit.relevant_memory(self.store, self.tmp)
        self.assertIn("pnpm test", ctx)
        self.assertIn("npm test", ctx)

    def test_post_tool_failure_records(self) -> None:
        payload = {
            "cwd": str(self.tmp),
            "tool_name": "Bash",
            "tool_input": {"command": "npm test"},
            "error": "This project uses pnpm; npm test is unsupported",
        }
        fid = nsit.record_tool_failure(self.store, payload)
        self.assertIsNotNone(fid)
        fails = self.store.load_failures()
        self.assertTrue(any("pnpm" in (x.fix or "").lower() or "pnpm" in x.why.lower() for x in fails))


class TestCriterion5Consolidate(TmpProject):
    def test_duplicates_and_conflicts(self) -> None:
        a = nsit.Rule(
            id=nsit.new_id("rule"),
            instruction="Use Vitest for frontend tests",
            fingerprint=nsit.content_fingerprint("Use Vitest for frontend tests"),
        )
        dup = nsit.Rule(
            id=nsit.new_id("rule"),
            instruction="Use Vitest for frontend tests",
            fingerprint=nsit.content_fingerprint("Use Vitest for frontend tests"),
        )
        conflict = nsit.Rule(
            id=nsit.new_id("rule"),
            instruction="Do not use Vitest for frontend tests",
            fingerprint=nsit.content_fingerprint("Do not use Vitest for frontend tests"),
        )
        with self.store.with_lock():
            self.store.save_rules([a, dup, conflict])
        report = nsit.consolidate(self.store)
        self.assertGreaterEqual(report["duplicates_merged"], 1)
        statuses = {r.id: r.status for r in self.store.load_rules()}
        # One of the conflicting pair should be review or superseded
        self.assertTrue(any(s in ("review", "superseded") for s in statuses.values()))


class TestCriterion6Enforcement(TmpProject):
    def test_blocks_prohibited_write(self) -> None:
        r = nsit.Rule(
            id=nsit.new_id("rule"),
            instruction="Do not modify legacy/checkout until migration is merged",
            reason="migration in progress",
            enforcement="block",
            path_deny_substrings=["legacy/checkout"],
            tool_match=["Write", "Edit"],
            fingerprint=nsit.content_fingerprint("Do not modify legacy/checkout"),
        )
        nsit.upsert_extracted(self.store, {"decisions": [], "rules": [r], "failures": []})

        deny = nsit.enforce_pre_tool(
            self.store,
            {
                "cwd": str(self.tmp),
                "tool_name": "Write",
                "tool_input": {"file_path": str(self.tmp / "legacy/checkout/cart.py"), "content": "x"},
            },
        )
        self.assertEqual(
            deny.get("hookSpecificOutput", {}).get("permissionDecision"),
            "deny",
        )

        allow = nsit.enforce_pre_tool(
            self.store,
            {
                "cwd": str(self.tmp),
                "tool_name": "Write",
                "tool_input": {"file_path": str(self.tmp / "backend/app.py"), "content": "x"},
            },
        )
        # empty or allow — must not deny
        decision = allow.get("hookSpecificOutput", {}).get("permissionDecision")
        self.assertNotEqual(decision, "deny")


class TestSecurity(TmpProject):
    def test_secret_redaction(self) -> None:
        # Build lookalike values at runtime so the source file never matches ./check secret regexes.
        fake_key = "sk-" + "ant-" + ("a" * 24)
        fake_mail = "user" + "@" + "example.com"
        text = f"token {fake_key} and {fake_mail}"
        red = nsit.redact_text(text)
        self.assertNotIn(fake_key, red)
        self.assertIn("[REDACTED:", red)
        self.assertNotIn(fake_mail, red)

    def test_path_escape_rejected(self) -> None:
        outside = nsit.safe_resolve_under(self.tmp, "/tmp/evil")
        self.assertIsNone(outside)
        inside = nsit.safe_resolve_under(self.tmp, "backend/app.py")
        self.assertIsNotNone(inside)

    def test_verify_ok(self) -> None:
        # Simulate CLI verify
        self.assertTrue(self.store.meta_path.exists())


class TestHooksSmoke(TmpProject):
    def test_session_start_emits_context(self) -> None:
        d = nsit.Decision(
            id=nsit.new_id("dec"),
            description="Prefer PostgreSQL for transactional data",
            reason="need relational consistency",
            fingerprint=nsit.content_fingerprint("Prefer PostgreSQL for transactional data"),
            project_id=self.store.project_id(),
        )
        nsit.upsert_extracted(self.store, {"decisions": [d], "rules": [], "failures": []})
        # Capture stdout
        import io
        from contextlib import redirect_stdout

        buf = io.StringIO()
        with redirect_stdout(buf):
            nsit.handle_session_start({"cwd": str(self.tmp)})
        out = json.loads(buf.getvalue())
        ctx = out["hookSpecificOutput"]["additionalContext"]
        self.assertIn("PostgreSQL", ctx)

    def test_stop_hook_does_not_emit_continue_feedback(self) -> None:
        """Regression: Stop must not return additionalContext/decision=block.

        Claude Code continues the turn when Stop returns
        hookSpecificOutput.additionalContext (or decision block / exit 2),
        which re-fires Stop and can loop. Consolidation must still run.
        """
        import io
        from contextlib import redirect_stdout

        fp = nsit.content_fingerprint("Use Vitest for frontend tests")
        with self.store.with_lock():
            self.store.save_rules(
                [
                    nsit.Rule(
                        id=nsit.new_id("rule"),
                        instruction="Use Vitest for frontend tests",
                        fingerprint=fp,
                    ),
                    nsit.Rule(
                        id=nsit.new_id("rule"),
                        instruction="Use Vitest for frontend tests",
                        fingerprint=fp,
                    ),
                ]
            )

        for active in (False, True):
            buf = io.StringIO()
            with redirect_stdout(buf):
                nsit.handle_stop(
                    {
                        "cwd": str(self.tmp),
                        "hook_event_name": "Stop",
                        "stop_hook_active": active,
                    }
                )
            raw = buf.getvalue().strip()
            self.assertEqual(
                raw,
                "",
                msg=f"Stop stdout must be empty to avoid continue loop; got: {raw!r}",
            )
            if raw:
                data = json.loads(raw)
                self.assertNotEqual(data.get("decision"), "block")
                hso = data.get("hookSpecificOutput") or {}
                self.assertFalse(hso.get("additionalContext"))

        statuses = [r.status for r in self.store.load_rules()]
        self.assertIn("superseded", statuses)
        self.assertIn("active", statuses)


if __name__ == "__main__":
    unittest.main(verbosity=2)
