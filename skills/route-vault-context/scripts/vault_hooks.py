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

from auto_route import context
from check_commands import masks_check_failure, reports_unsuccessful_end, shell_segments
from patch_preview import preview
from policy_catalog import sync
from policy_diff import findings, git
from python_rules import violations
import vault_check
from vault_core import VaultError

CHECK = Path(__file__).resolve().with_name("vault_check.py")
BEGIN = (
    f"From the checkout root run {shlex.join([sys.executable, '-B', str(CHECK)])} "
    "begin <fix|feature|change> once before Python edits. Use fix for behavior fixes, "
    "feature for new features, change for other edits. Use the same script with "
    "run <red|test|format|lint|mypy|basedpyright|mutation> -- <canonical command> "
    "and status. After the checks pass use review requirements --reason with the evidence. "
    "Record unresolved issues with report <failed|blocked> --reason. Keep reasons free of secrets. "
    "Share one baseline per checkout with children."
)
MANDATORY = (
    "QUALITY-001: Follow 10 Core/Workflow and Quality Gates.md#Mandatory acceptance. "
    "Every mandatory rule and check must pass for the final revision. Fix every failure "
    "and rerun all mandatory checks. Never weaken checks or conceal failures. Report PASSED, "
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

    def checkout(self, path: Path) -> Path | None:
        for parent in (path, *path.parents):
            if not self.includes(parent):
                break
            if (parent / ".git").exists():
                return parent
        return None

    def includes(self, path: Path) -> bool:
        return any(path.is_relative_to(root) for root in self.scopes)

    def remember(self, root: Path) -> None:
        self.state.mkdir(mode=0o700, parents=True, exist_ok=True)
        marker = self.state / hashlib.sha256(os.fsencode(root)).hexdigest()
        marker.write_text(str(root), encoding="utf-8")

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


def pre_patch(hook: Hook, command: str) -> Response:
    for path, before, after in preview(hook.cwd, command):
        path = path.resolve()
        if not hook.includes(path):
            continue
        root = hook.checkout(path.parent)
        if root:
            missing = vault_check.pending(root)
            if "begin" in missing:
                return deny(BEGIN)
            if "verification unavailable" in missing:
                return deny(
                    "PY-CHECKS-001: Verification unavailable. Inspect "
                    "checkout state and report the blocker."
                )
            if "red" in missing and not _test_path(path.relative_to(root)):
                return deny(
                    "FIX-RED-001: Run red on the failing focused node, "
                    "verify the test-only delta and report it before production edits."
                )
        if after is not None:
            issues = violations(before, after)
            if issues:
                return deny(f"{path.name}: " + "\n".join(issues[:6]))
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
    resolved = [hook.checkout(location.resolve()) for location in locations]
    return {root for root in resolved if root is not None}


def _input_fingerprint(root: Path, name: bytes) -> bytes:
    try:
        stat = (root / os.fsdecode(name)).lstat()
    except FileNotFoundError:
        return b""
    metadata = str((stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)).encode()
    return name + b"\0" + metadata


def file_stamp(root: Path) -> str:
    """Notice changes to the inputs used by the verification record."""
    paths = git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard")
    digest = hashlib.sha256()
    for name in paths.split(b"\0"):
        if name and vault_check.verification_input(os.fsdecode(name)):
            digest.update(_input_fingerprint(root, name))
    return digest.hexdigest()


def _record_stamp(hook: Hook, root: Path, stamp: Path) -> None:
    hook.state.mkdir(mode=0o700, parents=True, exist_ok=True)
    stamp.write_text(file_stamp(root), encoding="ascii")


def _changed_since_call(root: Path, stamp: Path) -> bool:
    before = stamp.read_text(encoding="ascii")
    stamp.unlink(missing_ok=True)
    return before != file_stamp(root)


def _review_edits(hook: Hook, root: Path) -> list[str]:
    paths = vault_check.changed_inputs(root)
    if not paths:
        return []
    hook.remember(root)
    return _issues(root, paths, include_advice=True)


def _review_recorded_call(hook: Hook, root: Path, stamp: Path) -> list[str]:
    if not stamp.exists():
        return _review_edits(hook, root)
    if not _changed_since_call(root, stamp):
        return []
    hook.remember(root)
    return _review_against_baseline(root)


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


def _quality_gap(hook: Hook, marker: Path) -> str:
    root = Path(marker.read_text(encoding="utf8")).resolve()
    if hook.checkout(root) != root:
        return "BLOCKED: A changed checkout is no longer available."
    result = vault_check.status(root)
    if result.outcome == "PASSED":
        return ""
    details = ", ".join(result.issues[:4] + result.failed + result.blocked + result.pending)
    return f"{root.name}: {result.outcome}: {details}"


def finish(hook: Hook, message: dict[str, object]) -> Response:
    if message.get("stop_hook_active") or not hook.state.is_dir():
        return {}
    if reports_unsuccessful_end(str(message.get("last_assistant_message", ""))):
        return {}
    gaps = [
        _quality_gap(hook, marker)
        for marker in hook.state.iterdir()
        if not marker.name.startswith("tool-")
    ]
    if not any(gaps):
        return {}
    return {
        "decision": "block",
        "reason": "QUALITY-001: "
        + "\n".join(filter(None, gaps))[:1800]
        + (
            "\nFix each violation or failed check, then rerun all mandatory checks. "
            "If work must end, start with FAILED or BLOCKED and give the cause. "
            "Respect read-only limits and user pauses."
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
    identity = json.dumps([message["session_id"], message.get("turn_id", "")]).encode()
    state = (
        Path(os.environ.get("CODEX_HOME", Path.home() / ".codex"))
        / "vault-hook-state"
        / hashlib.sha256(identity).hexdigest()
    )
    session_key = hashlib.sha256(str(message["session_id"]).encode()).hexdigest()
    hook = Hook(event, cwd, scopes, state, state.parent / ("route-" + session_key))
    if not hook.includes(cwd):
        return {}
    if event in {"SessionStart", "SubagentStart", "UserPromptSubmit"}:
        if not (vault / "00 Maps/Codex Instruction Map.md").is_file():
            return {
                "systemMessage": (
                    "Vault unavailable. Report the missing source before relying on memory."
                )
            }
        if event == "UserPromptSubmit":
            guidance = context(vault, str(message.get("prompt", "")))
            if not guidance:
                hook.session.unlink(missing_ok=True)
                return {}
            hook.session.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            # Only canonical excerpts and routes, never the prompt.
            hook.session.write_text(guidance, encoding="utf-8")
        else:
            guidance = (
                "Before codebase work read 10 Core/Workflow and Quality Gates.md, "
                "verify the graph and use route-vault-context for this scope. "
                "Children inherit task boundaries. Approval and merge remain human-only."
            )
        if event in {"SubagentStart", "SessionStart"} and hook.session.is_file():
            guidance += "\n" + hook.session.read_text(encoding="utf-8")[:5600]
        if event == "SessionStart":
            try:
                sync(vault, False, None)
            except VaultError:
                guidance = (
                    "Catalog drift. Review source notes directly and "
                    "reconcile policies/catalog.tsv.\n"
                ) + guidance
        return hook.additional(f"Vault {vault}\n{MANDATORY}\n{guidance}\n{BEGIN}")
    if event in {"Stop", "SubagentStop"}:
        return finish(hook, message)
    fields = message.get("tool_input")
    if not isinstance(fields, dict):
        return {}
    command = str(fields.get("command", ""))
    tool = str(message.get("tool_name"))
    if event == "PreToolUse":
        decision = _preflight(hook, tool, command)
        if decision:
            return decision
    if event in {"PreToolUse", "PostToolUse"}:
        call = str(message.get("tool_use_id") or "")
        if not call and event == "PreToolUse":
            return {}
        roots = checkouts(hook, tool, command, str(fields.get("workdir") or "."))
        return observe(hook, roots, call)
    return {}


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
