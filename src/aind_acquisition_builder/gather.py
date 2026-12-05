"""Predict what the transfer service's gather step will make of a ``metadata_dir``, before submitting the upload.

The rules reproduced, from aind-metadata-mapper's ``GatherMetadataJob``: an exact ``acquisition.json`` /
``instrument.json`` is used as-is; otherwise every file whose name starts with ``acquisition`` / ``instrument`` and
ends in ``.json`` is validated and folded with ``+`` in directory order. The merged acquisition must have an
``acquisition_type``. v1 ``session.json`` / ``rig.json`` are not read at all. Not reproduced: the instrument service
lookup (which can add an ``instrument_<modalities>.json`` when the job names an ``instrument_id``) and the registered
mappers (``fip``, ``mesoscope``).
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import reduce
from operator import add
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from aind_data_schema.base import DataCoreModel
from aind_data_schema.core.acquisition import Acquisition
from aind_data_schema.core.instrument import Instrument
from aind_data_schema.core.metadata import Metadata

from aind_acquisition_builder.contributions import V1_ACQUISITION_FILE, V1_INSTRUMENT_FILE

_CROSS_VALIDATORS: tuple[Callable[[Any], Any], ...] = (
    Metadata.validate_instrument_acquisition_compatibility,
    Metadata.validate_acquisition_active_devices,
    Metadata.validate_acquisition_connections,
)


@dataclass
class GatherCheck:
    """The documents the gather step would produce from a folder, the files each came from, and what went wrong."""

    acquisition: Acquisition | None = None
    instrument: Instrument | None = None
    acquisition_files: list[str] = field(default_factory=list)
    instrument_files: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        """Both documents were produced and nothing went wrong."""
        return not self.problems and self.acquisition is not None and self.instrument is not None


def _gather_files(metadata_dir: Path, core: str) -> list[str]:
    if (metadata_dir / f"{core}.json").is_file():
        return [f"{core}.json"]
    return [f for f in os.listdir(metadata_dir) if f.startswith(core) and f.endswith(".json")]


def _fold[CoreModel: DataCoreModel](
    metadata_dir: Path, files: list[str], model: type[CoreModel], problems: list[str]
) -> CoreModel | None:
    documents: list[CoreModel] = []
    for name in files:
        try:
            documents.append(model.model_validate(json.loads((metadata_dir / name).read_text())))
        except (OSError, ValueError) as exc:
            problems.append(f"{name} does not validate as {model.__name__}: {exc}")
    if not files or len(documents) < len(files):
        return None
    try:
        return reduce(add, documents)
    except ValueError as exc:
        problems.append(f"{' + '.join(files)} cannot be merged: {exc}")
        return None


def check_gather(metadata_dir: Path | str) -> GatherCheck:
    """Validate ``metadata_dir`` the way the gather step will, including the instrument/acquisition cross-checks."""
    metadata_dir = Path(metadata_dir)
    check = GatherCheck()
    if not metadata_dir.is_dir():
        check.problems.append(f"{metadata_dir} is not a directory")
        return check
    for v1_name in (V1_ACQUISITION_FILE, V1_INSTRUMENT_FILE):
        if (metadata_dir / v1_name).is_file():
            check.problems.append(f"{v1_name} is v1 metadata, which the gather step ignores; upgrade it to v2")

    check.acquisition_files = _gather_files(metadata_dir, "acquisition")
    check.instrument_files = _gather_files(metadata_dir, "instrument")
    if not check.acquisition_files:
        check.problems.append("no acquisition*.json")
    if not check.instrument_files:
        check.problems.append("no instrument*.json")
    check.acquisition = _fold(metadata_dir, check.acquisition_files, Acquisition, check.problems)
    check.instrument = _fold(metadata_dir, check.instrument_files, Instrument, check.problems)

    if check.acquisition is not None and not check.acquisition.acquisition_type:
        check.problems.append("merged acquisition has no acquisition_type; the gather step rejects it")
    if check.acquisition is not None and check.instrument is not None:
        pair = SimpleNamespace(acquisition=check.acquisition, instrument=check.instrument, procedures=None)
        for validator in _CROSS_VALIDATORS:
            try:
                validator(pair)
            except ValueError as exc:
                check.problems.append(f"{validator.__name__}: {exc}")
    return check
