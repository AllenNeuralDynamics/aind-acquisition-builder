"""Make contributions from different sources agree on the fields aind-data-schema's ``+`` requires to match.

Each source writes its documents knowing only its own side of the rig: the behavior software names the instrument
after its PC and picks its own coordinate system, the ephys generator labels the acquisition by modality. ``+``
refuses differing locations, coordinate systems and acquisition types, and joins differing instrument ids into
``"<a>_<b>"``. :func:`harmonize` sets those fields from one :class:`SessionSettings` and reports each value it
replaced; a field that differs with no setting for it raises instead of being guessed.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from aind_data_schema.components.coordinates import CoordinateSystem

from aind_acquisition_builder.contributions import Contribution

_UNSET: Any = object()


@dataclass(frozen=True)
class SessionSettings:
    """Session-level values written into every contribution; ``None`` leaves a field as the sources wrote it.

    ``temperature_control`` uses a sentinel default because ``None`` is a meaningful value for it.
    """

    instrument_id: str | None = None
    """Written to every acquisition and instrument, so the merged pair refer to each other."""
    acquisition_type: str | None = None
    global_coordinate_system: CoordinateSystem | None = None
    """Instrument coordinate system; acquisitions keep their own, which ``+`` merges separately."""
    location: str | None = None
    modification_date: date | None = None
    temperature_control: Any = field(default=_UNSET)
    experimenters: Sequence[str] | None = None
    """Replaces every acquisition's list; see :func:`normalize_experimenters` to derive it from the sources."""


@dataclass(frozen=True)
class Harmonized:
    """Contributions after :func:`harmonize`, with one line per value replaced."""

    contributions: tuple[Contribution, ...]
    changes: tuple[str, ...] = ()


def normalize_experimenters(names: Iterable[str]) -> list[str]:
    """Deduplicate experimenters, turning ``first.last`` logins into ``First Last``, in first-seen order."""
    by_key: dict[str, str] = {}
    for name in names:
        full = name if " " in name or "." not in name else " ".join(p.capitalize() for p in name.split(".") if p)
        by_key.setdefault(full.casefold(), full)
    return list(by_key.values())


def _describe(value: Any) -> str:
    return getattr(value, "name", None) or repr(value)


def harmonize(contributions: Iterable[Contribution], settings: SessionSettings) -> Harmonized:
    """Set the session-level fields in every contribution so the gather step's ``+`` accepts them.

    Raises
    ------
    ValueError
        If the acquisitions differ in ``subject_id`` or ``specimen_id``, more than one carries ``subject_details``,
        or a field ``+`` cannot reconcile differs and ``settings`` gives no value for it.
    """
    items = list(contributions)
    if not items:
        raise ValueError("harmonize needs at least one contribution")
    acquisitions = [(c.source, c.acquisition) for c in items if c.acquisition is not None]
    instruments = [(c.source, c.instrument) for c in items if c.instrument is not None]

    _require_same("subject_id", [(s, a.subject_id) for s, a in acquisitions])
    _require_same("specimen_id", [(s, a.specimen_id) for s, a in acquisitions])
    with_details = [s for s, a in acquisitions if a.subject_details is not None]
    if len(with_details) > 1:
        raise ValueError(f"subject_details in more than one acquisition ({', '.join(with_details)}); keep one")

    acq_fields: dict[str, Any] = {}
    inst_fields: dict[str, Any] = {}
    if settings.instrument_id is not None:
        acq_fields["instrument_id"] = inst_fields["instrument_id"] = settings.instrument_id
    else:
        _require_same("instrument_id", [(s, d.instrument_id) for s, d in (*acquisitions, *instruments)])
    if settings.acquisition_type is not None:
        acq_fields["acquisition_type"] = settings.acquisition_type
    else:
        # ``+`` keeps whichever is non-empty, so only two different non-empty types conflict.
        _require_same("acquisition_type", [(s, a.acquisition_type) for s, a in acquisitions if a.acquisition_type])
    if settings.experimenters is not None:
        acq_fields["experimenters"] = list(settings.experimenters)

    for name in ("global_coordinate_system", "location", "modification_date"):
        value = getattr(settings, name)
        if value is not None:
            inst_fields[name] = value
        elif name != "modification_date":  # ``+`` takes the latest date
            _require_same(name, [(s, getattr(i, name)) for s, i in instruments])
    if settings.temperature_control is not _UNSET:
        inst_fields["temperature_control"] = settings.temperature_control
    else:
        _require_same("temperature_control", [(s, i.temperature_control) for s, i in instruments])
    if "global_coordinate_system" in inst_fields:
        inst_fields["coordinate_system"] = None  # deprecated alias; leaving it would contradict the new value

    changes: list[str] = []
    harmonized: list[Contribution] = []
    for item in items:
        acquisition, instrument = item.acquisition, item.instrument
        if acquisition is not None:
            changes += _changes(f"acquisition_{item.source}", acquisition, acq_fields)
            acquisition = type(acquisition).model_validate({**acquisition.model_dump(), **acq_fields})
        if instrument is not None:
            changes += _changes(f"instrument_{item.source}", instrument, inst_fields)
            instrument = type(instrument).model_validate({**instrument.model_dump(), **inst_fields})
        harmonized.append(Contribution(item.source, acquisition, instrument))
    return Harmonized(tuple(harmonized), tuple(changes))


def _require_same(name: str, values: Sequence[tuple[str, Any]]) -> None:
    if len({_describe(v) for _, v in values}) > 1:
        listing = ", ".join(f"{source or '(bare)'}={_describe(v)}" for source, v in values)
        raise ValueError(f"{name} differs across contributions ({listing}); set it in SessionSettings")


def _changes(label: str, document: Any, fields: dict[str, Any]) -> list[str]:
    return [
        f"{label}.{name}: {_describe(getattr(document, name))} -> {_describe(value)}"
        for name, value in fields.items()
        if name != "coordinate_system" and getattr(document, name) != value
    ]
