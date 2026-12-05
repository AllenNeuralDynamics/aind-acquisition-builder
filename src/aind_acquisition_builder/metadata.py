"""Carry metadata files a rig already wrote into the session folder.

Nothing here generates or merges metadata. Core files are recognized by name, for both schema generations: v2's
``aind_data_schema.core.metadata.CORE_FILES`` plus v1's ``rig`` and ``session``, which v2 renamed to ``instrument`` and
``acquisition``. Per-source ``acquisition_<source>.json`` / ``instrument_<source>.json``, which the transfer service's
gather step merges, are carried too. They land in the session's ``metadata-dir/``, the folder the dynamic-foraging GUI
writes and staged sessions already use, which is passed to the transfer service as ``metadata_dir``.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from aind_data_schema.core.metadata import CORE_FILES

SESSION_METADATA_DIR = "metadata-dir"
"""Session subfolder holding carried metadata files."""

V1_ONLY_CORE_FILES = ("rig", "session")
METADATA_FILE_NAMES = tuple(f"{name}.json" for name in (*CORE_FILES, *V1_ONLY_CORE_FILES))
CONTRIBUTION_GLOBS = ("acquisition_*.json", "instrument_*.json")
"""Per-source files the transfer service's gather step merges when the bare core file is absent."""


class SchemaGeneration(StrEnum):
    """Major aind-data-schema generation a metadata file was written for."""

    V1 = "v1"
    V2 = "v2"


@dataclass(frozen=True)
class MetadataFile:
    """One core metadata file found beside a recording."""

    path: Path
    generation: SchemaGeneration | None
    """``None`` when the file is not JSON or carries no ``schema_version``; such a file is still carried."""

    @property
    def name(self) -> str:
        """File name, which is also its name in the session's metadata folder."""
        return self.path.name


@dataclass(frozen=True)
class MetadataCopy:
    """One metadata file and where it lands."""

    source: MetadataFile
    destination: Path
    already_present: bool = False
    """The session already holds an identical file, so nothing is written."""


@dataclass(frozen=True)
class MetadataPlan:
    """Metadata files to carry, and those refused with the reason."""

    copies: tuple[MetadataCopy, ...] = ()
    conflicts: tuple[str, ...] = ()


def classify_metadata_file(path: Path) -> SchemaGeneration | None:
    """Tell v1 from v2 by the ``schema_version`` major, falling back on names only one generation uses."""
    try:
        data = json.loads(path.read_bytes())
    except (OSError, ValueError):
        data = None
    version = data.get("schema_version") if isinstance(data, dict) else None
    if isinstance(version, str) and version.split(".", 1)[0].isdigit():
        return SchemaGeneration.V2 if int(version.split(".", 1)[0]) >= 2 else SchemaGeneration.V1
    if path.stem in V1_ONLY_CORE_FILES:
        return SchemaGeneration.V1
    if path.stem == "model":
        return SchemaGeneration.V2
    return None


def find_metadata_files(directories: Iterable[Path]) -> list[MetadataFile]:
    """Return the core and per-source contribution files directly inside each existing directory, in directory order."""
    found: list[MetadataFile] = []
    for directory in directories:
        paths = [directory / name for name in METADATA_FILE_NAMES]
        paths += sorted(p for pattern in CONTRIBUTION_GLOBS for p in directory.glob(pattern))
        found.extend(MetadataFile(path=p, generation=classify_metadata_file(p)) for p in paths if p.is_file())
    return found


def plan_metadata_copies(found: Sequence[MetadataFile], metadata_dir: Path) -> MetadataPlan:
    """Plan carrying ``found`` into the session's ``metadata_dir`` without overwriting or mixing generations.

    A file whose name is already in the session with different content is refused, as is one from a different schema
    generation than the session's other metadata: both rigs push into one session, and neither may undo the other.
    """
    copies: list[MetadataCopy] = []
    conflicts: list[str] = []
    by_name: dict[str, MetadataFile] = {}
    for item in found:
        earlier = by_name.get(item.name)
        if earlier is None:
            by_name[item.name] = item
        elif earlier.path.read_bytes() != item.path.read_bytes():
            conflicts.append(f"{item.name}: {earlier.path} and {item.path} differ")

    present = find_metadata_files([metadata_dir])
    generations = {item.generation for item in (*present, *by_name.values()) if item.generation is not None}
    if len(generations) > 1:
        listing = ", ".join(
            f"{item.path} ({item.generation})" for item in (*present, *by_name.values()) if item.generation is not None
        )
        conflicts.append(f"v1 and v2 metadata would mix in one session: {listing}")
        return MetadataPlan(conflicts=tuple(conflicts))

    for name, item in by_name.items():
        destination = metadata_dir / name
        if destination.exists():
            if destination.read_bytes() == item.path.read_bytes():
                copies.append(MetadataCopy(item, destination, already_present=True))
            else:
                conflicts.append(f"{name}: the session already holds a different {name}; not overwriting it")
            continue
        copies.append(MetadataCopy(item, destination))
    return MetadataPlan(copies=tuple(copies), conflicts=tuple(conflicts))


def copy_metadata(plan: MetadataPlan) -> None:
    """Write each planned file, never replacing one a peer rig wrote meanwhile."""
    for copy in plan.copies:
        if copy.already_present:
            continue
        data = copy.source.path.read_bytes()
        copy.destination.parent.mkdir(parents=True, exist_ok=True)
        try:
            # Exclusive create maps to SMB's CREATE_NEW, so a file a peer rig wrote meanwhile is never replaced.
            with copy.destination.open("xb") as handle:
                handle.write(data)
        except FileExistsError:
            if copy.destination.read_bytes() != data:
                raise FileExistsError(
                    f"a different {copy.destination.name} appeared in the session meanwhile"
                ) from None


def format_metadata_plan(plan: MetadataPlan) -> str:
    """Format a metadata plan for push output."""
    lines: list[str] = []
    for copy in plan.copies:
        generation = copy.source.generation or "schema version unknown"
        state = "already in session" if copy.already_present else f"-> {copy.destination}"
        lines.append(f"metadata {copy.source.name} ({generation})")
        lines.append(f"  {copy.source.path}")
        lines.append(f"  {state}")
    lines.extend(f"metadata NOT carried: {conflict}" for conflict in plan.conflicts)
    return "\n".join(lines)
