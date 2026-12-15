"""Read-only preview of Codex apply_patch operations for Python policy checks."""

from __future__ import annotations

import os
import re
import stat
from pathlib import Path

_HEADER = re.compile(r"^\*\*\* (Add|Update|Delete) File: (.+)$", re.MULTILINE)
_MAX_BYTES = 2 * 1024 * 1024
_PYTHON = {".py", ".pyi"}


def _source(root: Path, target: Path) -> str | None:
    """Return text, or None for a missing file. Never traverse a symlink."""
    parts = target.relative_to(root).parts
    if not parts or ".." in parts or not hasattr(os, "O_NOFOLLOW"):
        raise ValueError("Cannot safely open target")
    flags = os.O_RDONLY | os.O_NOFOLLOW
    directory = os.open(root, flags | os.O_DIRECTORY)
    try:
        for part in parts[:-1]:
            child = os.open(part, flags | os.O_DIRECTORY, dir_fd=directory)
            os.close(directory)
            directory = child
        entry = os.stat(parts[-1], dir_fd=directory, follow_symlinks=False)
        if not stat.S_ISREG(entry.st_mode) or entry.st_size > _MAX_BYTES:
            raise ValueError("Unsupported file")
        descriptor = os.open(parts[-1], flags | os.O_NONBLOCK, dir_fd=directory)
        with os.fdopen(descriptor, "rb") as source:
            if not os.path.samestat(entry, os.fstat(descriptor)):
                raise ValueError("Target changed during preview")
            content = source.read(_MAX_BYTES + 1)
            if len(content) > _MAX_BYTES:
                raise ValueError("Preview too large")
            return content.decode("utf-8")
    except FileNotFoundError:
        return None
    finally:
        os.close(directory)


def _unique_position(lines: list[str], context: list[str], start: int) -> int | None:
    found = None
    for index in range(start, len(lines) - len(context) + 1):
        if (
            lines[index] == context[0]
            and lines[index : index + len(context)] == context
        ):
            if found is not None:
                return None
            found = index
    return found


def _update(before: str, body: list[str]) -> str | None:
    """Use exact ordered context. Leave uncertain or fuzzy matches to post-edit checks."""
    lines = before.splitlines()
    result: list[str] = []
    start = index = 0
    while index < len(body):
        header = body[index]
        if header == "@@" or header.startswith("@@ "):
            index += 1
            if header.startswith("@@ "):
                anchor = _unique_position(lines, [header[3:]], start)
                if anchor is None:
                    return None
                result.extend(lines[start : anchor + 1])
                start = anchor + 1
        old: list[str] = []
        new: list[str] = []
        while index < len(body) and not body[index].startswith(("@@", "***")):
            line = body[index] or " "
            if line[0] not in "+- ":
                return None
            if line[0] != "+":
                old.append(line[1:])
            if line[0] != "-":
                new.append(line[1:])
            index += 1
        if not (old or new):
            return None
        position: int | None
        if index < len(body) and body[index] == "*** End of File":
            index += 1
            position = len(lines) - len(old)
            if index != len(body) or position < start or lines[position:] != old:
                return None
        elif old:
            position = _unique_position(lines, old, start)
            if position is None:
                return None
        else:
            position = len(lines)
        result.extend(lines[start:position])
        result.extend(new)
        start = position + len(old)
    result.extend(lines[start:])
    return "".join(line + "\n" for line in result)


def preview(cwd: Path, patch: str) -> list[tuple[Path, str, str | None]]:
    """Return (absolute path, before, after). None means preview unavailable."""
    root = cwd.absolute()
    patch = patch.replace("\r\n", "\n").strip()
    if not patch.startswith("*** Begin Patch\n") or not patch.endswith(
        "\n*** End Patch"
    ):
        return []
    parts = _HEADER.split(patch.removesuffix("\n*** End Patch"))
    changes: list[tuple[Path, str, str | None]] = []
    for index in range(1, len(parts), 3):
        operation, name, chunk = parts[index : index + 3]
        path = root / name.strip()
        body = chunk.strip("\n").splitlines()
        dest = path
        if operation == "Update" and body and body[0].startswith("*** Move to: "):
            dest = root / body.pop(0).removeprefix("*** Move to: ").strip()
        if path.suffix not in _PYTHON and dest.suffix not in _PYTHON:
            continue
        before = ""
        after: str | None = None
        try:
            source = _source(root, path)
            before = source or ""
            if (
                operation == "Add"
                and source is None
                and all(line.startswith("+") for line in body)
            ):
                after = "".join(line[1:] + "\n" for line in body)
            elif operation == "Delete" and source is not None and not body:
                after = ""
            elif (
                operation == "Update"
                and source is not None
                and (dest == path or _source(root, dest) is None)
            ):
                after = _update(source, body)
        except (OSError, ValueError):
            after = None
        if path != dest and path.suffix in _PYTHON:
            changes.append((path, before, "" if after is not None else None))
        if dest.suffix in _PYTHON:
            changes.append((dest, before if path.suffix in _PYTHON else "", after))
    return changes
