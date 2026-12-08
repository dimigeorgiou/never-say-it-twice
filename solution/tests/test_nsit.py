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

    def test_extract_decided_that_strips_that_and_remember_meta(self) -> None:
        """Regression: 'We decided that … because … Remember this…' must not
        keep leading 'that' or fold the remember-instruction into the reason.
        """
        prompt = (
            "We decided that all Python tests in this project must use the "
            "standard library unittest framework because we want to avoid "
            "adding test dependencies. Remember this decision with its "
            "reason and project scope."
        )
        extracted = nsit.extract_from_prompt(prompt, self.store.project_id())
        self.assertEqual(len(extracted["decisions"]), 1)
        d = extracted["decisions"][0]
        self.assertFalse(
            d.description.lower().startswith("that "),
            msg=f"description should not start with 'that': {d.description!r}",
        )
        self.assertIn("unittest", d.description.lower())
        self.assertIn("this project", d.description.lower())
        self.assertEqual(d.scope, "project")
        self.assertIn("avoid adding test dependencies", d.reason.lower())
        self.assertNotIn("remember", d.reason.lower())
        self.assertNotIn("remember", d.description.lower())
        self.assertNotIn("project scope", d.reason.lower())

    def test_remember_this_colon_body_creates_decision(self) -> None:
        """Remember this: <body> must capture; meta-only remember must not."""
        extracted = nsit.extract_from_prompt(
            "Remember this: use bcrypt for passwords.",
            self.store.project_id(),
        )
        self.assertEqual(len(extracted["decisions"]), 1)
        d = extracted["decisions"][0]
        self.assertIn("bcrypt", d.description.lower())
        self.assertIn("password", d.description.lower())
        self.assertFalse(
            d.description.lower().startswith("remember"),
            msg=f"description should be the body, not the cue: {d.description!r}",
        )
        meta = nsit.extract_from_prompt(
            "Remember this decision with its reason and scope.",
            self.store.project_id(),
        )
        self.assertEqual(meta["decisions"], [])
        self.assertEqual(meta["rules"], [])

    def test_upsert_does_not_duplicate_active_or_archived_equivalent(self) -> None:
        """Same unittest decision must not be re-created when active or archived."""
        prompt = (
            "We decided that all Python tests in this project must use the "
            "standard library unittest framework because we want to avoid "
            "adding test dependencies. Remember this decision with its "
            "reason and project scope."
        )
        # Dirty archived leftover (pre-normalization capture).
        dirty_desc = (
            "that all Python tests in this project must use the standard "
            "library unittest framework"
        )
        dirty_reason = (
            "we want to avoid adding test dependencies. Remember this "
            "decision with its reason and project scope."
        )
        archived = nsit.Decision(
            id="dec_archived_dirty",
            description=dirty_desc,
            reason=dirty_reason,
            status="archived",
            fingerprint=nsit.content_fingerprint(dirty_desc),
            project_id=self.store.project_id(),
        )
        with self.store.with_lock():
            self.store.save_decisions([archived])

        first = nsit.extract_from_prompt(prompt, self.store.project_id())
        c1 = nsit.upsert_extracted(self.store, first)
        # Equivalent to archived after normalization → do not recreate.
        self.assertEqual(c1["decisions"], 0)
        self.assertEqual(len(self.store.load_decisions()), 1)
        self.assertEqual(self.store.load_decisions()[0].status, "archived")

        # Seed a clean active decision; repeat prompt must not duplicate.
        clean = first["decisions"][0]
        clean.id = "dec_clean_active"
        clean.status = "active"
        with self.store.with_lock():
            self.store.save_decisions([archived, clean])
        c2 = nsit.upsert_extracted(
            self.store, nsit.extract_from_prompt(prompt, self.store.project_id())
        )
        self.assertEqual(c2["decisions"], 0)
        actives = [d for d in self.store.load_decisions() if d.status == "active"]
        self.assertEqual(len(actives), 1)
        self.assertEqual(actives[0].id, "dec_clean_active")
        self.assertNotIn("remember", actives[0].reason.lower())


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

    def test_hooks_json_uses_bash_sh_not_run_hook_cmd(self) -> None:
        """SessionStart run-hook.cmd failures come from other plugins (e.g. learn).
        This plugin must only invoke its own bash .sh hooks.
        """
        hooks_path = ROOT / "hooks" / "hooks.json"
        data = json.loads(hooks_path.read_text(encoding="utf-8"))
        commands = []
        for event_hooks in data.get("hooks", {}).values():
            for entry in event_hooks:
                for hook in entry.get("hooks", []):
                    commands.append(hook.get("command", ""))
        self.assertTrue(commands)
        for cmd in commands:
            self.assertNotIn("run-hook.cmd", cmd)
            self.assertIn("CLAUDE_PLUGIN_ROOT", cmd)
            self.assertIn(".sh", cmd)
            self.assertTrue(cmd.strip().startswith("bash "), cmd)


class TestEphemeralCaptureFilter(TmpProject):
    """Temporary session/audit constraints must not become durable memory."""

    def test_ignores_temporary_session_constraints(self) -> None:
        ignored = [
            "Do not edit any files.",
            "Do not modify memory.",
            "Never make changes in this session.",
            "READ-ONLY. Do not edit files, memory, or Git state.",
            "Do not modify application files until the audit is complete.",
            "Wait for approval.",
            "Do not stage, commit, or push.",
        ]
        for prompt in ignored:
            with self.subTest(prompt=prompt):
                extracted = nsit.extract_from_prompt(prompt, self.store.project_id())
                self.assertEqual(extracted["decisions"], [], prompt)
                self.assertEqual(extracted["rules"], [], prompt)

    def test_ignores_say_and_quoted_demo_examples(self) -> None:
        prompts = [
            'Say: "Do not modify legacy/checkout until migration is merged."',
            '"Do not modify legacy/checkout until migration is merged."',
        ]
        for prompt in prompts:
            with self.subTest(prompt=prompt):
                extracted = nsit.extract_from_prompt(prompt, self.store.project_id())
                self.assertEqual(extracted["decisions"], [])
                self.assertEqual(extracted["rules"], [])

    def test_multiline_audit_prompt_does_not_persist_temporary_lines(self) -> None:
        prompt = (
            "READ-ONLY investigation.\n"
            "Do not edit any files.\n"
            "Do not modify memory.\n"
            "Wait for approval.\n"
            "Do not stage, commit, or push.\n"
        )
        extracted = nsit.extract_from_prompt(prompt, self.store.project_id())
        self.assertEqual(extracted["decisions"], [])
        self.assertEqual(extracted["rules"], [])

    def test_multiline_prompt_still_captures_durable_instruction(self) -> None:
        prompt = (
            "READ-ONLY for this audit. Do not edit any files.\n"
            "Do not modify legacy/checkout until migration is merged.\n"
            "Wait for approval before committing.\n"
        )
        extracted = nsit.extract_from_prompt(prompt, self.store.project_id())
        self.assertEqual(extracted["decisions"], [])
        self.assertEqual(len(extracted["rules"]), 1)
        self.assertIn("legacy/checkout", extracted["rules"][0].instruction)
        self.assertIn("migration", extracted["rules"][0].instruction.lower())

    def test_captures_durable_project_instructions(self) -> None:
        cases = [
            (
                "Do not modify legacy/checkout until migration is merged.",
                "rules",
                "legacy/checkout",
            ),
            (
                "From now on, never invent hope stories.",
                "decisions",
                "Never",
            ),
            (
                "We decided to use unittest because we want to avoid test dependencies.",
                "decisions",
                "unittest",
            ),
            (
                "Use pnpm test instead of npm test.",
                "failures",
                "pnpm test",
            ),
        ]
        for prompt, kind, needle in cases:
            with self.subTest(prompt=prompt):
                extracted = nsit.extract_from_prompt(prompt, self.store.project_id())
                self.assertTrue(extracted[kind], f"expected {kind} from {prompt!r}")
                blob = json.dumps([x.to_dict() for x in extracted[kind]])
                self.assertIn(needle, blob)

    def test_never_polarity_retained_in_decision_and_rule(self) -> None:
        prompt = "Never fabricate a hope-feed story."
        extracted = nsit.extract_from_prompt(prompt, self.store.project_id())
        self.assertEqual(len(extracted["decisions"]), 1)
        self.assertTrue(
            extracted["decisions"][0].description.lower().startswith("never "),
            extracted["decisions"][0].description,
        )
        self.assertIn("fabricate", extracted["decisions"][0].description.lower())
        self.assertEqual(len(extracted["rules"]), 1)
        self.assertTrue(
            extracted["rules"][0].instruction.lower().startswith("never "),
            extracted["rules"][0].instruction,
        )
        # Must not invert into a positive instruction.
        self.assertFalse(
            extracted["decisions"][0].description.lower().startswith("fabricate")
        )

    def test_always_polarity_retained(self) -> None:
        prompt = "Always use unittest for Python tests in this project."
        extracted = nsit.extract_from_prompt(prompt, self.store.project_id())
        self.assertEqual(len(extracted["decisions"]), 1)
        self.assertTrue(
            extracted["decisions"][0].description.lower().startswith("always "),
            extracted["decisions"][0].description,
        )
        self.assertIn("unittest", extracted["decisions"][0].description.lower())
        self.assertEqual(len(extracted["rules"]), 1)
        self.assertTrue(
            extracted["rules"][0].instruction.lower().startswith("always "),
            extracted["rules"][0].instruction,
        )

    def test_code_review_until_remains_durable_block(self) -> None:
        prompt = "Do not modify legacy/checkout until code review is merged."
        extracted = nsit.extract_from_prompt(prompt, self.store.project_id())
        self.assertEqual(extracted["decisions"], [])
        self.assertEqual(len(extracted["rules"]), 1)
        rule = extracted["rules"][0]
        self.assertIn("legacy/checkout", rule.instruction)
        self.assertEqual(rule.enforcement, "block")
        self.assertEqual(rule.category, "conditional")
        self.assertIn("legacy/checkout", rule.path_deny_substrings)
        self.assertEqual(rule.scope, "directory")

    def test_design_review_until_remains_capturable(self) -> None:
        prompt = "Do not modify src/api until the design review lands."
        extracted = nsit.extract_from_prompt(prompt, self.store.project_id())
        self.assertEqual(len(extracted["rules"]), 1)
        rule = extracted["rules"][0]
        self.assertIn("src/api", rule.instruction)
        self.assertEqual(rule.enforcement, "block")
        self.assertIn("src/api", rule.path_deny_substrings)
        self.assertEqual(rule.scope, "directory")

    def test_mixed_line_preserves_decision_ignores_wait_for_approval(self) -> None:
        prompt = (
            "We decided to use Redis for caching because PostgreSQL queries "
            "are too expensive for this endpoint. Wait for approval."
        )
        extracted = nsit.extract_from_prompt(prompt, self.store.project_id())
        self.assertEqual(len(extracted["decisions"]), 1)
        d = extracted["decisions"][0]
        self.assertIn("Redis", d.description)
        self.assertIn("expensive", d.reason.lower())
        self.assertNotIn("approval", d.reason.lower())
        self.assertEqual(extracted["rules"], [])

    def test_mixed_line_preserves_vitest_ignores_generic_edit_ban(self) -> None:
        prompt = "From now on, always use Vitest. Do not edit any files."
        extracted = nsit.extract_from_prompt(prompt, self.store.project_id())
        self.assertEqual(len(extracted["decisions"]), 1)
        self.assertTrue(
            extracted["decisions"][0].description.lower().startswith("always "),
            extracted["decisions"][0].description,
        )
        self.assertIn("vitest", extracted["decisions"][0].description.lower())
        self.assertEqual(len(extracted["rules"]), 1)
        self.assertIn("vitest", extracted["rules"][0].instruction.lower())
        # Temporary generic restriction must not become its own rule.
        self.assertFalse(
            any("edit any files" in r.instruction.lower() for r in extracted["rules"])
        )

    def test_same_line_always_use_and_path_deny_both_stored(self) -> None:
        prompt = (
            "From now on, always use Vitest. "
            "Do not modify legacy/checkout until migration is merged."
        )
        extracted = nsit.extract_from_prompt(prompt, self.store.project_id())
        self.assertEqual(len(extracted["decisions"]), 1)
        self.assertIn("vitest", extracted["decisions"][0].description.lower())
        self.assertTrue(
            extracted["decisions"][0].description.lower().startswith("always ")
        )
        path_rules = [
            r
            for r in extracted["rules"]
            if "legacy/checkout" in r.path_deny_substrings
        ]
        use_rules = [
            r for r in extracted["rules"] if "vitest" in r.instruction.lower()
        ]
        self.assertEqual(len(path_rules), 1)
        self.assertEqual(path_rules[0].enforcement, "block")
        self.assertEqual(path_rules[0].category, "conditional")
        self.assertEqual(path_rules[0].scope, "directory")
        self.assertEqual(len(use_rules), 1)
        self.assertEqual(use_rules[0].enforcement, "remind")

    def test_multiline_two_independent_durable_instructions(self) -> None:
        prompt = (
            "Do not modify legacy/checkout until migration is merged.\n"
            "Never fabricate a hope-feed story.\n"
        )
        extracted = nsit.extract_from_prompt(prompt, self.store.project_id())
        self.assertEqual(len(extracted["decisions"]), 1)
        self.assertTrue(
            extracted["decisions"][0].description.lower().startswith("never ")
        )
        path_rules = [
            r
            for r in extracted["rules"]
            if "legacy/checkout" in r.path_deny_substrings
        ]
        never_rules = [
            r
            for r in extracted["rules"]
            if r.instruction.lower().startswith("never ")
        ]
        self.assertEqual(len(path_rules), 1)
        self.assertEqual(path_rules[0].enforcement, "block")
        self.assertEqual(path_rules[0].category, "conditional")
        self.assertEqual(len(never_rules), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
