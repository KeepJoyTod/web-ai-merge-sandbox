"""Local isolated-verifier boundaries for AI merge candidates."""

from .service import verify_candidate

__all__ = ["verify_candidate"]
"""Fail-closed isolated candidate verification components."""

from .report import (
    ArtifactSummary,
    CheckReceipt,
    VerificationReport,
    VerificationReportError,
    build_verification_report,
)

__all__ = [
    "ArtifactSummary",
    "CheckReceipt",
    "VerificationReport",
    "VerificationReportError",
    "build_verification_report",
]
