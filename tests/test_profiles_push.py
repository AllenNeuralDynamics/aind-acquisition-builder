"""Tests for rig profiles and transfers."""

from pathlib import Path

import pytest

from aind_acquisition_builder.profiles import BehaviorProfile, EcephysProfile, load_profile, parse_profile
from aind_acquisition_builder.push import build_transfer_plan, infer_start_time, transfer_recording
from aind_acquisition_builder.scripts.cli import main

RECORDING = "786867_2026-07-08_10-12-00"


class TestLoadProfile:
    def test_load_behavior_profile(self, tmp_path):
        profile_path = tmp_path / "behavior.toml"
        profile_path.write_text(
            r"""
modality = "behavior"
stage = '\\vast\bwcd\staging'
source_root = "D:/behavior"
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
                "source_roots": [{"name": "recording_drive_d", "path": "D:/ecephys"}],
            }
        )

        assert isinstance(profile, EcephysProfile)
        assert [(root.name, root.root) for root in profile.source_roots] == [("recording_drive_d", Path("D:/ecephys"))]

    def test_load_ecephys_profile(self, tmp_path):
        profile_path = tmp_path / "ecephys.toml"
        profile_path.write_text(
            r"""
modality = "ecephys"
stage = '\\vast\bwcd\staging'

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
            source_root=tmp_path / "source",
        )

        result = transfer_recording(
            profile,
            subject_id="786867",
            recording="786867_2026-07-08_10-12-00",
            dry_run=True,
        )

        assert result.session_dir == stage / "ecephys_786867_2026-07-08_10-12-00"
        assert "behavior video recordings" in result.plan_text
        assert not stage.exists()


class TestTransferOnly:
    @staticmethod
    def _behavior_profile(tmp_path: Path) -> BehaviorProfile:
        return BehaviorProfile(stage=tmp_path / "stage", source_root=tmp_path / "source")

    @pytest.mark.parametrize("field", ["instrument_id", "rig_config", "parser", "source_rots"])
    def test_unknown_profile_fields_are_refused(self, field):
        data = {"modality": "ecephys", "stage": "S:/stage", "source_roots": [{"name": "d", "path": "D:/ecephys"}]}

        with pytest.raises(ValueError, match=f"unknown ecephys profile fields: \\['{field}'\\]"):
            parse_profile({**data, field: "x"})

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
        assert result.session_dir.is_dir()
        assert list(result.session_dir.glob("partial_*.json")) == []


class TestPlatformAndLayout:
    def test_defaults_keep_existing_rigs_unchanged(self):
        profile = parse_profile({"modality": "behavior", "stage": "S:/", "source_root": "D:/behavior"})

        assert isinstance(profile, BehaviorProfile)
        assert (profile.platform, profile.layout) == ("ecephys", "nested-videos")

    def test_platform_names_the_session_folder(self, tmp_path):
        recording = "786867_2026-07-08_10-12-00"
        (tmp_path / "source" / recording / "behavior").mkdir(parents=True)
        profile = parse_profile(
            {
                "modality": "behavior",
                "stage": str(tmp_path / "stage"),
                "source_root": str(tmp_path / "source"),
                "platform": "behavior",
            }
        )

        result = transfer_recording(profile, subject_id="786867", recording=recording, dry_run=True)

        assert result.session_dir.name == "behavior_786867_2026-07-08_10-12-00"

    def test_modality_folders_layout_copies_both_folders_as_they_are(self, tmp_path):
        profile = parse_profile(
            {"modality": "behavior", "stage": "S:/", "source_root": str(tmp_path), "layout": "modality-folders"}
        )

        plan = build_transfer_plan(profile, recording="rec", session_dir=tmp_path / "session")

        assert [(step.source.name, step.destination.name, step.required) for step in plan.steps] == [
            ("behavior", "behavior", True),
            ("behavior-videos", "behavior-videos", False),
        ]

    @pytest.mark.parametrize(
        ("field", "value", "message"),
        [("platform", "ecephys_vr", "letters and digits"), ("layout", "flat", "must be one of")],
    )
    def test_bad_values_are_refused(self, field, value, message):
        with pytest.raises(ValueError, match=message):
            parse_profile({"modality": "behavior", "stage": "S:/", "source_root": "D:/b", field: value})


class TestPushCli:
    @staticmethod
    def _profile(tmp_path: Path) -> Path:
        path = tmp_path / "behavior.toml"
        path.write_text(
            f"modality = 'behavior'\nstage = '{tmp_path / 'stage'}'\nsource_root = '{tmp_path / 'source'}'\n"
        )
        (tmp_path / "source" / RECORDING / "behavior").mkdir(parents=True)
        return path

    def test_dry_run_prints_the_plan_and_copies_nothing(self, tmp_path, capsys):
        main(
            [
                "push",
                "--profile",
                str(self._profile(tmp_path)),
                "--subject",
                "786867",
                "--recording",
                RECORDING,
                "--dry-run",
            ]
        )

        assert "ecephys_786867_2026-07-08_10-12-00" in capsys.readouterr().out
        assert not (tmp_path / "stage").exists()

    def test_metadata_left_behind_exits_nonzero_after_copying(self, tmp_path, capsys, monkeypatch):
        profile = self._profile(tmp_path)
        (tmp_path / "source" / RECORDING / "subject.json").write_text('{"schema_version": "2.0.80", "subject_id": "a"}')
        session_metadata = tmp_path / "stage" / "ecephys_786867_2026-07-08_10-12-00" / "metadata-dir"
        session_metadata.mkdir(parents=True)
        (session_metadata / "subject.json").write_text('{"schema_version": "2.0.80", "subject_id": "b"}')
        copied: list[object] = []

        class Copier:
            def copy_plan(self, plan: object) -> None:
                copied.append(plan)

        monkeypatch.setattr("aind_acquisition_builder.push.RobocopyCopier", Copier)

        with pytest.raises(SystemExit) as exit_info:
            main(["push", "--profile", str(profile), "--subject", "786867", "--recording", RECORDING])

        assert exit_info.value.code == 1
        assert len(copied) == 1
        assert "metadata NOT carried" in capsys.readouterr().err
