"""Structured domain errors. API and CLI map these to explicit statuses and codes."""

from __future__ import annotations

from typing import Any


class ScriptGuardError(Exception):
    code = "scriptguard_error"
    status_code = 400

    def __init__(self, message: str, *, code: str | None = None, status_code: int | None = None, details: dict[str, Any] | None = None):
        super().__init__(message)
        self.message = message
        if code is not None:
            self.code = code
        if status_code is not None:
            self.status_code = status_code
        self.details = details or {}

    def to_dict(self) -> dict[str, Any]:
        return {"error": {"code": self.code, "message": self.message, "details": self.details}}


class ValidationError(ScriptGuardError):
    code = "validation_error"
    status_code = 400


class UnsupportedFormatError(ScriptGuardError):
    code = "unsupported_format"
    status_code = 415


class FileTooLargeError(ScriptGuardError):
    code = "file_too_large"
    status_code = 413


class ExtractionError(ScriptGuardError):
    code = "extraction_failed"
    status_code = 422


class NotFoundError(ScriptGuardError):
    code = "not_found"
    status_code = 404


class ConflictError(ScriptGuardError):
    code = "conflict"
    status_code = 409


class CancelledError(ScriptGuardError):
    code = "cancelled"
    status_code = 409
