"""Merge metadata contributions the way the transfer service's gather step does."""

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
