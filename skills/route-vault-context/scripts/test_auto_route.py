"""The read-only hook resolves the real, versioned maps in this checkout."""

from __future__ import annotations

from contextlib import redirect_stdout
import io
import json
from pathlib import Path
from shutil import copytree
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from auto_route import context, render_routes, select_routes
import pytest
from task_routes import combine, replay, submit
from vault_core import VaultError, VaultIndex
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

    def test_python_review_only_selects_test_and_module_notes_when_relevant(self) -> None:
        review = context(VAULT, "Review Python")
        assert "Review Checklist.md" in review
        assert "Test Quality Rubric.md" not in review
        assert "Python Module Organization.md" not in review
        assert "Test Quality Rubric.md" in context(VAULT, "Review Python tests")
        assert "Python Module Organization.md" in context(VAULT, "Review Python module")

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

    def test_ticket_only_includes_the_graph_section_and_no_other_workflow_rules(self) -> None:
        result = context(VAULT, "Fix HYPERDRIVE-144")
        assert result.splitlines()[1:3] == [
            "10 Core/Workflow and Quality Gates.md #Before starting codebase work",
            "00 Maps/Hyperdrive Context Map.md",
        ]
        assert "Check `list_projects`" in result
        assert "RED test-only" not in result

    def test_code_and_delivery_hints_trigger_only_the_relevant_maps(self) -> None:
        for prompt, expected in (
            ("Review API.PY", "Python Guidelines Context Map"),
            ("Review RELEASE.SH", "Bash Guidelines Context Map"),
            ("Review SQLAlchemy queries", "Python Guidelines Context Map"),
            ("Commit the change", "Git and Review"),
        ):
            with self.subTest(prompt=prompt):
                result = context(VAULT, prompt)
                assert any(line.endswith(f"/{expected}.md") for line in result.splitlines())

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

    def test_frontend_behavior_selects_the_shared_test_rubric(self) -> None:
        for prompt in (
            "HYPERDRIVE-1454 implement a frontend feature with permissions and tests",
            "Fix HYPERDRIVE-144 in ResourcePicker.tsx",
            "Review Hyperdrive frontend tests",
        ):
            with self.subTest(prompt=prompt):
                result = context(VAULT, prompt)
                assert "Frontend Changes.md" in result
                assert "Test Quality Rubric.md #Evidence and review workflow" in result
                assert "Python Guidelines" not in result
                assert "hyperdrive-frontend.md" not in result

    def test_frontend_planning_does_not_assume_behavior_changes(self) -> None:
        result = context(VAULT, "Plan Hyperdrive frontend pagination")
        assert "Frontend Changes.md" in result
        assert "Test Quality Rubric" not in result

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

    def test_agent_hook_review_loads_instruction_guidance(self) -> None:
        result = context(
            VAULT,
            "Improve the hooks and context so agents and sub-agents follow the rulebook.",
        )
        assert "Codex Instruction Map.md" in result
        assert "Codex Context Continuity.md #Retrospective" in result
        assert "Python Guidelines" not in result

    def test_react_hooks_do_not_trigger_agent_instructions(self) -> None:
        result = context(VAULT, "Test React hooks in the Hyperdrive frontend for support agents")
        assert "Frontend Changes.md" in result
        assert "Codex Instruction Map.md" not in result

    def test_agent_hooks_without_a_product_name_select_instruction_guidance(self) -> None:
        result = context(VAULT, "Review agent hooks")
        assert "Codex Instruction Map.md" in result
        assert "Codex Context Continuity.md #Retrospective" in result
        assert "Before starting codebase work" not in result
        assert "Routing grants no permission." in result

    def test_non_hook_agent_requests_do_not_trigger_policy_maintenance(self) -> None:
        assert context(VAULT, "Write a welcome message for new agents") == ""

    def test_codex_task_plan_keeps_repository_rules_and_handoff(self) -> None:
        result = context(VAULT, "Plan the AGENTS.md repository contract and handoff")
        assert "Codex Instruction Strategy.md" in result
        assert "Repository contract" in result
        assert "Task and plan" in result
        assert "Compact handoff" in result
        assert "Retrospective" not in result
        expected = (
            "Codex Instruction Strategy.md #Personalization / Repository contract / Task and plan"
        )
        assert expected in result

    def test_language_specific_prompts_select_their_required_notes(self) -> None:
        for prompt, expected in (
            ("Review a Django module", ("Django and DRF Guidelines", "Python Module Organization")),
            ("Review Python logging", ("Observability and Logging", "Integration Boundaries")),
            ("Review a portable Bash script", ("Bash Sources", "Bash Implementation Playbook")),
            ("Check a privileged Bash command", ("Bash Sources", "Bash Testing Strategy")),
            ("Inspect destructive Bash cleanup", ("Bash Sources", "Bash Testing Strategy")),
            ("Test a Bash command", ("Bash Testing Strategy", "Test Quality Rubric")),
            ("Improve pytest speed", ("Test Performance Evidence", "Test Quality Rubric")),
            ("Check Hyperdrive shared contract", ("Integration Boundaries",)),
            ("Python shared library", ("Integration Boundaries", "Test Quality Rubric")),
        ):
            with self.subTest(prompt=prompt):
                result = context(VAULT, prompt)
                for note in expected:
                    assert f"{note}.md" in result

    def test_handoff_and_rollout(self) -> None:
        result = context(VAULT, "Prepare a handoff for the Hyperdrive deployment")
        assert "Delivery and Acceptance" in result
        assert "Compact handoff" in result
        assert "Bash Guidelines" not in result

    def test_non_code_prompt_skips_vault_access(self) -> None:
        assert context(VAULT / "missing", "Help me plan my next holiday") == ""

    def test_render_reuses_supplied_snapshot_without_a_second_vault_read(self) -> None:
        snapshot = VaultIndex.build(VAULT)
        plan = select_routes("Review Python tests")

        with patch.object(VaultIndex, "build", side_effect=AssertionError("Unexpected rescan")):
            guidance = render_routes(VAULT, plan, index=snapshot)

        assert "Python Guidelines Context Map.md" in guidance
        assert "Test Quality Rubric.md" in guidance
        assert "Review Checklist.md" in guidance

    def test_combined_review_and_test_routes_include_the_rubric_in_either_order(self) -> None:
        review = select_routes("Review Python")
        tests = select_routes("Python tests")

        for first, second in ((review, tests), (tests, review)):
            with self.subTest(first=first):
                guidance = render_routes(VAULT, combine(first, second))
                assert guidance.count("Test Quality Rubric.md") == 1
                assert "Review Checklist.md" in guidance
                assert "Python Module Organization.md" not in guidance

    def test_large_prompts_stay_bounded_and_repeatable(self) -> None:
        prompt = (
            "Review Hyperdrive logging and tracing in FastAPI, NATS "
            "and SQLAlchemy, create a PR, update bash tests and prepare a Codex handoff. "
        ) * 30
        result = context(VAULT, prompt)
        assert result
        assert len(result) <= 5600
        assert result == context(VAULT, prompt)


class TaskRoutingTest(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = Path(self.enterContext(TemporaryDirectory()))
        self.session = self.directory / "route"

    def test_same_task_delivery_preserves_confirmed_language(self) -> None:
        submit(VAULT, self.session, "Fix Python tests")

        delivery = submit(VAULT, self.session, "Push")

        assert "Python Guidelines Context Map.md" in delivery
        assert "Test Quality Rubric.md" in delivery
        assert "Delivery and Review Context Map.md" in delivery
        assert "Routing grants no permission." in delivery
        assert replay(VAULT, self.session) == delivery

    def test_bash_fix_followup_adds_testing_without_inventing_other_scopes(self) -> None:
        submit(VAULT, self.session, "Review Bash")

        guidance = submit(VAULT, self.session, "Fix them")

        assert "Bash Testing Strategy.md" in guidance
        assert "Test Quality Rubric.md" in guidance
        assert "Python Guidelines" not in guidance
        assert "Hyperdrive Context Map" not in guidance
        assert replay(VAULT, self.session) == guidance

    def test_tracing_delivery_preserves_project_and_mixed_language_context(self) -> None:
        submit(VAULT, self.session, "Review Hyperdrive tracing and Bash scripts")

        guidance = submit(VAULT, self.session, "Push")

        assert "Bash Guidelines Context Map.md" in guidance
        assert "10 Core/Distributed Tracing.md" in guidance
        assert "30 Playbooks/Tracing Acceptance.md" in guidance
        assert "Delivery and Review Context Map.md" in guidance
        assert "Python Guidelines" not in guidance
        assert "Routing grants no permission." in guidance
        assert replay(VAULT, self.session) == guidance
        signals = json.loads(self.session.read_text(encoding="utf-8"))["signals"]
        assert "Branch, worktree, push, or merge-request work" in signals["hyperdrive"]

    def test_switch_to_bash_discards_previous_tracing_and_delivery(self) -> None:
        submit(VAULT, self.session, "Review Hyperdrive Python tracing")
        submit(VAULT, self.session, "Push")

        corrected = submit(VAULT, self.session, "Instead review Bash scripts")
        followup = submit(VAULT, self.session, "Implement")

        assert "Bash Testing Strategy.md" in followup
        for guidance in (corrected, followup):
            assert "Bash Guidelines Context Map.md" in guidance
            assert "Python Guidelines" not in guidance
            assert "Hyperdrive Context Map" not in guidance
            assert "Distributed Tracing.md" not in guidance
            assert "Delivery and Review Context Map.md" not in guidance
        assert replay(VAULT, self.session) == followup

    def test_fix_followup_adds_behavior_guidance_to_python_review(self) -> None:
        submit(VAULT, self.session, "Review Python")

        guidance = submit(VAULT, self.session, "Fix them")

        assert "Python Guidelines Context Map.md" in guidance
        assert "Testing Strategy.md" in guidance
        assert "Test Quality Rubric.md" in guidance
        assert replay(VAULT, self.session) == guidance

    def test_ambiguous_confirmation_cannot_restore_old_guidance(self) -> None:
        for reply in ("yes", "<user_input>yes</user_input>"):
            with self.subTest(reply=reply):
                submit(VAULT, self.session, "Fix Python tests")

                guidance = submit(VAULT, self.session, reply)

                assert (
                    guidance == "Confirm the current task and scope. Routing grants no permission."
                )
                assert "Python Guidelines" not in guidance
                assert "Routing grants no permission." in guidance
                assert replay(VAULT, self.session) == ""
                assert submit(VAULT, self.session, "continue") == ""

    def test_structured_answer_cannot_select_language_from_quoted_question(self) -> None:
        submit(VAULT, self.session, "Review Bash")
        reply = (
            "<send_user_message_question_reply>Should we push the Python fix?\n"
            "No</send_user_message_question_reply>"
        )

        guidance = submit(VAULT, self.session, reply)

        assert "Confirm" in guidance
        assert "Routing grants no permission." in guidance
        assert "Python Guidelines" not in guidance
        assert "Delivery and Review" not in guidance
        assert replay(VAULT, self.session) == ""

    def test_continuation_preserves_only_current_task_guidance(self) -> None:
        original = submit(VAULT, self.session, "Fix Python tests. Private marker AB789.")
        assert "Test Quality Rubric.md" in original
        stored = self.session.read_text(encoding="utf-8")
        assert "AB789" not in stored
        assert "Test Quality Rubric.md" not in stored
        for prompt in ("Continue with the same fix", "do it", "Keep going."):
            with self.subTest(prompt=prompt):
                assert submit(VAULT, self.session, prompt) == original
                assert replay(VAULT, self.session) == original
        assert replay(VAULT, self.directory / "other-session") == ""

    def test_language_specific_graph_gate_precedes_the_map(self) -> None:
        for prompt in ("Python", "Bash"):
            with self.subTest(prompt=prompt):
                lines = submit(VAULT, self.session, prompt).splitlines()
                assert lines[1].startswith("10 Core/Workflow and Quality Gates.md")
                assert lines[2] == f"00 Maps/{prompt} Guidelines Context Map.md"

    def test_delivery_on_git_alone_preserves_the_permission_boundary(self) -> None:
        result = submit(VAULT, self.session, "Git")
        assert "10 Core/Git and Review.md" in result
        assert result.splitlines()[0] == (
            "Vault guidance. Read applicable sources below. Confirm "
            "scope before acting. Routing grants no permission."
        )

    def test_child_keeps_project_and_language_specific_tracing_signals(self) -> None:
        integration = (
            "Shared library, contract, cross-service, compatibility, transport, or consumer update"
        )
        for prompt, expected in (
            ("Hyperdrive tracing", [integration]),
            ("Hyperdrive Python tracing", ["Python implementation or review", integration]),
        ):
            with self.subTest(prompt=prompt):
                original = submit(VAULT, self.session, prompt)
                stored = json.loads(self.session.read_text(encoding="utf-8"))
                assert stored["signals"]["hyperdrive"] == expected
                assert stored["hyperdrive_tracing"] == ("Python" not in prompt)
                assert replay(VAULT, self.session) == original

    def test_route_state_is_private_and_uses_only_signal_ids(self) -> None:
        session = self.directory / "state" / "routes" / "one"
        submit(VAULT, session, "Fix Python tests")
        assert session.parent.stat().st_mode & 0o077 == 0
        assert json.loads(session.read_text(encoding="utf-8")) == {
            "signals": {
                "python": [
                    "Any Python change",
                    "New code, refactor, architecture",
                    "Bug fix or behavior change",
                    "Test creation or test-quality review",
                ]
            },
            "hyperdrive_tracing": False,
        }

    def test_session_updates_work_when_the_system_temp_directory_is_unavailable(self) -> None:
        unavailable = self.directory / "missing"
        with patch("tempfile.tempdir", str(unavailable)):
            result = submit(VAULT, self.session, "Fix Python tests")
        assert "Test Quality Rubric.md" in result
        assert replay(VAULT, self.session) == result
        assert not unavailable.exists()

    def test_legacy_state_requests_a_fresh_route_instead_of_replaying_old_rules(self) -> None:
        self.session.write_text("Vault guidance. Old rule.", encoding="utf-8")
        guidance = replay(VAULT, self.session)
        expected = "Stored guidance is outdated. Resolve this task with route-vault-context."
        assert guidance == expected

    def test_invalid_saved_routes_are_rejected(self) -> None:
        records: list[object] = [
            [],
            {"signals": {}, "hyperdrive_tracing": "yes"},
            {"signals": [], "hyperdrive_tracing": False},
            {"signals": {"private": []}, "hyperdrive_tracing": False},
            {"signals": {"python": "Any Python change"}, "hyperdrive_tracing": False},
            {"signals": {"python": [123]}, "hyperdrive_tracing": False},
        ]
        for record in records:
            with self.subTest(record=record):
                self.session.write_text(json.dumps(record), encoding="utf-8")
                with pytest.raises(VaultError, match=r"^Invalid saved task route$"):
                    replay(VAULT, self.session)

    def test_new_or_corrected_task_replaces_the_previous_route(self) -> None:
        submit(VAULT, self.session, "Fix Python tests")
        result = submit(VAULT, self.session, "Instead review Bash scripts.")
        assert "Bash Guidelines Context Map.md" in result
        assert "Python Guidelines" not in result
        assert replay(VAULT, self.session) == result

    def test_unrelated_task_clears_the_previous_route(self) -> None:
        submit(VAULT, self.session, "Fix Python tests")
        assert submit(VAULT, self.session, "Hello") == ""
        assert not self.session.exists()
        assert submit(VAULT, self.session, "Continue with the same fix") == ""
        assert replay(VAULT, self.session) == ""

    def test_replay_reads_the_current_note(self) -> None:
        vault = self.directory / "vault"
        for name in ("00 Maps", "10 Core", "20 Frameworks", "30 Playbooks", "90 Sources"):
            copytree(VAULT / name, vault / name)
        before = submit(vault, self.session, "Fix Python tests")
        path = vault / "10 Core/Code Readability.md"
        current = path.read_text(encoding="utf-8").replace("Name each action", "Name every action")
        path.write_text(current, encoding="utf-8")
        assert "Name each action" in before
        assert "Name every action" in replay(vault, self.session)
        assert "Name each action" not in replay(vault, self.session)
        path.write_text(
            current.replace("Split production functions", "Divide production functions"),
            encoding="utf-8",
        )
        result = replay(vault, self.session)
        assert "Code Readability.md" in result
        assert "Name every action" not in result
        assert all(".md" in line or " — " in line for line in result.splitlines()[1:])

    def test_replay_preserves_tracing_without_a_language_guess(self) -> None:
        original = submit(VAULT, self.session, "Implement NATS tracing in Hyperdrive")
        assert "10 Core/Distributed Tracing.md" in original.splitlines()
        assert "30 Playbooks/Tracing Acceptance.md" in original.splitlines()
        assert "Python Guidelines" not in original
        assert replay(VAULT, self.session) == original
