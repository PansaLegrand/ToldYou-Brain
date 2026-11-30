"""ToldYou-Brain: a risk-first quant trading brain for US equities."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("toldyou-brain")
except PackageNotFoundError:  # pragma: no cover - only when running from an uninstalled tree
    __version__ = "0.0.0+unknown"

__all__ = ["__version__"]
