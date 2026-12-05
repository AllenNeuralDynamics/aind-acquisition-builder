"""Robocopy-backed transfer execution."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass

from aind_acquisition_builder.layout import CopyStep, TransferPlan, missing_required_sources, validate_transfer_plan


class RobocopyError(RuntimeError):
    """Raised when robocopy reports a failure return code."""


@dataclass(frozen=True)
class RobocopyCopier:
    """Copy directories with native Windows robocopy."""

    executable: str = "robocopy"
    retries: int = 3
    wait_seconds: int = 5

    def copy_tree(self, step: CopyStep) -> None:
        """Copy one planned directory tree."""
        if not step.source.exists():
            if step.required:
                raise FileNotFoundError(f"required source does not exist: {step.source}")
            return

        step.destination.parent.mkdir(parents=True, exist_ok=True)
        args = self._args(step)
        # check=False is load-bearing: robocopy returns 0-7 on success (bit flags
        # for what it copied) and only >=8 is a failure, so a raising check would
        # reject every copy that actually moved a file.
        result = subprocess.run(args, capture_output=True, text=True, check=False)

        if result.returncode >= 8:
            command = " ".join(args)
            raise RobocopyError(
                f"robocopy failed with return code {result.returncode}: {command}\n"
                f"stdout:\n{result.stdout}\n"
                f"stderr:\n{result.stderr}"
            )

    def copy_plan(self, plan: TransferPlan) -> None:
        """Validate and execute a transfer plan."""
        validate_transfer_plan(plan)
        missing = missing_required_sources(plan)
        if missing:
            formatted = ", ".join(str(path) for path in missing)
            raise FileNotFoundError(f"required source directories do not exist: {formatted}")

        for step in plan.steps:
            self.copy_tree(step)

    def _args(self, step: CopyStep) -> list[str]:
        args = [
            self.executable,
            str(step.source),
            str(step.destination),
            "/E",
            "/Z",
            f"/R:{self.retries}",
            f"/W:{self.wait_seconds}",
            "/NP",
        ]
        if step.exclude_dirs:
            args.append("/XD")
            args.extend(str(step.source / exclude_dir) for exclude_dir in step.exclude_dirs)
        if step.exclude_files:
            # Full paths: a bare name would exclude that name at every depth.
            args.append("/XF")
            args.extend(str(step.source / exclude_file) for exclude_file in step.exclude_files)
        return args
