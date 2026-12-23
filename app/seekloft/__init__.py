"""Seekloft: local search across your self-hosted services."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("seekloft")
except PackageNotFoundError:  # a source tree that is not installed
    __version__ = "0.0.0"
