"""Data models for per-rig contributions to a multi-modal Acquisition."""

from __future__ import annotations

from aind_data_schema.core.acquisition import DataStream
from pydantic import BaseModel, Field


class SessionPartial(BaseModel):
    """One rig's contribution to a multi-modal Acquisition.

    Each acquisition computer (ephys, behavior, ...) writes one of these to
    the shared session directory. ``merge_acquisition`` then combines partials
    from all rigs into a single ``Acquisition`` document.

    Session-level fields like ``acquisition_type`` are intentionally omitted:
    one rig should not unilaterally label the whole session, so the merger
    sets them explicitly.
    """

    subject_id: str
    """Subject identifier. Must match across all partials in a session."""

    instrument_id: str
    """Instrument identifier. Must match across all partials."""

    data_streams: list[DataStream] = Field(min_length=1)
    """One or more ``DataStream``s for this rig's modalities."""

    experimenters: list[str] = Field(default_factory=list)
    """Experimenter names; unioned across partials by the merger."""

    specimen_id: str | list[str] | None = None
    """Optional specimen identifier(s)."""

    notes: str | None = None
    """Free-text notes about this rig's contribution."""

    source_hostname: str | None = None
    """Hostname of the rig that produced this partial (provenance)."""
