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

Add the `upgrade` extra to read v1 `session.json` / `rig.json`. `push`
generates metadata only when the matching generator,
`aind-behavior-video-metadata` or `aind-bwcd-ephys-metadata-generation`, is
installed beside it; staging alone needs neither.

To develop the code, run:
```bash
uv sync --all-extras --all-groups
```

## CLI

`acquisition-builder` can push one rig's contribution into a shared session
directory and later merge all `partial_*.json` files into `acquisition.json`.
For the intended boundary between this reusable builder and rig-specific
operator tooling, see [RIG_LAYERING.md](RIG_LAYERING.md).

Behavior rig profile example:

```toml
modality = "behavior"
stage = '\\vast\bwcd\staging'
instrument_id = "EPHYS_RIG_323"
source_root = "D:/behavior-sessions"
parser = "justframes"
layout = "nested-videos"   # or "modality-folders"
platform = "ecephys"       # session folder prefix; both rigs must match
```

`layout` says how a recording folder is arranged. `nested-videos` (the
default) takes `behavior/` with `behavior-videos/` inside it and moves the
videos to the session's top level; `modality-folders` copies `behavior/` and
an optional `behavior-videos/` that already sit side by side. `platform` is
the first part of the session folder name, `<platform>_<subject>_<date>`,
and defaults to `ecephys`.

Ecephys rig profile example:

```toml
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
```

Run a dry run first:

```bash
acquisition-builder push --profile ephys_rig323.toml --subject 786867 --recording 786867_2026-07-08_10-12-00 --dry-run
```

Then push and merge:

```bash
acquisition-builder push --profile ephys_rig323.toml --subject 786867 --recording 786867_2026-07-08_10-12-00
acquisition-builder merge //vast/bwcd/staging/ecephys_786867_2026-07-08_10-12-00 --acquisition-type "Ephys + Behavior"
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
