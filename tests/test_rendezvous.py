"""Tests for rendezvous session directory resolution."""

import json
from datetime import UTC, datetime, timedelta

import pytest

from aind_acquisition_builder.rendezvous import ClaimLockTimeout, preview_session_dir, resolve_session_dir

BASE = datetime(2026, 7, 8, 10, 0, 0)


class TestResolveSessionDir:
    def test_first_caller_creates_session_dir(self, tmp_path):
        session = resolve_session_dir(tmp_path, subject_id="786867", start_time=BASE)
        assert session.exists()
        assert session.name == "ecephys_786867_2026-07-08_10-00-00"

    def test_second_caller_within_window_joins_existing(self, tmp_path):
        first = resolve_session_dir(tmp_path, subject_id="786867", start_time=BASE)
        second = resolve_session_dir(tmp_path, subject_id="786867", start_time=BASE + timedelta(minutes=45))
        assert second == first

    def test_outside_window_creates_new_session(self, tmp_path):
        first = resolve_session_dir(
            tmp_path, subject_id="786867", start_time=BASE, peer_lead_minutes=60, peer_lag_minutes=60
        )
        second = resolve_session_dir(
            tmp_path,
            subject_id="786867",
            start_time=BASE + timedelta(hours=2),
            peer_lead_minutes=60,
            peer_lag_minutes=60,
        )
        assert second != first
        assert second.name == "ecephys_786867_2026-07-08_12-00-00"

    def test_peer_naming_an_earlier_instant_joins_within_lead(self, tmp_path):
        """A behavior folder named at launch sits hours before the ephys start."""
        behavior = resolve_session_dir(
            tmp_path, subject_id="786867", start_time=BASE - timedelta(minutes=153)
        )
        ephys = resolve_session_dir(
            tmp_path,
            subject_id="786867",
            start_time=BASE,
            peer_lead_minutes=240,
            peer_lag_minutes=10,
        )
        assert ephys == behavior

    def test_peer_naming_a_later_instant_is_rejected_beyond_lag(self, tmp_path):
        """The same offset the other way is a different session, not a late peer."""
        later = resolve_session_dir(
            tmp_path, subject_id="786867", start_time=BASE + timedelta(minutes=153)
        )
        ephys = resolve_session_dir(
            tmp_path,
            subject_id="786867",
            start_time=BASE,
            peer_lead_minutes=240,
            peer_lag_minutes=10,
        )
        assert ephys != later

    def test_nearest_candidate_wins_on_either_side(self, tmp_path):
        far = resolve_session_dir(tmp_path, subject_id="786867", start_time=BASE - timedelta(minutes=200))
        near = resolve_session_dir(tmp_path, subject_id="786867", start_time=BASE - timedelta(minutes=20))
        chosen = resolve_session_dir(
            tmp_path,
            subject_id="786867",
            start_time=BASE,
            peer_lead_minutes=240,
            peer_lag_minutes=10,
        )
        assert chosen == near
        assert chosen != far

    def test_stale_lock_is_removed(self, tmp_path):
        lock = tmp_path / ".claim_ecephys_786867.lock"
        lock.write_text(json.dumps({"hostname": "old", "created_at": datetime(2000, 1, 1, tzinfo=UTC).isoformat()}))

        session = resolve_session_dir(tmp_path, subject_id="786867", start_time=BASE, lock_ttl_seconds=1)

        assert session.exists()
        assert not lock.exists()

    def test_fresh_lock_times_out(self, tmp_path):
        lock = tmp_path / ".claim_ecephys_786867.lock"
        lock.write_text(json.dumps({"hostname": "new", "created_at": datetime.now(UTC).isoformat()}))

        with pytest.raises(ClaimLockTimeout):
            resolve_session_dir(
                tmp_path,
                subject_id="786867",
                start_time=BASE,
                lock_timeout_seconds=0,
            )


class TestCrossTimezoneRendezvous:
    def test_aware_utc_start_creates_local_named_dir(self, tmp_path):
        # 17:00 UTC == 10:00 America/Los_Angeles (PDT). Name is AIND-spec local.
        session = resolve_session_dir(
            tmp_path, subject_id="786867", start_time=datetime(2026, 7, 8, 17, 0, 0, tzinfo=UTC)
        )
        assert session.name == "ecephys_786867_2026-07-08_10-00-00"
        assert "Z" not in session.name

    def test_utc_and_local_conventions_rendezvous_into_one_dir(self, tmp_path):
        # Behavior rig reports UTC; ephys rig reports local wall-clock; same moment.
        first = resolve_session_dir(
            tmp_path, subject_id="786867", start_time=datetime(2026, 7, 8, 17, 0, 0, tzinfo=UTC)
        )
        second = resolve_session_dir(tmp_path, subject_id="786867", start_time=datetime(2026, 7, 8, 10, 15, 0))
        assert second == first

    def test_same_wall_clock_different_zone_does_not_falsely_match(self, tmp_path):
        # 10:00 UTC and 10:00 local are 7h apart -> outside a 2h window.
        first = resolve_session_dir(
            tmp_path, subject_id="786867", start_time=datetime(2026, 7, 8, 10, 0, 0, tzinfo=UTC)
        )
        second = resolve_session_dir(tmp_path, subject_id="786867", start_time=datetime(2026, 7, 8, 10, 0, 0))
        assert second != first


class TestPreviewSessionDir:
    def test_preview_does_not_create_session_or_stage(self, tmp_path):
        stage = tmp_path / "missing-stage"
        session = preview_session_dir(stage, subject_id="786867", start_time=BASE)
        assert session == stage / "ecephys_786867_2026-07-08_10-00-00"
        assert not stage.exists()

    def test_preview_joins_existing_when_stage_exists(self, tmp_path):
        existing = resolve_session_dir(tmp_path, subject_id="786867", start_time=BASE)
        preview = preview_session_dir(tmp_path, subject_id="786867", start_time=BASE + timedelta(minutes=15))
        assert preview == existing
