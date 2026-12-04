"""Merge per-rig SessionPartials into a single Acquisition."""

from __future__ import annotations

from collections.abc import Iterable

from aind_data_schema.core.acquisition import Acquisition

from aind_acquisition_builder.models import SessionPartial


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
