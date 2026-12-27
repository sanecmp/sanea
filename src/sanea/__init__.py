"""Parent application for sanex-managed computers."""

from importlib.metadata import PackageNotFoundError, version

VERSION = '0.2.0'

try:
    __version__ = version("sanecmp-sanea")

except PackageNotFoundError:
    __version__ = "development"
