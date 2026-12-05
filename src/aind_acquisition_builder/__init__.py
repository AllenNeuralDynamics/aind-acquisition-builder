"""Make you some acquisition.jsons for questionable good."""

from importlib.metadata import PackageNotFoundError, version

from aind_acquisition_builder.contributions import (
    Contribution,
    load_acquisition,
    load_instrument,
    read_contributions,
    upgrade_v1,
    write_contributions,
)
from aind_acquisition_builder.gather import GatherCheck, check_gather
from aind_acquisition_builder.io import read_partials, write_acquisition, write_instrument, write_partial
from aind_acquisition_builder.merge import (
    MergedSession,
    merge_acquisition,
    merge_acquisitions,
    merge_instruments,
    merge_session,
)
from aind_acquisition_builder.models import SessionPartial
from aind_acquisition_builder.session import Harmonized, SessionSettings, harmonize, normalize_experimenters

try:
    __version__ = version("aind-acquisition-builder")
except PackageNotFoundError:
    __version__ = "0.0.0.dev0"

__all__ = [
    "Contribution",
    "GatherCheck",
    "Harmonized",
    "MergedSession",
    "SessionPartial",
    "SessionSettings",
    "check_gather",
    "harmonize",
    "load_acquisition",
    "load_instrument",
    "merge_acquisition",
    "merge_acquisitions",
    "merge_instruments",
    "merge_session",
    "normalize_experimenters",
    "read_contributions",
    "read_partials",
    "upgrade_v1",
    "write_acquisition",
    "write_contributions",
    "write_instrument",
    "write_partial",
]
