"""Recognize Git-registered worktrees of approved repositories under Codex home."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess

from policy_diff import git

_MAX_POINTER_BYTES = 8192


class WorktreeScopeError(ValueError):
    """A candidate worktree could not be verified safely."""


def linked_checkout(path: Path, scopes: tuple[Path, ...]) -> Path | None:
    """Find the nearest registered checkout, including for a new file under it."""
    home = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex"))
    area = home.resolve() / "worktrees"
    target = path.resolve()
    if not target.is_relative_to(area):
        return None
    try:
        return _find_checkout(target, area, scopes)
    except (OSError, subprocess.SubprocessError) as exc:
        raise WorktreeScopeError("Unable to verify Git worktree registration") from exc


def _find_checkout(target: Path, area: Path, scopes: tuple[Path, ...]) -> Path | None:
    marker = _nearest_marker(target, area)
    if marker is None:
        return None
    if marker.is_symlink():
        raise WorktreeScopeError("Refusing a symlinked worktree Git pointer")
    if marker.is_dir():
        return None
    if not marker.is_file():
        raise WorktreeScopeError("Expected a regular worktree Git pointer")
    return _registered_checkout(marker.parent, scopes)


def _nearest_marker(target: Path, area: Path) -> Path | None:
    for root in (target, *target.parents):
        if root == area:
            break
        marker = root / ".git"
        try:
            marker.lstat()
        except (FileNotFoundError, NotADirectoryError):
            continue
        return marker
    return None


def _registered_checkout(root: Path, scopes: tuple[Path, ...]) -> Path | None:
    admin = _administration(root)
    if admin is None or not any(admin.is_relative_to(scope) for scope in scopes):
        return None
    common = admin.parent.parent
    if admin.parent.name != "worktrees" or common.name != ".git":
        return None
    _verify_registration(root, admin, common)
    return root


def _administration(root: Path) -> Path | None:
    with (root / ".git").open("rb") as pointer:
        contents = pointer.read(_MAX_POINTER_BYTES + 1)
    if len(contents) > _MAX_POINTER_BYTES:
        raise WorktreeScopeError("Refusing an oversized worktree Git pointer")
    line = contents.rstrip(b"\r\n")
    if not line.startswith(b"gitdir: "):
        return None
    location = os.fsdecode(line.removeprefix(b"gitdir: "))
    return (root / location).resolve()


def _verify_registration(root: Path, admin: Path, common: Path) -> None:
    details = git(
        root,
        "rev-parse",
        "--path-format=absolute",
        "--show-toplevel",
        "--git-dir",
        "--git-common-dir",
    )
    expected = b"".join(os.fsencode(path) + b"\n" for path in (root, admin, common))
    if details != expected:
        raise WorktreeScopeError("Git worktree identity does not match the approved repository")
    entries = git(common.parent, "--git-dir", str(common), "worktree", "list", "--porcelain", "-z")
    if b"worktree " + os.fsencode(root) not in entries.split(b"\0"):
        raise WorktreeScopeError("Git worktree is not registered at this path")
