# Rig layering

This repository should stay the reusable acquisition-asset builder. A rig
package can sit above it, but that package should mostly provide local rig
knowledge and operator workflow. The lower layers should continue to own the
portable mechanics: rendezvous, transfer layout, metadata partials, and merge.

## Layers

```text
rig package / contraqtor / launcher
  operator commands, rig defaults, acquisition-system conventions

aind-acquisition-builder
  session rendezvous, transfer plans, robocopy execution, partial writes, merge

modality metadata packages
  behavior stream builders, ecephys stream builders, schema-specific helpers

aind-data-schema and upload services
  canonical models, validation, upload submission
```

## What this package owns

`aind-acquisition-builder` owns behavior that should be the same across rigs:

- choosing or creating the shared session directory on the staging share;
- converting rig-local source directories into a canonical asset layout;
- handling robocopy semantics, including success return codes and retries;
- writing `partial_<modality>.json` files into the session directory;
- merging partials into one `acquisition.json`;
- exposing both a CLI and importable Python functions for those operations.

Concrete layout rules belong here when they reflect the upload asset shape, not
one operator's preference. For example:

- `behavior/behavior-videos` can be hoisted into top-level
  `behavior-videos/`;
- ecephys data from two local drives can be copied into one top-level
  `ecephys/` subtree;
- repeated pushes should be idempotent and should not delete another rig's
  contribution.

The implementation can keep a small copy protocol for testability and future
copy engines, but the only production implementation should remain robocopy
until there is a concrete reason to support another engine.

## What a rig package owns

A rig-specific package should encode facts that are local to one rig or one
rig family:

- where acquisition software writes local recordings;
- which profile file or default profile should be used;
- how an operator selects a subject, recording, or insertion file;
- rig-specific preflight checks such as expected drives, config files, or clock
  sync;
- small command aliases that match local operating procedures;
- optional upload submission after the asset has been built and merged.

The rig package should call this package rather than reimplement its internals.
It can do that in either of two ways.

CLI-first integration:

```bash
acquisition-builder push --profile rig323-ephys.toml \
  --subject 786867 \
  --recording 786867_2026-07-08_10-12-00
```

Library integration:

```python
from pathlib import Path

from aind_acquisition_builder.profiles import load_profile
from aind_acquisition_builder.push import push_recording

profile = load_profile(Path("rig323-ephys.toml"))
result = push_recording(
    profile,
    subject_id="786867",
    recording="786867_2026-07-08_10-12-00",
)
print(result.session_dir)
```

The CLI path is easiest to review and debug. The library path is useful when a
rig package needs a richer operator UI, a contraqtor task, or a workflow that
chains push, merge, and upload.

## Where contraqtor fits

Contraqtor is in the same orchestration space as a rig package or launcher. It
should sit above `aind-acquisition-builder`, not inside it.

That means contraqtor can:

- discover the just-finished recording;
- collect or validate operator inputs;
- pick the right rig profile;
- invoke `push_recording()` or the `acquisition-builder push` command;
- run merge when expected partials are present;
- submit the final asset to an upload service.

Contraqtor should not own:

- the shared-session rendezvous algorithm;
- robocopy return-code handling;
- behavior-video hoisting;
- ecephys multi-source layout;
- `SessionPartial` or `acquisition.json` merge semantics.

Keeping those pieces in this package gives the rig layer one narrow job:
translate local rig context into a call to the builder.

## Suggested rig package shape

```text
aind-rig323-acquisition/
  src/aind_rig323_acquisition/
    __init__.py
    cli.py              # operator commands
    profiles.py         # packaged/default profile paths
    preflight.py        # local drive/config checks
    upload.py           # optional upload-service integration
  profiles/
    ephys.toml
    behavior.toml
```

Example operator commands:

```bash
rig323-acquisition push-ephys --subject 786867 --recording latest
rig323-acquisition push-behavior --subject 786867 --recording latest
rig323-acquisition finalize --subject 786867 --recording latest
```

Those commands can be friendly and rig-specific. Internally, they should still
produce the same `aind-acquisition-builder` profile and call the same
builder-level API.

## Review boundary

When reviewing future changes, use this boundary:

- if the behavior changes the canonical staged asset or metadata merge, it
  belongs in `aind-acquisition-builder`;
- if the behavior is about one rig's local paths, operator UX, or upload
  policy, it belongs in the rig package or contraqtor layer;
- if the behavior is schema or modality metadata generation, it belongs in the
  relevant metadata package and should be imported lazily here.
