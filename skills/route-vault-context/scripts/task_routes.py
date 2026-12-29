"""Remember only the active session's route identifiers, never its prompts or excerpts."""

from __future__ import annotations

from dataclasses import asdict, dataclass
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
_FOLLOWUP = re.compile(
    r"(?:please\s+)?(?:fix (?:it|them|these|those|the findings)|"
    r"implement(?: (?:it|this|that|the plan|the fix))?|"
    r"push(?: (?:it|this|the branch|the changes))?|"
    r"commit(?: (?:it|this|the changes))?|"
    r"(?:open|create) (?:the |a )?(?:mr|pr|merge request|pull request))"
    r"(?:\s+please)?[.!?]*",
    re.IGNORECASE,
)
_CONFIRMATION = re.compile(
    r"(?:yes|ok(?:ay)?|sure|confirmed|approved|no)[.!?]*|"
    r"<(?:user_input|answers?|user_response|send_user_message_question_reply)\b[^>]*>.*",
    re.IGNORECASE | re.DOTALL,
)


@dataclass(frozen=True, slots=True)
class RouteSelection:
    plan: RoutePlan | None = None
    notice: str = ""


def submit(vault: Path, session: Path, prompt: str) -> str:
    """Keep explicit follow-ups scoped to this session's current selection."""
    selection = select_submission(session, prompt)
    if not selection.plan:
        return selection.notice
    guidance = render_routes(vault, selection.plan)
    save_plan(session, selection.plan)
    return guidance


def select_submission(session: Path, prompt: str) -> RouteSelection:
    message = prompt.strip()
    if _CONTINUATION.fullmatch(message):
        return read_selection(session)
    previous = read_plan(session) if _FOLLOWUP.fullmatch(message) else None
    session.unlink(missing_ok=True)
    if _CONFIRMATION.fullmatch(message):
        return RouteSelection(
            notice="Confirm the current task and scope. Routing grants no permission."
        )
    plan = _followup(previous, message) if previous else select_routes(message)
    return RouteSelection(plan if plan.signals else None)


def replay(vault: Path, session: Path) -> str:
    """Resolve the current notes on resume and delegation, including after note edits."""
    selection = read_selection(session)
    return render_routes(vault, selection.plan) if selection.plan else selection.notice


def read_plan(session: Path) -> RoutePlan | None:
    return read_selection(session).plan


def read_selection(session: Path) -> RouteSelection:
    try:
        stored = session.read_text(encoding="utf-8")
    except FileNotFoundError:
        return RouteSelection()
    if stored.startswith("Vault guidance."):
        return RouteSelection(
            notice="Stored guidance is outdated. Resolve this task with route-vault-context."
        )
    return RouteSelection(_decode(stored))


def _followup(previous: RoutePlan, prompt: str) -> RoutePlan:
    context = [name for name in ("python", "bash", "hyperdrive") if name in previous.signals]
    additions = select_routes(" ".join([*context, prompt]))
    return combine(previous, additions)


def combine(previous: RoutePlan, additions: RoutePlan) -> RoutePlan:
    signals = dict(previous.signals)
    for name, selected in additions.signals.items():
        signals[name] = list(dict.fromkeys([*signals.get(name, []), *selected]))
    return RoutePlan(signals, previous.hyperdrive_tracing or additions.hyperdrive_tracing)


def save_plan(session: Path, plan: RoutePlan) -> None:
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
