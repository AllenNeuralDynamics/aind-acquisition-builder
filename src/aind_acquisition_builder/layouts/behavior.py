"""Behavior rig asset layout planning."""

from __future__ import annotations

from pathlib import Path

from aind_acquisition_builder.layout import CopyStep, TransferPlan


def plan_behavior_transfer(source: Path, session_dir: Path) -> TransferPlan:
    """Plan behavior data transfer with behavior-videos hoisted to the asset root.

    The source session is expected to contain ``behavior/``. Some BWCD behavior
    sessions write ``behavior-videos/`` inside that directory, but the final
    asset layout needs ``behavior-videos/`` as a top-level modality directory.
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
