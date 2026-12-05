"""Tyro CLI for acquisition builder."""

from __future__ import annotations

import sys
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Literal, cast

import tyro

from aind_acquisition_builder.contributions import Contribution, read_contributions, write_contributions
from aind_acquisition_builder.gather import check_gather
from aind_acquisition_builder.io import read_partials, write_acquisition, write_instrument
from aind_acquisition_builder.merge import merge_acquisition, merge_session
from aind_acquisition_builder.profiles import load_profile
from aind_acquisition_builder.push import push_recording
from aind_acquisition_builder.session import SessionSettings, harmonize, normalize_experimenters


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


@dataclass(frozen=True)
class Combine:
    """Harmonize a metadata folder's per-source acquisition/instrument files, then write them split or merged."""

    metadata_dir: Path
    out: Path
    """Output folder; must differ from metadata_dir so the inputs stay as the sources wrote them."""
    output: Literal["split", "merged"] = "split"
    """split: harmonized per-source files, merged by the gather step; merged: one acquisition.json/instrument.json."""
    instrument_id: str | None = None
    acquisition_type: str | None = None
    coordinate_system_from: str | None = None
    """Source whose instrument global_coordinate_system every instrument takes."""
    location: str | None = None
    modification_date: date | None = None
    normalize_experimenters: bool = True
    """Union all sources' experimenters, turning first.last logins into names."""

    def run(self) -> None:
        """Run the combine command."""
        if self.out.resolve() == self.metadata_dir.resolve():
            raise SystemExit("--out must differ from metadata-dir")
        contributions = read_contributions(self.metadata_dir)
        settings = SessionSettings(
            instrument_id=self.instrument_id,
            acquisition_type=self.acquisition_type,
            global_coordinate_system=_coordinate_system(contributions, self.coordinate_system_from),
            location=self.location,
            modification_date=self.modification_date,
            experimenters=(
                normalize_experimenters(e for c in contributions if c.acquisition for e in c.acquisition.experimenters)
                if self.normalize_experimenters
                else None
            ),
        )
        harmonized = harmonize(contributions, settings)
        for change in harmonized.changes:
            print(change)
        self.out.mkdir(parents=True, exist_ok=True)
        if self.output == "split":
            written = write_contributions(self.out, harmonized.contributions)
        else:
            merged = merge_session(harmonized.contributions)
            written = [
                *([write_acquisition(self.out, merged.acquisition)] if merged.acquisition else []),
                *([write_instrument(self.out, merged.instrument)] if merged.instrument else []),
            ]
        for path in written:
            print(f"Wrote: {path}")


def _coordinate_system(contributions: Sequence[Contribution], source: str | None) -> Any:
    if source is None:
        return None
    instrument = next((c.instrument for c in contributions if c.source == source and c.instrument), None)
    if instrument is None:
        raise SystemExit(f"no instrument_{source}.json to take the coordinate system from")
    return instrument.global_coordinate_system


@dataclass(frozen=True)
class Check:
    """Report what the transfer service's gather step will make of a metadata folder; exits 1 on any problem."""

    metadata_dir: Path

    def run(self) -> None:
        """Run the check command."""
        check = check_gather(self.metadata_dir)
        print(f"acquisition from: {', '.join(sorted(check.acquisition_files)) or '-'}")
        print(f"instrument from: {', '.join(sorted(check.instrument_files)) or '-'}")
        for problem in check.problems:
            print(f"PROBLEM: {problem}", file=sys.stderr)
        if not check.ok:
            raise SystemExit(1)
        print("ok")


Command = Push | Merge | Combine | Check


def main(argv: Sequence[str] | None = None) -> None:
    """CLI entry point."""
    command = tyro.cli(cast(Any, Command), args=argv)
    command.run()


if __name__ == "__main__":
    main()
