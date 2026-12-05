r"""Read/write ``SessionPartial``\s and merged ``Acquisition`` / ``Instrument`` documents on disk."""

from __future__ import annotations

from pathlib import Path

from aind_data_schema.core.acquisition import Acquisition
from aind_data_schema.core.instrument import Instrument

from aind_acquisition_builder.models import SessionPartial

PARTIAL_GLOB = "partial_*.json"
"""Glob pattern that ``read_partials`` looks for in a session directory.

Each rig writes its partial as e.g. ``partial_ecephys.json`` or
``partial_behavior.json`` — the suffix after ``partial_`` is conventional
and used only for human readability; the rig identity lives inside the JSON.
"""

ACQUISITION_FILENAME = "acquisition.json"
"""Filename ``write_acquisition`` uses for the merged document."""


def write_partial(session_dir: Path | str, modality: str, partial: SessionPartial) -> Path:
    """Write one rig's partial metadata file.

    Parameters
    ----------
    session_dir
        Shared session directory.
    modality
        Human-readable modality suffix used in ``partial_<modality>.json``.
    partial
        Partial acquisition contribution to write.
    """
    if "/" in modality or "\\" in modality or not modality:
        raise ValueError(f"invalid partial modality suffix: {modality!r}")

    session_dir = Path(session_dir)
    out = session_dir / f"partial_{modality}.json"
    out.write_text(partial.model_dump_json(indent=2))
    return out


def read_partials(session_dir: Path | str) -> list[SessionPartial]:
    """Read all ``SessionPartial`` JSON files from a session directory.

    Files are matched by :data:`PARTIAL_GLOB` and returned sorted by filename
    for deterministic ordering.

    Parameters
    ----------
    session_dir
        Directory containing one or more ``partial_*.json`` files.
    """
    session_dir = Path(session_dir)
    paths = sorted(session_dir.glob(PARTIAL_GLOB))
    return [SessionPartial.model_validate_json(p.read_text()) for p in paths]


def write_acquisition(session_dir: Path | str, acquisition: Acquisition) -> Path:
    """Write the merged ``Acquisition`` to ``<session_dir>/acquisition.json``.

    Returns
    -------
    Path
        The path of the written file.
    """
    session_dir = Path(session_dir)
    out = session_dir / ACQUISITION_FILENAME
    out.write_text(acquisition.model_dump_json(indent=2))
    return out


INSTRUMENT_FILENAME = "instrument.json"
"""Filename ``write_instrument`` uses for the merged document."""


def write_instrument(session_dir: Path | str, instrument: Instrument) -> Path:
    """Write the merged ``Instrument`` to ``<session_dir>/instrument.json``."""
    out = Path(session_dir) / INSTRUMENT_FILENAME
    out.write_text(instrument.model_dump_json(indent=2))
    return out
