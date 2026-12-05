"""Tests for rig profiles and push dry-run behavior."""

from pathlib import Path

import pytest

from aind_acquisition_builder.profiles import BehaviorProfile, EcephysProfile, load_profile, parse_profile
from aind_acquisition_builder.push import infer_start_time, push_recording, transfer_recording


class TestLoadProfile:
    def test_load_behavior_profile(self, tmp_path):
        profile_path = tmp_path / "behavior.toml"
        profile_path.write_text(
            r"""
modality = "behavior"
stage = '\\vast\bwcd\staging'
instrument_id = "EPHYS_RIG_323"
source_root = "D:/behavior"
parser = "justframes"
""".strip()
        )

        profile = load_profile(profile_path)

        assert isinstance(profile, BehaviorProfile)
        assert profile.stage == Path("\\\\vast\\bwcd\\staging")
        assert profile.source_root == Path("D:/behavior")

    def test_parse_profile_accepts_fields_assembled_in_memory(self):
        profile = parse_profile(
            {
                "modality": "ecephys",
                "stage": "S:/stage",
                "instrument_id": "323_EPHYS2-VR_20261204",
                "rig_config": "C:/metadata/rig_config.json",
                "source_roots": [{"name": "recording_drive_d", "path": "D:/ecephys"}],
            }
        )

        assert isinstance(profile, EcephysProfile)
        assert profile.instrument_id == "323_EPHYS2-VR_20261204"
        assert [(root.name, root.root) for root in profile.source_roots] == [("recording_drive_d", Path("D:/ecephys"))]

    def test_load_ecephys_profile(self, tmp_path):
        profile_path = tmp_path / "ecephys.toml"
        profile_path.write_text(
            r"""
modality = "ecephys"
stage = '\\vast\bwcd\staging'
instrument_id = "EPHYS_RIG_323"
rig_config = "C:/metadata/rig_config.json"
insertions_dir = "C:/metadata/insertions"
metadata_source_name = "recording"

[[source_roots]]
name = "recording"
path = "D:/open-ephys"

[[source_roots]]
name = "sync"
path = "E:/open-ephys"
""".strip()
        )

        profile = load_profile(profile_path)

        assert isinstance(profile, EcephysProfile)
        assert [source.name for source in profile.source_roots] == ["recording", "sync"]
        assert profile.source_roots[0].root == Path("D:/open-ephys")
        assert profile.insertions_dir == Path("C:/metadata/insertions")


class TestPushDryRun:
    def test_infer_standard_recording_start_time(self):
        start = infer_start_time("786867_2026-07-08_10-12-00", subject_id="786867")
        assert start.year == 2026
        assert start.hour == 10

    def test_infer_compact_utc_recording_start_time(self):
        start = infer_start_time("786867_2026-07-08T101200Z", subject_id="786867")
        assert start.year == 2026
        assert start.hour == 10

    def test_dry_run_does_not_create_stage(self, tmp_path):
        stage = tmp_path / "stage"
        profile = BehaviorProfile(
            stage=stage,
            instrument_id="EPHYS_RIG_323",
            source_root=tmp_path / "source",
        )

        result = push_recording(
            profile,
            subject_id="786867",
            recording="786867_2026-07-08_10-12-00",
            dry_run=True,
        )

        assert result.partial_path is None
        assert result.session_dir == stage / "ecephys_786867_2026-07-08_10-12-00"
        assert "behavior video recordings" in result.plan_text
        assert not stage.exists()


class TestTransferOnly:
    @staticmethod
    def _behavior_profile(tmp_path: Path) -> BehaviorProfile:
        return BehaviorProfile(stage=tmp_path / "stage", source_root=tmp_path / "source")

    def test_profiles_load_without_metadata_fields(self, tmp_path):
        profile = parse_profile(
            {"modality": "ecephys", "stage": "S:/stage", "source_roots": [{"name": "d", "path": "D:/ecephys"}]}
        )

        assert isinstance(profile, EcephysProfile)
        assert profile.instrument_id is None
        assert profile.rig_config is None

    def test_transfer_copies_and_writes_no_metadata(self, tmp_path):
        recording = "786867_2026-07-08_10-12-00"
        (tmp_path / "source" / recording / "behavior").mkdir(parents=True)
        copied: list[object] = []

        class Copier:
            def copy_plan(self, plan: object) -> None:
                copied.append(plan)

        result = transfer_recording(
            self._behavior_profile(tmp_path), subject_id="786867", recording=recording, copier=Copier()
        )

        assert copied == [result.plan]
        assert result.partial_path is None
        assert result.session_dir.is_dir()
        assert list(result.session_dir.glob("partial_*.json")) == []

    def test_generating_metadata_without_instrument_id_says_what_is_missing(self, tmp_path):
        recording = "786867_2026-07-08_10-12-00"
        (tmp_path / "source" / recording / "behavior").mkdir(parents=True)

        class Copier:
            def copy_plan(self, plan: object) -> None:
                pass

        with pytest.raises(ValueError, match="requires instrument_id"):
            push_recording(self._behavior_profile(tmp_path), subject_id="786867", recording=recording, copier=Copier())
