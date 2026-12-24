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
from check_commands import masks_check_failure, reports_unsuccessful_end, shell_segments
from patch_preview import preview
from policy_catalog import sync
from policy_diff import findings, git
from python_rules import violations
from task_routes import replay, submit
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
    "Every mandatory rule and check must pass for the final revision. Fix every failure "
    "and rerun all mandatory checks. Never weaken checks or conceal failures. "
    "Never use comments to suppress type-checker or linter diagnostics. Report PASSED, "
    "FAILED or BLOCKED as appropriate. Explain failures and unavailable checks before ending."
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

    def remember(self, root: Path) -> None:
        vault_check.remember_checkout(self.state.parent, self.actor, root)
        if owner := vault_check.owner(root):
            vault_check.remember_checkout(self.state.parent, owner, root)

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


def _record_stamp(hook: Hook, root: Path, stamp: Path) -> None:
    hook.state.mkdir(mode=0o700, parents=True, exist_ok=True)
    stamp.write_text(json.dumps(_stamps(root)), encoding="ascii")


def _changed_since_call(root: Path, stamp: Path) -> list[Path]:
    before = json.loads(stamp.read_text(encoding="ascii"))
    stamp.unlink(missing_ok=True)
    after = _stamps(root)
    return [
        root / name for name in before.keys() | after.keys() if before.get(name) != after.get(name)
    ]


def _scope_issues(hook: Hook, root: Path, paths: list[Path]) -> list[str]:
    task = vault_check.token(root)
    if not task:
        return []
    if not vault_check.owns(root, hook.actor) and any(
        not permitted(root, task, hook.actor, path) for path in paths
    ):
        reason = "Check ownership of shell edits outside the assigned files."
    elif {"red", "review red"}.intersection(vault_check.pending(root)) and any(
        not _test_path(path.relative_to(root)) for path in paths
    ):
        reason = "Production changes observed before the test-only RED review."
    else:
        return []
    vault_check.report_violation(root, task, reason)
    return [reason]


def _review_edits(hook: Hook, root: Path) -> list[str]:
    paths = vault_check.changed_inputs(root)
    if not paths:
        return []
    hook.remember(root)
    return _issues(root, paths, include_advice=True)


def _review_recorded_call(hook: Hook, root: Path, stamp: Path) -> list[str]:
    if not stamp.exists():
        return _review_edits(hook, root)
    paths = _changed_since_call(root, stamp)
    if not paths:
        return []
    hook.remember(root)
    return _scope_issues(hook, root, paths) + _review_against_baseline(root)


def _review_against_baseline(root: Path) -> list[str]:
    if not vault_check.token(root):
        return [
            "Missing pre-edit baseline. Inspect the actual diff "
            "with policy_diff.py. Do not claim an earlier RED."
        ]
    return _issues(root, vault_check.changed(root), include_advice=True)


def _stamp_path(hook: Hook, root: Path, call: str) -> Path:
    key = hashlib.sha256((call + str(root)).encode()).hexdigest()
    return hook.state / ("tool-" + key)


def _observe_checkout(hook: Hook, root: Path, call: str) -> list[str]:
    if not call:
        return _review_edits(hook, root)
    stamp = _stamp_path(hook, root, call)
    if hook.event == "PreToolUse":
        _record_stamp(hook, root, stamp)
        return []
    return _review_recorded_call(hook, root, stamp)


def observe(hook: Hook, roots: set[Path], call: str) -> Response:
    issues = [issue for root in roots for issue in _observe_checkout(hook, root, call)]
    issues.sort(key=lambda issue: ": PY-READ-001:" in issue)
    return hook.additional("\n".join(issues[:6]))


def _quality_gap(hook: Hook, marker: Path) -> tuple[str, str]:
    root = Path(marker.read_text(encoding="utf8")).resolve()
    if hook.checkout(root) != root:
        return "BLOCKED", "A changed checkout is no longer available."
    result = vault_check.status(root)
    if (
        hook.event == "SubagentStop"
        and permitted(root, vault_check.token(root), hook.actor, None)
        and result.outcome == "BLOCKED"
    ):
        return "PASSED", ""
    details = ", ".join(result.issues[:4] + result.failed + result.blocked + result.pending)
    return result.outcome, f"{root.name}: {result.outcome}: {details}"


def _mentions_failure(message: str, gap: str) -> bool:
    detail = gap.partition(": FAILED: ")[2].partition(", ")[0].casefold()
    first = detail.partition(":")[0]
    if first.endswith((".py", ".pyi")):
        return Path(first).name in message or detail.split(": ")[1].split(":")[0] in message
    if first.startswith("manual-"):
        item, _, reason = detail.partition(" ")
        return item in message or bool(reason and reason in message)
    return bool(first and re.search(r"\b" + re.escape(first.split()[0]) + r"\b", message))


def _accurate_report(message: str, outcome: str, results: list[tuple[str, str]]) -> bool:
    if not reports_unsuccessful_end(message):
        return False
    if not message.lstrip("* \t\r\n").upper().startswith(outcome):
        return False
    success = r"\b(?:all (?:mandatory |required )?checks passed|ready to merge|overall passed)\b"
    if re.search(success, message, re.IGNORECASE):
        return False
    return all(
        _mentions_failure(message.casefold(), detail)
        for status, detail in results
        if status == "FAILED"
    )


def finish(hook: Hook, message: dict[str, object]) -> Response:
    if not hook.state.is_dir():
        return {}
    results = [
        _quality_gap(hook, marker)
        for marker in sorted(hook.state.iterdir())
        if not marker.name.startswith("tool-")
    ]
    gaps = [text for status, text in results if status != "PASSED"]
    if not gaps or message.get("stop_hook_active"):
        return {}
    outcome = "FAILED" if any(s == "FAILED" for s, _ in results) else "BLOCKED"
    if _accurate_report(str(message.get("last_assistant_message", "")), outcome, results):
        return {}
    return {
        "decision": "block",
        "reason": f"QUALITY-001: {outcome}. "
        + "\n".join(gaps)[:1800]
        + (
            "\nResolve the failures and rerun mandatory checks. If stopping, start with "
            f"{outcome} and report causes and gaps. Respect user pauses and read-only work."
        ),
    }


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
    hook = Hook(event, cwd, scopes, state, state.parent / ("route-" + session_key), actor)
    try:
        closing = event in {"Stop", "SubagentStop"} and state.is_dir()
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
    event = hook.event
    if not (vault / "00 Maps/Codex Instruction Map.md").is_file():
        return {
            "systemMessage": (
                "Vault unavailable. Report the missing source before relying on memory."
            )
        }
    guidance = _task_guidance(hook, message, vault)
    if not guidance:
        return {}
    if event == "SessionStart":
        guidance = _catalog_warning(vault) + guidance
    return hook.additional(f"Vault {vault}\n{MANDATORY}\n{BEGIN}\n{guidance}")


def _task_guidance(hook: Hook, message: dict[str, object], vault: Path) -> str:
    if hook.event == "UserPromptSubmit":
        return submit(vault, hook.session, str(message.get("prompt", "")))
    return (
        "Before codebase work read 10 Core/Workflow and Quality Gates.md, "
        "verify the graph and use route-vault-context for this scope. "
        "Children inherit task boundaries. Approval and merge remain human-only.\n"
        + replay(vault, hook.session)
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
    return _inspect_tool(hook, message, fields)


def _spawn(hook: Hook, fields: dict[str, object]) -> Response:
    error = validate_spawn(fields, hook.actor, hook.scopes)
    return deny(error) if error else {}


def _inspect_tool(hook: Hook, message: dict[str, object], fields: dict[str, object]) -> Response:
    event = hook.event
    command = str(fields.get("command", ""))
    tool = str(message.get("tool_name"))
    if event == "PreToolUse" and tool in {"spawn_agent", "Agent"}:
        return _spawn(hook, fields)
    if event == "PreToolUse" and (decision := _preflight(hook, tool, command)):
        return decision
    call = str(message.get("tool_use_id") or "")
    if not call and event == "PreToolUse":
        return {}
    roots = checkouts(hook, tool, command, str(fields.get("workdir") or "."))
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
