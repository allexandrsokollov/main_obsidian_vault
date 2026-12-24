"""Install or remove the personal Codex skill and its scoped, reviewable hooks."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shlex
import shutil
import sys
import tempfile
from typing import TypedDict

VAULT = Path(__file__).resolve().parents[1]
SKILL = Path("skills/route-vault-context")
ENTRY = Path("scripts/vault_hooks.py")
MANIFEST = ".vault-policy-install.json"
TOOL_MATCHER = "^(Bash|apply_patch)$"
PREFLIGHT_MATCHER = "^(Bash|apply_patch|spawn_agent|Agent)$"
EVENTS = (
    "SessionStart",
    "SubagentStart",
    "UserPromptSubmit",
    "PreToolUse",
    "PostToolUse",
    "Stop",
    "SubagentStop",
)


class Snapshot(TypedDict):
    command: str
    digest: str
    preflight_matcher: str
    had_file: bool
    had_hooks: bool
    empty_events: list[str]


def _unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Repeated JSON keys in configuration")
    return result


def _read(path: Path) -> dict[str, object]:
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"Expected a regular file at {path}")
    decoded = json.loads(path.read_bytes(), object_pairs_hook=_unique)
    if not isinstance(decoded, dict):
        raise TypeError(f"Expected a JSON object in {path}")
    return decoded


def _digest(directory: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(directory.rglob("*")):
        if path == directory / MANIFEST:
            continue
        if path.is_symlink() or not (path.is_file() or path.is_dir()):
            raise ValueError(f"Unexpected snapshot entry at {path}")
        digest.update(os.fsencode(path.relative_to(directory)) + b"\0")
        if path.is_file():
            digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def _snapshot(target: Path) -> Snapshot:
    marker = target / MANIFEST
    if not marker.is_file():
        raise ValueError(f"Unmanaged skill at {target}. Move it aside before installing.")
    saved = _read(marker)
    if saved.get("digest") != _digest(target):
        raise ValueError(f"Local changes in {target}. Preserve and reconcile them first.")
    command = saved.get("command")
    if not isinstance(command, str) or shlex.quote(str(target / ENTRY)) not in command:
        raise ValueError(f"Unrecognized hook manifest at {marker}")
    empty = saved["empty_events"]
    if not isinstance(empty, list) or any(event not in EVENTS for event in empty):
        raise ValueError(f"Invalid hook manifest at {marker}")
    matcher = saved.get("preflight_matcher", TOOL_MATCHER)
    if not isinstance(matcher, str) or matcher not in (TOOL_MATCHER, PREFLIGHT_MATCHER):
        raise ValueError(f"Invalid preflight matcher at {marker}")
    return Snapshot(
        command=command,
        digest=str(saved["digest"]),
        preflight_matcher=matcher,
        had_file=saved["had_file"] is True,
        had_hooks=saved["had_hooks"] is True,
        empty_events=empty,
    )


def _stage(directory: Path) -> str:
    source = VAULT / SKILL
    if not (source / ENTRY).is_file():
        raise ValueError("Missing vault hook entry point")
    files = [source / "SKILL.md", source / "agents/openai.yaml"]
    files.extend((source / "scripts").glob("*.py"))
    for path in files:
        if path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(source):
            raise ValueError(f"Unexpected skill source at {path}")
        destination = directory / path.relative_to(source)
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, destination)
    return _digest(directory)


def _command(target: Path, scopes: list[Path], digest: str) -> str:
    args = [
        str(Path(sys.executable).resolve()),
        "-I",
        "-B",
        str(target / ENTRY),
        "--vault",
        str(VAULT),
    ]
    for scope in scopes:
        root = scope.resolve(strict=True)
        if not scope.is_absolute() or root == root.parent or not root.is_dir():
            raise ValueError(f"Expected an absolute project directory, got {scope}")
        args.extend(("--scope", str(root)))
    return f"VAULT_HOOK_REVISION={digest} {shlex.join(args)}"


def _group(
    event: str, command: str, *, preflight_matcher: str = PREFLIGHT_MATCHER
) -> dict[str, object]:
    group: dict[str, object] = {"hooks": [{"type": "command", "command": command, "timeout": 10}]}
    if event == "PreToolUse":
        group["matcher"] = preflight_matcher
    if event == "PostToolUse":
        group["matcher"] = TOOL_MATCHER
    return group


def _owned_position(groups: list[object], event: str, prior: Snapshot) -> int:
    command = prior["command"]
    owned = _group(event, command, preflight_matcher=prior["preflight_matcher"])
    # An upgrade must also reject a second copy using the other matcher.
    variants = [
        _group(event, command, preflight_matcher=matcher)
        for matcher in (TOOL_MATCHER, PREFLIGHT_MATCHER)
    ]
    if [group for group in groups if group in variants] != [owned]:
        raise ValueError(f"Missing, duplicated or edited vault hook for {event}")
    return groups.index(owned)


def _update(
    document: dict[str, object],
    prior: Snapshot | None,
    command: str | None,
) -> None:
    hooks = document.setdefault("hooks", {})
    if not isinstance(hooks, dict):
        raise TypeError("Invalid hooks object")
    for event in EVENTS:
        groups = hooks.setdefault(event, [])
        if not isinstance(groups, list):
            raise TypeError(f"Invalid hooks for {event}")
        position = len(groups)
        if prior:
            position = _owned_position(groups, event, prior)
            groups.pop(position)
        if command:
            groups.insert(position, _group(event, command))
        elif not groups and prior and event not in prior["empty_events"]:
            del hooks[event]
    if not hooks and prior and not prior["had_hooks"]:
        del document["hooks"]


def _configure(home: Path, scopes: list[Path]) -> None:
    target = home / SKILL
    config = home / "hooks.json"
    if target.is_symlink() or target.parent.is_symlink() or config.is_symlink():
        raise ValueError("Refusing to replace symlinked Codex files or skill directories")
    prior = _snapshot(target) if target.exists() else None
    if not scopes and not prior:
        return
    document = _read(config) if config.exists() else {}
    had_file = prior["had_file"] if prior else config.exists()
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=home) as temporary:
        stage = Path(temporary) / "new"
        backup = Path(temporary) / "old"
        replacement = Path(temporary) / "hooks.json"
        command = None
        if scopes:
            digest = _stage(stage)
            command = _command(target, scopes, digest)
            hooks = document.get("hooks", {})
            if not isinstance(hooks, dict):
                raise TypeError("Invalid hooks object")
            manifest = Snapshot(
                command=command,
                digest=digest,
                preflight_matcher=PREFLIGHT_MATCHER,
                had_file=had_file,
                had_hooks=prior["had_hooks"] if prior else "hooks" in document,
                empty_events=prior["empty_events"]
                if prior
                else [event for event in EVENTS if hooks.get(event) == []],
            )
            (stage / MANIFEST).write_text(json.dumps(manifest), encoding="utf-8")
        _update(document, prior, command)
        if document or had_file:
            replacement.write_text(
                json.dumps(document, indent=2, allow_nan=False) + "\n", encoding="utf-8"
            )
            replacement.chmod(0o600)
        if prior:
            target.rename(backup)
        try:
            if command:
                stage.rename(target)
            if replacement.exists():
                replacement.replace(config)
            else:
                config.unlink()
        except OSError:
            if command and not stage.exists():
                target.rename(stage)
            if prior:
                backup.rename(target)
            raise


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument(
        "--scope",
        type=Path,
        action="append",
        help="Absolute project root. Repeat for each root.",
    )
    action.add_argument(
        "--uninstall",
        action="store_true",
        help="Remove only the managed snapshot and hooks.",
    )
    options = parser.parse_args()
    home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex").expanduser()
    if not home.is_absolute() or home == home.parent or os.name != "posix":
        parser.error("Use an absolute, non-root Codex home on a POSIX system.")
    try:
        _configure(home.resolve(), options.scope or [])
    except (OSError, ValueError, TypeError, KeyError) as exc:
        parser.error(str(exc))
    if options.uninstall:
        sys.stdout.write("Vault policy hooks and managed skill removed." + "\n")
    else:
        sys.stdout.write("Installed. Review the hooks in Codex and start a fresh session." + "\n")


if __name__ == "__main__":
    main()
