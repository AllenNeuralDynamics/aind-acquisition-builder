"""Make you some acquisition.jsons for questionable good"""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("aind-acquisition-builder")
except PackageNotFoundError:
    __version__ = "0.0.0.dev0"
