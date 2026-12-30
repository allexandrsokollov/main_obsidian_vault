"""Bind Python writers to one checkout, verification task and set of files."""

from __future__ import annotations

import argparse
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass, replace
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile

import vault_check
from worktree_scope import linked_checkout

_HEADER = "Vault-Write:"
_PYTHON = re.compile(r"\b(?:python|pytest)\b|\.pyi?\b", re.IGNORECASE)
_EDIT = re.compile(
    r"\b(?:edit|implement|write|modify|change|patch|refactor|fix|add|update)\b", re.IGNORECASE
)
_NO_EDITS = re.compile(r"\b(?:do not|never|no) (?:edit|modify|write|change|patch)\b", re.IGNORECASE)
_ID = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,127}")
_FIELDS = {"task", "checkout", "base", "owner", "files", "exclusions", "checks"}


class AssignmentError(ValueError):
    """The supplied task or worker ownership failed an assignment check."""


@dataclass(frozen=True, slots=True)
class Assignment:
    task: str
    checkout: str
    base: str
    owner: str
    files: tuple[str, ...]
    exclusions: tuple[str, ...]
    checks: tuple[str, ...]
    session: str = ""


def validate_spawn(fields: dict[str, object], session: str, scopes: tuple[Path, ...]) -> str:
    """Return a denial reason or reserve the writer's paths before dispatch."""
    message = fields.get("message", fields.get("prompt", ""))
    if not isinstance(message, str):
        return "Expected a text assignment."
    try:
        return _reserve(message, session, scopes)
    except AssignmentError as exc:
        return f"Invalid Vault-Write assignment. {exc}"
    except (ValueError, OSError, RuntimeError) as exc:
        return f"Invalid Vault-Write assignment ({type(exc).__name__}). Check the task and scope."


def join(root: Path, task: str, session: str, owner: str) -> None:
    """Claim an existing assignment once, without replacing the parent's baseline."""
    _require_task(root, task)
    if not _ID.fullmatch(session) or vault_check.owns(root, session):
        raise AssignmentError("Use the worker session to join the shared task.")
    with _locked(root, task) as path:
        assignments = _read(path)
        claim = _claim(assignments, owner, session)
        assignments[owner] = replace(claim, session=session)
        vault_check.remember_checkout(session, root, expected_task=task)
        _save(path, assignments)


def permitted(root: Path, task: str, session: str, target: Path | None) -> bool:
    """Allow a joined worker to inspect its checkout or edit an assigned file."""
    if not session or not task or vault_check.token(root) != task:
        return False
    try:
        return _allows(root, task, session, target)
    except (OSError, ValueError, RuntimeError):
        return False


def _reserve(message: str, session: str, scopes: tuple[Path, ...]) -> str:
    lines = [
        line.removeprefix(_HEADER).strip()
        for line in message.splitlines()
        if line.startswith(_HEADER)
    ]
    if not lines:
        return _missing_assignment(message)
    if len(lines) != 1:
        return "Provide exactly one Vault-Write assignment."
    claim = _parse(json.loads(lines[0], object_pairs_hook=_unique_fields))
    root = Path(claim.checkout)
    _require_owner(root, claim, session, scopes)
    _require_safe_paths(root, claim)
    with _locked(root, claim.task) as path:
        assignments = _read(path)
        _require_available(assignments, claim)
        assignments[claim.owner] = claim
        _save(path, assignments)
    return ""


def _missing_assignment(message: str) -> str:
    if not _PYTHON.search(message):
        return ""
    if _EDIT.search(_NO_EDITS.sub("", message)):
        return "Python writers require a Vault-Write assignment."
    return ""


def _unique_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise AssignmentError("Duplicate assignment fields.")
    return fields


def _parse(value: object) -> Assignment:
    if not isinstance(value, dict) or value.keys() != _FIELDS:
        raise AssignmentError("Expected task, checkout, base, owner, files, exclusions and checks.")
    claim = Assignment(
        task=_text(value["task"]),
        checkout=_text(value["checkout"]),
        base=_text(value["base"]),
        owner=_text(value["owner"]),
        files=_list(value["files"]),
        exclusions=_list(value["exclusions"]),
        checks=_list(value["checks"]),
    )
    if not _ID.fullmatch(claim.owner) or not claim.files or not claim.checks:
        raise AssignmentError("Provide an owner, assigned files and required checks.")
    return claim


def _text(value: object) -> str:
    if not isinstance(value, str) or not value.strip() or value != value.strip():
        raise AssignmentError("Expected a nonempty string.")
    return value


def _list(value: object) -> tuple[str, ...]:
    if not isinstance(value, list):
        raise AssignmentError("Expected a list of strings.")
    return tuple(_text(item) for item in value)


def _require_task(root: Path, task: str) -> None:
    if not task or vault_check.token(root) != task:
        raise AssignmentError("The verification task is missing or stale.")


def _require_owner(root: Path, claim: Assignment, session: str, scopes: tuple[Path, ...]) -> None:
    if not root.is_absolute() or root.resolve(strict=True) != root or str(root) != claim.checkout:
        raise AssignmentError("Use a canonical checkout path.")
    if (
        not any(root.is_relative_to(scope) for scope in scopes)
        and linked_checkout(root, scopes) != root
    ):
        raise AssignmentError("The checkout is outside the configured scope.")
    _require_task(root, claim.task)
    if not vault_check.owns(root, session) or vault_check.base(root) != claim.base:
        raise AssignmentError("Use the active parent's checkout and base revision.")


def _require_safe_paths(root: Path, claim: Assignment) -> None:
    for name in (*claim.files, *claim.exclusions):
        _require_relative(root, name)
    for name in claim.files:
        if any(Path(name).is_relative_to(exclusion) for exclusion in claim.exclusions):
            raise AssignmentError("An assigned file is excluded.")
    if len(set(claim.files)) != len(claim.files):
        raise AssignmentError("Duplicate file ownership.")


def _require_relative(root: Path, name: str) -> None:
    relative = Path(name)
    if relative.is_absolute() or relative.as_posix() != name or not relative.parts:
        raise AssignmentError("Use a canonical repository-relative path.")
    if ".." in relative.parts or ".git" in relative.parts:
        raise AssignmentError("The assignment must stay inside the checkout.")
    target = root / relative
    if target.resolve() != target:
        raise AssignmentError("Refusing a symlinked assignment path.")
    if any(
        (parent / ".git").exists()
        for parent in target.parents
        if parent != root and parent.is_relative_to(root)
    ):
        raise AssignmentError("Refusing a nested checkout.")


def _require_available(assignments: dict[str, Assignment], claim: Assignment) -> None:
    previous = assignments.get(claim.owner)
    if previous is not None and previous != claim:
        raise AssignmentError("The owner already has an assignment.")
    for other in assignments.values():
        if other.owner != claim.owner and not set(claim.files).isdisjoint(other.files):
            raise AssignmentError("A file already belongs to another worker.")


def _claim(assignments: dict[str, Assignment], owner: str, session: str) -> Assignment:
    claim = assignments.get(owner)
    if claim is None or claim.session not in ("", session):
        raise AssignmentError("The assignment is missing or already claimed.")
    if any(other.session == session and other.owner != owner for other in assignments.values()):
        raise AssignmentError("The worker already owns an assignment.")
    return claim


def _allows(root: Path, task: str, session: str, target: Path | None) -> bool:
    assignments = _read(_path(root, task))
    for claim in assignments.values():
        if claim.session == session:
            return target is None or _matches(root, claim, target)
    return False


def _matches(root: Path, claim: Assignment, target: Path) -> bool:
    if not target.is_relative_to(root):
        return False
    name = target.relative_to(root).as_posix()
    _require_relative(root, name)
    return name in claim.files


def _path(root: Path, task: str) -> Path:
    home = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex"))
    key = hashlib.sha256(json.dumps([str(root), task]).encode()).hexdigest()
    return home / "vault-assignments" / f"{key}.json"


@contextmanager
def _locked(root: Path, task: str) -> Iterator[Path]:
    path = _path(root, task)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with path.with_suffix(".lock").open("a", encoding="utf-8") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield path


def _read(path: Path) -> dict[str, Assignment]:
    if not path.is_file():
        return {}
    records = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_unique_fields)
    if not isinstance(records, dict):
        raise AssignmentError("Expected a mapping of assignment owners.")
    return {owner: _restore(owner, record) for owner, record in records.items()}


def _restore(owner: str, record: object) -> Assignment:
    if not isinstance(record, dict) or not isinstance(record.get("session"), str):
        raise AssignmentError("Expected a stored worker session.")
    session = record.pop("session")
    claim = _parse(record)
    if claim.owner != owner or (session and not _ID.fullmatch(session)):
        raise AssignmentError("The stored assignment identity is invalid.")
    return replace(claim, session=session)


def _save(path: Path, assignments: dict[str, Assignment]) -> None:
    with tempfile.NamedTemporaryFile(
        "w", dir=path.parent, delete=False, encoding="utf-8"
    ) as stream:
        json.dump({owner: asdict(claim) for owner, claim in assignments.items()}, stream)
    os.replace(stream.name, path)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("join",))
    parser.add_argument("task")
    parser.add_argument("owner")
    args = parser.parse_args()
    try:
        join(Path.cwd().resolve(), args.task, os.environ.get("CODEX_THREAD_ID", ""), args.owner)
    except AssignmentError as exc:
        sys.stderr.write(f"Unable to join the shared task: {exc}\n")
        return 1
    except (ValueError, OSError, RuntimeError) as exc:
        sys.stderr.write(f"Unable to read worker assignments ({type(exc).__name__}).\n")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
