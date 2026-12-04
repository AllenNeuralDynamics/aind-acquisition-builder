"""Tests for SessionPartial model, merge_acquisition, and I/O helpers."""

from datetime import UTC, datetime

import pytest
from aind_data_schema.components.configs import DetectorConfig, TriggerType
from aind_data_schema.core.acquisition import DataStream
from aind_data_schema_models.modalities import Modality

from aind_acquisition_builder import (
    SessionPartial,
    merge_acquisition,
    read_partials,
    write_acquisition,
)

# ---------------------------------------------------------------------------
# Helpers
#
# These build minimal valid DataStreams for two synthetic modalities — the
# test stand-ins for "ephys" and "behavior". We use BEHAVIOR (no device
# requirement) and BEHAVIOR_VIDEOS (one DetectorConfig) because they have the
# lightest validation footprint; the merge logic doesn't care about modality.
# ---------------------------------------------------------------------------

BASE = datetime(2025, 5, 20, 10, 0, 0, tzinfo=UTC)


def _behavior_stream(start_min: int, end_min: int) -> DataStream:
    return DataStream(
        stream_start_time=BASE.replace(minute=start_min),
        stream_end_time=BASE.replace(minute=end_min),
        modalities=[Modality.BEHAVIOR],
        active_devices=[],
        configurations=[],
    )


def _video_stream(start_min: int, end_min: int) -> DataStream:
    det = DetectorConfig(device_name="cam0", trigger_type=TriggerType.INTERNAL)
    return DataStream(
        stream_start_time=BASE.replace(minute=start_min),
        stream_end_time=BASE.replace(minute=end_min),
        modalities=[Modality.BEHAVIOR_VIDEOS],
        active_devices=["cam0"],
        configurations=[det],
    )


def _partial_a(**overrides) -> SessionPartial:
    defaults = dict(
        subject_id="836934",
        instrument_id="RIG_323",
        data_streams=[_behavior_stream(0, 30)],
        experimenters=["Alice"],
        source_hostname="rig-a-01",
    )
    defaults.update(overrides)
    return SessionPartial(**defaults)


def _partial_b(**overrides) -> SessionPartial:
    defaults = dict(
        subject_id="836934",
        instrument_id="RIG_323",
        data_streams=[_video_stream(5, 25)],
        experimenters=["Bob"],
        source_hostname="rig-b-01",
    )
    defaults.update(overrides)
    return SessionPartial(**defaults)


# ---------------------------------------------------------------------------
# merge_acquisition
# ---------------------------------------------------------------------------


class TestMergeAcquisition:
    def test_combines_data_streams(self):
        acq = merge_acquisition(
            [_partial_a(), _partial_b()],
            acquisition_type="Behavior + Video",
        )
        assert len(acq.data_streams) == 2

    def test_unions_experimenters_preserving_order(self):
        acq = merge_acquisition(
            [_partial_a(), _partial_b()],
            acquisition_type="Behavior + Video",
        )
        assert acq.experimenters == ["Alice", "Bob"]

    def test_dedupes_experimenters(self):
        acq = merge_acquisition(
            [
                _partial_a(experimenters=["Alice"]),
                _partial_b(experimenters=["Alice"]),
            ],
            acquisition_type="Behavior + Video",
        )
        assert acq.experimenters == ["Alice"]

    def test_start_time_is_min(self):
        acq = merge_acquisition(
            [_partial_a(), _partial_b()],
            acquisition_type="Behavior + Video",
        )
        assert acq.acquisition_start_time.minute == 0

    def test_end_time_is_max(self):
        acq = merge_acquisition(
            [_partial_a(), _partial_b()],
            acquisition_type="Behavior + Video",
        )
        assert acq.acquisition_end_time.minute == 30

    def test_subject_id_propagated(self):
        acq = merge_acquisition(
            [_partial_a(), _partial_b()],
            acquisition_type="Behavior + Video",
        )
        assert acq.subject_id == "836934"

    def test_subject_id_mismatch_raises(self):
        with pytest.raises(ValueError, match="subject_id mismatch"):
            merge_acquisition(
                [
                    _partial_a(subject_id="836934"),
                    _partial_b(subject_id="999999"),
                ],
                acquisition_type="Behavior + Video",
            )

    def test_instrument_id_mismatch_raises(self):
        with pytest.raises(ValueError, match="instrument_id mismatch"):
            merge_acquisition(
                [
                    _partial_a(instrument_id="rig_A"),
                    _partial_b(instrument_id="rig_B"),
                ],
                acquisition_type="Behavior + Video",
            )

    def test_empty_partials_raises(self):
        with pytest.raises(ValueError, match="at least one partial"):
            merge_acquisition([], acquisition_type="X")

    def test_single_partial_works(self):
        acq = merge_acquisition([_partial_a()], acquisition_type="Behavior")
        assert len(acq.data_streams) == 1
        assert acq.acquisition_type == "Behavior"

    def test_notes_combined_with_hostname_prefix(self):
        acq = merge_acquisition(
            [
                _partial_a(notes="3 probes inserted"),
                _partial_b(notes="2 cameras active"),
            ],
            acquisition_type="Behavior + Video",
        )
        assert acq.notes is not None
        assert "[rig-a-01] 3 probes inserted" in acq.notes
        assert "[rig-b-01] 2 cameras active" in acq.notes

    def test_no_notes_means_none(self):
        acq = merge_acquisition(
            [_partial_a(), _partial_b()],
            acquisition_type="Behavior + Video",
        )
        assert acq.notes is None

    def test_takes_first_non_empty_specimen_id(self):
        # aind-data-schema requires subject_id to appear in specimen_id.
        specimen = "836934_specimen_001"
        acq = merge_acquisition(
            [
                _partial_a(specimen_id=None),
                _partial_b(specimen_id=specimen),
            ],
            acquisition_type="Behavior + Video",
        )
        assert acq.specimen_id == specimen


# ---------------------------------------------------------------------------
# I/O round-trip
# ---------------------------------------------------------------------------


class TestIO:
    def test_round_trip(self, tmp_path):
        (tmp_path / "partial_a.json").write_text(_partial_a().model_dump_json())
        (tmp_path / "partial_b.json").write_text(_partial_b().model_dump_json())

        partials = read_partials(tmp_path)
        assert len(partials) == 2

        acq = merge_acquisition(partials, acquisition_type="Behavior + Video")
        out = write_acquisition(tmp_path, acq)

        assert out.exists()
        assert out.name == "acquisition.json"

    def test_read_partials_empty_dir(self, tmp_path):
        assert read_partials(tmp_path) == []

    def test_written_acquisition_is_valid_json(self, tmp_path):
        from aind_data_schema.core.acquisition import Acquisition

        acq = merge_acquisition(
            [_partial_a(), _partial_b()],
            acquisition_type="Behavior + Video",
        )
        out = write_acquisition(tmp_path, acq)

        restored = Acquisition.model_validate_json(out.read_text())
        assert restored.subject_id == "836934"
        assert len(restored.data_streams) == 2
