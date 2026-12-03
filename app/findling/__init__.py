"""Findling: local search across your self-hosted services."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("findling")
except PackageNotFoundError:  # a source tree that is not installed
    __version__ = "0.0.0"
