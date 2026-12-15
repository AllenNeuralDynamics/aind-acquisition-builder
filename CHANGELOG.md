# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## v0.2.0 (2026-12-15)

### BREAKING CHANGE

- push_recording, build_partial, SessionPartial,
read_partials, write_partial, merge_acquisition and the merge command
are removed. Profiles no longer take instrument_id, rig_config,
insertions, insertions_dir, parser or metadata_source_name, and
parse_profile refuses any field it does not know, so a misspelled field
cannot fall back to its default. push exits 1 when a metadata file was
left behind.
- the behavior, ecephys and all extras are removed;
install a generator package beside the builder instead.

### Feat

- set the session platform and behavior layout per profile
- harmonize, merge and gather-check per-source metadata
- carry rig-written metadata files into the session
- transfer a recording without generating metadata
- build a rig profile from parsed fields
- add session rendezvous, transfer, and push mechanics

### Fix

- let mypy pass whether or not the upgrade extra is installed
- carry metadata into the session's metadata-dir
- orient the rendezvous window to the peer rig

### Refactor

- stage and assemble only; generate metadata in a later step


- drop the generator extras and local path sources
