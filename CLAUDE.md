# CLAUDE.md

Guidance for Claude Code when working in this repo.

## What this package does

`aind-acquisition-builder` stages the recordings several rig PCs made of one
session into a single session folder on the stage share, carrying the metadata
files they wrote. It then assembles that session's aind-data-schema v2
`acquisition.json` / `instrument.json` from what each source wrote, and checks
the result the way the transfer service will. It generates no metadata itself.

The transfer service's `gather_preliminary_metadata` task (aind-metadata-mapper
`GatherMetadataJob`) uses an exact `acquisition.json` / `instrument.json` from
`metadata_dir` as-is; otherwise it folds every `acquisition*.json` /
`instrument*.json` there with aind-data-schema's `+`. `+` refuses differing
location, coordinate system, acquisition type, subject or specimen, and joins
differing instrument ids into `"<a>_<b>"`. Sources that each describe their own
side of a rig (e.g. the VR-foraging software and the ephys generator) therefore
need harmonizing before gather will accept them. This package does that.

Companion generators, run separately on a staged session, produce the
documents consumed here:

- `aind-bwcd-ephys-metadata-generation` → ecephys acquisition/instrument from
  Open Ephys data
- `aind-behavior-video-metadata` → behavior-video `DataStream`
- rig software (VR foraging, dynamic foraging) → its own v2 files, or v1
  `session.json` / `rig.json`

## Architecture

`src/` layout, Python ≥3.12, hatchling build, mypy strict.

- `contributions.py` — `Contribution(source, acquisition, instrument)`, one
  source's pair under the gather names `acquisition_<source>.json` /
  `instrument_<source>.json` (bare names when `source == ""`).
  `read_contributions(dir)` / `write_contributions(dir, ...)`. v2 files from an
  older 2.x minor version are revalidated against the installed schema; v1
  `session.json` / `rig.json` are upgraded with `upgrade_v1` (the `upgrade`
  extra, aind-metadata-upgrader). A folder mixing v1 and v2 is refused.
- `session.py` — `harmonize(contributions, SessionSettings)` sets instrument_id,
  acquisition_type, the instrument global_coordinate_system, location,
  modification_date, temperature_control and experimenters everywhere, and
  returns one line per replaced value. A field `+` cannot reconcile that differs
  with no setting raises. `normalize_experimenters` turns `first.last` logins
  into names and dedupes.
- `merge.py` — `merge_acquisitions` / `merge_instruments` fold with `+` as
  gather does. `merge_instruments(..., connections=, drop_components=)` adds
  connections spanning sources (they only validate once both sides are in one
  instrument) and drops components with every connection touching them.
  Differing definitions of one component name raise (`+` would silently keep
  the first), except Harp clock generators. `merge_session` does both.
- `gather.py` — `check_gather(metadata_dir)` reproduces gather's file choice
  and fold, requires an acquisition_type, runs `Metadata`'s
  instrument/acquisition cross-validators, and flags v1 files gather ignores.
  It does not reproduce the instrument-service lookup or the registered mappers.
- `io.py` — `write_acquisition`, `write_instrument`.
- `profiles.py` — rig profile TOML (`parse_profile` refuses unknown fields);
  `rendezvous.py` finds or makes the shared session folder; `layouts/` plan
  each modality's copy; `transfer.py` runs robocopy.
- `push.py` — `transfer_recording` resolves the session folder, copies the
  recording, and carries its metadata files.
- `metadata.py` — carries rig-written files, including per-source
  contribution files, into the session's `metadata-dir/`, never overwriting a
  different file or mixing v1 with v2.
- CLI: `push` (stage one recording), `combine` (harmonize, then write split
  per-source files or merged `acquisition.json` / `instrument.json`), `check`.

Two output modes. Split files keep each source's document recognizable, and
gather merges them. Merged files are required when the instrument needs
connections between components from different sources, since no single
source's instrument can hold those.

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
- **A `build` command** that runs the generators on a staged session and
  writes their files into its `metadata-dir/`, with each generator as an
  extra, once the generators are on PyPI.
- Rig facts (instrument-id pattern, sync-line connections, components to drop)
  are supplied by the caller of `merge_instruments`; they belong in rig
  profiles so `combine` can apply them.

## Conventions

- Line length 120, numpy docstrings
- Tests put helpers above the test classes; one `Test<Thing>` class per concern
- Use `Path | str` for filesystem-accepting parameters; coerce internally
- Keyword-only args for "configuration" parameters (e.g.
  `merge_instruments(..., *, connections=...)`) so positional misuse is
  impossible
