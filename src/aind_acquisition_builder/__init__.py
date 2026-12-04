"""Make you some acquisition.jsons for questionable good."""

from importlib.metadata import PackageNotFoundError, version

from aind_acquisition_builder.io import read_partials, write_acquisition, write_partial
from aind_acquisition_builder.merge import merge_acquisition
from aind_acquisition_builder.models import SessionPartial

try:
    __version__ = version("aind-acquisition-builder")
except PackageNotFoundError:
    __version__ = "0.0.0.dev0"

__all__ = [
    "SessionPartial",
    "merge_acquisition",
    "read_partials",
    "write_acquisition",
    "write_partial",
]
