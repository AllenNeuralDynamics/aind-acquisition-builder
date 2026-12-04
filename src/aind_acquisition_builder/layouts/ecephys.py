"""Ecephys rig asset layout planning."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from aind_acquisition_builder.layout import CopyStep, NamedSource, TransferPlan


def plan_ecephys_transfer(
    sources: Sequence[NamedSource],
    session_dir: Path,
    *,
    merge_into_ecephys: bool = False,
) -> TransferPlan:
    """Plan ecephys transfer from one or more source directories.

    By default, each source lands under ``ecephys/<source.name>/`` so multiple
    drives can contribute to one final ecephys subtree without silent filename
    collisions. If ``merge_into_ecephys`` is set, every source targets
    ``ecephys/`` directly and the resulting copy steps are marked ``merge_ok``.
    """
    if not sources:
        raise ValueError("at least one ecephys source is required")

    steps: list[CopyStep] = []
    seen_names: set[str] = set()
    for source in sources:
        if source.name in seen_names and not merge_into_ecephys:
            raise ValueError(f"duplicate ecephys source name: {source.name!r}")
        seen_names.add(source.name)

        destination = session_dir / "ecephys"
        if not merge_into_ecephys:
            destination = destination / source.name

        steps.append(
            CopyStep(
                source=source.path,
                destination=destination,
                description=f"ecephys source {source.name}",
                merge_ok=merge_into_ecephys,
            )
        )

    return TransferPlan(tuple(steps))
