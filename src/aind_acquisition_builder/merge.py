"""Merge metadata contributions the way the transfer service's gather step does, plus partial-based merging."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from functools import reduce
from operator import add

from aind_data_schema.components.connections import Connection
from aind_data_schema.components.devices import Device, HarpDevice
from aind_data_schema.core.acquisition import Acquisition
from aind_data_schema.core.instrument import Instrument

from aind_acquisition_builder.contributions import Contribution
from aind_acquisition_builder.models import SessionPartial


@dataclass(frozen=True)
class MergedSession:
    """One session's merged acquisition and instrument; either is ``None`` when no contribution had one."""

    acquisition: Acquisition | None
    instrument: Instrument | None


def merge_acquisitions(acquisitions: Iterable[Acquisition]) -> Acquisition:
    """Fold acquisitions with aind-data-schema's ``+``, as the gather step does.

    Streams overlapping in time are combined into one; calibrations, maintenance and stimulus epochs concatenate.
    Run :func:`~aind_acquisition_builder.session.harmonize` first so key fields agree.
    """
    items = list(acquisitions)
    if not items:
        raise ValueError("merge_acquisitions needs at least one acquisition")
    return reduce(add, items)


def merge_instruments(
    instruments: Iterable[Instrument],
    *,
    connections: Sequence[Connection] = (),
    drop_components: Sequence[str] = (),
) -> Instrument:
    """Fold instruments with ``+``, then drop components and add connections that span the sources.

    A connection between devices from different sources can only be validated once both are in one instrument, so
    it is added here rather than by either source. Dropping a component also drops every connection touching it.

    Raises
    ------
    ValueError
        If two sources define a component with the same name but different content (``+`` would keep the first
        silently), or a name in ``drop_components`` is not a top-level component.
    """
    items = list(instruments)
    if not items:
        raise ValueError("merge_instruments needs at least one instrument")
    _check_duplicate_components(items)
    merged = reduce(add, items)
    if not drop_components and not connections:
        return merged

    data = merged.model_dump(mode="json")
    names = {c["name"] for c in data["components"]}
    unknown = sorted(set(drop_components) - names)
    if unknown:
        raise ValueError(f"cannot drop components not in the instrument: {unknown}")
    dropped = set(drop_components)
    data["components"] = [c for c in data["components"] if c["name"] not in dropped]
    data["connections"] = [
        c for c in data["connections"] if c["source_device"] not in dropped and c["target_device"] not in dropped
    ] + [c.model_dump(mode="json") for c in connections]
    return Instrument.model_validate(data)


def _check_duplicate_components(instruments: Sequence[Instrument]) -> None:
    seen: dict[str, Device] = {}
    for instrument in instruments:
        for component in instrument.components:
            earlier = seen.setdefault(component.name, component)
            # ``+`` keeps one Harp clock generator when several sources list theirs; that duplication is expected.
            if earlier != component and not (_is_harp_clock(earlier) and _is_harp_clock(component)):
                raise ValueError(f"component {component.name!r} is defined differently by two instruments")


def _is_harp_clock(component: Device) -> bool:
    return isinstance(component, HarpDevice) and component.is_clock_generator is True


def merge_session(
    contributions: Iterable[Contribution],
    *,
    connections: Sequence[Connection] = (),
    drop_components: Sequence[str] = (),
) -> MergedSession:
    """Merge every contribution's acquisition and instrument; see :func:`merge_instruments` for the options."""
    items = list(contributions)
    acquisitions = [c.acquisition for c in items if c.acquisition is not None]
    instruments = [c.instrument for c in items if c.instrument is not None]
    if (connections or drop_components) and not instruments:
        raise ValueError("connections or drop_components given but no contribution has an instrument")
    return MergedSession(
        acquisition=merge_acquisitions(acquisitions) if acquisitions else None,
        instrument=(
            merge_instruments(instruments, connections=connections, drop_components=drop_components)
            if instruments
            else None
        ),
    )


def merge_acquisition(
    partials: Iterable[SessionPartial],
    *,
    acquisition_type: str,
) -> Acquisition:
    r"""Combine per-rig ``SessionPartial``\s into a single ``Acquisition``.

    The merger:

    - asserts ``subject_id`` and ``instrument_id`` match across all partials
    - concatenates ``data_streams``
    - unions ``experimenters`` (preserving first-seen order, deduped)
    - sets ``acquisition_start_time`` / ``acquisition_end_time`` to the
      min / max across all data streams
    - concatenates per-partial ``notes`` with ``[hostname]`` prefixes
    - takes the first non-empty ``specimen_id``

    Parameters
    ----------
    partials
        Iterable of ``SessionPartial`` documents — typically one per rig.
    acquisition_type
        Session-level acquisition type (e.g. ``"Ephys + Behavior"``). Set
        explicitly by the caller rather than inferred from any single rig.

    Returns
    -------
    Acquisition
        Merged ``Acquisition`` with one or more ``DataStream``\\s.

    Raises
    ------
    ValueError
        If ``partials`` is empty, or if ``subject_id`` or ``instrument_id``
        differ across partials.
    """
    partial_list = list(partials)
    if not partial_list:
        raise ValueError("merge_acquisition requires at least one partial")

    subject_ids = {p.subject_id for p in partial_list}
    if len(subject_ids) > 1:
        raise ValueError(f"subject_id mismatch across partials: {sorted(subject_ids)}")

    instrument_ids = {p.instrument_id for p in partial_list}
    if len(instrument_ids) > 1:
        raise ValueError(f"instrument_id mismatch across partials: {sorted(instrument_ids)}")

    all_streams = [s for p in partial_list for s in p.data_streams]

    # Union experimenters (preserve first-seen order, dedupe).
    seen: set[str] = set()
    experimenters: list[str] = []
    for p in partial_list:
        for name in p.experimenters:
            if name not in seen:
                seen.add(name)
                experimenters.append(name)

    start = min(s.stream_start_time for s in all_streams)
    end = max(s.stream_end_time for s in all_streams)

    note_parts: list[str] = []
    for p in partial_list:
        if p.notes:
            prefix = f"[{p.source_hostname}] " if p.source_hostname else ""
            note_parts.append(f"{prefix}{p.notes}")
    combined_notes = "\n".join(note_parts) if note_parts else None

    specimen_id = next((p.specimen_id for p in partial_list if p.specimen_id), None)

    return Acquisition(
        subject_id=subject_ids.pop(),
        acquisition_start_time=start,
        acquisition_end_time=end,
        experimenters=experimenters,
        instrument_id=instrument_ids.pop(),
        acquisition_type=acquisition_type,
        data_streams=all_streams,
        notes=combined_notes,
        specimen_id=specimen_id,
    )
