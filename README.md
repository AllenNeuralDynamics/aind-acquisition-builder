# AIND acquisition builder

![CI](https://github.com/AllenNeuralDynamics/aind-acquisition-builder/actions/workflows/ci-call.yml/badge.svg)
[![PyPI - Version](https://img.shields.io/pypi/v/aind-acquisition-builder)](https://pypi.org/project/aind-acquisition-builder/)
[![semantic-release: angular](https://img.shields.io/badge/semantic--release-angular-e10079?logo=semantic-release)](https://github.com/semantic-release/semantic-release)
[![License](https://img.shields.io/badge/license-MIT-brightgreen)](LICENSE)
[![ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)
[![uv](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/uv/main/assets/badge/v0.json)](https://github.com/astral-sh/uv)
[![Copier](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/copier-org/copier/master/img/badge/badge-grayscale-inverted-border.json)](https://github.com/copier-org/copier)

Stages recordings that several rig PCs made of one session into a single
session folder, and assembles that session's aind-data-schema metadata.

## Installation

```bash
uv tool install aind-acquisition-builder   # the acquisition-builder command
uv add aind-acquisition-builder            # as a library
```

Add the `upgrade` extra to read v1 `session.json` / `rig.json`.

To develop the code, run:
```bash
uv sync --all-extras --all-groups
```

## CLI

`push` stages each rig's recording into the session folder; `combine` and
`check` then assemble the metadata files that the rig software and the
generators (such as `aind-bwcd-ephys-metadata-generation`, run on the staged
session) wrote into its `metadata-dir/`. Nothing here generates metadata.

### Staging a recording

`push` copies one rig PC's recording into the session folder on the stage
share, joining the folder a peer rig already made for the same session when
their start times fall within the profile's peer window. Metadata files the rig
software left in the recording (`metadata_dirs`, by default `metadata-dir/`
and then the recording's top level) are carried into the session's
`metadata-dir/`. A file that would overwrite a different one there, or mix v1
with v2 files, is left behind, and `push` exits 1 after copying the data.

Behavior rig profile:

```toml
modality = "behavior"
stage = '\\vast\bwcd\staging'
source_root = "D:/behavior-sessions"
layout = "modality-folders"   # default "nested-videos"
platform = "ecephys"          # session folder prefix; every rig in a session must match
```

`layout` says how a recording folder is arranged. `nested-videos` takes
`behavior/` with `behavior-videos/` inside it and moves the videos to the
session's top level; `modality-folders` copies `behavior/` and an optional
`behavior-videos/` that already sit side by side. `platform` is the first part
of the session folder name, `<platform>_<subject>_<date>`, and defaults to
`ecephys`.

Ecephys rig profile:

```toml
modality = "ecephys"
stage = '\\vast\bwcd\staging'

[[source_roots]]
name = "recording"
path = "D:/open-ephys"

[[source_roots]]
name = "sync"
path = "E:/open-ephys"
```

A profile naming any other field is refused. Run a dry run first, then push:

```bash
acquisition-builder push --profile ephys_rig323.toml --subject 786867 --recording 786867_2026-07-08_10-12-00 --dry-run
acquisition-builder push --profile ephys_rig323.toml --subject 786867 --recording 786867_2026-07-08_10-12-00
```

### Combining sources' own acquisition/instrument files

When each source writes full v2 documents (`acquisition_<source>.json` /
`instrument_<source>.json`, the names the transfer service's gather step
merges), or v1 `session.json` / `rig.json`, `combine` makes their key fields
agree and prints every value it replaced. `check` then reports what the gather
step will make of the folder:

```bash
acquisition-builder combine --metadata-dir SESSION/metadata-dir --out OUT \
    --instrument-id 323_ND-EPHYS-2-VR_20261118 --acquisition-type AindVrForaging \
    --coordinate-system-from ecephys --location 323 [--output merged]
acquisition-builder check --metadata-dir OUT
```

Reading v1 files needs the `upgrade` extra. Connections between components from
different sources can only be added in merged output, through
`merge_instruments(..., connections=...)` in Python.

## Development

Please test your changes using the full linting and testing suite:

```bash
./scripts/run_linters_and_checks.sh -c
```

Or run individual commands:
```bash
uv run --frozen ruff format          # Code formatting
uv run --frozen ruff check           # Linting
uv run --frozen mypy                 # Type checking
uv run --frozen interrogate -v src   # Documentation coverage
uv run --frozen codespell --check-filenames  # Spell checking
uv run --frozen pytest --cov aind_acquisition_builder # Tests with coverage
```



## License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.
