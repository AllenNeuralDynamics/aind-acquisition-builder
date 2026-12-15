"""Rig profile models and TOML loading."""

from __future__ import annotations

import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath
from typing import Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from aind_acquisition_builder.layout import NamedSource
from aind_acquisition_builder.layouts.behavior import BEHAVIOR_LAYOUTS, DEFAULT_BEHAVIOR_LAYOUT
from aind_acquisition_builder.rendezvous import DEFAULT_PLATFORM

Modality = Literal["behavior", "ecephys"]

DEFAULT_SOURCE_TIMEZONE = "America/Los_Angeles"
"""Zone used to interpret naive recording-folder timestamps (no ``Z``/offset)."""

DEFAULT_PEER_LEAD_MINUTES = 120.0
"""How far the peer rig's session name may precede this rig's, by default."""

DEFAULT_PEER_LAG_MINUTES = 120.0
"""How far the peer rig's session name may follow this rig's, by default."""


@dataclass(frozen=True)
class SourceRoot:
    """Named source root configured for a rig."""

    name: str
    root: Path

    def source_for_recording(self, recording: str) -> NamedSource:
        """Resolve this root for one recording folder."""
        return NamedSource(self.name, self.root / recording)


@dataclass(frozen=True)
class BehaviorProfile:
    """Stable behavior rig settings."""

    stage: Path
    source_root: Path
    instrument_id: str | None = None
    """Needed only to generate metadata; a transfer alone does not use it."""
    parser: str = "justframes"
    layout: str = DEFAULT_BEHAVIOR_LAYOUT
    """How the recording folder is arranged; a key of ``BEHAVIOR_LAYOUTS``."""
    platform: str = DEFAULT_PLATFORM
    """First part of the session folder name; every rig pushing into one session must use the same one."""
    metadata_dirs: tuple[Path, ...] = (Path("metadata-dir"), Path("."))
    """Where, relative to a recording folder, rig software leaves metadata files to carry into the session."""
    source_timezone: str = DEFAULT_SOURCE_TIMEZONE
    peer_lead_minutes: float = DEFAULT_PEER_LEAD_MINUTES
    peer_lag_minutes: float = DEFAULT_PEER_LAG_MINUTES
    modality: Literal["behavior"] = "behavior"


@dataclass(frozen=True)
class EcephysProfile:
    """Stable ecephys rig settings."""

    stage: Path
    source_roots: tuple[SourceRoot, ...]
    instrument_id: str | None = None
    """Needed only to generate metadata; a transfer alone does not use it."""
    rig_config: Path | None = None
    """Needed only to generate metadata; a transfer alone does not use it."""
    insertions: Path | None = None
    insertions_dir: Path | None = None
    merge_into_ecephys: bool = False
    metadata_source_name: str | None = None
    platform: str = DEFAULT_PLATFORM
    """First part of the session folder name; every rig pushing into one session must use the same one."""
    metadata_dirs: tuple[Path, ...] = (Path("metadata-dir"), Path("."))
    """Where, relative to a recording folder, rig software leaves metadata files to carry into the session."""
    source_timezone: str = DEFAULT_SOURCE_TIMEZONE
    peer_lead_minutes: float = DEFAULT_PEER_LEAD_MINUTES
    peer_lag_minutes: float = DEFAULT_PEER_LAG_MINUTES
    modality: Literal["ecephys"] = "ecephys"


RigProfile = BehaviorProfile | EcephysProfile


def load_profile(path: Path | str) -> RigProfile:
    """Load a behavior or ecephys rig profile from TOML."""
    return parse_profile(tomllib.loads(Path(path).read_text()))


def parse_profile(data: Mapping[str, Any]) -> RigProfile:
    """Build a rig profile from already-parsed fields, as :func:`load_profile` reads them from TOML.

    Lets a caller assemble one profile from several sources, e.g. shared rig settings plus a machine's local paths.
    """
    data = dict(data)
    modality = _required_str(data, "modality")
    stage = _required_path(data, "stage")
    instrument_id = _optional_str(data, "instrument_id")
    platform = _platform(data)
    source_timezone = _timezone(data)
    peer_lead_minutes = _optional_minutes(data, "peer_lead_minutes", DEFAULT_PEER_LEAD_MINUTES)
    peer_lag_minutes = _optional_minutes(data, "peer_lag_minutes", DEFAULT_PEER_LAG_MINUTES)

    if modality == "behavior":
        return BehaviorProfile(
            stage=stage,
            instrument_id=instrument_id,
            source_root=_required_path(data, "source_root"),
            parser=_optional_str(data, "parser") or "justframes",
            layout=_behavior_layout(data),
            platform=platform,
            metadata_dirs=_metadata_dirs(data),
            source_timezone=source_timezone,
            peer_lead_minutes=peer_lead_minutes,
            peer_lag_minutes=peer_lag_minutes,
        )

    if modality == "ecephys":
        return EcephysProfile(
            stage=stage,
            instrument_id=instrument_id,
            source_roots=_source_roots(data),
            rig_config=_optional_path(data, "rig_config"),
            insertions=_optional_path(data, "insertions"),
            insertions_dir=_optional_path(data, "insertions_dir"),
            merge_into_ecephys=bool(data.get("merge_into_ecephys", False)),
            metadata_source_name=_optional_str(data, "metadata_source_name"),
            platform=platform,
            metadata_dirs=_metadata_dirs(data),
            source_timezone=source_timezone,
            peer_lead_minutes=peer_lead_minutes,
            peer_lag_minutes=peer_lag_minutes,
        )

    raise ValueError(f"unsupported profile modality: {modality!r}")


def _timezone(data: dict[str, Any]) -> str:
    """Read and validate the ``source_timezone`` field (defaults to the lab zone)."""
    value = _optional_str(data, "source_timezone") or DEFAULT_SOURCE_TIMEZONE
    try:
        ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError(f"profile field 'source_timezone' is not a valid IANA zone: {value!r}") from exc
    return value


def _platform(data: dict[str, Any]) -> str:
    value = _optional_str(data, "platform") or DEFAULT_PLATFORM
    if not value.isalnum():
        raise ValueError(f"profile field 'platform' must be letters and digits only, as in 'ecephys': {value!r}")
    return value


def _behavior_layout(data: dict[str, Any]) -> str:
    value = _optional_str(data, "layout") or DEFAULT_BEHAVIOR_LAYOUT
    if value not in BEHAVIOR_LAYOUTS:
        raise ValueError(f"profile field 'layout' must be one of {sorted(BEHAVIOR_LAYOUTS)}: {value!r}")
    return value


def _metadata_dirs(data: dict[str, Any]) -> tuple[Path, ...]:
    raw = data.get("metadata_dirs", ["metadata-dir", "."])
    if not isinstance(raw, list) or not all(isinstance(entry, str) and entry for entry in raw):
        raise ValueError("profile field 'metadata_dirs' must be a list of non-empty relative paths")
    dirs = tuple(Path(entry) for entry in raw)
    # PureWindowsPath catches drive and UNC anchors whatever OS parses the profile.
    if any(PureWindowsPath(path).anchor or path.is_absolute() or ".." in path.parts for path in dirs):
        raise ValueError("profile field 'metadata_dirs' entries must stay inside the recording folder")
    return dirs


def _optional_minutes(data: dict[str, Any], key: str, default: float) -> float:
    """Read a non-negative minute count, falling back to *default* when unset."""
    value = data.get(key)
    if value is None:
        return default
    if not isinstance(value, int | float) or isinstance(value, bool) or value < 0:
        raise ValueError(f"profile field {key!r} must be a non-negative number of minutes")
    return float(value)


def _required_str(data: dict[str, Any], key: str) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not value:
        raise ValueError(f"profile field {key!r} must be a non-empty string")
    return value


def _optional_str(data: dict[str, Any], key: str) -> str | None:
    value = data.get(key)
    if value is None:
        return None
    if not isinstance(value, str) or not value:
        raise ValueError(f"profile field {key!r} must be a non-empty string when set")
    return value


def _required_path(data: dict[str, Any], key: str) -> Path:
    return Path(_required_str(data, key))


def _optional_path(data: dict[str, Any], key: str) -> Path | None:
    value = _optional_str(data, key)
    return Path(value) if value is not None else None


def _source_roots(data: dict[str, Any]) -> tuple[SourceRoot, ...]:
    raw = data.get("source_roots")
    if not isinstance(raw, list) or not raw:
        raise ValueError("ecephys profiles require a non-empty source_roots list")

    roots: list[SourceRoot] = []
    for index, entry in enumerate(raw, start=1):
        if isinstance(entry, str):
            roots.append(SourceRoot(name=f"source{index}", root=Path(entry)))
            continue

        if isinstance(entry, dict):
            name = entry.get("name")
            path = entry.get("path", entry.get("root"))
            if not isinstance(name, str) or not name:
                raise ValueError("source_roots table entries require a non-empty name")
            if not isinstance(path, str) or not path:
                raise ValueError("source_roots table entries require a non-empty path or root")
            roots.append(SourceRoot(name=name, root=Path(path)))
            continue

        raise ValueError("source_roots entries must be strings or tables")

    return tuple(roots)
