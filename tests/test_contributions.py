"""Tests for reading, harmonizing, merging and gather-checking per-source metadata contributions.

The fixture is a VR-foraging ephys session: the VR software's own v2 files plus the ephys generator's.
"""

import json
import shutil
import sys
from datetime import date
from pathlib import Path

import pytest
from aind_data_schema.components.connections import Connection
from aind_data_schema.core.acquisition import Acquisition

from aind_acquisition_builder.contributions import (
    Contribution,
    V1MetadataError,
    load_v2,
    read_contributions,
    upgrade_v1,
    write_contributions,
)
from aind_acquisition_builder.gather import check_gather
from aind_acquisition_builder.merge import merge_instruments, merge_session
from aind_acquisition_builder.metadata import find_metadata_files
from aind_acquisition_builder.session import SessionSettings, harmonize, normalize_experimenters

FIXTURE = Path(__file__).parent / "fixtures" / "vr_ecephys_session"
V1_FIXTURE = Path(__file__).parent / "fixtures" / "v1_ecephys_session"
INSTRUMENT_ID = "323_ND-EPHYS-2-VR_20261118"


@pytest.fixture(scope="module")
def contributions() -> list[Contribution]:
    return read_contributions(FIXTURE)


def by_source(contributions: list[Contribution], source: str) -> Contribution:
    return next(c for c in contributions if c.source == source)


def settings_for(contributions: list[Contribution], **overrides: object) -> SessionSettings:
    ephys_instrument = by_source(contributions, "ecephys").instrument
    assert ephys_instrument is not None
    values: dict[str, object] = {
        "instrument_id": INSTRUMENT_ID,
        "acquisition_type": "AindVrForaging",
        "global_coordinate_system": ephys_instrument.global_coordinate_system,
        "location": "323",
        "modification_date": date(2026, 11, 18),
        "temperature_control": None,
    }
    values.update(overrides)
    return SessionSettings(**values)  # type: ignore[arg-type]


@pytest.fixture(scope="module")
def harmonized(contributions: list[Contribution]) -> tuple[Contribution, ...]:
    return harmonize(contributions, settings_for(contributions)).contributions


def write_raw(directory: Path, name: str, data: object) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / name).write_text(json.dumps(data))


class TestReadContributions:
    def test_reads_each_source_pair(self, contributions: list[Contribution]) -> None:
        assert [c.source for c in contributions] == ["ecephys", "vrforaging"]
        assert all(c.acquisition is not None and c.instrument is not None for c in contributions)

    def test_bare_files_have_empty_source(self, tmp_path: Path) -> None:
        shutil.copy(FIXTURE / "acquisition_ecephys.json", tmp_path / "acquisition.json")
        [only] = read_contributions(tmp_path)
        assert only.source == "" and only.instrument is None

    def test_rejects_v1_document(self) -> None:
        with pytest.raises(V1MetadataError):
            load_v2({"schema_version": "1.1.3"}, Acquisition)

    def test_refuses_mixed_generations(self, tmp_path: Path) -> None:
        shutil.copy(FIXTURE / "acquisition_ecephys.json", tmp_path)
        write_raw(tmp_path, "session.json", {"schema_version": "1.0.0"})
        with pytest.raises(ValueError, match="mixes v1"):
            read_contributions(tmp_path)

    def test_round_trips_through_written_files(self, contributions: list[Contribution], tmp_path: Path) -> None:
        written = write_contributions(tmp_path, contributions)
        assert sorted(p.name for p in written) == sorted(p.name for p in FIXTURE.glob("*.json"))
        assert read_contributions(tmp_path) == contributions

    def test_contribution_needs_a_document(self) -> None:
        with pytest.raises(ValueError, match="neither"):
            Contribution("empty")


class TestUpgradeV1:
    def test_without_upgrader_says_which_extra(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setitem(sys.modules, "aind_metadata_upgrader.upgrade", None)
        with pytest.raises(ImportError, match=r"\[upgrade\]"):
            upgrade_v1({"schema_version": "1.0.0"})

    def test_needs_a_document(self) -> None:
        pytest.importorskip("aind_metadata_upgrader")
        with pytest.raises(ValueError, match="session, a rig"):
            upgrade_v1()

    def test_v1_folder_reads_as_one_upgraded_contribution(self) -> None:
        pytest.importorskip("aind_metadata_upgrader")
        [only] = read_contributions(V1_FIXTURE)
        assert only.source == "v1"
        assert only.acquisition is not None and only.instrument is not None
        assert only.acquisition.instrument_id == only.instrument.instrument_id == "323_EPHYS1_20231003"

    def test_gather_ignores_v1(self) -> None:
        problems = check_gather(V1_FIXTURE).problems
        assert any("session.json is v1" in p for p in problems)
        assert "no acquisition*.json" in problems


class TestHarmonize:
    def test_reports_each_replaced_value(self, contributions: list[Contribution]) -> None:
        changes = harmonize(contributions, settings_for(contributions)).changes
        assert "acquisition_vrforaging.instrument_id: 'ND_Ephys.2-Beh' -> '323_ND-EPHYS-2-VR_20261118'" in changes
        assert "instrument_vrforaging.global_coordinate_system: origin -> Ephys Rig" in changes
        assert not any("coordinate_system:" in c and c.startswith("instrument_ecephys") for c in changes)

    def test_sets_fields_everywhere(self, harmonized: tuple[Contribution, ...]) -> None:
        for c in harmonized:
            assert c.acquisition is not None and c.instrument is not None
            assert c.acquisition.instrument_id == c.instrument.instrument_id == INSTRUMENT_ID
            assert c.acquisition.acquisition_type == "AindVrForaging"
            assert c.instrument.location == "323"

    def test_differing_field_without_setting_raises(self, contributions: list[Contribution]) -> None:
        with pytest.raises(ValueError, match="instrument_id differs"):
            harmonize(contributions, settings_for(contributions, instrument_id=None))
        with pytest.raises(ValueError, match="global_coordinate_system differs"):
            harmonize(contributions, settings_for(contributions, global_coordinate_system=None))

    def test_unset_temperature_control_is_checked_not_set(self, contributions: list[Contribution]) -> None:
        settings = settings_for(contributions)
        loose = SessionSettings(**{k: v for k, v in vars(settings).items() if k != "temperature_control"})
        assert not any("temperature_control" in c for c in harmonize(contributions, loose).changes)

    def test_subject_must_match(self, contributions: list[Contribution]) -> None:
        ephys = by_source(contributions, "ecephys")
        assert ephys.acquisition is not None
        other = Contribution("other", ephys.acquisition.model_copy(update={"subject_id": "1"}))
        with pytest.raises(ValueError, match="subject_id differs"):
            harmonize([*contributions, other], settings_for(contributions))


class TestNormalizeExperimenters:
    def test_logins_become_names_and_dedupe(self) -> None:
        names = ["blair.example", "Casey Example", "casey.example", "Blair Example", "Drew Example"]
        assert normalize_experimenters(names) == ["Blair Example", "Casey Example", "Drew Example"]


class TestMerge:
    def test_merges_one_stream_and_all_modalities(self, harmonized: tuple[Contribution, ...]) -> None:
        merged = merge_session(harmonized)
        assert merged.acquisition is not None and merged.instrument is not None
        assert merged.acquisition.instrument_id == merged.instrument.instrument_id == INSTRUMENT_ID
        assert len(merged.acquisition.data_streams) == 1
        assert [m.abbreviation for m in merged.instrument.modalities] == ["behavior", "behavior-videos", "ecephys"]
        assert merged.acquisition.calibrations, "the VR acquisition's calibration is kept"

    def test_cross_source_connection_and_drop(self, harmonized: tuple[Contribution, ...]) -> None:
        instruments = [c.instrument for c in harmonized if c.instrument is not None]
        bridge = Connection(source_device="harp_clock_generator", target_device="NI PXIe-6341", target_port="DI line 6")
        merged = merge_instruments(instruments, connections=[bridge], drop_components=["photodiode"])
        assert bridge in merged.connections
        names = merged.get_component_names()
        assert "photodiode" not in names
        assert not any("photodiode" in (c.source_device, c.target_device) for c in merged.connections)

    def test_connection_to_unknown_device_fails(self, harmonized: tuple[Contribution, ...]) -> None:
        instruments = [c.instrument for c in harmonized if c.instrument is not None]
        with pytest.raises(ValueError):
            merge_instruments(instruments, connections=[Connection(source_device="nope", target_device="computer")])

    def test_drop_unknown_component_fails(self, harmonized: tuple[Contribution, ...]) -> None:
        instruments = [c.instrument for c in harmonized if c.instrument is not None]
        with pytest.raises(ValueError, match="cannot drop"):
            merge_instruments(instruments, drop_components=["nope"])

    def test_conflicting_component_definitions_fail(self, harmonized: tuple[Contribution, ...]) -> None:
        ephys = by_source(list(harmonized), "ecephys").instrument
        assert ephys is not None
        data = ephys.model_dump(mode="json")
        data["components"][-1]["notes"] = "different"
        changed = type(ephys).model_validate(data)
        with pytest.raises(ValueError, match="defined differently"):
            merge_instruments([ephys, changed])


class TestCheckGather:
    def test_harmonized_split_files_pass(self, harmonized: tuple[Contribution, ...], tmp_path: Path) -> None:
        write_contributions(tmp_path, harmonized)
        check = check_gather(tmp_path)
        assert check.ok, check.problems
        assert sorted(check.acquisition_files) == ["acquisition_ecephys.json", "acquisition_vrforaging.json"]

    def test_raw_files_fail_on_key_fields(self, tmp_path: Path) -> None:
        shutil.copytree(FIXTURE, tmp_path, dirs_exist_ok=True)
        check = check_gather(tmp_path)
        assert not check.ok
        assert any("cannot be merged" in p for p in check.problems)

    def test_exact_file_wins(self, harmonized: tuple[Contribution, ...], tmp_path: Path) -> None:
        write_contributions(tmp_path, harmonized)
        merged = merge_session(harmonized)
        assert merged.acquisition is not None and merged.instrument is not None
        write_contributions(tmp_path, [Contribution("", merged.acquisition, merged.instrument)])
        check = check_gather(tmp_path)
        assert check.ok and check.acquisition_files == ["acquisition.json"]

    def test_missing_acquisition_type_and_v1_flagged(
        self, harmonized: tuple[Contribution, ...], tmp_path: Path
    ) -> None:
        ephys = by_source(list(harmonized), "ecephys")
        assert ephys.acquisition is not None
        untyped = Contribution(
            "ecephys", ephys.acquisition.model_copy(update={"acquisition_type": ""}), ephys.instrument
        )
        write_contributions(tmp_path, [untyped])
        write_raw(tmp_path, "rig.json", {"schema_version": "1.0.0"})
        problems = check_gather(tmp_path).problems
        assert any("acquisition_type" in p for p in problems)
        assert any("rig.json is v1" in p for p in problems)

    def test_cross_validation_runs(self, harmonized: tuple[Contribution, ...], tmp_path: Path) -> None:
        vr = by_source(list(harmonized), "vrforaging")
        ephys = by_source(list(harmonized), "ecephys")
        write_contributions(tmp_path, [Contribution("x", ephys.acquisition, vr.instrument)])
        assert any("validate_" in p for p in check_gather(tmp_path).problems)


class TestCarryContributions:
    def test_prefixed_files_are_found(self) -> None:
        names = sorted(f.name for f in find_metadata_files([FIXTURE]))
        assert names == sorted(p.name for p in FIXTURE.glob("*.json"))


class TestCli:
    def test_combine_split_then_check(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        from aind_acquisition_builder.scripts.cli import main

        out = tmp_path / "out"
        main(
            [
                "combine",
                "--metadata-dir", str(FIXTURE),
                "--out", str(out),
                "--instrument-id", INSTRUMENT_ID,
                "--acquisition-type", "AindVrForaging",
                "--coordinate-system-from", "ecephys",
                "--location", "323",
            ]
        )  # fmt: skip
        assert "instrument_vrforaging.location: None -> '323'" in capsys.readouterr().out
        main(["check", "--metadata-dir", str(out)])
        assert capsys.readouterr().out.rstrip().endswith("ok")

    def test_combine_merged(self, tmp_path: Path) -> None:
        from aind_acquisition_builder.scripts.cli import main

        out = tmp_path / "out"
        main(
            [
                "combine",
                "--metadata-dir", str(FIXTURE),
                "--out", str(out),
                "--output", "merged",
                "--instrument-id", INSTRUMENT_ID,
                "--acquisition-type", "AindVrForaging",
                "--coordinate-system-from", "ecephys",
                "--location", "323",
            ]
        )  # fmt: skip
        assert sorted(p.name for p in out.iterdir()) == ["acquisition.json", "instrument.json"]
        assert check_gather(out).ok

    def test_check_fails_on_raw_folder(self) -> None:
        from aind_acquisition_builder.scripts.cli import main

        with pytest.raises(SystemExit) as exc:
            main(["check", "--metadata-dir", str(FIXTURE)])
        assert exc.value.code == 1
