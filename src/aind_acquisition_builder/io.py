"""Write merged ``Acquisition`` / ``Instrument`` documents to disk."""

from __future__ import annotations

from pathlib import Path

from aind_data_schema.core.acquisition import Acquisition
from aind_data_schema.core.instrument import Instrument

ACQUISITION_FILENAME = "acquisition.json"
"""Filename ``write_acquisition`` uses for the merged document."""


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
