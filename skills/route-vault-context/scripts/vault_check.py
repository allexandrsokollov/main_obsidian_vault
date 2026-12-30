"""Explicit verification receipts per checkout. Hooks only inspect local evidence."""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass, field, replace
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shlex
import subprocess
import sys
import tempfile

if __name__ == "__main__" and sys.flags.isolated:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from check_commands import verification_command
from hook_observation import locked as observation_lock, pending_calls
from policy_diff import debt, findings
from quality_gates import Verification, complete_test_run, require_project_policy
from route_guidance import policy_baseline, policy_fingerprints
import task_lifecycle
import task_scope
from vault_core import VaultError

MODES = ("change", "fix", "feature")
REQUIRED = ("test", "format", "lint", "mypy", "basedpyright")
COMMANDS = {
    "red": ("pytest",),
    "test": ("pytest", "unittest"),
    "related": ("pytest",),
    "suite": ("pytest",),
    "lint": ("ruff check",),
    "format": ("ruff format",),
    "mypy": ("mypy",),
    "basedpyright": ("basedpyright",),
    "mutation": ("mutmut run", "make mutation"),
}
CONFIG = {
    ".coveragerc",
    "setup.cfg",
    "tox.ini",
    "pyproject.toml",
    "pytest.ini",
    "mypy.ini",
    ".mypy.ini",
    "pyrightconfig.json",
    "basedpyrightconfig.json",
    "ruff.toml",
    ".ruff.toml",
    "Pipfile",
    "Makefile",
    ".python-version",
    "mutmut_config.py",
}
READ_ERRORS = (OSError, ValueError, TypeError, subprocess.SubprocessError, VaultError)


@dataclass(slots=True)
class Record:
    kind: str
    nonce: str
    base: str
    files: dict[str, str]
    receipts: dict[str, dict[str, str]] = field(default_factory=dict)
    failed: dict[str, str] = field(default_factory=dict)
    blocked: dict[str, str] = field(default_factory=dict)
    node: str = ""
    red_hash: str = ""
    owner: str = ""
    suite: list[str] = field(default_factory=list)
    resolved: dict[str, str] = field(default_factory=dict)
    baseline_findings: dict[str, list[str]] = field(default_factory=dict)
    checkout: str = ""
    closed_digest: str = ""


@dataclass(slots=True)
class HistoricalFindings:
    task: str
    failed: list[str]
    blocked: list[str]


@dataclass(slots=True)
class AuditEntry:
    marker: str
    checkout: str
    task: str
    selected: bool
    state: str
    result: Verification
    historical: HistoricalFindings | None = None


def _record_path(root: Path) -> Path:
    home = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex"))
    key = hashlib.sha256(os.fsencode(root.resolve())).hexdigest()
    return home / "vault-checks" / f"{key}.json"


def _read(root: Path) -> Record | None:
    path = _record_path(root)
    if not path.is_file():
        return None
    state = _read_record(path)
    if state.closed_digest:
        raise ValueError("A closed record cannot authorize work")
    if state.checkout and state.checkout != task_lifecycle.checkout_identity(root):
        raise ValueError("Checkout identity changed. Preserve the original task.")
    return state


def _read_record(path: Path) -> Record:
    state = Record(**json.loads(path.read_text(encoding="utf-8")))
    if (
        state.kind not in MODES
        or not re.fullmatch("(?:[a-f0-9]{40}(?:[a-f0-9]{24})?)?", state.base)
        or not isinstance(state.files, dict)
        or not isinstance(state.baseline_findings, dict)
        or not isinstance(state.receipts, dict)
        or not isinstance(state.failed, dict)
        or not isinstance(state.blocked, dict)
        or not re.fullmatch("[a-f0-9]{32}", state.nonce)
        or not isinstance(state.owner, str)
        or not isinstance(state.suite, list)
        or not isinstance(state.resolved, dict)
        or not isinstance(state.node, str)
        or not isinstance(state.red_hash, str)
        or not re.fullmatch(r"(?:[a-f0-9]{64})?", state.checkout)
        or not re.fullmatch(r"(?:[a-f0-9]{64})?", state.closed_digest)
    ):
        raise ValueError("Invalid verification record")
    for name in state.files:
        if Path(name).is_absolute() or ".." in Path(name).parts:
            raise ValueError("Invalid baseline path")
    for result in state.receipts.values():
        if not isinstance(result, dict) or "digest" not in result:
            raise ValueError("Invalid receipt")
    return state


def _save(root: Path, state: Record, *, independent: bool = False) -> None:
    path = _record_path(root)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        "w", dir=path.parent, delete=False, encoding="utf-8"
    ) as stream:
        json.dump(asdict(state), stream)
    os.replace(stream.name, path)
    _enroll_owner(root, state, independent=independent)


def _actor_state(root: Path, actor: str) -> Path:
    return actor_directory(_record_path(root).parent.parent / "vault-hook-state", actor)


def _enroll_owner(root: Path, state: Record, *, independent: bool) -> None:
    if state.owner != "local-cli":
        task_scope.enroll(
            _actor_state(root, state.owner), root, state.nonce, independent=independent
        )


def _retire_owner(root: Path, state: Record) -> None:
    if state.owner and state.owner != "local-cli":
        task_scope.retire(_actor_state(root, state.owner), root, state.nonce)


def remember_checkout(actor: str, root: Path, *, expected_task: str) -> None:
    path = _record_path(root)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with path.with_suffix(".lock").open("a", encoding="utf-8") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        state = _read(root)
        task = state.nonce if state else ""
        if expected_task != task:
            raise ValueError("The observed task is no longer active")
        task_scope.enroll(_actor_state(root, actor), root, task)


def marker_root(marker: Path) -> Path:
    return task_lifecycle.marker_root(marker)


def current_task(root: Path, actor: str, *, acceptance: bool) -> str | None:
    """Recover current evidence for pre-upgrade owners and explicit foreign checks."""
    state = _read(root)
    if state and (state.owner == actor or acceptance):
        return state.nonce
    return None


def marker_task(marker: Path, root: Path) -> str | None:
    """Resolve only this actor's task. Never attach a delayed event to a successor."""
    task = task_lifecycle.marker_id(marker)
    if not task:
        return _legacy_marker_task(marker, _read(root))
    return bound_task(root, task)


def bound_task(root: Path, task: str) -> str | None:
    if not task:
        return ""
    state = _read(root)
    if state and state.nonce == task:
        return task
    archive = task_lifecycle.archive_path(_record_path(root).parent, task)
    if archive.is_file() and _read_record(archive).nonce == task:
        return None
    raise ValueError("The remembered task is missing. Review the checkout history.")


def _legacy_marker_task(marker: Path, state: Record | None) -> str | None:
    if any(marker.parent.glob(f"{marker.name}-*")):
        return None
    if not state:
        return ""
    if (
        not state.checkout
        and state.owner
        and marker.parent == actor_directory(marker.parent.parent, state.owner)
    ):
        return state.nonce
    raise ValueError("Unbound checkout marker. Review ownership and task history.")


def _audit() -> int:
    """Inspect the actor's permanent markers from any directory without changing scope."""
    state = _actor_state(Path.cwd(), _identity())
    members = task_scope.selected(state) or {}
    entries = [_audit_entry(state / name, members) for name in _marker_names(state, members)]
    _print_audit(entries)
    return int(any(entry.result.outcome != "PASSED" for entry in entries))


def _marker_names(state: Path, members: dict[str, str]) -> list[str]:
    names = set(members)
    if state.exists():
        names.update(
            marker.name for marker in state.iterdir() if not marker.name.startswith("tool-")
        )
    return sorted(names)


def _print_audit(entries: list[AuditEntry]) -> None:
    sys.stdout.write(json.dumps({"entries": [_audit_report(entry) for entry in entries]}) + "\n")


def _audit_report(entry: AuditEntry) -> dict[str, object]:
    report = asdict(entry)
    report["outcome"] = entry.result.outcome
    return report


def _audit_entry(marker: Path, members: dict[str, str]) -> AuditEntry:
    name = marker.name
    entry = AuditEntry(
        name, members.get(name, ""), "", name in members, "invalid", Verification([])
    )
    try:
        entry.task = task_lifecycle.marker_id(marker)
        root = marker_root(marker)
        entry.checkout = str(root)
        entry.state, entry.result = _audit_task(root, entry.task)
        if entry.state in {"unavailable", "identity-changed"}:
            entry.historical = _historical_findings(marker, root, entry.task)
    except READ_ERRORS:
        entry.result = Verification([], blocked=["Check task identity and history"])
    return entry


def _historical_findings(marker: Path, root: Path, task: str) -> HistoricalFindings | None:
    """Read only stored manual findings bound to this owner and task, without Git."""
    record = _historical_record(root, task)
    if not record or record.owner != _identity():
        return None
    if not task and not _unique_legacy_marker(marker, record):
        return None
    return HistoricalFindings(
        record.nonce, list(record.failed.values()), list(record.blocked.values())
    )


def _historical_record(root: Path, task: str) -> Record | None:
    path = _record_path(root)
    current = _read_record(path) if path.is_file() else None
    if not task or (current and current.nonce == task):
        return current
    archive = task_lifecycle.archive_path(path.parent, task)
    if not archive.is_file():
        return None
    record = _read_record(archive)
    return record if record.nonce == task else None


def _unique_legacy_marker(marker: Path, record: Record) -> bool:
    return not record.checkout and not any(marker.parent.glob(f"{marker.name}-*"))


def _audit_task(root: Path, task: str) -> tuple[str, Verification]:
    if not root.is_dir():
        return "unavailable", Verification([], blocked=["Checkout unavailable"])
    path = _record_path(root)
    state = _read_record(path) if path.exists() else None
    if state and state.nonce == task:
        return _audit_active(root, state)
    if task:
        return _audit_archive(root, task)
    return "unbound", Verification([], blocked=["Review the unbound checkout marker"])


def _audit_active(root: Path, state: Record) -> tuple[str, Verification]:
    if state.checkout and state.checkout != task_lifecycle.checkout_identity(root):
        return "identity-changed", Verification([], blocked=["Checkout identity changed"])
    return "active", status(root, expected_task=state.nonce)


def _audit_archive(root: Path, task: str) -> tuple[str, Verification]:
    path = task_lifecycle.archive_path(_record_path(root).parent, task)
    if not path.is_file():
        return "missing", Verification([], blocked=["Missing verification record"])
    state = _read_record(path)
    if state.nonce != task:
        raise ValueError("Archive task identity changed")
    if state.checkout and state.checkout != task_lifecycle.checkout_identity(root):
        return "identity-changed", Verification([], blocked=["Checkout identity changed"])
    if state.closed_digest:
        return "closed", Verification([])
    return "archived", Verification([], blocked=["Replaced without verified closure"])


def actor_directory(directory: Path, actor: str) -> Path:
    return directory / ("checks-" + hashlib.sha256(actor.encode()).hexdigest())


def _git(root: Path, *args: str) -> str:
    if not (root / ".git").exists():
        raise ValueError("Run at the root of a Git checkout")
    cmd = ["git", "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null", *args]
    return subprocess.check_output(cmd, cwd=root, stderr=subprocess.DEVNULL, timeout=4).decode()


def _head(root: Path) -> str:
    head = _git(root, "rev-parse", "--revs-only", "HEAD").strip()
    if head and not re.fullmatch("[a-f0-9]{40}(?:[a-f0-9]{24})?", head):
        raise ValueError("Expected HEAD commit")
    return head


def base(root: Path) -> str:
    try:
        state = _read(root)
        return state.base if state else ""
    except READ_ERRORS:
        return ""


def verification_input(name: str) -> bool:
    filename = Path(name).name
    return (
        filename in CONFIG
        or name.endswith((".py", ".pyi", ".lock"))
        or filename.startswith(("requirements", "constraints"))
    )


def _snapshot(root: Path) -> dict[str, str]:
    names = _git(root, "ls-files", "--cached", "--others", "--exclude-standard", "-z")
    files: dict[str, str] = {}
    for name in names.split("\0"):
        path = root / name
        if not name:
            continue
        if not path.is_file():
            continue
        if path.resolve() != path:
            raise ValueError("Symlinked inputs require separate verification")
        with path.open("rb") as stream:
            files[name] = hashlib.file_digest(stream, "sha256").hexdigest()
    return files


def _digest(root: Path, files: dict[str, str]) -> str:
    # Bind even unchanged file contents to the reviewed revision and active policy.
    identity = (str(root), _head(root), files, _policy_version(), _environment(root))
    return hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()


def _vault_root() -> Path:
    folder = Path(__file__).resolve().parent
    manifest = folder.parent / ".vault-policy-install.json"
    if not manifest.exists():
        return folder.parents[2]
    command = shlex.split(json.loads(manifest.read_text(encoding="utf-8"))["command"])
    if command.count("--vault") != 1 or command[-1] == "--vault":
        raise ValueError("Expected a single vault in the managed installation")
    vault = Path(command[command.index("--vault") + 1])
    if not vault.is_absolute():
        raise ValueError("Expected an absolute vault path")
    return vault


def _policy_version() -> str:
    folder = Path(__file__).resolve().parent
    digest = hashlib.sha256()
    for script in sorted(folder.glob("*.py")):
        if not script.name.startswith("test_"):
            digest.update(script.name.encode())
            digest.update(script.read_bytes())
    digest.update(json.dumps(policy_baseline(_vault_root()), sort_keys=True).encode())
    return digest.hexdigest()


def _review_sources(root: Path, state: Record) -> str:
    sources = policy_fingerprints(_vault_root(), state.owner, root, state.nonce)
    return json.dumps(sources, sort_keys=True)


def _environment(root: Path) -> list[str]:
    # The checkout snapshot already covers locks, constraints and tracked configuration.
    env = root / ".venv"
    config = env / "pyvenv.cfg"
    if not config.is_file():
        return []
    versions = sorted(path.name for path in env.glob("lib/python*/site-packages/*.dist-info"))
    return [hashlib.sha256(config.read_bytes()).hexdigest(), *versions]


def owner(root: Path) -> str:
    state = _read(root)
    return state.owner if state else ""


def owns(root: Path, session: str) -> bool:
    return bool(session and owner(root) == session)


def report_violation(root: Path, task: str, reason: str, *, outcome: str = "failed") -> str | None:
    """Post-tool findings must also invalidate the parent's final receipts."""
    if outcome not in {"failed", "blocked"}:
        raise ValueError("Expected a failed or blocked observation")
    with _record_path(root).with_suffix(".lock").open("a", encoding="utf-8") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        state = _read(root)
        if state is not None and state.nonce == task:
            return _report(root, state, outcome, reason)
    return None


def _identity() -> str:
    return os.environ.get("CODEX_THREAD_ID") or "local-cli"


def _delta(state: Record, files: dict[str, str]) -> list[str]:
    return sorted(
        key for key in state.files.keys() | files.keys() if state.files.get(key) != files.get(key)
    )


def token(root: Path) -> str:
    """One workflow identity. Starting a new task invalidates earlier receipts."""
    try:
        state = _read(root)
        return state.nonce if state else ""
    except READ_ERRORS:
        return ""


def baseline_findings(root: Path) -> dict[str, list[str]]:
    try:
        state = _read(root)
        return state.baseline_findings if state else {}
    except READ_ERRORS:
        return {}


def changed(root: Path) -> list[Path]:
    return [path for path in changed_inputs(root) if path.suffix in {".py", ".pyi"}]


def changed_inputs(root: Path) -> list[Path]:
    try:
        state = _read(root)
        if not state:
            return []
        root = root.resolve()
        return [root / name for name in _delta(state, _snapshot(root))]
    except READ_ERRORS:
        return []


def _remaining(root: Path, state: Record, files: dict[str, str], *, key: str = "") -> list[str]:
    key = key or _digest(root, files)
    gates: list[str] = list(REQUIRED)
    if state.kind in {"fix", "feature"}:
        gates.append("related")
    if state.suite:
        gates.append("suite")
    missing = [gate for gate in gates if state.receipts.get(gate, {}).get("digest") != key]
    if state.kind in {"fix", "feature"}:
        if not state.node:
            missing.insert(0, "red")
        elif "review red" not in state.receipts:
            missing.insert(0, "review red")
        elif (
            state.red_hash != files.get(state.node.split("::")[0])
            and state.receipts.get("review red-test", {}).get("digest") != key
        ):
            missing.append("review changed RED test")
    if state.kind == "feature" or "mutation" in state.receipts:
        if state.receipts.get("mutation", {}).get("digest") != key:
            missing.append("mutation")
        elif state.receipts.get("review mutation", {}).get("digest") != key:
            missing.append("review mutation results")
    review = state.receipts.get("review requirements", {})
    if review.get("digest") != key or review.get("policy_sources") != _review_sources(root, state):
        missing.append("review requirements")
    return missing


def pending(root: Path) -> list[str]:
    try:
        state = _read(root)
        return _remaining(root, state, _snapshot(root.resolve())) if state else ["begin"]
    except READ_ERRORS:
        return ["verification unavailable"]


def _inspect_change(root: Path, state: Record, files: dict[str, str]) -> tuple[Verification, str]:
    key = _digest(root, files)
    paths = [root / name for name in _delta(state, files)]
    result = Verification(
        pending=_remaining(root, state, files, key=key),
        failed=list(state.failed.values()),
        blocked=list(state.blocked.values()),
    )
    if pending_calls(root, state.nonce):
        result.blocked.append("Outstanding tool calls require reconciliation")
    for issue in findings(root, paths, state.base, state.baseline_findings):
        target = result.blocked if ": check unavailable" in issue else result.issues
        target.append(issue)
    return result, key


def status(root: Path, *, expected_task: str | None = None) -> Verification:
    return _current_status(root, expected_task)[1]


def verification_snapshot(root: Path, *, expected_task: str) -> tuple[Verification, str]:
    """Identify the checked inputs and failed invocations without another checkout scan."""
    state, result, key = _current_status(root, expected_task)
    if state is None:
        return result, ""
    evidence = json.dumps([key, sorted(state.failed)])
    return result, hashlib.sha256(evidence.encode()).hexdigest()


def _current_status(
    root: Path, expected_task: str | None
) -> tuple[Record | None, Verification, str]:
    try:
        state = _read(root)
        if expected_task is not None and expected_task != (state.nonce if state else ""):
            return None, Verification(["task identity changed"]), ""
        if not state:
            return None, Verification(["begin"]), ""
        result, key = _inspect_change(root, state, _snapshot(root.resolve()))
        return state, result, key
    except READ_ERRORS as error:
        return None, Verification(["verification unavailable"], blocked=[type(error).__name__]), ""


def revision(root: Path) -> str:
    return _digest(root, _snapshot(root.resolve()))


def _tool(gate: str, argv: list[str]) -> list[str]:
    parts = verification_command(argv)
    if len(parts) >= 2 and re.fullmatch(r"python(?:3(?:\.\d+)?)?", parts[0]) and parts[1] == "-m":
        parts = parts[2:]
    elif parts[:1] == ["unittest"]:
        raise ValueError("Use python -m unittest")
    if not any(parts[: len(prefix.split())] == prefix.split() for prefix in COMMANDS[gate]):
        raise ValueError(f"Expected one of {COMMANDS[gate]}")
    excluded = {
        "-h",
        "-V",
        "--help",
        "--version",
        "--collect-only",
        "--co",
        "--fix",
        "--unsafe-fixes",
        "--fix-only",
        "--exit-zero",
        "--diff",
        "--statistics",
        "--show-files",
        "--show-settings",
        "--show-config",
        "--dry-run",
        "--exit-non-zero-on-fix",
        "--verifytypes",
        "--show-traceback",
        "--show-sources",
        "--writebaseline",
        "--createstub",
        "--plugins",
        "--fixtures",
        "--markers",
        "--trace-config",
        "--explain",
        "--init",
    }
    if any(arg.split("=")[0] in excluded for arg in parts):
        raise ValueError("Expected a non-mutating verification command")
    if parts[:2] == ["make", "mutation"] and len(parts) != 2:
        raise ValueError("Expected make mutation")
    require_project_policy(parts)
    if gate == "format" and "--check" not in parts:
        raise ValueError("Use ruff format --check")
    if os.environ.get("PYTHONPATH"):
        raise ValueError("Remove PYTHONPATH before canonical verification")
    return parts


def _red_target(state: Record, files: dict[str, str], parts: list[str]) -> str:
    nodes = [arg for arg in parts if "::" in arg and not arg.startswith("-")]
    if state.kind not in {"fix", "feature"} or len(nodes) != 1:
        raise ValueError("RED requires begin fix or feature and a single pytest node")
    name = nodes[0].split("::")[0]
    path = Path(name)
    if (
        name not in files
        or path.suffix != ".py"
        or not (
            "tests" in path.parts or path.name.startswith("test_") or path.name.endswith("_test.py")
        )
        or _delta(state, files) != [name]
    ):
        raise ValueError("RED requires only the targeted test file to change since begin")
    return nodes[0]


def _run_tool(argv: list[str]) -> tuple[int, str]:
    result = subprocess.run(
        argv,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        check=False,
        text=True,
        errors="replace",
    )
    sys.stdout.write(result.stdout)
    return result.returncode, re.sub(r"\x1b\[[0-9;]*m", "", result.stdout)


def _validate_red(node: str, code: int, output: str) -> bool:
    return bool(
        code == 1
        and re.search(rf"^FAILED {re.escape(node)}(?: -|$)", output, re.MULTILINE)
        and re.search(r"^E\s+(?:assert |AssertionError)", output, re.MULTILINE)
        and not re.search(r"\b(?:ERROR|ImportError|ModuleNotFoundError)\b", output)
    )


def _verify(root: Path, state: Record, gate: str, argv: list[str]) -> int:
    if gate == "related" and state.kind == "change":
        raise ValueError("The related gate requires a fix or feature. Use the declared suite.")
    if gate == "suite" and not state.suite:
        raise ValueError("Declare mandatory suite paths at begin before using the suite gate")
    if gate == "red" and state.kind not in {"fix", "feature"}:
        raise ValueError("RED requires begin fix or feature")
    if gate == "red" and state.node:
        raise ValueError("RED is already recorded. Review any subsequent test changes.")
    try:
        return _execute_gate(root, state, gate, argv)
    except READ_ERRORS as error:
        reason = str(error) if isinstance(error, ValueError) else type(error).__name__
        _invalidate(state)
        state.blocked[gate] = f"{gate}: {reason}"
        _save(root, state)
        raise


def _invalidate(state: Record) -> None:
    # A test-only RED checkpoint is historical and must never be replayed.
    state.receipts = {
        key: value for key, value in state.receipts.items() if key in {"red", "review red"}
    }


def _start_gate(root: Path, state: Record, gate: str, files: dict[str, str]) -> None:
    missing = _remaining(root, state, files)
    if gate != "red" and {"red", "review red", "review changed RED test"}.intersection(missing):
        raise ValueError("Missing RED or changed RED test. Review the test-only baseline.")
    if gate == "mutation" and {"test", "related", "suite"}.intersection(missing):
        raise ValueError("Run tests first")
    if gate == "mutation":
        state.receipts.pop("review mutation", None)
    state.receipts.pop("review requirements", None)
    state.receipts.pop(gate, None)
    _save(root, state)


def _require_focused_test(gate: str, node: str, parts: list[str]) -> None:
    if (
        gate in ("red", "test")
        and node
        and (
            parts[0] != "pytest"
            or parts[-1] != node
            or any(
                option
                not in {
                    "-q",
                    "-v",
                    "-vv",
                    "-x",
                    "--disable-warnings",
                    "--tb=short",
                    "--tb=long",
                    "--color=no",
                }
                for option in parts[1:-1]
            )
        )
    ):
        raise ValueError(f"Use one exact pytest node (e.g. pytest -q): {node}")


def _static_targets(parts: list[str]) -> list[Path]:
    args = parts[2:] if parts[0] == "ruff" else parts[1:]
    return [Path(arg).resolve() for arg in args if not arg.startswith("-")]


def _check_static_scope(parts: list[str], changed_files: list[str]) -> None:
    if parts[0] not in {"mypy", "basedpyright", "ruff"}:
        return
    targets = _static_targets(parts)
    if not targets:
        return  # Project-wide defaults still need the final configuration review.
    for path in map(Path, changed_files):
        if path.suffix not in {".py", ".pyi"} or not path.is_file():
            continue
        if not any(path.resolve().is_relative_to(target) for target in targets):
            raise ValueError(f"Static check omitted changed file {path}")


def _check_selection(state: Record, gate: str, parts: list[str]) -> None:
    if gate not in {"related", "suite"}:
        return
    paths = _suite_paths(parts)
    if gate == "suite":
        if not state.suite or sorted(paths) != sorted(state.suite):
            raise ValueError("Run the suite paths declared at begin")
        return
    focused = Path(state.node.split("::")[0])
    if not state.node or not any(focused.is_relative_to(folder) for folder in paths):
        raise ValueError("Run the related test file or its directory")


def _suite_paths(parts: list[str]) -> list[str]:
    paths = [arg for arg in parts[1:] if not arg.startswith("-")]
    options = {"-q", "-v", "-vv", "-x", "--disable-warnings", "--tb=short", "--tb=long"}
    if any(arg.startswith("-") and arg not in options for arg in parts[1:]):
        raise ValueError("Unexpected test selection option")
    if any("::" in arg for arg in paths):
        raise ValueError("A suite cannot select individual nodes")
    return paths


def _record_red(state: Record, files: dict[str, str], node: str) -> None:
    state.node = node
    state.red_hash = files[node.split("::")[0]]
    sys.stdout.write(
        "Confirm the failure reason and report the test-only diff before implementation.\n"
    )


def _record_failure(root: Path, state: Record, command_hash: str, reason: str) -> int:
    _invalidate(state)
    state.failed[command_hash] = reason
    _save(root, state)
    sys.stderr.write(reason + "\n")
    return 1


def _run_unchanged(
    root: Path, state: Record, argv: list[str], files: dict[str, str]
) -> tuple[int, str]:
    original = _digest(root, files)
    result = _run_tool(argv)
    if _digest(root, _snapshot(root)) != original or token(root) != state.nonce:
        raise ValueError("Inputs changed while checking. Rerun.")
    return result


def _validate_selection(state: Record, files: dict[str, str], gate: str, parts: list[str]) -> str:
    node = _red_target(state, files, parts) if gate == "red" else state.node
    _require_focused_test(gate, node, parts)
    _check_selection(state, gate, parts)
    _check_static_scope(parts, _delta(state, files))
    return node


def _selected_inputs(args: list[str]) -> str:
    return json.dumps(
        [arg for arg in args if not arg.startswith("-") and (Path(arg).exists() or "::" in arg)]
    )


def _execute_gate(root: Path, state: Record, gate: str, argv: list[str]) -> int:
    files = _snapshot(root)
    _start_gate(root, state, gate, files)
    parts = _tool(gate, argv)
    node = _validate_selection(state, files, gate, parts)
    code, output = _run_unchanged(root, state, argv, files)
    command_hash = hashlib.sha256(json.dumps(argv).encode()).hexdigest()
    state.blocked.pop(gate, None)
    if gate == "red":
        if not _validate_red(node, code, output):
            raise ValueError("Expected pytest assertion failure for the edited node")
        _record_red(state, files, node)
    elif code:
        return _record_failure(root, state, command_hash, f"{gate} failed (exit {code})")
    if gate in {"test", "related", "suite"} and not complete_test_run(parts[0], output):
        raise ValueError("Incomplete test run. Check for skipped or missing tests.")
    receipt = {
        "digest": _digest(root, files),
        "head": _head(root),
        "tool": parts[0],
        "selection": _selected_inputs(parts[1:]),
        "counts": ", ".join(re.findall(r"[0-9]+ (?:passed|failed|skipped|errors?)\b", output))
        if gate in {"red", "test", "suite", "related"}
        else "",
        "exit": str(code),
        "command_hash": command_hash,
    }
    _record_success(root, state, gate, receipt)
    return 0


def _record_success(root: Path, state: Record, gate: str, receipt: dict[str, str]) -> None:
    state.failed.pop(receipt["command_hash"], None)
    state.receipts[gate] = receipt
    _save(root, state)
    if gate == "mutation":
        sys.stdout.write("Review mutation results and survivor dispositions separately.\n")


def _review(root: Path, state: Record, args: argparse.Namespace) -> int:
    subject, reason = args.subject, args.reason
    files = _snapshot(root)
    label = {
        "red": "review red",
        "mutation": "review mutation results",
        "red-test": "review changed RED test",
        "requirements": "review requirements",
    }[subject]
    if label not in _remaining(root, state, files) or not reason.strip():
        raise ValueError("A pending review and a specific reason are required")
    if subject == "red-test" and state.node.split("::")[0] not in files:
        raise ValueError("Restore the RED test before reviewing the change")
    receipt = {"digest": _digest(root, files), "reason": reason.strip()}
    if subject == "red":
        if not args.report.strip() or receipt["digest"] != state.receipts["red"]["digest"]:
            raise ValueError("Review the unchanged test-only failure and provide --report")
        receipt["report"] = args.report.strip()
    if subject == "requirements":
        _confirm_requirements(root, state, files)
        receipt.update(_evidence(args, _delta(state, files)))
        receipt["policy_sources"] = _review_sources(root, state)
    state.receipts[f"review {subject}"] = receipt
    _save(root, state)
    return 0


def _confirm_requirements(root: Path, state: Record, files: dict[str, str]) -> None:
    result, _ = _inspect_change(root, state, files)
    if result.pending != ["review requirements"] or result.issues:
        raise ValueError("Resolve violations and rerun all mandatory checks before review")
    if result.failed or result.blocked:
        raise ValueError("Verification remains incomplete")


def _evidence(args: argparse.Namespace, changes: list[str]) -> dict[str, str]:
    requirements = _references(args.requirement)
    reviews = _references(args.test_review)
    tests = {path for path in changes if _test_file(Path(path))}
    if not requirements or not args.scope.strip() or not tests.issubset(reviews):
        raise ValueError("Supply --scope, --requirement ID=ref and --test-review path=ref")
    return {
        "scope": args.scope.strip(),
        "requirements": json.dumps(requirements),
        "tests": json.dumps(reviews),
    }


def _references(values: list[str]) -> dict[str, str]:
    result: dict[str, str] = {}
    for value in values:
        key, _, detail = value.partition("=")
        if not key.strip() or not detail.strip() or key in result:
            raise ValueError("Expected distinct ID=evidence references")
        result[key] = detail.strip()
    return result


def _test_file(path: Path) -> bool:
    return path.suffix == ".py" and (
        "tests" in path.parts or path.name.startswith("test_") or path.name.endswith("_test.py")
    )


def _report(root: Path, state: Record, outcome: str, reason: str) -> str:
    if not reason.strip():
        raise ValueError("Describe the violation or unavailable check")
    _invalidate(state)
    reports = state.failed if outcome == "failed" else state.blocked
    item = "manual-" + secrets.token_hex(5)
    reports[item] = f"{item} {reason.strip()}"
    _save(root, state)
    return item


def _resolve(root: Path, state: Record, item: str, reason: str) -> int:
    if not _resolvable(state, item) or not reason.strip():
        raise ValueError("Identify an open manual finding and its resolution")
    if _remaining(root, state, _snapshot(root)) != ["review requirements"]:
        raise ValueError("Rerun all mandatory checks before resolving a finding")
    finding = state.failed.pop(item, "") or state.blocked.pop(item)
    state.resolved[item] = f"{finding} -> {reason.strip()}"
    _save(root, state)
    return 0


def _resolvable(state: Record, item: str) -> bool:
    if item == "manual" or item.startswith("manual-"):
        return item in state.failed | state.blocked
    # Earlier recorders made a selection error into a persistent, impossible gate.
    return (
        item == "related"
        and state.kind == "change"
        and not state.node
        and item not in state.receipts
        and state.blocked.get(item) == "related: Run the related test file or its directory"
    )


def _raise_if_invalid_suite(paths: list[str]) -> None:
    for name in paths:
        if (
            not name
            or Path(name).is_absolute()
            or ".." in Path(name).parts
            or name.startswith("-")
            or "::" in name
        ):
            raise ValueError("Expected repository-relative suite paths")


def _begin(root: Path, args: argparse.Namespace) -> int:
    previous = _read(root)
    if previous and not args.replace:
        if (previous.owner, previous.kind, previous.suite) != (_identity(), args.kind, args.suite):
            raise ValueError("Active task. Inspect status, join it or explicitly replace it")
        _enroll_owner(root, previous, independent=args.new_scope)
        return _show_task(previous)
    _raise_if_invalid_suite(args.suite)
    state = Record(
        args.kind,
        secrets.token_hex(16),
        _head(root),
        _snapshot(root),
        owner=_identity(),
        suite=args.suite,
        checkout=task_lifecycle.checkout_identity(root),
    )
    state.baseline_findings = debt(root, state.base)
    if previous:
        _archive(root, previous, args.replace)
    _save(root, state, independent=args.new_scope)
    if previous:
        _retire_owner(root, previous)
    return _show_task(state)


def _show_task(state: Record) -> int:
    sys.stdout.write(state.nonce + "\n")
    sys.stderr.write("Applicable verification commands: " + json.dumps(_commands(state)) + "\n")
    return 0


def _commands(state: Record) -> dict[str, str]:
    commands = {
        "test": "pytest <focused test>",
        "format": "ruff format --check <changed scope>",
        "lint": "ruff check --no-fix <changed scope>",
        "mypy": "mypy <changed scope>",
        "basedpyright": "basedpyright",
        "review requirements": "review requirements --scope TEXT --requirement ID=REF --reason WHY",
    }
    if state.kind in {"fix", "feature"}:
        node = state.node or "<single pytest node>"
        commands["red"] = commands["test"] = f"pytest -q {node}"
        commands["review red"] = "review red --report REF --reason WHY"
        commands["related"] = f"pytest -q {node.split('::')[0]} or its directory"
    if state.suite:
        commands["suite"] = "pytest -q " + shlex.join(state.suite)
    if state.kind == "feature" or "mutation" in state.receipts:
        commands["mutation"] = "make mutation or mutmut run <target>"
        commands["review mutation"] = "review mutation --reason WHY"
    return commands


def _archive(root: Path, previous: Record, expected: str) -> None:
    if previous.nonce != expected or previous.failed or previous.blocked:
        raise ValueError("Wrong task or unresolved findings. Preserve the record")
    if _git(root, "status", "--porcelain"):
        raise ValueError("Use a clean checkout when changing tasks")
    _ensure_idle(root, previous.nonce)
    _write_archive(root, previous)


def _write_archive(root: Path, state: Record) -> None:
    destination = task_lifecycle.archive_path(_record_path(root).parent, state.nonce)
    task_lifecycle.write_snapshot(destination, json.dumps(asdict(state)).encode())


def _ensure_idle(root: Path, task: str) -> None:
    if pending_calls(root, task):
        raise ValueError("Finish outstanding tool calls before releasing this checkout")


def _close(root: Path, task: str) -> int:
    active = _read(root)
    if not active or active.nonce != task:
        return _confirm_closed(root, task)
    if active.owner != _identity() or not active.checkout:
        raise ValueError("Only the owner of a verified checkout can close the task")
    _ensure_idle(root, task)
    files = _snapshot(root)
    result, key = _inspect_change(root, active, files)
    if result.outcome != "PASSED":
        raise ValueError("Close requires current passing checks and completed reviews")
    closed = replace(active, closed_digest=key)
    _write_archive(root, closed)
    _record_path(root).unlink()
    _retire_owner(root, closed)
    return 0


def _confirm_closed(root: Path, task: str) -> int:
    path = task_lifecycle.archive_path(_record_path(root).parent, task)
    if not path.is_file():
        raise ValueError("Unknown task. Inspect the active task before closing.")
    archived = _read_record(path)
    if (
        archived.nonce != task
        or archived.owner != _identity()
        or not archived.closed_digest
        or archived.checkout != task_lifecycle.checkout_identity(root)
    ):
        raise ValueError("Only the original owner can confirm a closed task")
    return 0


def _owned_record(root: Path) -> Record:
    current = _read(root)
    if current is None:
        raise ValueError("Use begin before editing")
    if current.owner != _identity():
        raise ValueError("Only the baseline owner can record checks. Return results to the parent")
    return current


def _act(root: Path, args: argparse.Namespace) -> int:
    if args.action == "begin":
        return _begin(root, args)
    if args.action == "close":
        return _close(root, args.task)
    return _record_action(root, _owned_record(root), args)


def _record_action(root: Path, current: Record, args: argparse.Namespace) -> int:
    if args.action == "report":
        item = _report(root, current, args.outcome, args.reason)
        sys.stdout.write(item + "\n")
        return 0
    if args.action == "resolve":
        return _resolve(root, current, args.item, args.reason)
    if args.action == "review":
        return _review(root, current, args)
    return _verify(root, current, args.gate, args.command)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    begin = actions.add_parser("begin")
    begin.add_argument("kind", choices=MODES)
    begin.add_argument("--replace", metavar="PREVIOUS_TASK")
    begin.add_argument("--new-scope", action="store_true")
    begin.add_argument("--suite", action="append", default=[])
    close = actions.add_parser("close")
    close.add_argument("--task", required=True)
    run = actions.add_parser("run")
    run.add_argument("gate", choices=sorted(COMMANDS))
    run.add_argument("command", nargs=argparse.REMAINDER)
    review = actions.add_parser("review")
    review.add_argument("subject", choices=("red", "red-test", "mutation", "requirements"))
    review.add_argument("--reason", required=True)
    review.add_argument("--scope", default="")
    review.add_argument("--requirement", action="append", default=[])
    review.add_argument("--test-review", action="append", default=[])
    review.add_argument("--report", default="")
    resolve = actions.add_parser("resolve")
    resolve.add_argument("item")
    resolve.add_argument("--reason", required=True)
    report = actions.add_parser("report")
    report.add_argument("outcome", choices=("failed", "blocked"))
    report.add_argument("--reason", required=True)
    actions.add_parser("status")
    actions.add_parser("audit")
    args = parser.parse_args(argv)
    root = Path.cwd().resolve()
    try:
        if args.action == "audit":
            return _audit()
        if args.action == "status":
            active, result, _ = _current_status(root, None)
            sys.stdout.write(
                json.dumps(
                    {
                        "outcome": result.outcome,
                        "task": active.nonce if active else "",
                        "base": active.base if active else "",
                        "state": _task_state(active, result),
                        "kind": active.kind if active else "",
                        "commands": _commands(active) if active else {},
                        **asdict(result),
                    }
                )
                + "\n"
            )
            return int(result.outcome != "PASSED")
        if args.action in {"begin", "close"}:
            with observation_lock(root):
                return _locked_action(root, args)
        return _locked_action(root, args)
    except BlockingIOError:
        sys.stderr.write("A verification command is in progress. Run commands serially." + "\n")
        return 1
    except READ_ERRORS as error:
        sys.stderr.write(f"Verification unavailable: {error}" + "\n")
        return 1


def _task_state(active: Record | None, result: Verification) -> str:
    if "verification unavailable" in result.pending:
        return "unavailable"
    return "active" if active else "idle"


def _locked_action(root: Path, args: argparse.Namespace) -> int:
    path = _record_path(root)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with path.with_suffix(".lock").open("a", encoding="utf-8") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return _act(root, args)


if __name__ == "__main__":
    raise SystemExit(main())
