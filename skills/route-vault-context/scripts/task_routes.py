"""Remember only the active session's route identifiers, never its prompts or excerpts."""

from __future__ import annotations

from dataclasses import asdict
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from auto_route import RoutePlan, render_routes, select_routes
from vault_core import MAP_FILES, VaultError

_CONTINUATION = re.compile(
    r"(?:please\s+)?(?:do it|go ahead|keep going|proceed|"
    r"continue(?:\s+(?:with\s+)?(?:the same|this|that)\s+"
    r"(?:fix|task|work|change|review|implementation|plan))?)(?:\s+please)?[.!?]*",
    re.IGNORECASE,
)


def submit(vault: Path, session: Path, prompt: str) -> str:
    """Reuse an explicit continuation. A new prompt supersedes the former selection."""
    if _CONTINUATION.fullmatch(prompt.strip()):
        return replay(vault, session)
    session.unlink(missing_ok=True)
    plan = select_routes(prompt)
    if not plan.signals:
        return ""
    guidance = render_routes(vault, plan)
    _save(session, plan)
    return guidance


def replay(vault: Path, session: Path) -> str:
    """Resolve the current notes on resume and delegation, including after note edits."""
    try:
        stored = session.read_text(encoding="utf-8")
    except FileNotFoundError:
        return ""
    if stored.startswith("Vault guidance."):
        return "Stored guidance is outdated. Resolve this task with route-vault-context."
    return render_routes(vault, _decode(stored))


def _save(session: Path, plan: RoutePlan) -> None:
    session.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with TemporaryDirectory(dir=session.parent) as directory:
        draft = Path(directory) / "route"
        draft.write_text(json.dumps(asdict(plan)), encoding="utf-8")
        draft.replace(session)


def _decode(stored: str) -> RoutePlan:
    record: object = json.loads(stored)
    if not isinstance(record, dict):
        raise _build_invalid_route()
    signals = record.get("signals")
    tracing = record.get("hyperdrive_tracing")
    if not isinstance(signals, dict) or not isinstance(tracing, bool):
        raise _build_invalid_route()
    for name, selected in signals.items():
        if name not in MAP_FILES or not _valid_signals(selected):
            raise _build_invalid_route()
    return RoutePlan(signals, tracing)


def _build_invalid_route() -> VaultError:
    return VaultError("Invalid saved task route")


def _valid_signals(selected: object) -> bool:
    return isinstance(selected, list) and all(isinstance(signal, str) for signal in selected)
