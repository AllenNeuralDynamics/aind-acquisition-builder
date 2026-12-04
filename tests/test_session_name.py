"""Tests for acquisition session naming."""

from datetime import UTC, datetime

import pytest

from aind_acquisition_builder.session_name import build_session_name, parse_session_name, parse_timestamp


class TestSessionName:
    def test_build_session_name(self):
        name = build_session_name("ecephys", "786867", datetime(2026, 7, 8, 10, 12, 0))
        assert name == "ecephys_786867_2026-07-08_10-12-00"

    def test_build_session_name_converts_aware_to_local_zone(self):
        # 2026-07-08 17:12 UTC == 10:12 America/Los_Angeles (PDT, -07:00).
        name = build_session_name("ecephys", "786867", datetime(2026, 7, 8, 17, 12, 0, tzinfo=UTC))
        assert name == "ecephys_786867_2026-07-08_10-12-00"

    def test_build_session_name_never_writes_a_timezone_specifier(self):
        name = build_session_name("ecephys", "786867", datetime(2026, 1, 8, 20, 12, 0, tzinfo=UTC))
        assert "Z" not in name and "+" not in name
        # Winter: 2026-01-08 20:12 UTC == 12:12 PST (-08:00).
        assert name == "ecephys_786867_2026-01-08_12-12-00"

    def test_parse_session_name(self):
        parsed = parse_session_name("ecephys_786867_2026-07-08_10-12-00")
        assert parsed is not None
        assert parsed.platform == "ecephys"
        assert parsed.subject_id == "786867"
        assert parsed.start_time == datetime(2026, 7, 8, 10, 12, 0)
        assert parsed.start_time.tzinfo is None

    def test_parse_session_name_with_embedded_utc(self):
        parsed = parse_session_name("ecephys_786867_2026-07-08T171200Z")
        assert parsed is not None
        assert parsed.start_time == datetime(2026, 7, 8, 17, 12, 0, tzinfo=UTC)

    def test_parse_invalid_session_name_returns_none(self):
        assert parse_session_name("not-a-session") is None

    def test_rejects_underscores_in_platform_or_subject(self):
        with pytest.raises(ValueError, match="platform"):
            build_session_name("ece_phys", "786867", datetime(2026, 7, 8))
        with pytest.raises(ValueError, match="subject_id"):
            build_session_name("ecephys", "subject_1", datetime(2026, 7, 8))


class TestParseTimestamp:
    def test_aind_local_is_naive(self):
        assert parse_timestamp("2026-07-08_10-12-00") == datetime(2026, 7, 8, 10, 12, 0)
        assert parse_timestamp("2026-07-08_10-12-00").tzinfo is None

    def test_compact_utc_is_aware(self):
        assert parse_timestamp("2026-07-08T171200Z") == datetime(2026, 7, 8, 17, 12, 0, tzinfo=UTC)

    def test_compact_offset_is_aware(self):
        parsed = parse_timestamp("2026-07-08T101200-0700")
        assert parsed == datetime(2026, 7, 8, 17, 12, 0, tzinfo=UTC)

    def test_unknown_returns_none(self):
        assert parse_timestamp("garbage") is None
