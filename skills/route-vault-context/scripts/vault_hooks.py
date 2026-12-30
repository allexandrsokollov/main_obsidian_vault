"""Codex command hooks. Never execute the model's command or import project code."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys

if __name__ == "__main__" and sys.flags.isolated:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from assignments import permitted, validate_spawn
from check_commands import masks_check_failure, shell_segments
from hook_observation import (
    Call,
    Changes,
    concerns_worker,
    finish as finish_call,
    locked,
    observed_issue,
    remember_issue,
    remember_observation,
    review,
    stale_call,
    start,
)
from patch_preview import preview
from policy_catalog import sync
from policy_diff import findings, git
from python_rules import violations
from quality_gates import Verification
from route_guidance import assignment_guidance, guidance, target_guidance
from stop_feedback import Gap, feedback, is_acceptance, remember_request
from task_lifecycle import marker_id
import task_scope
import vault_check
from vault_core import VaultError
from worktree_scope import WorktreeScopeError, linked_checkout

CHECK = Path(__file__).resolve().with_name("vault_check.py")
BEGIN = (
    f"From the checkout root run {shlex.join([sys.executable, '-B', str(CHECK)])} "
    "begin <fix|feature|change> [--suite PATH] once before Python edits. The owner runs "
    "run <red|test|related|suite|format|lint|mypy|basedpyright|mutation> -- <command>. "
    "Fix and feature require test-only RED, report it, then review red --report REF --reason WHY "
    "before implementation. Run the same test, related file, all required gates, and status. "
    "See policies/README.md for Vault-Write assignments, assignments.py join TASK OWNER, "
    "resolving findings and review requirements --scope TEXT --requirement ID=REF "
    "--test-review PATH=REF --reason WHY. Use report <failed|blocked> --reason safely. "
    "Never reset a baseline or disclose secrets."
)
MANDATORY = (
    "QUALITY-001: Follow 10 Core/Workflow and Quality Gates.md#Mandatory acceptance. "
    "Fix failures, rerun all mandatory checks on the final revision, never weaken or hide them. "
    "Never use comments to suppress type-checker or linter diagnostics. "
    "Report PASSED, FAILED or BLOCKED with evidence and gaps."
)
CHECKPOINT = (
    "Before Python edits run vault_check.py begin once per checkout and task. "
    "Fixes and features require test-only RED, report and review before implementation. "
    "Owner verifies all gates and reviews. See policies/README.md for assignment and commands."
)
Response = dict[str, object]


@dataclass(frozen=True, slots=True)
class Hook:
    event: str
    cwd: Path
    scopes: tuple[Path, ...]
    state: Path
    session: Path
    actor: str
    turn: str

    def checkout(self, path: Path) -> Path | None:
        if not any(path.is_relative_to(root) for root in self.scopes):
            return linked_checkout(path, self.scopes)
        for parent in (path, *path.parents):
            if not self.includes(parent):
                break
            if (parent / ".git").exists():
                return parent
        return None

    def includes(self, path: Path) -> bool:
        return any(path.is_relative_to(root) for root in self.scopes) or (
            linked_checkout(path, self.scopes) is not None
        )

    def remember(self, root: Path, task: str) -> None:
        vault_check.remember_checkout(self.actor, root, expected_task=task)

    def additional(self, text: str) -> Response:
        if not text:
            return {}
        return {
            "hookSpecificOutput": {
                "hookEventName": self.event,
                "additionalContext": text[:6500],
            }
        }


def deny(reason: str) -> Response:
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason[:1500],
        }
    }


def shell_commands(command: str) -> list[list[str]]:
    return [arguments for arguments, _ in shell_segments(command)]


def human_only(argv: list[str]) -> bool:
    program = Path(argv[0]).name
    if program in {"gh", "glab"} and argv[1:2] in (["pr"], ["mr"]):
        return argv[2:3] in (["merge"], ["approve"]) or (
            argv[2:3] == ["review"] and "--approve" in argv[3:]
        )
    return (
        program == "git"
        and "push" in argv
        and any(
            re.fullmatch(
                (
                    r"(?:--push-option=|-o)?merge_request\.(?:auto_merge|"
                    r"merge_when_pipeline_succeeds)(?:=true)?"
                ),
                arg,
            )
            for arg in argv
        )
    )


def _test_path(path: Path) -> bool:
    return "tests" in path.parts or path.name.startswith("test_") or path.name.endswith("_test.py")


def _write_gate(hook: Hook, root: Path, path: Path) -> Response:
    missing = vault_check.pending(root)
    if "begin" in missing:
        return deny(BEGIN)
    if "verification unavailable" in missing:
        return deny("PY-CHECKS-001: Verification unavailable. Inspect the checkout state.")
    if not vault_check.owns(root, hook.actor) and not permitted(
        root, vault_check.token(root), hook.actor, path
    ):
        return deny("Join the active task and check file ownership before editing. " + BEGIN)
    if {"red", "review red"} & set(missing) and not _test_path(path.relative_to(root)):
        return deny("FIX-RED-001: Report and review the test-only RED before production edits.")
    return {}


def _unsafe_move(hook: Hook, command: str) -> bool:
    moves = re.findall(
        r"^\*\*\* Update File: (.+)\n\*\*\* Move to: (.+)$",
        command.replace("\r\n", "\n"),
        re.MULTILINE,
    )
    return any(_crosses_boundary(hook, source, dest) for source, dest in moves)


def _crosses_boundary(hook: Hook, source: str, dest: str) -> bool:
    paths = [(hook.cwd / name.strip()).resolve() for name in (source, dest)]
    if not any(item.suffix in {".py", ".pyi"} for item in paths):
        return False
    return _unauthorized_move(hook, paths)


def _unauthorized_move(hook: Hook, paths: list[Path]) -> bool:
    roots = {hook.checkout(item.parent) for item in paths}
    if len(roots) > 1:
        return True
    root = roots.pop()
    return bool(root and any(_write_gate(hook, root, path) for path in paths))


def pre_patch(hook: Hook, command: str) -> Response:
    origin = hook.checkout(hook.cwd)
    if _unsafe_move(hook, command):
        return deny("Check both ends of the move. Keep files in the approved checkout.")
    for path, before, after in preview(hook.cwd, command):
        target = path.resolve()
        if not hook.includes(target):
            if origin and vault_check.token(origin):
                return deny("Destination outside the approved checkout. Verify worktree coverage.")
            continue
        root = hook.checkout(target.parent)
        if root and (decision := _write_gate(hook, root, target)):
            return decision
        if after is not None and (issues := violations(before, after)):
            return deny(f"{target.name}: " + "\n".join(issues[:6]))
    return {}


def _issues(root: Path, paths: list[Path], *, include_advice: bool = False) -> list[str]:
    if not paths:
        return []
    return findings(
        root,
        paths,
        vault_check.base(root),
        vault_check.baseline_findings(root),
        include_advice=include_advice,
    )


def checkouts(hook: Hook, tool: str, command: str, workdir: str) -> set[Path]:
    locations = {hook.cwd / workdir}
    if tool == "apply_patch":
        locations.update(
            (hook.cwd / name.strip()).parent
            for name in re.findall(
                r"^\*\*\* (?:Update File|Add File|Delete File|Move to): (.+)$",
                command,
                re.MULTILINE,
            )
            if vault_check.verification_input(name.strip())
        )
    elif tool == "Bash":
        for argv in shell_commands(command):
            if argv[0] == "cd" and len(argv) == 2:
                locations.add(hook.cwd / workdir / argv[1])
            locations.update(
                Path(arg).parent
                for arg in argv
                if arg.startswith("/") and vault_check.verification_input(arg)
            )
    resolved = [hook.checkout(location.resolve()) for location in locations]
    return {root for root in resolved if root is not None}


def _input_fingerprint(root: Path, name: bytes) -> bytes:
    try:
        stat = (root / os.fsdecode(name)).lstat()
    except FileNotFoundError:
        return b""
    metadata = str((stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)).encode()
    return name + b"\0" + metadata


def _stamps(root: Path) -> dict[str, str]:
    paths = git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard")
    tracked = bool(vault_check.token(root))
    return {
        os.fsdecode(name): hashlib.sha256(_input_fingerprint(root, name)).hexdigest()
        for name in paths.split(b"\0")
        if name and (tracked or vault_check.verification_input(os.fsdecode(name)))
    }


def _record_issue(call: Call, reason: str, *, outcome: str = "failed") -> str:
    if not call.task:
        return reason
    revision = vault_check.revision(call.root)
    current = vault_check.status(call.root, expected_task=call.task)
    previous = current.failed + current.blocked
    if issue := observed_issue(call, revision, reason, previous):
        remember_issue(call, issue)
        return reason
    item = vault_check.report_violation(call.root, call.task, reason, outcome=outcome)
    if item:
        remember_issue(call, item)
        remember_observation(call, revision, reason, item)
    return reason


def _scope_issues(call: Call, paths: list[Path]) -> list[str]:
    if not call.task or not paths:
        return []
    if not vault_check.owns(call.root, call.actor) and any(
        not permitted(call.root, call.task, call.actor, path) for path in paths
    ):
        return [_record_issue(call, "Check ownership of shell edits outside the assigned files.")]
    if {"red", "review red"}.intersection(vault_check.pending(call.root)) and any(
        not _test_path(path.relative_to(call.root)) for path in paths
    ):
        return [_record_issue(call, "Production changes observed before the test-only RED review.")]
    return []


def _review_edits(hook: Hook, root: Path) -> list[str]:
    paths = vault_check.changed_inputs(root)
    if not paths:
        return []
    task = vault_check.token(root)
    hook.remember(root, task)
    return _issues(root, paths, include_advice=True)


def _review_recorded_call(hook: Hook, call: Call, tool: ToolCall) -> list[str]:
    changes = review(call, _stamps(call.root))
    if changes is None:
        return _missing_observation(hook, call, tool)
    if not changes.paths and not changes.ambiguous:
        finish_call(call)
        return []
    hook.remember(call.root, call.task)
    messages = _review_changes(call, changes)
    finish_call(call)
    return messages


def _review_changes(call: Call, changes: Changes) -> list[str]:
    messages = _scope_issues(call, changes.paths)
    if changes.ambiguous:
        reason = "Overlapping or unattributed changes require owner reconciliation."
        messages.append(_record_issue(call, reason, outcome="blocked"))
    if not call.task:
        return ["Missing pre-edit baseline. Inspect the actual diff with policy_diff.py."]
    findings = _issues(call.root, vault_check.changed(call.root), include_advice=True)
    for path in changes.paths:
        remember_issue(call, path.relative_to(call.root).as_posix())
    return messages + findings


def _missing_observation(hook: Hook, call: Call, tool: ToolCall) -> list[str]:
    if stale_call(call):
        return ["The original tool call belongs to a different task. Review its history."]
    if tool.read_only or not call.task:
        return _review_unpaired(hook, call.root, tool)
    return _missing_pre_tool(hook, call, tool)


def _missing_pre_tool(hook: Hook, call: Call, tool: ToolCall) -> list[str]:
    if not vault_check.owns(call.root, call.actor) and not permitted(
        call.root, call.task, call.actor, None
    ):
        if _targets_verification_input(call.root, tool.targets):
            hook.remember(call.root, call.task)
        return ["Missing tool observation. Confirm the task and checkout with the owner."]
    hook.remember(call.root, call.task)
    reason = "Missing pre-tool observation. Reconcile changes and rerun required checks."
    return [_record_issue(call, reason, outcome="blocked")]


def _observe_checkout(hook: Hook, root: Path, tool: ToolCall) -> list[str]:
    if not tool.identifier:
        return _review_unpaired(hook, root, tool)
    with locked(root):
        call = Call(root, vault_check.token(root), hook.actor, tool.identifier)
        if hook.event == "PreToolUse":
            _start_observation(hook, call, tool)
            return []
        issues = _review_recorded_call(hook, call, tool)
        task_scope.finish_write(hook.state, call)
        return issues


def _review_unpaired(hook: Hook, root: Path, tool: ToolCall) -> list[str]:
    if tool.read_only:
        call = Call(root, vault_check.token(root), hook.actor, tool.identifier)
        task_scope.observe_read(hook.state, hook.turn, call)
        return []
    if not vault_check.token(root) and _targets_verification_input(root, tool.targets):
        hook.remember(root, "")
        return ["Missing pre-edit baseline. Inspect the actual diff with policy_diff.py."]
    return _review_edits(hook, root)


def _targets_verification_input(root: Path, targets: tuple[Path, ...]) -> bool:
    return any(
        path.is_relative_to(root) and vault_check.verification_input(path.name) for path in targets
    )


def _start_observation(hook: Hook, call: Call, tool: ToolCall) -> None:
    targets = [
        p.relative_to(call.root).as_posix() for p in tool.targets if p.is_relative_to(call.root)
    ]
    start(call, _stamps(call.root), targets, tool.read_only)
    if tool.read_only:
        task_scope.observe_read(hook.state, hook.turn, call)
    else:
        task_scope.observe_write(hook.state, call)


def observe(hook: Hook, roots: set[Path], tool: ToolCall) -> Response:
    issues = [issue for root in roots for issue in _observe_checkout(hook, root, tool)]
    issues.sort(key=lambda issue: ": PY-READ-001:" in issue)
    return hook.additional("\n".join(issues[:6]))


def _quality_gap(hook: Hook, marker: Path, root: Path, *, acceptance: bool) -> Gap | None:
    try:
        if vault_check.marker_root(marker) != root:
            raise ValueError("Task marker changed")
        return _checkout_gap(hook, root, marker.name, acceptance=acceptance)
    except (OSError, ValueError):
        return _unavailable(root, marker.name)


def _unavailable(root: Path, name: str) -> Gap:
    reason = "Checkout unavailable" if not root.is_dir() else "Check task identity and history"
    return Gap(root, name, Verification([], blocked=[reason]))


def _checkout_gap(hook: Hook, root: Path, name: str, *, acceptance: bool) -> Gap | None:
    try:
        if hook.checkout(root) != root:
            return Gap(root, name, Verification([], blocked=["Checkout unavailable"]))
        task = vault_check.bound_task(root, marker_id(Path(name)))
        if task is None:
            return None
        return _task_gap(hook, root, task, acceptance=acceptance)
    except (OSError, ValueError, TypeError, subprocess.SubprocessError):
        return _unavailable(root, name)


def _task_gap(hook: Hook, root: Path, task: str, *, acceptance: bool) -> Gap | None:
    result, revision = vault_check.verification_snapshot(root, expected_task=task)
    if task and revision and not acceptance and not vault_check.owns(root, hook.actor):
        result = _worker_findings(root, task, hook.actor, result)
    return Gap(root, task, result, revision) if result.outcome != "PASSED" else None


def _worker_findings(root: Path, task: str, actor: str, result: Verification) -> Verification:
    def belongs(item: str) -> bool:
        key = item.partition(" ")[0].removesuffix(":")
        return concerns_worker(root, task, actor, key)

    return Verification(
        pending=[],
        issues=[item for item in result.issues if belongs(item)],
        failed=[item for item in result.failed if belongs(item)],
        blocked=[item for item in result.blocked if belongs(item)],
    )


def finish(hook: Hook, message: dict[str, object]) -> Response:
    acceptance = is_acceptance(hook.state, message)
    gaps = _gaps(hook, acceptance=acceptance)
    reason = feedback(hook.state, gaps, message, acceptance=acceptance)
    return {"decision": "block", "reason": reason} if reason else {}


def _gaps(hook: Hook, *, acceptance: bool) -> list[Gap]:
    try:
        return _scope_gaps(hook, acceptance=acceptance)
    except (OSError, ValueError):
        return [Gap(None, "", Verification([], blocked=["Check task identity and history"]))]


def _scope_gaps(hook: Hook, *, acceptance: bool) -> list[Gap]:
    members = task_scope.selected(hook.state)
    observed = task_scope.pending_writes(hook.state)
    if members is None and acceptance:
        observed.update(task_scope.observed_reads(hook.state, hook.turn))
    if members is None and not observed:
        return _current_gaps(hook, acceptance=acceptance)
    selected = members or {}
    gaps = _selected_gaps(hook, selected, acceptance=acceptance)
    for name in selected:
        observed.pop(name, None)
    gaps.extend(_observed_gaps(hook, observed, acceptance=acceptance))
    return gaps


def _selected_gaps(hook: Hook, members: dict[str, str], *, acceptance: bool) -> list[Gap]:
    return [
        gap
        for name, root in sorted(members.items())
        if (gap := _quality_gap(hook, hook.state / name, Path(root), acceptance=acceptance))
    ]


def _observed_gaps(hook: Hook, members: dict[str, str], *, acceptance: bool) -> list[Gap]:
    return [
        gap
        for name, root in sorted(members.items())
        if (gap := _checkout_gap(hook, Path(root), name, acceptance=acceptance))
    ]


def _current_gaps(hook: Hook, *, acceptance: bool) -> list[Gap]:
    """A current checkout can supply evidence when no explicit scope was selected."""
    root = hook.checkout(hook.cwd)
    if root is None:
        return []
    try:
        task = vault_check.current_task(root, hook.actor, acceptance=acceptance)
        if task and (gap := _task_gap(hook, root, task, acceptance=acceptance)):
            return [gap]
    except (OSError, ValueError, TypeError, subprocess.SubprocessError):
        return [Gap(root, "", Verification([], blocked=["Check task identity and history"]))]
    return []


def _pre_shell(command: str) -> Response:
    segments = shell_segments(command)
    if any(human_only(argv) for argv, _ in segments):
        return deny(
            "HUMAN-MERGE-001: Agents cannot approve, merge, enqueue or enable automatic merge."
        )
    if masks_check_failure(segments):
        return deny("QUALITY-001: Preserve the exit status of mandatory checks.")
    return {}


def _preflight(hook: Hook, tool: str, command: str) -> Response:
    if tool == "Bash":
        return _pre_shell(command)
    if tool == "apply_patch":
        return pre_patch(hook, command)
    return {}


def dispatch(message: dict[str, object], vault: Path, scopes: tuple[Path, ...]) -> Response:
    cwd = Path(str(message["cwd"])).resolve()
    event = str(message["hook_event_name"])
    session = str(message["session_id"])
    actor = str(message.get("agent_id") or session)
    session_key = hashlib.sha256(session.encode()).hexdigest()
    home = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex"))
    state = vault_check.actor_directory(home / "vault-hook-state", actor)
    turn = hashlib.sha256(str(message.get("turn_id") or "").encode()).hexdigest()
    hook = Hook(event, cwd, scopes, state, state.parent / ("route-" + session_key), actor, turn)
    try:
        closing = event in {"Stop", "SubagentStop"}
        if not closing and not hook.includes(cwd) and not _targets_scope(hook, message):
            return {}
        return _handle(hook, message, vault)
    except WorktreeScopeError:
        reason = "Cannot verify worktree membership. Check Git registration and scope."
        return deny(reason) if event == "PreToolUse" else {"systemMessage": reason}


def _targets_scope(hook: Hook, message: dict[str, object]) -> bool:
    fields = message.get("tool_input")
    if not isinstance(fields, dict):
        return False
    return bool(
        checkouts(
            hook,
            str(message.get("tool_name")),
            str(fields.get("command", "")),
            str(fields.get("workdir") or "."),
        )
    )


def _guidance(hook: Hook, message: dict[str, object], vault: Path) -> Response:
    if hook.event == "UserPromptSubmit":
        remember_request(
            hook.state,
            message.get("turn_id"),
            str(message.get("prompt", "")),
            lambda: _gaps(hook, acceptance=False),
        )
    if not (vault / "00 Maps/Codex Instruction Map.md").is_file():
        return {
            "systemMessage": "Vault unavailable. Report the missing source before using memory."
        }
    selected = _task_guidance(hook, message, vault)
    if not selected and hook.event == "UserPromptSubmit":
        return {}
    return hook.additional(_render_guidance(hook, vault, selected))


def _render_guidance(hook: Hook, vault: Path, selected: str) -> str:
    lines = [f"Vault {vault}", MANDATORY]
    if hook.event == "SessionStart":
        lines.append(_catalog_warning(vault).rstrip())
    if hook.event != "UserPromptSubmit":
        lines.append(
            "Before codebase work read Workflow and Quality Gates, verify the graph and route "
            "the task. Children inherit scope. Approval and merge remain human-only."
        )
    if hook.event != "UserPromptSubmit" or "Python Guidelines Context Map.md" in selected:
        lines.append(CHECKPOINT)
    return "\n".join([line for line in lines if line] + [selected]).rstrip()


def _task_guidance(hook: Hook, message: dict[str, object], vault: Path) -> str:
    root = hook.checkout(hook.cwd)
    task = vault_check.token(root) if root else ""
    return guidance(
        vault,
        hook.session,
        hook.actor,
        root or hook.cwd,
        hook.event,
        str(message.get("prompt", "")),
        task,
        resume=message.get("source") == "resume",
    )


def _catalog_warning(vault: Path) -> str:
    try:
        sync(vault, False, None)
    except VaultError:
        return "Catalog drift. Review source notes and reconcile policies/catalog.tsv.\n"
    return ""


def _handle(hook: Hook, message: dict[str, object], vault: Path) -> Response:
    event = hook.event
    if event in {"SessionStart", "SubagentStart", "UserPromptSubmit"}:
        return _guidance(hook, message, vault)
    if event in {"Stop", "SubagentStop"}:
        return finish(hook, message)
    fields = message.get("tool_input")
    if not isinstance(fields, dict) or event not in {"PreToolUse", "PostToolUse"}:
        return {}
    return _inspect_tool(hook, message, fields, vault)


def _spawn(hook: Hook, fields: dict[str, object], vault: Path) -> Response:
    error = validate_spawn(fields, hook.actor, hook.scopes)
    if error:
        return deny(error)
    message = fields.get("message", fields.get("prompt", ""))
    if not isinstance(message, str) or not (vault / "00 Maps/Codex Instruction Map.md").is_file():
        return {}
    return hook.additional(_assignment_context(vault, message))


def _assignment_context(vault: Path, message: str) -> str:
    for line in message.splitlines():
        if line.startswith("Vault-Write:"):
            assignment = json.loads(line.removeprefix("Vault-Write:"))
            return assignment_guidance(
                vault, Path(assignment["checkout"]), tuple(map(Path, assignment["files"]))
            )
    return ""


@dataclass(frozen=True, slots=True)
class ToolCall:
    identifier: str
    targets: tuple[Path, ...]
    read_only: bool


def _direct_recorder(tool: str, command: str) -> bool:
    if tool != "Bash" or re.search(r"[;&|<>\n]", command):
        return False
    argv = shell_commands(command)
    if len(argv) != 1 or len(argv[0]) < 4:
        return False
    program, option, script, action = argv[0][:4]
    return (
        re.fullmatch(r"python(?:3(?:\.\d+)?)?", Path(program).name) is not None
        and option == "-B"
        and Path(script).expanduser() == CHECK
        and action in {"begin", "status", "audit", "close", "run", "review", "report", "resolve"}
    )


def _read_only(tool: str, command: str) -> bool:
    if tool != "Bash" or re.search(r"[;&|<>\n]", command):
        return False
    argv = shell_commands(command)
    return len(argv) == 1 and argv[0][:2] in (["git", "status"], ["git", "diff"], ["git", "log"])


def _target_paths(hook: Hook, tool: str, command: str, workdir: str) -> tuple[Path, ...]:
    if tool == "apply_patch":
        return _patch_targets(hook.cwd, command)
    if tool == "Bash":
        return _shell_targets(hook.cwd / workdir, command)
    return ()


def _patch_targets(cwd: Path, command: str) -> tuple[Path, ...]:
    names = re.findall(
        r"^\*\*\* (?:Update File|Add File|Delete File|Move to): (.+)$", command, re.MULTILINE
    )
    return tuple((cwd / name.strip()).resolve() for name in names)


def _shell_targets(cwd: Path, command: str) -> tuple[Path, ...]:
    names = re.findall(r"(?:^|\s)>{1,2}\s*([^\s;&|]+)", command)
    return tuple((cwd / name).resolve() for name in names)


def _target_review(hook: Hook, vault: Path, roots: set[Path], tool: ToolCall) -> Response:
    for root in sorted(roots):
        paths = tuple(path for path in tool.targets if path.is_relative_to(root))
        if not paths:
            continue
        missing = target_guidance(
            vault, hook.session, hook.actor, root, paths, vault_check.token(root)
        )
        if missing:
            return deny(missing)
    return {}


def _inspect_tool(
    hook: Hook, message: dict[str, object], fields: dict[str, object], vault: Path
) -> Response:
    command = str(fields.get("command", ""))
    tool = str(message.get("tool_name"))
    if hook.event == "PreToolUse" and tool in {"spawn_agent", "Agent"}:
        return _spawn(hook, fields, vault)
    if hook.event == "PreToolUse" and (decision := _preflight(hook, tool, command)):
        return decision
    if _direct_recorder(tool, command):
        return {}
    workdir = str(fields.get("workdir") or ".")
    roots = checkouts(hook, tool, command, workdir)
    call = ToolCall(
        str(message.get("tool_use_id") or ""),
        _target_paths(hook, tool, command, workdir),
        _read_only(tool, command),
    )
    return _review_tool(hook, vault, roots, call)


def _review_tool(hook: Hook, vault: Path, roots: set[Path], call: ToolCall) -> Response:
    if hook.event == "PreToolUse":
        if decision := _target_review(hook, vault, roots, call):
            return decision
        if not call.identifier:
            return {}
    return observe(hook, roots, call)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scope", type=Path, action="append", required=True)
    parser.add_argument("--vault", type=Path, required=True)
    opts = parser.parse_args()
    try:
        reply = dispatch(
            json.load(sys.stdin),
            opts.vault,
            tuple(path.resolve() for path in opts.scope),
        )
    except (
        KeyError,
        TypeError,
        ValueError,
        OSError,
        VaultError,
        subprocess.SubprocessError,
    ) as exc:
        reply = {"systemMessage": f"Policy unavailable ({type(exc).__name__}). Report the gap."}
    sys.stdout.write(json.dumps(reply) + "\n")


if __name__ == "__main__":
    main()
