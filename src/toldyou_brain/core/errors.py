"""Exceptions raised deliberately by ToldYou-Brain."""


class ToldYouError(Exception):
    """Base class for all expected, user-facing errors in ToldYou-Brain."""


class DataQualityError(ToldYouError):
    """Market data failed ingest or snapshot integrity checks."""


class LookAheadError(ToldYouError):
    """Attempted to access market data after the MarketView's as-of session."""


class ReconciliationError(ToldYouError):
    """Live/paper account snapshot failed pre-decision validation or reconciliation."""
