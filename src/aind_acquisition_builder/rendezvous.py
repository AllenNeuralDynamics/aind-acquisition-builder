"""Resolve shared acquisition session directories on a staging share."""

from __future__ import annotations

import json
import socket
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from aind_acquisition_builder.session_name import (
    AIND_NAMING_TIMEZONE,
    SessionName,
    build_session_name,
    parse_session_name,
)

DEFAULT_PLATFORM = "ecephys"
"""Session-name platform used when a profile names none."""

DEFAULT_PEER_LEAD_MINUTES = 120.0
"""How far the peer rig's session name may precede this rig's, by default."""

DEFAULT_PEER_LAG_MINUTES = 120.0
"""How far the peer rig's session name may follow this rig's, by default."""

DEFAULT_LOCK_TTL_SECONDS = 10 * 60
"""Age after which a claim lock is considered abandoned."""

DEFAULT_LOCK_TIMEOUT_SECONDS = 60.0
"""Maximum time spent waiting for the claim lock."""

DEFAULT_LOCK_RETRY_SECONDS = 0.2
"""Delay between claim lock attempts."""


class ClaimLockTimeout(TimeoutError):
    """Raised when a rendezvous claim lock cannot be acquired."""


def _lock_path(stage: Path, *, platform: str, subject_id: str) -> Path:
    return stage / f".claim_{platform}_{subject_id}.lock"


def _lock_payload() -> str:
    payload = {
        "hostname": socket.gethostname(),
        "created_at": datetime.now(UTC).isoformat(),
    }
    return json.dumps(payload, indent=2)


def _lock_age_seconds(path: Path) -> float | None:
    try:
        data: dict[str, Any] = json.loads(path.read_text())
        created_at_raw = data.get("created_at")
        if not isinstance(created_at_raw, str):
            return None
        created_at = datetime.fromisoformat(created_at_raw)
    except (OSError, ValueError, json.JSONDecodeError):
        return None

    if created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=UTC)
    return (datetime.now(UTC) - created_at.astimezone(UTC)).total_seconds()


@contextmanager
def claim_lock(
    stage: Path | str,
    *,
    platform: str,
    subject_id: str,
    ttl_seconds: float = DEFAULT_LOCK_TTL_SECONDS,
    timeout_seconds: float = DEFAULT_LOCK_TIMEOUT_SECONDS,
    retry_seconds: float = DEFAULT_LOCK_RETRY_SECONDS,
) -> Iterator[Path]:
    """Acquire the short-lived claim lock for a subject/platform pair."""
    stage = Path(stage)
    lock_path = _lock_path(stage, platform=platform, subject_id=subject_id)
    deadline = time.monotonic() + timeout_seconds
    acquired = False

    while not acquired:
        try:
            with lock_path.open("x") as f:
                f.write(_lock_payload())
            acquired = True
        except FileExistsError as exc:
            age_seconds = _lock_age_seconds(lock_path)
            if age_seconds is None or age_seconds > ttl_seconds:
                try:
                    lock_path.unlink()
                    continue
                except FileNotFoundError:
                    continue
                except OSError as unlink_exc:
                    raise ClaimLockTimeout(f"stale claim lock exists but could not be removed: {lock_path}") from (
                        unlink_exc
                    )

            if time.monotonic() >= deadline:
                raise ClaimLockTimeout(f"timed out waiting for claim lock: {lock_path}") from exc
            time.sleep(retry_seconds)

    try:
        yield lock_path
    finally:
        try:
            lock_path.unlink()
        except FileNotFoundError:
            pass


def _as_instant(value: datetime, local_timezone: ZoneInfo) -> datetime:
    """Return an aware instant, localizing naive values with ``local_timezone``."""
    return value if value.tzinfo is not None else value.replace(tzinfo=local_timezone)


def _matching_sessions(
    stage: Path,
    *,
    platform: str,
    subject_id: str,
    start_time: datetime,
    peer_lead: timedelta,
    peer_lag: timedelta,
    local_timezone: ZoneInfo,
) -> list[tuple[timedelta, Path, SessionName]]:
    start = _as_instant(start_time, local_timezone)
    matches: list[tuple[timedelta, Path, SessionName]] = []

    for candidate in stage.glob(f"{platform}_{subject_id}_*"):
        parsed = parse_session_name(candidate.name)
        if parsed is None or parsed.platform != platform or parsed.subject_id != subject_id:
            continue
        # Compare absolute instants: a Z-form dir and a local-form start
        # resolve to the same moment even though their strings differ.
        delta = _as_instant(parsed.start_time, local_timezone) - start
        if -peer_lead <= delta <= peer_lag:
            matches.append((abs(delta), candidate, parsed))

    return sorted(matches, key=lambda item: (item[0], item[1].name))


def resolve_session_dir(
    stage: Path | str,
    *,
    subject_id: str,
    start_time: datetime,
    peer_lead_minutes: float = DEFAULT_PEER_LEAD_MINUTES,
    peer_lag_minutes: float = DEFAULT_PEER_LAG_MINUTES,
    platform: str = DEFAULT_PLATFORM,
    local_timezone: ZoneInfo = AIND_NAMING_TIMEZONE,
    lock_ttl_seconds: float = DEFAULT_LOCK_TTL_SECONDS,
    lock_timeout_seconds: float = DEFAULT_LOCK_TIMEOUT_SECONDS,
) -> Path:
    """Resolve the shared session directory for one rig's contribution.

    The scan/create decision is protected by a short-lived claim lock so two
    rigs finishing at nearly the same time agree on a single directory.

    Matching compares absolute instants, so a rig whose start time is in UTC
    and one whose start time is local-wall-clock rendezvous into the same
    directory. The created directory is always named in ``local_timezone``
    (AIND spec: naive local, no timezone specifier).

    The window is one-sided on purpose. A rig whose folder name records when
    its software launched rather than when data started always names an
    instant earlier than its peer, never later, so the peer's tolerance
    belongs on that side alone; widening both sides instead would admit a
    different session of the same subject for no gain. ``peer_lead_minutes``
    is how far the peer may precede this rig, ``peer_lag_minutes`` how far it
    may follow, and each rig's profile sets the pair in its own orientation.
    """
    if peer_lead_minutes < 0 or peer_lag_minutes < 0:
        raise ValueError("peer_lead_minutes and peer_lag_minutes must be non-negative")

    stage = Path(stage)
    stage.mkdir(parents=True, exist_ok=True)
    peer_lead = timedelta(minutes=peer_lead_minutes)
    peer_lag = timedelta(minutes=peer_lag_minutes)

    with claim_lock(
        stage,
        platform=platform,
        subject_id=subject_id,
        ttl_seconds=lock_ttl_seconds,
        timeout_seconds=lock_timeout_seconds,
    ):
        matches = _matching_sessions(
            stage,
            platform=platform,
            subject_id=subject_id,
            start_time=start_time,
            peer_lead=peer_lead,
            peer_lag=peer_lag,
            local_timezone=local_timezone,
        )
        if matches:
            return matches[0][1]

        session_dir = stage / build_session_name(platform, subject_id, start_time, naming_timezone=local_timezone)
        session_dir.mkdir()
        return session_dir


def preview_session_dir(
    stage: Path | str,
    *,
    subject_id: str,
    start_time: datetime,
    peer_lead_minutes: float = DEFAULT_PEER_LEAD_MINUTES,
    peer_lag_minutes: float = DEFAULT_PEER_LAG_MINUTES,
    platform: str = DEFAULT_PLATFORM,
    local_timezone: ZoneInfo = AIND_NAMING_TIMEZONE,
) -> Path:
    """Preview the session directory that rendezvous would use.

    This does not acquire a claim lock and does not create directories. It is
    intended for dry-run display only.
    """
    if peer_lead_minutes < 0 or peer_lag_minutes < 0:
        raise ValueError("peer_lead_minutes and peer_lag_minutes must be non-negative")

    stage = Path(stage)
    if stage.exists():
        matches = _matching_sessions(
            stage,
            platform=platform,
            subject_id=subject_id,
            start_time=start_time,
            peer_lead=timedelta(minutes=peer_lead_minutes),
            peer_lag=timedelta(minutes=peer_lag_minutes),
            local_timezone=local_timezone,
        )
        if matches:
            return matches[0][1]

    return stage / build_session_name(platform, subject_id, start_time, naming_timezone=local_timezone)
