"""Track overlapping tool calls per checkout and task without saving command text."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass
import fcntl
import hashlib
import json
import os
from pathlib import Path
import tempfile


def _digest(value: str) -> str:
    return hashlib.sha256(os.fsencode(value)).hexdigest()


def _directory(root: Path) -> Path:
    home = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex"))
    return home / "vault-hook-state" / ("calls-" + _digest(str(root)))


def pending_calls(root: Path, task: str) -> bool:
    return any(_directory(root).glob(f"{task}-*.json"))


@dataclass(frozen=True, slots=True)
class Call:
    root: Path
    task: str
    actor: str
    identifier: str

    @property
    def key(self) -> str:
        return _digest(json.dumps([self.actor, self.identifier]))

    @property
    def path(self) -> Path:
        return _directory(self.root) / f"{self.task}-{self.key}.json"


@dataclass(slots=True)
class Observation:
    before: dict[str, str]
    targets: list[str]
    read_only: bool
    witnesses: dict[str, str | None]


@contextmanager
def locked(root: Path) -> Iterator[None]:
    folder = _directory(root)
    folder.mkdir(parents=True, mode=0o700, exist_ok=True)
    with (folder / "lock").open("a", encoding="ascii") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def _save(path: Path, observation: Observation) -> None:
    with tempfile.TemporaryDirectory(dir=path.parent) as directory:
        draft = Path(directory) / "observation"
        draft.write_text(json.dumps(asdict(observation)), encoding="ascii")
        draft.replace(path)


def start(call: Call, initial: dict[str, str], targets: list[str], read_only: bool) -> None:
    if call.path.exists():
        raise ValueError("Tool call already in progress")
    _save(call.path, Observation(initial, targets, read_only, {}))


@dataclass(slots=True)
class Changes:
    paths: list[Path]
    ambiguous: list[Path]


def _read(path: Path) -> Observation:
    return Observation(**json.loads(path.read_text(encoding="ascii")))


def _changes(before: dict[str, str], after: dict[str, str]) -> list[str]:
    return sorted(
        name for name in before.keys() | after.keys() if before.get(name) != after.get(name)
    )


def _writers(calls: dict[Path, Observation], name: str) -> list[Path]:
    return [
        path
        for path, observation in calls.items()
        if not observation.read_only and (not observation.targets or name in observation.targets)
    ]


def _assign_change(
    calls: dict[Path, Observation], current: Path, name: str, fingerprint: str | None
) -> str:
    """A reader can see the same change before or after its writer finishes."""
    if len(calls) == 1 and not calls[current].read_only:
        return "observed"
    writers = _writers(calls, name)
    if len(writers) != 1:
        return "ambiguous"
    writer = writers[0]
    if writer != current:
        calls[writer].witnesses[name] = fingerprint
        return "pending"
    for other, observation in calls.items():
        if other != current:
            _advance_reader(observation, name, fingerprint)
    return "observed"


def _advance_reader(observation: Observation, name: str, fingerprint: str | None) -> None:
    if fingerprint is None:
        observation.before.pop(name, None)
    else:
        observation.before[name] = fingerprint


def review(call: Call, final: dict[str, str]) -> Changes | None:
    if not call.path.exists():
        return None
    calls = {p: _read(p) for p in call.path.parent.glob(f"{call.task}-*.json")}
    changes = _classify_changes(call, calls, final)
    for path, observation in calls.items():
        if path != call.path:
            _save(path, observation)
    return changes


def _classify_changes(call: Call, calls: dict[Path, Observation], final: dict[str, str]) -> Changes:
    current = calls[call.path]
    changes = Changes([], _conflicts(call.root, current, final))
    for name in _changes(current.before, final):
        action = _assign_change(calls, call.path, name, final.get(name))
        if action == "observed":
            changes.paths.append(call.root / name)
        if action == "ambiguous":
            changes.ambiguous.append(call.root / name)
    return changes


def _conflicts(root: Path, current: Observation, final: dict[str, str]) -> list[Path]:
    return [
        root / name for name, expected in current.witnesses.items() if expected != final.get(name)
    ]


def finish(call: Call) -> None:
    call.path.unlink()


def stale_call(call: Call) -> bool:
    return any(call.path.parent.glob(f"*-{call.key}.json"))


def _worker_path(root: Path, task: str, actor: str) -> Path:
    return _directory(root) / f"worker-{task}-{_digest(actor)}"


def remember_issue(call: Call, issue: str) -> None:
    path = _worker_path(call.root, call.task, call.actor)
    path.mkdir(mode=0o700, exist_ok=True)
    (path / _digest(issue)).touch()


def concerns_worker(root: Path, task: str, actor: str, issue: str) -> bool:
    return (_worker_path(root, task, actor) / _digest(issue)).is_file()


def _group_path(call: Call, revision: str, reason: str) -> Path:
    key = _digest(json.dumps([call.task, revision, reason]))
    return _directory(call.root) / f"finding-{key}"


def observed_issue(call: Call, revision: str, reason: str, active: list[str]) -> str:
    path = _group_path(call, revision, reason)
    if not path.is_file():
        return ""
    item = path.read_text(encoding="ascii")
    return item if f"{item} {reason}" in active else ""


def remember_observation(call: Call, revision: str, reason: str, item: str) -> None:
    _group_path(call, revision, reason).write_text(item, encoding="ascii")
