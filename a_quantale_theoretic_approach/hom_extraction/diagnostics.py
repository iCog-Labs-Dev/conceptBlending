"""Structured diagnostics and bounded stage logging for the Hom enrichment stages.

Every stage that can fail on evidence (assembly, mappings, comparison) reports
``HomDiagnostic`` records instead of raising, so the caller can distinguish a
blocked stage, an incomplete stage, and a clean one.  Logging is deliberately
coarse: one INFO line per stage, one WARNING line per diagnostic *code* (with its
count), and per-item detail only at DEBUG.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from enum import Enum
import logging

from a_quantale_theoretic_approach.core_representation.world_atom import metta_atom

LOGGER = logging.getLogger("a_quantale_theoretic_approach.hom_extraction")


class Severity(str, Enum):
    """``ERROR`` prevents the affected artifact from being produced."""

    INFO = "info"
    WARNING = "warning"
    ERROR = "error"


@dataclass(frozen=True)
class HomDiagnostic:
    """One explicit, machine-readable finding about missing, ambiguous or invalid evidence."""

    code: str
    severity: Severity
    subject: str
    message: str

    def __post_init__(self) -> None:
        if not self.code.strip() or not self.message.strip():
            raise ValueError("HomDiagnostic requires a code and a message.")
        if not isinstance(self.severity, Severity):
            object.__setattr__(self, "severity", Severity(self.severity))

    def to_metta(self) -> str:
        return (
            f"(HomDiagnostic {metta_atom(self.code)} {self.severity.value} "
            f"{metta_atom(self.subject or 'none')} {metta_atom(self.message)})"
        )

    def to_dict(self) -> dict[str, str]:
        return {
            "code": self.code,
            "severity": self.severity.value,
            "subject": self.subject,
            "message": self.message,
        }


def has_errors(diagnostics: Iterable[HomDiagnostic]) -> bool:
    return any(item.severity is Severity.ERROR for item in diagnostics)


def log_stage(stage: str, **fields: object) -> None:
    """One INFO line per stage: ``[HOM][STAGE] name key=value ...``."""
    if LOGGER.isEnabledFor(logging.INFO):
        rendered = " ".join(f"{key}={value}" for key, value in fields.items())
        LOGGER.info("[HOM][STAGE] %s %s", stage, rendered)


def log_diagnostics(stage: str, diagnostics: Iterable[HomDiagnostic]) -> None:
    """Summarize diagnostics: one line per (severity, code) with a count; items at DEBUG."""
    items = tuple(diagnostics)
    counts = Counter((item.severity, item.code) for item in items)
    for (severity, code), count in sorted(counts.items(), key=lambda pair: (pair[0][0].value, pair[0][1])):
        level = {
            Severity.ERROR: logging.WARNING,
            Severity.WARNING: logging.WARNING,
            Severity.INFO: logging.INFO,
        }[severity]
        LOGGER.log(level, "[HOM][DIAG] %s %s code=%s count=%d", stage, severity.value, code, count)
    if LOGGER.isEnabledFor(logging.DEBUG):
        for item in items:
            LOGGER.debug("[HOM][DIAG] %s %s %s: %s", stage, item.code, item.subject, item.message)
