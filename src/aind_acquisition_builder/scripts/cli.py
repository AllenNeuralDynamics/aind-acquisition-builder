"""Tyro CLI for acquisition builder."""

from __future__ import annotations

import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

import tyro

from aind_acquisition_builder.io import read_partials, write_acquisition
from aind_acquisition_builder.merge import merge_acquisition
from aind_acquisition_builder.profiles import load_profile
from aind_acquisition_builder.push import push_recording


@dataclass(frozen=True)
class Push:
    """Push one rig's data and write its partial metadata."""

    profile: Path
    subject: str
    recording: str
    start_time: str | None = None
    peer_lead_minutes: float | None = None
    peer_lag_minutes: float | None = None
    dry_run: bool = False
    insertions: Path | None = None

    def run(self) -> None:
        """Run the push command."""
        profile = load_profile(self.profile)
        result = push_recording(
            profile,
            subject_id=self.subject,
            recording=self.recording,
            start_time=self.start_time,
            peer_lead_minutes=self.peer_lead_minutes,
            peer_lag_minutes=self.peer_lag_minutes,
            dry_run=self.dry_run,
            insertions=self.insertions,
        )
        print(f"Session: {result.session_dir}")
        if self.dry_run:
            print(result.plan_text)
            return
        for conflict in result.metadata.conflicts:
            print(f"metadata NOT carried: {conflict}", file=sys.stderr)
        if result.partial_path is not None:
            print(f"Partial: {result.partial_path}")


@dataclass(frozen=True)
class Merge:
    """Merge partial metadata files into acquisition.json."""

    session_dir: Path
    acquisition_type: str

    def run(self) -> None:
        """Run the merge command."""
        partials = read_partials(self.session_dir)
        acquisition = merge_acquisition(partials, acquisition_type=self.acquisition_type)
        out = write_acquisition(self.session_dir, acquisition)
        print(f"Wrote: {out}")


Command = Push | Merge


def main(argv: Sequence[str] | None = None) -> None:
    """CLI entry point."""
    command = tyro.cli(cast(Any, Command), args=argv)
    command.run()


if __name__ == "__main__":
    main()
