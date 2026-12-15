"""High-level push workflow for one rig contribution."""

from __future__ import annotations

import re
import socket
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import Protocol
from zoneinfo import ZoneInfo

from aind_acquisition_builder.io import write_partial
from aind_acquisition_builder.layout import TransferPlan, format_transfer_plan, validate_transfer_plan
from aind_acquisition_builder.layouts.behavior import BEHAVIOR_LAYOUTS
from aind_acquisition_builder.layouts.ecephys import plan_ecephys_transfer
from aind_acquisition_builder.metadata import (
    SESSION_METADATA_DIR,
    MetadataFile,
    MetadataPlan,
    copy_metadata,
    find_metadata_files,
    format_metadata_plan,
    plan_metadata_copies,
)
from aind_acquisition_builder.models import SessionPartial
from aind_acquisition_builder.profiles import BehaviorProfile, EcephysProfile, RigProfile
from aind_acquisition_builder.rendezvous import (
    preview_session_dir,
    resolve_session_dir,
)
from aind_acquisition_builder.session_name import TIMESTAMP_PATTERN, parse_timestamp
from aind_acquisition_builder.transfer import RobocopyCopier

_RECORDING_NAME_RE = re.compile(rf"^(?P<subject_id>[^_]+)_(?P<timestamp>{TIMESTAMP_PATTERN})$")


class _PlanCopier(Protocol):
    def copy_plan(self, plan: TransferPlan) -> None:
        """Copy a validated transfer plan."""


@dataclass(frozen=True)
class PushResult:
    """Result from a push or dry-run."""

    session_dir: Path
    plan: TransferPlan
    partial_path: Path | None = None
    metadata: MetadataPlan = field(default_factory=MetadataPlan)

    @property
    def plan_text(self) -> str:
        """Human-readable copy plan."""
        return "\n".join(
            text for text in (format_transfer_plan(self.plan), format_metadata_plan(self.metadata)) if text
        )


def infer_start_time(
    recording: str,
    *,
    subject_id: str,
    source_timezone: ZoneInfo = ZoneInfo("America/Los_Angeles"),
) -> datetime:
    """Infer acquisition start time from a recording folder name.

    A timestamp carrying a timezone (``...T101200Z`` or an ``±HHMM`` offset) is
    honored as-is; a naive AIND ``SUBJECT_YYYY-MM-DD_HH-MM-SS`` timestamp is
    localized with ``source_timezone``. Always returns an aware datetime.
    """
    match = _RECORDING_NAME_RE.match(recording)
    if match is None:
        raise ValueError(
            "could not infer start time from recording name; pass --start-time or use SUBJECT_YYYY-MM-DD_HH-MM-SS"
        )

    _check_recording_subject(match.group("subject_id"), subject_id)
    parsed = parse_timestamp(match.group("timestamp"))
    if parsed is None:  # pragma: no cover - regex guarantees a parseable timestamp
        raise ValueError(f"could not parse recording timestamp: {recording!r}")
    return _localize(parsed, source_timezone)


def parse_start_time(
    value: str | None,
    *,
    recording: str,
    subject_id: str,
    source_timezone: ZoneInfo = ZoneInfo("America/Los_Angeles"),
) -> datetime:
    """Parse an explicit start time or infer it from the recording name.

    Naive values are localized with ``source_timezone``; values carrying a
    timezone are honored. Always returns an aware datetime.
    """
    if value is None:
        return infer_start_time(recording, subject_id=subject_id, source_timezone=source_timezone)

    parsed: datetime | None = None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        for fmt in ("%Y-%m-%d_%H-%M-%S", "%Y-%m-%dT%H%M%S%z"):
            try:
                parsed = datetime.strptime(value, fmt)
                break
            except ValueError:
                continue

    if parsed is None:
        raise ValueError(f"could not parse start time: {value!r}")
    return _localize(parsed, source_timezone)


def _localize(value: datetime, source_timezone: ZoneInfo) -> datetime:
    """Attach ``source_timezone`` to a naive datetime; leave aware values as-is."""
    return value if value.tzinfo is not None else value.replace(tzinfo=source_timezone)


def build_transfer_plan(profile: RigProfile, *, recording: str, session_dir: Path) -> TransferPlan:
    """Build the copy plan for a profile and recording."""
    if isinstance(profile, BehaviorProfile):
        return BEHAVIOR_LAYOUTS[profile.layout](profile.source_root / recording, session_dir)

    return plan_ecephys_transfer(
        [source_root.source_for_recording(recording) for source_root in profile.source_roots],
        session_dir,
        merge_into_ecephys=profile.merge_into_ecephys,
    )


def recording_folders(profile: RigProfile, recording: str) -> list[Path]:
    """Every folder holding part of one recording: one per source root."""
    if isinstance(profile, BehaviorProfile):
        return [profile.source_root / recording]
    return [source_root.root / recording for source_root in profile.source_roots]


def find_recording_metadata(profile: RigProfile, recording: str) -> list[MetadataFile]:
    """Core metadata files the rig left in the profile's ``metadata_dirs`` of each recording folder."""
    folders = recording_folders(profile, recording)
    return find_metadata_files(folder / metadata_dir for folder in folders for metadata_dir in profile.metadata_dirs)


def _exclude_metadata(plan: TransferPlan, found: list[MetadataFile]) -> TransferPlan:
    """Keep carried metadata out of the data copy, which would otherwise file it under a modality folder.

    A folder holding nothing but carried files is excluded whole, so no empty copy of it lands in the data.
    """
    carried = {item.path for item in found}
    steps = []
    for step in plan.steps:
        dirs: list[Path] = []
        files: list[Path] = []
        for folder in dict.fromkeys(item.path.parent for item in found if item.path.is_relative_to(step.source)):
            entries = set(folder.iterdir())
            if folder != step.source and entries <= carried:
                dirs.append(folder.relative_to(step.source))
            else:
                files.extend(path.relative_to(step.source) for path in sorted(entries & carried))
        if dirs or files:
            step = replace(
                step, exclude_dirs=step.exclude_dirs + tuple(dirs), exclude_files=step.exclude_files + tuple(files)
            )
        steps.append(step)
    return TransferPlan(tuple(steps))


def transfer_recording(
    profile: RigProfile,
    *,
    subject_id: str,
    recording: str,
    start_time: str | None = None,
    peer_lead_minutes: float | None = None,
    peer_lag_minutes: float | None = None,
    dry_run: bool = False,
    copier: _PlanCopier | None = None,
) -> PushResult:
    """Resolve the shared session folder and copy one rig's recording into it, generating no metadata.

    Metadata files the rig already wrote are carried to the session's ``metadata-dir/``; any refused is listed in
    ``PushResult.metadata.conflicts`` and the data still copies.
    """
    source_timezone = ZoneInfo(profile.source_timezone)
    resolved_start_time = parse_start_time(
        start_time, recording=recording, subject_id=subject_id, source_timezone=source_timezone
    )
    resolver = preview_session_dir if dry_run else resolve_session_dir
    session_dir = resolver(
        profile.stage,
        subject_id=subject_id,
        start_time=resolved_start_time,
        peer_lead_minutes=(profile.peer_lead_minutes if peer_lead_minutes is None else peer_lead_minutes),
        peer_lag_minutes=(profile.peer_lag_minutes if peer_lag_minutes is None else peer_lag_minutes),
        platform=profile.platform,
    )
    found = find_recording_metadata(profile, recording)
    plan = _exclude_metadata(build_transfer_plan(profile, recording=recording, session_dir=session_dir), found)
    validate_transfer_plan(plan)
    metadata = plan_metadata_copies(found, session_dir / SESSION_METADATA_DIR)

    if not dry_run:
        (copier or RobocopyCopier()).copy_plan(plan)
        copy_metadata(metadata)
    return PushResult(session_dir=session_dir, plan=plan, metadata=metadata)


def push_recording(
    profile: RigProfile,
    *,
    subject_id: str,
    recording: str,
    start_time: str | None = None,
    peer_lead_minutes: float | None = None,
    peer_lag_minutes: float | None = None,
    dry_run: bool = False,
    insertions: Path | None = None,
    copier: _PlanCopier | None = None,
) -> PushResult:
    """Transfer one recording, then generate its metadata and write this rig's partial."""
    transferred = transfer_recording(
        profile,
        subject_id=subject_id,
        recording=recording,
        start_time=start_time,
        peer_lead_minutes=peer_lead_minutes,
        peer_lag_minutes=peer_lag_minutes,
        dry_run=dry_run,
        copier=copier,
    )
    if dry_run:
        return transferred

    session_dir = transferred.session_dir
    partial = build_partial(
        profile, subject_id=subject_id, recording=recording, session_dir=session_dir, insertions=insertions
    )
    partial_path = write_partial(session_dir, profile.modality, partial)
    return PushResult(
        session_dir=session_dir, plan=transferred.plan, partial_path=partial_path, metadata=transferred.metadata
    )


def build_partial(
    profile: RigProfile,
    *,
    subject_id: str,
    recording: str,
    session_dir: Path,
    insertions: Path | None = None,
) -> SessionPartial:
    """Build a ``SessionPartial`` for a copied rig contribution."""
    if isinstance(profile, BehaviorProfile):
        return build_behavior_partial(profile, subject_id=subject_id, session_dir=session_dir)
    return build_ecephys_partial(
        profile,
        subject_id=subject_id,
        recording=recording,
        session_dir=session_dir,
        insertions=insertions,
    )


def build_behavior_partial(profile: BehaviorProfile, *, subject_id: str, session_dir: Path) -> SessionPartial:
    """Build behavior partial metadata from the landed asset files."""
    if profile.parser != "justframes":
        raise ValueError(f"unsupported behavior parser: {profile.parser!r}")
    instrument_id = _require_instrument_id(profile)

    try:
        from aind_behavior_video_metadata.parsers.justframes import parse_justframes_session
        from aind_behavior_video_metadata.stream import build_behavior_video_stream
    except ImportError as exc:
        raise ImportError("generating behavior metadata needs aind-behavior-video-metadata installed") from exc

    session = parse_justframes_session(session_dir)
    stream = build_behavior_video_stream(session)
    return SessionPartial(
        subject_id=subject_id,
        instrument_id=instrument_id,
        data_streams=[stream],
        source_hostname=socket.gethostname(),
    )


def build_ecephys_partial(
    profile: EcephysProfile,
    *,
    subject_id: str,
    recording: str,
    session_dir: Path,
    insertions: Path | None = None,
) -> SessionPartial:
    """Build ecephys partial metadata from the landed asset files."""
    if profile.rig_config is None:
        raise ValueError("generating ecephys metadata requires rig_config in the profile")
    instrument_id = _require_instrument_id(profile)
    try:
        from aind_bwcd_ephys_metadata_generation.acquisition import generate_ecephys_stream
        from aind_bwcd_ephys_metadata_generation.models.insertion import SessionInsertions
        from aind_bwcd_ephys_metadata_generation.models.rig_config import RigConfig
        from aind_bwcd_ephys_metadata_generation.parsers.openephys import parse_settings_xml
    except ImportError as exc:
        raise ImportError("generating ecephys metadata needs aind-bwcd-ephys-metadata-generation installed") from exc

    rig_config = RigConfig.model_validate_json(profile.rig_config.read_text())
    insertions_path = _resolve_insertions_path(profile, recording=recording, override=insertions)
    session_insertions = SessionInsertions.model_validate_json(insertions_path.read_text())
    if session_insertions.subject_id != subject_id:
        raise ValueError(
            f"insertions subject_id {session_insertions.subject_id!r} does not match push subject_id {subject_id!r}"
        )

    recording_path = _ecephys_metadata_recording_path(profile, session_dir=session_dir)
    recording_metadata = parse_settings_xml(recording_path)
    stream = generate_ecephys_stream(recording_metadata, session_insertions, rig_config)

    return SessionPartial(
        subject_id=subject_id,
        instrument_id=instrument_id,
        data_streams=[stream],
        experimenters=rig_config.experimenters,
        source_hostname=socket.gethostname(),
    )


def _require_instrument_id(profile: RigProfile) -> str:
    if profile.instrument_id is None:
        raise ValueError("generating metadata requires instrument_id in the profile")
    return profile.instrument_id


def _check_recording_subject(recording_subject_id: str, subject_id: str) -> None:
    if recording_subject_id != subject_id:
        raise ValueError(f"recording subject_id {recording_subject_id!r} does not match {subject_id!r}")


def _resolve_insertions_path(profile: EcephysProfile, *, recording: str, override: Path | None) -> Path:
    if override is not None:
        return override
    if profile.insertions is not None:
        return profile.insertions
    if profile.insertions_dir is not None:
        return profile.insertions_dir / f"{recording}.json"
    raise ValueError("ecephys push requires insertions or insertions_dir in the profile, or --insertions")


def _ecephys_metadata_recording_path(profile: EcephysProfile, *, session_dir: Path) -> Path:
    if profile.merge_into_ecephys:
        return session_dir / "ecephys"

    source_name = profile.metadata_source_name or profile.source_roots[0].name
    known_names = {source_root.name for source_root in profile.source_roots}
    if source_name not in known_names:
        raise ValueError(f"metadata_source_name {source_name!r} is not one of {sorted(known_names)}")
    return session_dir / "ecephys" / source_name
