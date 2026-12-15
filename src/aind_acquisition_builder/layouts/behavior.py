"""Behavior rig asset layout planning."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from aind_acquisition_builder.layout import CopyStep, TransferPlan


def plan_behavior_transfer(source: Path, session_dir: Path) -> TransferPlan:
    """Plan the ``nested-videos`` layout: ``behavior/``, with the ``behavior-videos/`` inside it hoisted to the top.

    Some rig software writes ``behavior-videos/`` inside ``behavior/``, but the asset needs it as a top-level modality
    folder.
    """
    behavior_source = source / "behavior"
    videos_source = behavior_source / "behavior-videos"

    return TransferPlan(
        steps=(
            CopyStep(
                source=behavior_source,
                destination=session_dir / "behavior",
                description="behavior logs and task output",
                exclude_dirs=(Path("behavior-videos"),),
            ),
            CopyStep(
                source=videos_source,
                destination=session_dir / "behavior-videos",
                description="behavior video recordings",
            ),
        )
    )


def plan_modality_folders_transfer(source: Path, session_dir: Path) -> TransferPlan:
    """Plan the ``modality-folders`` layout: ``behavior/`` and ``behavior-videos/`` already side by side, copied as-is.

    ``behavior-videos/`` is optional, since not every behavior session records video.
    """
    return TransferPlan(
        steps=(
            CopyStep(
                source=source / "behavior",
                destination=session_dir / "behavior",
                description="behavior logs and task output",
            ),
            CopyStep(
                source=source / "behavior-videos",
                destination=session_dir / "behavior-videos",
                description="behavior video recordings",
                required=False,
            ),
        )
    )


BEHAVIOR_LAYOUTS: dict[str, Callable[[Path, Path], TransferPlan]] = {
    "nested-videos": plan_behavior_transfer,
    "modality-folders": plan_modality_folders_transfer,
}
"""Behavior source layouts a profile may name, mapped to their planners."""

DEFAULT_BEHAVIOR_LAYOUT = "nested-videos"
