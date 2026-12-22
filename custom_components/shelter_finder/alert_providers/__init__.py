"""Alert provider package for French government sources."""

from .base import AlertProvider, GouvAlert, ProviderError, meets_min_severity

__all__ = ["AlertProvider", "GouvAlert", "ProviderError", "meets_min_severity"]
