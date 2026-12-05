"""Copy-step planning for acquisition assets."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class NamedSource:
    """A named source directory that lands under a stable destination name."""

    name: str
    path: Path

    def __post_init__(self) -> None:
        """Validate the destination-safe name."""
        if not self.name or self.name in {".", ".."}:
            raise ValueError("source name must be non-empty")
        if "/" in self.name or "\\" in self.name:
            raise ValueError(f"source name must not contain path separators: {self.name!r}")


@dataclass(frozen=True)
class CopyStep:
    """One directory copy in the asset layout plan."""

    source: Path
    destination: Path
    description: str
    exclude_dirs: tuple[Path, ...] = ()
    exclude_files: tuple[Path, ...] = ()
    """Files, relative to ``source``, left out of the copy."""
    required: bool = True
    merge_ok: bool = False


@dataclass(frozen=True)
class TransferPlan:
    """Concrete copy plan for a single rig contribution."""

    steps: tuple[CopyStep, ...]


def validate_transfer_plan(plan: TransferPlan) -> None:
    """Validate copy-step destinations before transfer."""
    destinations: dict[Path, list[CopyStep]] = {}
    for step in plan.steps:
        destinations.setdefault(step.destination, []).append(step)

    conflicts = [
        destination
        for destination, steps in destinations.items()
        if len(steps) > 1 and not all(step.merge_ok for step in steps)
    ]
    if conflicts:
        formatted = ", ".join(str(path) for path in conflicts)
        raise ValueError(f"multiple copy steps target the same destination without merge_ok: {formatted}")


def missing_required_sources(plan: TransferPlan) -> list[Path]:
    """Return required source directories that do not exist."""
    return [step.source for step in plan.steps if step.required and not step.source.exists()]


def format_transfer_plan(plan: TransferPlan) -> str:
    """Format a copy plan for dry-run output."""
    lines: list[str] = []
    for step in plan.steps:
        lines.append(step.description)
        lines.append(f"  {step.source}")
        lines.append(f"  -> {step.destination}")
        if step.exclude_dirs:
            excludes = ", ".join(str(path) for path in step.exclude_dirs)
            lines.append(f"  excludes: {excludes}")
        if step.exclude_files:
            excluded_files = ", ".join(str(path) for path in step.exclude_files)
            lines.append(f"  excludes files: {excluded_files}")
        if step.merge_ok:
            lines.append("  merge: allowed")
    return "\n".join(lines)


def combine_transfer_plans(plans: Iterable[TransferPlan]) -> TransferPlan:
    """Combine transfer plans while preserving step order."""
    steps: list[CopyStep] = []
    for plan in plans:
        steps.extend(plan.steps)
    return TransferPlan(tuple(steps))
