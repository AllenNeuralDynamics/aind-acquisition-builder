"""Tests for transfer planning and robocopy execution."""

import subprocess
from pathlib import Path

import pytest

from aind_acquisition_builder.layout import CopyStep, NamedSource, TransferPlan, validate_transfer_plan
from aind_acquisition_builder.layouts.behavior import plan_behavior_transfer
from aind_acquisition_builder.layouts.ecephys import plan_ecephys_transfer
from aind_acquisition_builder.transfer import RobocopyCopier, RobocopyError


class TestBehaviorLayout:
    def test_behavior_videos_are_hoisted(self, tmp_path):
        source = tmp_path / "source"
        session = tmp_path / "session"
        plan = plan_behavior_transfer(source, session)

        assert plan.steps[0] == CopyStep(
            source=source / "behavior",
            destination=session / "behavior",
            description="behavior logs and task output",
            exclude_dirs=(Path("behavior-videos"),),
        )
        assert plan.steps[1] == CopyStep(
            source=source / "behavior" / "behavior-videos",
            destination=session / "behavior-videos",
            description="behavior video recordings",
        )


class TestEcephysLayout:
    def test_multiple_sources_land_under_one_ecephys_subtree(self, tmp_path):
        session = tmp_path / "session"
        plan = plan_ecephys_transfer(
            [
                NamedSource("recording", Path("D:/open-ephys/rec")),
                NamedSource("sync", Path("E:/open-ephys/rec")),
            ],
            session,
        )

        assert plan.steps[0].destination == session / "ecephys" / "recording"
        assert plan.steps[1].destination == session / "ecephys" / "sync"

    def test_duplicate_source_names_raise(self, tmp_path):
        with pytest.raises(ValueError, match="duplicate"):
            plan_ecephys_transfer(
                [
                    NamedSource("recording", tmp_path / "a"),
                    NamedSource("recording", tmp_path / "b"),
                ],
                tmp_path / "session",
            )

    def test_merge_into_ecephys_marks_steps_merge_ok(self, tmp_path):
        plan = plan_ecephys_transfer(
            [NamedSource("a", tmp_path / "a"), NamedSource("b", tmp_path / "b")],
            tmp_path / "session",
            merge_into_ecephys=True,
        )

        assert {step.destination for step in plan.steps} == {tmp_path / "session" / "ecephys"}
        assert all(step.merge_ok for step in plan.steps)
        validate_transfer_plan(plan)


class TestTransferPlanValidation:
    def test_duplicate_destination_without_merge_ok_raises(self, tmp_path):
        plan = TransferPlan(
            (
                CopyStep(tmp_path / "a", tmp_path / "dest", "a"),
                CopyStep(tmp_path / "b", tmp_path / "dest", "b"),
            )
        )

        with pytest.raises(ValueError, match="same destination"):
            validate_transfer_plan(plan)


class TestRobocopyCopier:
    def test_return_code_below_eight_is_success(self, tmp_path, monkeypatch):
        source = tmp_path / "source"
        source.mkdir()
        destination = tmp_path / "destination"
        calls = []

        def fake_run(args, capture_output, text, check=False):
            calls.append((args, capture_output, text))
            return subprocess.CompletedProcess(args=args, returncode=7, stdout="ok", stderr="")

        monkeypatch.setattr(subprocess, "run", fake_run)

        RobocopyCopier().copy_tree(
            CopyStep(
                source=source,
                destination=destination,
                description="copy",
                exclude_dirs=(Path("behavior-videos"),),
            )
        )

        args, capture_output, text = calls[0]
        assert args[:3] == ["robocopy", str(source), str(destination)]
        assert "/XD" in args
        assert str(source / "behavior-videos") in args
        assert capture_output is True
        assert text is True

    def test_return_code_eight_raises(self, tmp_path, monkeypatch):
        source = tmp_path / "source"
        source.mkdir()

        def fake_run(args, capture_output, text, check=False):
            return subprocess.CompletedProcess(args=args, returncode=8, stdout="bad", stderr="worse")

        monkeypatch.setattr(subprocess, "run", fake_run)

        with pytest.raises(RobocopyError, match="return code 8"):
            RobocopyCopier().copy_tree(CopyStep(source, tmp_path / "dest", "copy"))
