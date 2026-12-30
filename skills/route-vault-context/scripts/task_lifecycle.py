"""Bind active tasks and delayed hook events to a specific checkout."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import tempfile

from policy_diff import git


def checkout_identity(root: Path) -> str:
    """Distinguish a recreated checkout even when its Git revision is identical."""
    root = root.resolve(strict=True)
    pointer = root / ".git"
    if pointer.is_symlink() or not pointer.exists():
        raise ValueError("Expected a Git checkout with a local administrative entry")
    admin = _git_directory(root)
    if pointer.is_file():
        _verify_worktree(root)
    identity = [str(root), str(admin), *(_file_identity(p) for p in (root, pointer, admin))]
    return hashlib.sha256(json.dumps(identity).encode()).hexdigest()


def _git_directory(root: Path) -> Path:
    details = git(root, "rev-parse", "--show-toplevel", "--absolute-git-dir").splitlines()
    if len(details) != 2 or Path(os.fsdecode(details[0])) != root:
        raise ValueError("Expected the root of the registered Git checkout")
    return Path(os.fsdecode(details[1])).resolve(strict=True)


def _verify_worktree(root: Path) -> None:
    entries = git(root, "worktree", "list", "--porcelain", "-z").split(b"\0")
    if b"worktree " + os.fsencode(root) not in entries:
        raise ValueError("Git worktree registration changed")


def _file_identity(path: Path) -> tuple[int, int, float]:
    info = path.stat()
    return info.st_dev, info.st_ino, getattr(info, "st_birthtime", 0.0)


def archive_path(directory: Path, task: str) -> Path:
    if not re.fullmatch("[a-f0-9]{32}", task):
        raise ValueError("Expected an exact verification task ID")
    return directory / "history" / f"{task}.json"


def write_snapshot(path: Path, content: bytes) -> None:
    """Publish only complete snapshots. A retry must match the archived bytes."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as temporary:
        candidate = Path(temporary) / "record"
        candidate.write_bytes(content)
        try:
            os.link(candidate, path)
        except FileExistsError:
            if path.read_bytes() != content:
                raise ValueError("Archive conflicts with the active record") from None


def save_marker(directory: Path, root: Path, task: str) -> None:
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    marker = directory / marker_name(root, task)
    if not marker.exists():
        write_snapshot(marker, os.fsencode(root))


def marker_name(root: Path, task: str) -> str:
    key = hashlib.sha256(os.fsencode(root)).hexdigest()
    return f"{key}-{task}" if task else key


def marker_root(marker: Path) -> Path:
    root = Path(os.fsdecode(marker.read_bytes()))
    if not root.is_absolute():
        raise ValueError("Expected an absolute checkout marker")
    key = hashlib.sha256(os.fsencode(root)).hexdigest()
    if marker.name.partition("-")[0] != key:
        raise ValueError("Checkout marker does not match its path")
    return root


def marker_id(marker: Path) -> str:
    task = marker.name.partition("-")[2]
    if task and not re.fullmatch("[a-f0-9]{32}", task):
        raise ValueError("Invalid task marker")
    return task
