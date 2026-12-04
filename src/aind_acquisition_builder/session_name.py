"""Build and parse acquisition session directory names.

Session directories follow the AIND file-standards convention: a naive
local wall-clock timestamp with **no timezone specifier** —
``platform_subject_YYYY-MM-DD_HH-MM-SS``. The canonical local zone is
America/Los_Angeles (:data:`AIND_NAMING_TIMEZONE`).

Timezone information *is* honored on read: source recording folders and
pre-existing session directories may carry a compact UTC ``Z`` or numeric
``±HHMM`` offset (e.g. ``...T205233Z``), which :func:`parse_timestamp`
resolves to an aware datetime. But such a specifier is never *written* into
a session name — the exact aware datetime lives in the acquisition metadata,
not the directory name.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

AIND_NAMING_TIMEZONE = ZoneInfo("America/Los_Angeles")
"""Canonical local timezone for naive session names and for naming output."""

_AIND_TIMESTAMP = r"\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}"
"""AIND local wall-clock timestamp (no timezone), e.g. ``2026-07-08_10-12-00``."""

_COMPACT_TIMESTAMP = r"\d{4}-\d{2}-\d{2}T\d{6}(?:Z|[+-]\d{4})"
"""Compact ISO basic timestamp with timezone, e.g. ``2026-07-08T171200Z``."""

TIMESTAMP_PATTERN = rf"(?:{_AIND_TIMESTAMP}|{_COMPACT_TIMESTAMP})"
"""Combined pattern matching either the AIND local or compact-tz timestamp forms."""

SESSION_NAME_RE = re.compile(rf"^(?P<platform>[^_]+)_(?P<subject_id>[^_]+)_(?P<timestamp>{TIMESTAMP_PATTERN})$")
"""Regular expression for ``platform_subject_<timestamp>`` session names."""

SESSION_DATETIME_FORMAT = "%Y-%m-%d_%H-%M-%S"
"""Datetime format written into session directory names (AIND spec, no tz)."""


@dataclass(frozen=True)
class SessionName:
    """Parsed acquisition session directory name.

    ``start_time`` is aware when the name carried a timezone specifier
    (``Z`` or ``±HHMM``) and naive for the plain AIND local form.
    """

    platform: str
    subject_id: str
    start_time: datetime


def parse_timestamp(timestamp: str) -> datetime | None:
    """Parse a directory-name timestamp into a datetime.

    Returns an **aware** datetime when the string carries a timezone (trailing
    ``Z`` or ``±HHMM``), a **naive** datetime for the AIND
    ``YYYY-MM-DD_HH-MM-SS`` local form, or ``None`` when it matches no known
    form.
    """
    if re.fullmatch(_AIND_TIMESTAMP, timestamp):
        return datetime.strptime(timestamp, SESSION_DATETIME_FORMAT)

    if re.fullmatch(_COMPACT_TIMESTAMP, timestamp):
        # %z parses both ``Z`` (Python >=3.7) and ``±HHMM``.
        return datetime.strptime(timestamp, "%Y-%m-%dT%H%M%S%z")

    return None


def build_session_name(
    platform: str,
    subject_id: str,
    start_time: datetime,
    *,
    naming_timezone: ZoneInfo = AIND_NAMING_TIMEZONE,
) -> str:
    """Build an AIND-spec session directory name (naive local, no tz).

    An aware ``start_time`` is converted to ``naming_timezone`` before
    formatting; a naive ``start_time`` is assumed to already be in that zone.
    The written name never contains a timezone specifier.

    Parameters
    ----------
    platform
        Session platform, e.g. ``"ecephys"``.
    subject_id
        Subject identifier.
    start_time
        Acquisition start time (aware or naive).
    naming_timezone
        Local zone the name is expressed in. Defaults to America/Los_Angeles.
    """
    if "_" in platform:
        raise ValueError("platform must not contain underscores")
    if "_" in subject_id:
        raise ValueError("subject_id must not contain underscores")

    local = start_time.astimezone(naming_timezone) if start_time.tzinfo is not None else start_time
    timestamp = local.replace(tzinfo=None).strftime(SESSION_DATETIME_FORMAT)
    return f"{platform}_{subject_id}_{timestamp}"


def parse_session_name(name: str) -> SessionName | None:
    """Parse a session directory name, returning ``None`` when it does not match."""
    match = SESSION_NAME_RE.match(name)
    if match is None:
        return None

    start_time = parse_timestamp(match.group("timestamp"))
    if start_time is None:  # pragma: no cover - regex guarantees a parseable timestamp
        return None

    return SessionName(
        platform=match.group("platform"),
        subject_id=match.group("subject_id"),
        start_time=start_time,
    )
