"""The read-only hook resolves the real, versioned maps in this checkout."""

from __future__ import annotations

import io
import json
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from auto_route import context
from vault_router import main

VAULT = Path(__file__).resolve().parents[3]


class AutoRoutingTest(unittest.TestCase):
    def test_extended_cli_routes_include_the_required_notes(self) -> None:
        for name, signal, note in [
            ("bash", "Code review", "10 Core/Bash Design and Safety.md"),
            (
                "hyperdrive",
                "Deployment or live Hyperdrive testing",
                "30 Playbooks/Delivery and Acceptance.md",
            ),
        ]:
            with self.subTest(name=name):
                output = io.StringIO()
                with redirect_stdout(output):
                    status = main(
                        (
                            "route",
                            "--vault",
                            str(VAULT),
                            "--map",
                            name,
                            "--signal",
                            signal,
                        )
                    )
                self.assertEqual(status, 0)
                self.assertIn(
                    note,
                    [row["path"] for row in json.loads(output.getvalue())["sources"]],
                )

    def test_python_fix_retrieves_test_and_signature_rules(self) -> None:
        result = context(
            VAULT,
            "Fix FastAPI exception handling and add pytest fixtures for secret_marker",
        )
        for expected in (
            "Workflow and Quality Gates",
            "Before starting codebase work",
            "RED test-only",
            "FastAPI Guidelines",
            "Type every argument and return value",
            "Test Quality Rubric",
            "except BaseException",
        ):
            self.assertIn(expected, result)
        for unrelated in (
            "secret_marker",
            "Git and Review.md",
            "Bash Design",
            "OpenTelemetry",
            "Django",
        ):
            self.assertNotIn(unrelated, result)

    def test_cross_service_tracing_selects_only_used_transports(self) -> None:
        result = context(VAULT, "Implement Python NATS tracing in Hyperdrive")
        for expected in (
            "Hyperdrive Context Map",
            "Integration Boundaries",
            "Distributed Tracing",
            "FastStream and NATS boundaries",
            "Tracing Acceptance",
        ):
            self.assertIn(expected, result)
        self.assertNotIn("SQLAlchemy", result)

    def test_bash_workflow_and_delivery(self) -> None:
        result = context(VAULT, "Fix release.sh and create a pull request")
        for expected in (
            "Bash Design and Safety",
            "Bash Testing Strategy",
            "ShellCheck",
            "Merge-request descriptions",
            "Git and Review",
            "human",
        ):
            self.assertIn(expected, result)
        self.assertNotIn("Python Guidelines", result)

    def test_unknown_language_does_not_assume_python(self) -> None:
        for task in ("Fix HYPERDRIVE-144", "Implement NATS tracing for Hyperdrive"):
            with self.subTest(task=task):
                result = context(VAULT, task)
                self.assertIn("Hyperdrive Context Map", result)
                self.assertIn("Before starting codebase work", result)
                self.assertNotIn("Python Guidelines", result)
        self.assertIn(
            "Distributed Tracing",
            context(VAULT, "Implement NATS tracing for Hyperdrive"),
        )

    def test_codex_retro_targets_the_source_section(self) -> None:
        result = context(VAULT, "Codex retrospective")
        self.assertIn("Codex Context Continuity.md #Retrospective", result)
        self.assertNotIn("Python Guidelines", result)

    def test_handoff_and_rollout(self) -> None:
        result = context(VAULT, "Prepare a handoff for the Hyperdrive deployment")
        self.assertIn("Delivery and Acceptance", result)
        self.assertIn("Compact handoff", result)
        self.assertNotIn("Bash Guidelines", result)

    def test_non_code_prompt_skips_vault_access(self) -> None:
        self.assertEqual(context(VAULT / "missing", "Help me plan my next holiday"), "")

    def test_large_prompts_stay_bounded_and_repeatable(self) -> None:
        prompt = (
            "Review Hyperdrive logging and tracing in FastAPI, NATS and SQLAlchemy, create a PR, update bash tests and prepare a Codex handoff. "
            * 30
        )
        result = context(VAULT, prompt)
        self.assertTrue(result)
        self.assertLessEqual(len(result), 5600)
        self.assertEqual(result, context(VAULT, prompt))
