# CLAUDE.md

Guidance for Claude Code when working in this repo.

## What this package does

`aind-acquisition-builder` merges per-rig metadata into a single
aind-data-schema `Acquisition` document.

In a multi-modal session (e.g. ephys + behavior), each acquisition computer
writes a `SessionPartial` JSON file to a shared session directory on the NAS.
A small downstream step calls `merge_acquisition` to combine them into the
final `acquisition.json`.

The companion modality-specific packages produce the `DataStream`s consumed
here:

- `aind-bwcd-ephys-metadata-generation.generate_ecephys_stream()` → ecephys
  `DataStream` from Open Ephys data
- `aind-behavior-video-metadata.build_behavior_video_stream()` → behavior
  video `DataStream` from camera recordings

## Architecture

`src/` layout, Python ≥3.10, hatchling build, mypy strict.

- `models.py` — `SessionPartial` pydantic model (one rig's contribution)
- `merge.py` — `merge_acquisition(partials, *, acquisition_type) -> Acquisition`
- `io.py` — `read_partials(dir)`, `write_acquisition(dir, acq)`; convention is
  `partial_*.json` files in the session directory, output is `acquisition.json`

### Merge semantics

When combining partials, `merge_acquisition`:

- **Asserts** `subject_id` and `instrument_id` match across all partials
  (raises `ValueError` on mismatch — these are not reconcilable silently)
- **Concatenates** `data_streams`
- **Unions** `experimenters`, preserving first-seen order and deduping
- Sets `acquisition_start_time` / `acquisition_end_time` to min / max across
  all streams
- Concatenates per-partial `notes` with `[<source_hostname>]` prefixes
- Takes the first non-empty `specimen_id`
- Caller specifies `acquisition_type` explicitly — one rig should not label
  the whole session

### What `SessionPartial` intentionally does *not* contain

- `acquisition_type` — set by the merger, not by any single rig
- `acquisition_start_time` / `_end_time` — derived from `data_streams`
- Calibrations, stimulus_epochs, manipulations, subject_details — not modelled
  yet; add when there's a concrete need

## Working with aind-data-schema

`Acquisition` and `DataStream` carry **cross-field validators** that surprise
tests:

- `DataStream` requires modality-specific devices in `configurations`. E.g.,
  `Modality.ECEPHYS` needs at least one of `EphysAssemblyConfig`,
  `ProbeConfig`, `ManipulatorConfig`. `Modality.BEHAVIOR` accepts an empty
  `configurations` list — useful for lightweight test fixtures.
- `Acquisition.specimen_id` must contain the `subject_id` substring.

The test helpers in `tests/test_merge.py` use `Modality.BEHAVIOR` (empty
configs) and `Modality.BEHAVIOR_VIDEOS` (one `DetectorConfig`) precisely
because they need the lightest valid configurations. The merge logic itself
is modality-agnostic.

## Commands

```bash
uv sync --all-groups                       # install runtime + dev deps
./scripts/run_linters_and_checks.sh -c     # full pre-commit suite
uv run pytest                              # tests only
uv run pytest -k test_name                 # single test
uv run ruff format
uv run ruff check --fix
uv run mypy
uv run codespell --check-filenames
```

Always use `uv` — never bare `pip` or `python`. `ruff`, `mypy`, `codespell`,
and `interrogate` are also installed globally and can be invoked directly
during development; the pre-commit script uses the venv copies.

## Open work

- **Nothing here has run on Windows or against the real share.** `transfer.py`
  and `scripts/cli.py` have only met test doubles, so robocopy, UNC paths and
  SMB locking are unexercised.
- **Rendezvous pairs on folder-name timestamps**, which record when a rig's
  software launched rather than when its data started. The asymmetric peer
  window absorbs that offset; pairing on the data window itself (the video
  `metadata.csv` mtime and the ReferenceTime span) would remove the guess.
- **No way to produce a partial for a session already laid out on the share.**
  `push` couples copy and partial, and `merge` only combines partials that
  already exist.
- Subject details, calibrations, stimulus_epochs in `SessionPartial` — add
  on demand.

## Conventions

- Line length 120, numpy docstrings
- Tests put helpers above the test classes; one `Test<Thing>` class per concern
- Use `Path | str` for filesystem-accepting parameters; coerce internally
- Keyword-only args for "configuration" parameters (e.g.
  `merge_acquisition(..., *, acquisition_type=...)`) so positional misuse is
  impossible
