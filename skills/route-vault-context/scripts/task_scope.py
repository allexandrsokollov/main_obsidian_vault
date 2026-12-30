"""Select exact task bindings for Stop independently of permanent history."""

from collections.abc import Iterator
from contextlib import contextmanager
import fcntl
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from hook_observation import Call
from task_lifecycle import marker_id, marker_name, marker_root, save_marker


def _path(state: Path) -> Path:
    return state.with_name("active-" + state.name + ".json")


def initialized(state: Path) -> bool:
    return _path(state).exists()


def selected(state: Path) -> dict[str, str] | None:
    """Return marker names and checkout paths without scanning historical markers."""
    path = _path(state)
    try:
        raw = json.loads(path.read_bytes())
    except FileNotFoundError:
        return None
    return _bindings(raw)


def _bindings(raw: object) -> dict[str, str]:
    if not isinstance(raw, dict):
        raise ValueError("Invalid task scope")
    for name, location in raw.items():
        _validate(name, location)
    return raw


def _validate(name: str, location: object) -> None:
    if not isinstance(location, str) or not Path(location).is_absolute():
        raise ValueError("Invalid checkout in task scope")
    if marker_name(Path(location), marker_id(Path(name))) != name:
        raise ValueError("Invalid task binding")


@contextmanager
def _locked(path: Path) -> Iterator[None]:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with path.with_suffix(".lock").open("a", encoding="ascii") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def _save(path: Path, content: object) -> None:
    with TemporaryDirectory(dir=path.parent) as folder:
        draft = Path(folder) / "active"
        draft.write_text(json.dumps(content), encoding="ascii")
        draft.replace(path)


@contextmanager
def _update(state: Path) -> Iterator[dict[str, str]]:
    path = _path(state)
    with _locked(path):
        members = selected(state) or {}
        yield members
        _save(path, members)


def enroll(state: Path, root: Path, task: str, *, independent: bool = False) -> None:
    """Register an observed write, a successful begin or a joined assignment."""
    name = marker_name(root, task)
    with _update(state) as members:
        if name not in members:
            save_marker(state, root, task)
        if marker_root(state / name) != root:
            raise ValueError("Invalid checkout marker")
        if independent:
            members.clear()
        if task:
            members.pop(marker_name(root, ""), None)
        members[name] = str(root)


def retire(state: Path, root: Path, task: str) -> None:
    """Release only an archived binding. Leave the marker and record intact."""
    with _update(state) as members:
        members.pop(marker_name(root, task), None)


def _reads(state: Path) -> Path:
    return state.with_name("reads-" + state.name + ".json")


def observed_reads(state: Path, turn: str) -> dict[str, str]:
    """Only claims in the observing turn can use these read-only bindings."""
    try:
        record = json.loads(_reads(state).read_bytes())
    except FileNotFoundError:
        return {}
    if not isinstance(record, dict) or set(record) != {"turn", "members"}:
        raise ValueError("Invalid read observations")
    return _bindings(record["members"]) if record["turn"] == turn else {}


def observe_read(state: Path, turn: str, call: Call) -> None:
    if not call.task or initialized(state):
        return
    path = _reads(state)
    with _locked(path):
        members = observed_reads(state, turn)
        members[marker_name(call.root, call.task)] = str(call.root)
        _save(path, {"turn": turn, "members": members})


def _pending(state: Path) -> Path:
    return state.with_name("pending-" + state.name)


def observe_write(state: Path, call: Call) -> None:
    """Keep a possible write in scope until the corresponding PostToolUse."""
    save_marker(_pending(state) / call.key, call.root, call.task)


def finish_write(state: Path, call: Call) -> None:
    pending = _pending(state) / call.key
    marker = pending / marker_name(call.root, call.task)
    if marker.exists():
        marker.unlink()
        if not any(pending.iterdir()):
            pending.rmdir()


def pending_writes(state: Path) -> dict[str, str]:
    return {marker.name: str(marker_root(marker)) for marker in _pending(state).glob("*/*")}
