"""Atlas : infrastructure cumulative de connaissance, avec provenance et audit."""

__version__ = "0.1.0"


class Refus(Exception):
    """Une règle du système interdit l'opération (droit, provenance, cohérence)."""
