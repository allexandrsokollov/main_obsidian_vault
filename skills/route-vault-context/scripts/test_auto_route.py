"""The read-only hook resolves the real, versioned maps in this checkout."""

from __future__ import annotations

from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import unittest

from auto_route import context
from vault_router import main

VAULT = Path(__file__).resolve().parents[3]


class AutoRoutingTest(unittest.TestCase):
    def test_type_checker_prompts_require_the_real_resource_instead_of_a_cast(self) -> None:
        for prompt in ("Resolve mypy errors", "Pyright diagnostics", "Run BasedPyright"):
            with self.subTest(prompt=prompt):
                result = context(VAULT, prompt)
                assert "10 Core/Linting and Type Checking.md" in result
                assert "Do not use `typing.cast`" in result
                assert "function or class requires" in result
        assert "typing.cast" not in context(VAULT, "Review Bash")

    def test_readability_is_part_of_every_python_route(self) -> None:
        for prompt in ("Refactor orders.py", "Review Python", "Add a FastStream subscriber"):
            with self.subTest(prompt=prompt):
                result = context(VAULT, prompt)
                assert result.count("10 Core/Code Readability.md") == 1
                assert "1\u20135 lines of logic" in result
                assert "routine calls" in result
                assert "Name each action" in result
                assert "guard clauses" in result
                assert "raise_if_" in result
        assert "Code Readability.md" not in context(VAULT, "Review Bash")

    def test_extended_cli_routes_include_the_required_notes(self) -> None:
        for name, signal, note in [
            ("bash", "Code review", "10 Core/Bash Design and Safety.md"),
            (
                "hyperdrive",
                "Frontend implementation or review",
                "30 Playbooks/Frontend Changes.md",
            ),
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
                assert status == 0
                assert note in [row["path"] for row in json.loads(output.getvalue())["sources"]]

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
            assert expected in result
        for unrelated in (
            "secret_marker",
            "Git and Review.md",
            "Bash Design",
            "OpenTelemetry",
            "Django",
        ):
            assert unrelated not in result

    def test_framework_tasks_include_provider_guidance_without_tracing(self) -> None:
        for prompt, framework, unrelated in (
            ("Add a FastStream subscriber", "FastStream", "FastAPI"),
            ("Review FastAPI endpoints", "FastAPI", "FastStream"),
        ):
            with self.subTest(prompt=prompt):
                result = context(VAULT, prompt)
                assert f"20 Frameworks/{framework} Guidelines.md" in result
                assert "20 Frameworks/Dependency Injection.md" in result
                assert "Prefer a single `yield`" in result
                assert f"{unrelated} Guidelines.md" not in result
                assert "OpenTelemetry" not in result

    def test_python_provider_tasks_do_not_guess_a_framework(self) -> None:
        for prompt in (
            "Python dependency injection",
            "Add dependency providers to services.py",
            "Review Python generator dependencies",
            "Use a yield dependency in Python",
            "Refactor Depends(get_client) in routes.py",
            "Use Depends(get_session) to inject the session",
            "Python request-scoped sessions",
            "Python message-scoped clients",
            "Review Python subscriber error handling",
            "Centralize RPC exception handling in Python",
        ):
            with self.subTest(prompt=prompt):
                result = context(VAULT, prompt)
                assert "20 Frameworks/Dependency Injection.md" in result
                assert "FastAPI Guidelines.md" not in result
                assert "FastStream Guidelines.md" not in result

    def test_unrelated_prompts_skip_provider_guidance(self) -> None:
        for prompt in (
            "Upgrade Python package dependencies",
            "Python code depends on a file",
            "A makefile uses depends(target)",
            "Python MyDepends(get_session)",
            "Delivery depends (as always) on the courier",
            "Review Python generator performance",
            "Explain dependency injection in Java",
            "Add a newsletter subscriber",
        ):
            with self.subTest(prompt=prompt):
                assert "Dependency Injection.md" not in context(VAULT, prompt)

    def test_combined_framework_prompt_preserves_tracing_and_deduplicates_providers(self) -> None:
        result = context(VAULT, "Review FastAPI and FastStream dependency injection and tracing")
        assert result.count("20 Frameworks/Dependency Injection.md") == 1
        assert "FastAPI Guidelines.md" in result
        assert "FastStream Guidelines.md" in result
        assert "FastAPI ingress and application scope" in result
        assert "FastStream and NATS boundaries" in result

    def test_provider_notes_precede_the_general_review_checklist(self) -> None:
        for prompt, note in (
            ("Review FastStream", "FastStream Guidelines.md"),
            ("Review Python dependency injection", "Dependency Injection.md"),
        ):
            with self.subTest(prompt=prompt):
                result = context(VAULT, prompt)
                assert result.index(note) < result.index("Review Checklist.md")

    def test_cross_service_tracing_selects_only_used_transports(self) -> None:
        result = context(VAULT, "Implement Python NATS tracing in Hyperdrive")
        for expected in (
            "Hyperdrive Context Map",
            "Integration Boundaries",
            "Distributed Tracing",
            "FastStream and NATS boundaries",
            "Tracing Acceptance",
        ):
            assert expected in result
        assert "SQLAlchemy" not in result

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
            assert expected in result
        assert "Python Guidelines" not in result

    def test_new_pull_and_merge_requests_open_ready_for_review(self) -> None:
        for prompt in ("Create a pull request", "Open a merge request"):
            with self.subTest(prompt=prompt):
                result = context(VAULT, prompt)
                assert "Open new pull requests and merge requests ready for review." in result
                assert "Do not use draft mode" in result
                assert "mark an existing draft ready only with user authorization" in result

    def test_unknown_language_does_not_assume_python(self) -> None:
        for task in ("Fix HYPERDRIVE-144", "Implement NATS tracing for Hyperdrive"):
            with self.subTest(task=task):
                result = context(VAULT, task)
                assert "Hyperdrive Context Map" in result
                assert "Before starting codebase work" in result
                assert "Python Guidelines" not in result
        assert "Distributed Tracing" in context(VAULT, "Implement NATS tracing for Hyperdrive")

    def test_frontend_prompts_load_checkout_guidance_without_assuming_python(self) -> None:
        for task in (
            "Plan Hyperdrive frontend pagination",
            "Review the Hyperdrive front end",
            "Fix HYPERDRIVE-144 in ResourcePicker.tsx",
            "Update Hyperdrive InventoryView.jsx",
        ):
            with self.subTest(task=task):
                result = context(VAULT, task)
                assert "30 Playbooks/Frontend Changes.md" in result
                assert "Identify the target checkout" in result
                assert "Before starting codebase work" in result
                assert "Python Guidelines" not in result

    def test_frontend_review_preserves_backend_and_delivery_routes(self) -> None:
        result = context(VAULT, "Review a Hyperdrive front-end and Python PR")
        assert "Frontend Changes.md" in result
        assert "Python Guidelines Context Map" in result
        assert "Git and Review.md" in result
        assert result.index("Frontend Changes.md") < result.index("Git and Review.md")

    def test_frontend_route_requires_both_project_and_frontend_hints(self) -> None:
        for task in (
            "Fix HYPERDRIVE-144",
            "Review Hyperdrive backend pagination in Python",
            "Review a frontend PR for another project",
            "Fix ResourcePicker.tsx",
        ):
            with self.subTest(task=task):
                assert "Frontend Changes.md" not in context(VAULT, task)

    def test_codex_retro_targets_the_source_section(self) -> None:
        result = context(VAULT, "Codex retrospective")
        assert "Codex Context Continuity.md #Retrospective" in result
        assert "Python Guidelines" not in result

    def test_handoff_and_rollout(self) -> None:
        result = context(VAULT, "Prepare a handoff for the Hyperdrive deployment")
        assert "Delivery and Acceptance" in result
        assert "Compact handoff" in result
        assert "Bash Guidelines" not in result

    def test_non_code_prompt_skips_vault_access(self) -> None:
        assert context(VAULT / "missing", "Help me plan my next holiday") == ""

    def test_large_prompts_stay_bounded_and_repeatable(self) -> None:
        prompt = (
            "Review Hyperdrive logging and tracing in FastAPI, NATS "
            "and SQLAlchemy, create a PR, update bash tests and prepare a Codex handoff. "
        ) * 30
        result = context(VAULT, prompt)
        assert result
        assert len(result) <= 5600
        assert result == context(VAULT, prompt)
