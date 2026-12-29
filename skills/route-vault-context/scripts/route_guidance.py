"""Scope advisory routes to one actor and checkout, retaining only identifiers and hashes."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from auto_route import RoutePlan, render_routes, route_targets, select_routes
from task_routes import (
    RouteSelection,
    combine,
    read_plan,
    read_selection,
    save_plan,
    select_submission,
)
from vault_core import MAP_FILES, Note, VaultError, VaultIndex, get_section

COMPACT_GUIDANCE = (
    "Continue with the current guidance. Confirm scope. Routing grants no permission."
)

_PYTHON_NOTES = (
    MAP_FILES["python"],
    "10 Core/Clean Code and Architecture.md",
    "10 Core/Code Readability.md",
    "10 Core/Linting and Type Checking.md",
    "10 Core/Workflow and Quality Gates.md",
    "10 Core/Testing Strategy.md",
    "10 Core/Test Quality Rubric.md",
    "10 Core/Typing and DTO Contracts.md",
    "30 Playbooks/Implementation Playbook.md",
)
_LANGUAGES = {".py": "python", ".pyi": "python", ".sh": "bash", ".bash": "bash"}


@dataclass(frozen=True, slots=True)
class ActorRoute:
    path: Path
    checkout: Path
    actor: str
    task: str

    @property
    def scope(self) -> Path:
        return self.path.with_name("scope-" + self.path.name)

    @property
    def checkout_id(self) -> str:
        return _hash(str(self.checkout.resolve()))

    @property
    def task_id(self) -> str:
        return _hash(self.task) if self.task else ""


def guidance(
    vault: Path,
    session: Path,
    actor: str,
    cwd: Path,
    event: str,
    prompt: str = "",
    task: str = "",
    *,
    resume: bool = False,
) -> str:
    """Re-read current guidance on startup and isolate a child's later choices."""
    route = _actor_route(session, actor, cwd, task)
    previous = _current(route)
    if event == "SubagentStart":
        _inherit_parent(session, route)
    selection = _select(route, event, prompt)
    compact = event == "UserPromptSubmit" or (event == "SessionStart" and resume)
    return _deliver(vault, route, selection, previous if compact else "")


def assignment_guidance(vault: Path, cwd: Path, paths: tuple[Path, ...]) -> str:
    """Preview an assignment without modifying any actor's stored route."""
    languages = _languages(cwd, paths)
    return render_routes(vault, select_routes(" ".join(languages)))


def target_guidance(
    vault: Path,
    session: Path,
    actor: str,
    cwd: Path,
    paths: tuple[Path, ...],
    task: str = "",
    *,
    assigned: bool = False,
) -> str:
    """Supply missing language guidance when a scoped target becomes known."""
    route = _actor_route(session, actor, cwd, task)
    if not route.scope.exists() and not session.exists() and not assigned:
        return ""
    languages = _languages(cwd, paths)
    if not languages:
        return ""
    previous = _current(route)
    plan = _target_plan(route, languages)
    return _deliver_target(vault, route, plan, previous, assigned)


def policy_baseline(vault: Path) -> dict[str, str]:
    """Hash stable Python policy inputs independently of the current conversation."""
    return {path: _hash((vault / path).read_text(encoding="utf-8")) for path in _PYTHON_NOTES}


def policy_fingerprints(vault: Path, actor: str, root: Path, task: str) -> dict[str, str]:
    """Resolve recorded route identifiers against the current notes for final review."""
    baseline = policy_baseline(vault)
    directory = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex")) / "vault-hook-state"
    path = _review_path(directory, actor, root, task)
    plans = _review_plans(path)
    if plans:
        index = VaultIndex.build(vault)
        for plan in plans:
            baseline.update(_fingerprints(index, plan))
    return baseline


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _actor_route(session: Path, actor: str, cwd: Path, task: str) -> ActorRoute:
    path = session.with_name("route-" + _hash(actor))
    return ActorRoute(path, cwd, actor, task)


def _current(route: ActorRoute) -> str:
    digest = _matching_scope(route, route.path)
    if digest is None:
        route.path.unlink(missing_ok=True)
        return ""
    return digest


def _matching_scope(route: ActorRoute, path: Path) -> str | None:
    scope = path.with_name("scope-" + path.name)
    if not scope.is_file():
        return None
    fields = scope.read_text(encoding="ascii").split("\n")
    if len(fields) != 3:
        raise VaultError("Invalid saved routing scope")
    checkout, task, digest = fields
    if checkout != route.checkout_id or (task and task != route.task_id):
        return None
    return digest


def _inherit_parent(session: Path, route: ActorRoute) -> None:
    if session == route.path:
        return
    parent = read_plan(session) if _matching_scope(route, session) is not None else None
    if parent:
        save_plan(route.path, parent)
    else:
        route.path.unlink(missing_ok=True)


def _select(route: ActorRoute, event: str, prompt: str) -> RouteSelection:
    if event == "UserPromptSubmit":
        return select_submission(route.path, prompt)
    return read_selection(route.path)


def _deliver(vault: Path, route: ActorRoute, selection: RouteSelection, previous: str) -> str:
    if not selection.plan:
        _save_scope(route, "")
        return selection.notice
    index = VaultIndex.build(vault)
    digest = _remember(index, route, selection.plan)
    if digest == previous:
        return COMPACT_GUIDANCE
    return render_routes(vault, selection.plan, index=index)


def _languages(cwd: Path, paths: tuple[Path, ...]) -> list[str]:
    languages: list[str] = []
    for path in paths:
        target = (cwd / path).resolve()
        language = _LANGUAGES.get(target.suffix)
        if language and target.is_relative_to(cwd.resolve()) and language not in languages:
            languages.append(language)
    return languages


def _target_plan(route: ActorRoute, languages: list[str]) -> RoutePlan:
    confirmed = select_routes(" ".join(languages))
    previous = read_plan(route.path)
    if not previous:
        return confirmed
    return combine(previous, confirmed)


def _deliver_target(
    vault: Path, route: ActorRoute, plan: RoutePlan, previous: str, assigned: bool
) -> str:
    index = VaultIndex.build(vault)
    digest = _remember(index, route, plan)
    if digest == previous:
        return ""
    if assigned:
        return render_routes(vault, plan, index=index)
    maps = [MAP_FILES[name] for name in plan.signals if name in {"python", "bash"}]
    return (
        "Confirm the target and read applicable guidance before retrying. "
        "Routing grants no permission.\n" + "\n".join(maps)
    )


def _remember(index: VaultIndex, route: ActorRoute, plan: RoutePlan) -> str:
    digest = _hash(json.dumps(_fingerprints(index, plan), sort_keys=True))
    save_plan(route.path, plan)
    if route.task:
        _remember_review(route, plan)
    _save_scope(route, digest)
    return digest


def _save_scope(route: ActorRoute, digest: str) -> None:
    route.scope.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with TemporaryDirectory(dir=route.scope.parent) as directory:
        draft = Path(directory) / "scope"
        draft.write_text(f"{route.checkout_id}\n{route.task_id}\n{digest}", encoding="ascii")
        draft.replace(route.scope)


def _review_path(directory: Path, actor: str, root: Path, task: str) -> Path:
    key = _hash(json.dumps([str(root.resolve()), task]))
    return directory / ("review-" + key) / _hash(actor)


def _review_plans(owner: Path) -> list[RoutePlan]:
    paths = [owner, *sorted(path for path in owner.parent.glob("*") if path != owner)]
    return [plan for path in paths if path.is_file() and (plan := read_plan(path))]


def _remember_review(route: ActorRoute, plan: RoutePlan) -> None:
    path = _review_path(route.path.parent, route.actor, route.checkout, route.task)
    previous = read_plan(path)
    selected = combine(previous, plan) if previous else plan
    if selected != previous:
        save_plan(path, selected)


def _fingerprints(index: VaultIndex, plan: RoutePlan) -> dict[str, str]:
    result: dict[str, str] = {}
    for path, headings in route_targets(index, plan).items():
        result.update(_note_fingerprints(index.find_note(path), headings))
    return result


def _note_fingerprints(note: Note, headings: list[str]) -> dict[str, str]:
    if not headings:
        return {note.relative_path: _hash(note.text)}
    return {
        f"{note.relative_path}#{heading}": _hash(get_section(note, heading).content)
        for heading in headings
    }
