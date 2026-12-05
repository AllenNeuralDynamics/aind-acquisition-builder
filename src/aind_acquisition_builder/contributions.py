r"""One source's metadata for a session, read from and written to the transfer service's file convention.

The transfer service's gather step reads ``acquisition.json`` / ``instrument.json`` from ``metadata_dir`` as-is, and
otherwise merges every ``acquisition_<source>.json`` / ``instrument_<source>.json`` there with aind-data-schema's
``+``. A :class:`Contribution` is one ``<source>``'s pair; this module reads and writes them under those names.

v1 rig-written ``session.json`` / ``rig.json`` are upgraded to v2 (``aind-metadata-upgrader``, the ``upgrade`` extra);
v2 files written by an older schema minor version are revalidated against the installed one.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from aind_data_schema.base import DataCoreModel
from aind_data_schema.core.acquisition import Acquisition
from aind_data_schema.core.instrument import Instrument

V1_ACQUISITION_FILE = "session.json"
V1_INSTRUMENT_FILE = "rig.json"
V1_SOURCE = "v1"
"""Source name given to a contribution upgraded from v1 ``session.json`` / ``rig.json``."""


class V1MetadataError(ValueError):
    """A v1 document was passed where v2 was expected; upgrade it with :func:`upgrade_v1`."""


@dataclass(frozen=True)
class Contribution:
    """One source's acquisition and/or instrument for a session.

    ``source`` names the files: ``acquisition_<source>.json`` / ``instrument_<source>.json``, or the bare
    ``acquisition.json`` / ``instrument.json`` when empty.
    """

    source: str
    acquisition: Acquisition | None = None
    instrument: Instrument | None = None

    def __post_init__(self) -> None:
        """Require at least one document and a source usable in a file name."""
        if self.acquisition is None and self.instrument is None:
            raise ValueError(f"contribution {self.source!r} has neither an acquisition nor an instrument")
        if "/" in self.source or "\\" in self.source:
            raise ValueError(f"invalid contribution source: {self.source!r}")


def contribution_file_name(core: str, source: str) -> str:
    """File name the gather step reads ``core`` (``acquisition``/``instrument``) from for ``source``."""
    return f"{core}_{source}.json" if source else f"{core}.json"


def load_v2[CoreModel: DataCoreModel](data: Mapping[str, Any], model: type[CoreModel]) -> CoreModel:
    """Validate a v2 document against the installed schema, accepting one written by another 2.x minor version.

    Raises
    ------
    V1MetadataError
        If the document declares a 1.x (or older) schema version.
    """
    raw = dict(data)
    version = str(raw.get("schema_version", ""))
    major = version.split(".", 1)[0]
    if major.isdigit() and int(major) < 2:
        raise V1MetadataError(f"{model.__name__} is schema {version}; upgrade v1 metadata with upgrade_v1()")
    # schema_version is a Literal pinned to the installed release; the content is what must validate.
    raw.pop("schema_version", None)
    validated: CoreModel = model.model_validate(raw)
    return validated


def load_acquisition(path: Path | str) -> Acquisition:
    """Read a v2 acquisition file (see :func:`load_v2`)."""
    return load_v2(json.loads(Path(path).read_text()), Acquisition)


def load_instrument(path: Path | str) -> Instrument:
    """Read a v2 instrument file (see :func:`load_v2`)."""
    return load_v2(json.loads(Path(path).read_text()), Instrument)


def upgrade_v1(
    session: Mapping[str, Any] | None = None, rig: Mapping[str, Any] | None = None, *, source: str = V1_SOURCE
) -> Contribution:
    """Upgrade v1 ``session.json`` / ``rig.json`` contents to a v2 contribution."""
    try:
        from aind_metadata_upgrader.upgrade import Upgrade  # type: ignore[import-untyped]
    except ImportError as exc:
        raise ImportError("Install aind-acquisition-builder[upgrade] to read v1 metadata") from exc

    record: dict[str, Any] = {}
    if session is not None:
        record["session"] = dict(session)
    if rig is not None:
        record["rig"] = dict(rig)
    if not record:
        raise ValueError("upgrade_v1 needs a session, a rig, or both")
    upgraded = Upgrade(record, skip_metadata_validation=True).metadata
    acquisition = getattr(upgraded, "acquisition", None)
    instrument = getattr(upgraded, "instrument", None)
    return Contribution(
        source=source,
        acquisition=None if acquisition is None else _as_model(acquisition, Acquisition),
        instrument=None if instrument is None else _as_model(instrument, Instrument),
    )


def _as_model[CoreModel: DataCoreModel](obj: Any, model: type[CoreModel]) -> CoreModel:
    # The upgrader returns models or plain dicts depending on the record; normalize to the installed model.
    data = obj.model_dump(mode="json") if hasattr(obj, "model_dump") else obj
    return load_v2(data, model)


def read_contributions(metadata_dir: Path | str) -> list[Contribution]:
    """Read every source's acquisition/instrument files from ``metadata_dir``, sorted by source.

    v1 ``session.json`` / ``rig.json`` become one upgraded contribution named :data:`V1_SOURCE`.

    Raises
    ------
    ValueError
        If the folder mixes v1 and v2 files, which the gather step would not merge.
    """
    metadata_dir = Path(metadata_dir)
    by_source: dict[str, dict[str, Path]] = {}
    for core in ("acquisition", "instrument"):
        for path in metadata_dir.glob(f"{core}*.json"):
            stem = path.stem
            if stem == core:
                source = ""
            elif stem.startswith(f"{core}_"):
                source = stem[len(core) + 1 :]
            else:
                continue
            by_source.setdefault(source, {})[core] = path

    v1_session = metadata_dir / V1_ACQUISITION_FILE
    v1_rig = metadata_dir / V1_INSTRUMENT_FILE
    has_v1 = v1_session.is_file() or v1_rig.is_file()
    if has_v1 and by_source:
        raise ValueError(f"{metadata_dir} mixes v1 session/rig files with v2 acquisition/instrument files")

    contributions = [
        Contribution(
            source=source,
            acquisition=load_acquisition(files["acquisition"]) if "acquisition" in files else None,
            instrument=load_instrument(files["instrument"]) if "instrument" in files else None,
        )
        for source, files in sorted(by_source.items())
    ]
    if has_v1:
        contributions.append(
            upgrade_v1(
                json.loads(v1_session.read_text()) if v1_session.is_file() else None,
                json.loads(v1_rig.read_text()) if v1_rig.is_file() else None,
            )
        )
    return contributions


def write_contributions(metadata_dir: Path | str, contributions: Iterable[Contribution]) -> list[Path]:
    """Write each contribution under the gather step's per-source names; returns the written paths."""
    metadata_dir = Path(metadata_dir)
    written: list[Path] = []
    for contribution in contributions:
        for core, document in (("acquisition", contribution.acquisition), ("instrument", contribution.instrument)):
            if document is None:
                continue
            out = metadata_dir / contribution_file_name(core, contribution.source)
            out.write_text(document.model_dump_json(indent=2))
            written.append(out)
    return written
