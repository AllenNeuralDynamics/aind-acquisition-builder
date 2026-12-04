# Design: multi-rig session transfer + rendezvous + acquisition merge

Status: **design, not yet implemented.** This document reconstructs and
completes a design first sketched in a 2026-05-20 session whose live transcript
is gone; the surviving evidence is this repo's code, its `CLAUDE.md` "Open
work" section, and the user-prompt history in `~/.claude/history.jsonl`.
Implementation is intended for a **separate conversation**.

---

## Context

Brain-wide circuit-dynamics (BWCD) ephys sessions are acquired on **two
separate Windows computers** that do not talk to each other:

- an **ephys computer** (Open Ephys) and
- a **behavior computer** (behavior + behavior videos).

Both need to push their session data to the lab NAS (**`vast`**, reached as an
**SMB/CIFS share**), rename it to
[aind-file-standards](https://allenneuraldynamics.github.io/aind-file-standards/),
and contribute to a single aind-data-schema `acquisition.json` for the session.

Hard constraints from the original discussion:

- **No coordination between the two rigs.** They must independently agree on
  one shared session directory on the NAS, using only a loose common timestamp
  (start times can differ by up to ~1 hr; **±1–2 hr precision** is acceptable).
- **No launcher wrapping acquisition.** The operator **triggers the tool
  manually at the *end*** of acquisition on each computer ("claim at the end").
- Sessions run **once or twice a day**.
- The two metadata streams (ephys, behavior) must be **merged** into one
  `acquisition.json`.

### What already exists (do not rebuild)

- `aind_acquisition_builder.models.SessionPartial` — one rig's contribution.
- `aind_acquisition_builder.merge.merge_acquisition(partials, *, acquisition_type)`
  — combines partials → `Acquisition`.
- `aind_acquisition_builder.io.read_partials()` / `write_acquisition()` —
  `partial_*.json` in a session dir → `acquisition.json`.
- Upstream `DataStream` generators, both present:
  - `aind_bwcd_ephys_metadata_generation.acquisition.generate_ecephys_stream()`
  - `aind_behavior_video_metadata.stream.build_behavior_video_stream()`

### What this design adds (the gaps)

1. **Rendezvous** — independent agreement on one NAS session directory.
2. **Transfer** — native **robocopy** copy of rig data into that directory,
   renamed to aind-file-standards.
3. **CLI** — wire rendezvous → transfer → stream generation → partial write,
   plus a `merge` subcommand.

---

## Decisions (locked)

| Decision | Choice | Rationale |
|---|---|---|
| Transfer engine | **Native `robocopy`** (no WSL) | Orchestration is Python (already required for metadata). robocopy is only the copy engine, called via `subprocess`. Removes the WSL dependency from every rig at no cost. Battle-tested on Windows→SMB, restartable (`/Z`). |
| Code home | **Extend `aind-acquisition-builder`** | Its `CLAUDE.md` already lists rendezvous + CLI as open work. Keeps merge + rendezvous + CLI in one place. |
| Metadata timing | **Generate after data lands on NAS** | Stream is built from the final landed files, so paths in `acquisition.json` are the canonical NAS paths — no path rewriting. |
| Copy abstraction | Thin `Copier` seam, robocopy impl only | Lets rsync slot in later without over-building now. |

### Feasibility of native robocopy (the open question)

Fully feasible. Everything that is *not* a raw file copy is Python running
natively on Windows (the same interpreter that runs metadata generation):

- **Rendezvous / atomic claim** — `os.mkdir` / `open(..., "x")` on the SMB
  share are atomic and raise `FileExistsError` on collision → clean
  first-writer-wins. No WSL needed.
- **Renaming to aind-file-standards** — Python computes the destination path;
  robocopy copies `source → dest`.
- **The one gotcha** — robocopy uses **bit-coded exit codes**: **0–7 =
  success** (1=copied, 2=extra, 4=mismatch, etc.), **≥8 = failure**. A naive
  `check=True` treats exit 1 as an error. The `RobocopyCopier` must treat
  `returncode < 8` as success.

---

## End-to-end flow (per rig, run manually after acquisition)

```
operator runs:  acquisition-builder push --modality ecephys \
                    --subject 786867 --source D:\data\... \
                    --stage \\vast\bwcd\staging

 1. RENDEZVOUS   agree on session dir name on the NAS (see below)
 2. TRANSFER     robocopy rig data -> <session_dir>/<aind-standard-subtree>
 3. GENERATE     build DataStream from the *landed* files
 4. PARTIAL      write <session_dir>/partial_<modality>.json  (SessionPartial)

later (either rig, or a cron/manual step once both partials present):
 5. MERGE        acquisition-builder merge <session_dir>
                    -> read_partials -> merge_acquisition -> acquisition.json
```

---

## 1. Rendezvous protocol

**Goal:** two rigs, no direct coordination, must land in the same session
directory named to aind-file-standards.

**Session directory name** (aind-file-standards):
`ecephys_{subject_id}_{YYYY-MM-DD}_{HH-MM-SS}`.
`ecephys` is the session *platform* (behavior video is a *modality* inside the
ecephys session, not its own platform), so the only value needing agreement is
the **datetime** — subject and platform are known identically to both rigs.

**Join criterion (the ±N-hr window):** a rig looking to join scans
`{stage}/ecephys_{subject_id}_*`, parses each datetime, and joins any existing
directory whose timestamp is within **±N hours** (default `N=2`) of its own
acquisition start. Otherwise it creates a new one named from its own start time.

**Race:** two rigs finishing within the window, both scanning empty, both
creating differently-named dirs. Eliminate it with a **short-lived claim-file
mutex** guarding the scan-or-create critical section:

```
lock = {stage}/.claim_ecephys_{subject_id}.lock
acquire: open(lock, "x")           # atomic exclusive create on SMB; retry w/ backoff
  session = scan for existing ecephys_{subject}_* within ±N hr
  if none: session = mkdir(ecephys_{subject}_{my_start})   # atomic
release: unlink(lock)
```

- The lock only serializes the *decision* (milliseconds), not the transfer.
- **Stale-lock safety:** stamp the lock with host + ISO time; if a lock is
  older than a TTL (e.g. 10 min) treat it as abandoned and steal it.
- Because sessions are ≤2/day, contention is near-zero; the mutex is a
  correctness backstop, not a hot path.

**`rendezvous.py` API (new):**

```python
def resolve_session_dir(
    stage: Path | str, *, subject_id: str, start_time: datetime,
    window_hours: float = 2.0, platform: str = "ecephys",
) -> Path: ...   # returns the (created or joined) session directory
```

---

## 2. Transfer (`transfer.py`, new)

```python
class Copier(Protocol):
    def copy_tree(self, src: Path, dst: Path) -> None: ...

class RobocopyCopier:
    """robocopy /E /Z /R:3 /W:5 /NP /NFL /NDL <src> <dst>; ok if rc < 8."""
```

- `/E` recurse incl. empty dirs, `/Z` restartable, `/R:3 /W:5` bounded retries,
  `/NP /NFL /NDL` quiet-ish logging. **Do not** use `/MIR` (it deletes on the
  destination — dangerous for a shared session dir).
- **Verification:** optional post-copy pass — re-run robocopy in list-only mode
  (`/L`) and assert nothing remains to copy; or compare file counts + sizes.
  robocopy has no content checksums, so treat `/Z` + size/count as sufficient
  and note the limitation.
- Destination subtree follows aind-file-standards for the modality (e.g.
  ephys under the session root; behavior video under `behavior-videos/`).

---

## 3. Metadata generation + partial write (after landing)

After the copy completes, build the stream from the **landed** files and write
the partial into the session directory:

- ephys rig → `generate_ecephys_stream(<session_dir>/...)` →
  `SessionPartial(subject_id, instrument_id, data_streams=[stream],
  source_hostname=socket.gethostname(), ...)` → `partial_ecephys.json`
- behavior rig → `build_behavior_video_stream(...)` → `partial_behavior.json`

Filenames follow `io.PARTIAL_GLOB` (`partial_*.json`). Nothing else changes in
`io.py` / `models.py` / `merge.py`.

---

## 4. Merge (existing library, new CLI wrapper)

`acquisition-builder merge <session_dir>` =
`write_acquisition(dir, merge_acquisition(read_partials(dir),
acquisition_type=...))`.

- Run manually, or by a tiny "both partials present?" poll. The merge is
  idempotent — safe to re-run when the second partial arrives.
- `acquisition_type` (e.g. `"Ephys + Behavior"`) is a CLI arg — per the merge
  contract, no single rig labels the whole session.

---

## Proposed module / CLI layout (in `aind-acquisition-builder`)

```
src/aind_acquisition_builder/
  models.py        # exists
  merge.py         # exists
  io.py            # exists
  rendezvous.py    # NEW  resolve_session_dir + claim-file mutex
  transfer.py      # NEW  Copier protocol + RobocopyCopier
  session_name.py  # NEW  aind-file-standards name build/parse (datetime <-> name)
  scripts/cli.py   # NEW  pydantic-settings CliApp: `push` and `merge` subcommands
```

CLI (pydantic-settings `CliApp`, matching the sibling repos' pattern):

- `acquisition-builder push` — rendezvous + transfer + generate + partial, for
  one rig. Flags: `--modality {ecephys,behavior}`, `--subject`, `--source`,
  `--stage`, `--start-time` (default: infer from source), `--window-hours`,
  `--instrument-id`.
- `acquisition-builder merge <session_dir>` — `--acquisition-type`.

Modality → stream-generator dispatch lives in `push`; the ephys and behavior
generator packages stay as separate deps (import lazily so a behavior rig need
not install ephys deps).

---

## Edge cases / failure modes

- **Rig runs twice for one session** → re-scan finds its own dir, re-copies
  (robocopy skips unchanged), overwrites its own partial. Idempotent.
- **Second rig never runs** → session dir has one partial; `merge` still
  produces a valid single-stream `acquisition.json`.
- **Clocks skewed > window** → the two rigs create separate dirs. Mitigate with
  a generous `N=2`; document that both rig clocks should be NTP-synced.
- **Crash mid-copy** → `/Z` resumes on re-run; partial not yet written, so no
  half-merged metadata.
- **subject_id / instrument_id mismatch between partials** →
  `merge_acquisition` raises `ValueError` (already implemented) — surfaces
  operator error rather than silently merging.
- **Stale claim lock** (rig crashed holding it) → TTL steal.

---

## Open questions for implementation

- Exact aind-file-standards subtree for behavior video vs ephys within a
  combined `ecephys_*` session — confirm against the current spec.
- Where `instrument_id` comes from on each rig (config file? CLI arg?).
- Whether `push` should also delete local source on verified success (the
  original chat raised auto-delete-after-upload; recommend **off by default**,
  opt-in `--purge-source` only after verification passes).
- Merge trigger: manual vs a scheduled "both partials present" watcher.

---

## Verification plan

1. **Unit** — `rendezvous.resolve_session_dir` with a `tmp_path` acting as the
   stage: (a) first caller creates, (b) second caller within window joins,
   (c) second caller outside window creates a second dir, (d) simulated
   concurrent claim serializes to one dir.
2. **Unit** — `RobocopyCopier` exit-code handling: mock `subprocess.run` to
   return rc=1 (success) and rc=8 (failure); assert only ≥8 raises. Skip on
   non-Windows (`shutil.which("robocopy")`).
3. **Integration (Windows rig)** — point `--stage` at the real `\\vast` share,
   run `push` on each computer against a small fake session, confirm one shared
   dir with two `partial_*.json`, then `merge` → validate `acquisition.json`
   with `Acquisition.model_validate`.
4. Run the repo suite: `./scripts/run_linters_and_checks.sh -c`.
