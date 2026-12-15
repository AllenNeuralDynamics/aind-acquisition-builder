"""Tests for carrying rig-written metadata files into the session folder."""

import json
import subprocess
from pathlib import Path

import pytest

from aind_acquisition_builder.layout import CopyStep, TransferPlan
from aind_acquisition_builder.metadata import (
    MetadataFile,
    SchemaGeneration,
    classify_metadata_file,
    copy_metadata,
    find_metadata_files,
    plan_metadata_copies,
)
from aind_acquisition_builder.profiles import EcephysProfile, SourceRoot, parse_profile
from aind_acquisition_builder.push import transfer_recording
from aind_acquisition_builder.transfer import RobocopyCopier

RECORDING = "786867_2026-07-08_10-12-00"


def write_json(path: Path, data: object) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data))
    return path


def found(path: Path) -> MetadataFile:
    return MetadataFile(path=path, generation=classify_metadata_file(path))


class RecordingCopier:
    def __init__(self) -> None:
        self.plans: list[TransferPlan] = []

    def copy_plan(self, plan: TransferPlan) -> None:
        self.plans.append(plan)


class TestClassify:
    @pytest.mark.parametrize(
        ("version", "expected"),
        [("2.0.80", SchemaGeneration.V2), ("1.1.3", SchemaGeneration.V1), ("0.5.4", SchemaGeneration.V1)],
    )
    def test_schema_version_major_decides(self, tmp_path, version, expected):
        path = write_json(tmp_path / "subject.json", {"schema_version": version})
        assert classify_metadata_file(path) is expected

    def test_v1_only_name_without_version_is_v1(self, tmp_path):
        assert classify_metadata_file(write_json(tmp_path / "rig.json", {})) is SchemaGeneration.V1

    def test_unreadable_file_is_unknown_but_still_found(self, tmp_path):
        (tmp_path / "subject.json").write_text("not json")
        assert find_metadata_files([tmp_path]) == [MetadataFile(tmp_path / "subject.json", None)]


class TestFind:
    def test_only_core_names_directly_inside_count(self, tmp_path):
        write_json(tmp_path / "session.json", {"schema_version": "1.0.0"})
        write_json(tmp_path / "notes.json", {})
        write_json(tmp_path / "nested" / "subject.json", {})

        assert [item.name for item in find_metadata_files([tmp_path, tmp_path / "missing"])] == ["session.json"]


class TestPlan:
    def test_new_file_is_copied_and_identical_one_is_left(self, tmp_path):
        source = write_json(tmp_path / "rec" / "subject.json", {"schema_version": "2.0.0"})
        same = write_json(tmp_path / "rec" / "procedures.json", {"schema_version": "2.0.0"})
        session = tmp_path / "session"
        write_json(session / "procedures.json", {"schema_version": "2.0.0"})

        plan = plan_metadata_copies([found(source), found(same)], session)
        copy_metadata(plan)

        assert plan.conflicts == ()
        assert [copy.already_present for copy in plan.copies] == [False, True]
        assert (session / "subject.json").read_bytes() == source.read_bytes()

    def test_different_file_already_in_session_is_not_overwritten(self, tmp_path):
        source = write_json(tmp_path / "rec" / "subject.json", {"schema_version": "2.0.0", "subject_id": "1"})
        existing = write_json(tmp_path / "session" / "subject.json", {"schema_version": "2.0.0", "subject_id": "2"})

        plan = plan_metadata_copies([found(source)], tmp_path / "session")

        assert plan.copies == ()
        assert "not overwriting" in plan.conflicts[0]
        assert json.loads(existing.read_text())["subject_id"] == "2"

    def test_v1_and_v2_are_never_mixed(self, tmp_path):
        source = write_json(tmp_path / "rec" / "session.json", {"schema_version": "1.0.0"})
        write_json(tmp_path / "session" / "acquisition.json", {"schema_version": "2.0.0"})

        plan = plan_metadata_copies([found(source)], tmp_path / "session")

        assert plan.copies == ()
        assert "mix" in plan.conflicts[0]

    def test_same_name_from_two_folders_must_match(self, tmp_path):
        first = write_json(tmp_path / "d" / "subject.json", {"subject_id": "1"})
        second = write_json(tmp_path / "e" / "subject.json", {"subject_id": "2"})

        plan = plan_metadata_copies([found(first), found(second)], tmp_path / "session")

        assert [copy.source.path for copy in plan.copies] == [first]
        assert "differ" in plan.conflicts[0]

    def test_peer_write_between_plan_and_copy_is_not_replaced(self, tmp_path):
        source = write_json(tmp_path / "rec" / "subject.json", {"subject_id": "1"})
        plan = plan_metadata_copies([found(source)], tmp_path / "session")
        write_json(tmp_path / "session" / "subject.json", {"subject_id": "peer"})

        with pytest.raises(FileExistsError, match="meanwhile"):
            copy_metadata(plan)
        assert json.loads((tmp_path / "session" / "subject.json").read_text())["subject_id"] == "peer"


class TestTransferCarriesMetadata:
    def test_ecephys_metadata_lands_at_session_top_and_is_kept_out_of_ecephys(self, tmp_path):
        source = tmp_path / "d" / RECORDING
        (source / "Record Node 101").mkdir(parents=True)
        write_json(source / "data_description.json", {"schema_version": "2.0.0"})
        profile = EcephysProfile(stage=tmp_path / "stage", source_roots=(SourceRoot("d", tmp_path / "d"),))
        copier = RecordingCopier()

        result = transfer_recording(profile, subject_id="786867", recording=RECORDING, copier=copier)

        assert copier.plans[0].steps[0].exclude_files == (Path("data_description.json"),)
        assert (result.session_dir / "metadata-dir" / "data_description.json").is_file()
        assert "metadata data_description.json (v2)" in result.plan_text

    def test_rig_metadata_dir_is_carried_and_left_out_of_the_data_whole(self, tmp_path):
        source = tmp_path / "d" / RECORDING
        write_json(source / "metadata-dir" / "session.json", {"schema_version": "1.1.0"})
        write_json(source / "metadata-dir" / "rig.json", {"schema_version": "1.1.0"})
        write_json(source / "extras" / "subject.json", {"schema_version": "1.1.0"})
        (source / "extras" / "notes.txt").write_text("kept with the data")
        profile = EcephysProfile(
            stage=tmp_path / "stage",
            source_roots=(SourceRoot("d", tmp_path / "d"),),
            metadata_dirs=(Path("metadata-dir"), Path("extras")),
        )
        copier = RecordingCopier()

        result = transfer_recording(profile, subject_id="786867", recording=RECORDING, copier=copier)

        step = copier.plans[0].steps[0]
        assert step.exclude_dirs == (Path("metadata-dir"),)
        assert step.exclude_files == (Path("extras/subject.json"),)
        carried = sorted(path.name for path in (result.session_dir / "metadata-dir").iterdir())
        assert carried == ["rig.json", "session.json", "subject.json"]

    def test_per_source_vr_foraging_files_are_carried_beside_the_modality_folders(self, tmp_path):
        source = tmp_path / "behavior-root" / RECORDING
        (source / "behavior").mkdir(parents=True)
        (source / "behavior-videos").mkdir()
        write_json(source / "acquisition_vrforaging.json", {"schema_version": "2.0.80"})
        write_json(source / "instrument_vrforaging.json", {"schema_version": "2.0.80"})
        profile = parse_profile(
            {
                "modality": "behavior",
                "stage": str(tmp_path / "stage"),
                "source_root": str(tmp_path / "behavior-root"),
                "layout": "modality-folders",
            }
        )

        result = transfer_recording(profile, subject_id="786867", recording=RECORDING, copier=RecordingCopier())

        carried = sorted(path.name for path in (result.session_dir / "metadata-dir").iterdir())
        assert carried == ["acquisition_vrforaging.json", "instrument_vrforaging.json"]
        assert {copy.source.generation for copy in result.metadata.copies} == {SchemaGeneration.V2}

    def test_dry_run_reports_without_writing(self, tmp_path):
        source = tmp_path / "d" / RECORDING
        write_json(source / "session.json", {"schema_version": "1.1.0"})
        profile = EcephysProfile(stage=tmp_path / "stage", source_roots=(SourceRoot("d", tmp_path / "d"),))

        result = transfer_recording(profile, subject_id="786867", recording=RECORDING, dry_run=True)

        assert [copy.source.name for copy in result.metadata.copies] == ["session.json"]
        assert not (result.session_dir / "metadata-dir").exists()

    def test_no_metadata_is_fine(self, tmp_path):
        (tmp_path / "d" / RECORDING).mkdir(parents=True)
        profile = EcephysProfile(stage=tmp_path / "stage", source_roots=(SourceRoot("d", tmp_path / "d"),))

        result = transfer_recording(profile, subject_id="786867", recording=RECORDING, copier=RecordingCopier())

        assert result.metadata.copies == ()
        assert result.metadata.conflicts == ()


class TestMetadataDirsProfile:
    def test_default_is_the_recording_metadata_dir_then_its_top_level(self):
        profile = parse_profile({"modality": "behavior", "stage": "S:/", "source_root": "D:/behavior"})
        assert profile.metadata_dirs == (Path("metadata-dir"), Path("."))

    @pytest.mark.parametrize("entry", ["C:/metadata", "../elsewhere", r"\\server\share"])
    def test_entries_must_stay_inside_the_recording(self, entry):
        with pytest.raises(ValueError, match="inside the recording"):
            parse_profile({"modality": "behavior", "stage": "S:/", "source_root": "D:/b", "metadata_dirs": [entry]})


class TestRobocopyExcludeFiles:
    def test_excluded_files_pass_as_full_paths(self, tmp_path, monkeypatch):
        (tmp_path / "src").mkdir()
        calls = []

        def fake_run(args, capture_output, text, check=False):
            calls.append(args)
            return subprocess.CompletedProcess(args=args, returncode=1, stdout="", stderr="")

        monkeypatch.setattr(subprocess, "run", fake_run)
        RobocopyCopier().copy_tree(
            CopyStep(tmp_path / "src", tmp_path / "dst", "copy", exclude_files=(Path("subject.json"),))
        )

        assert calls[0][-2:] == ["/XF", str(tmp_path / "src" / "subject.json")]
