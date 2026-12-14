"""Domain errors.

Infrastructure adapters translate OSError/struct.error into these so the
application and presentation layers never depend on low-level exception types.
"""
from __future__ import annotations


class DomainError(Exception):
    """Base class for all domain-level failures."""


class UnsupportedFormatError(DomainError):
    """The file is not a btsnoop capture we can read."""


class CaptureOpenError(DomainError):
    """The capture could not be opened (permissions, missing file, ...)."""


class CorruptRecordError(DomainError):
    """A record could not be decoded; may be recoverable by skipping it."""

    def __init__(self, message: str, record_index: int = -1, offset: int = -1):
        super().__init__(message)
        self.record_index = record_index
        self.offset = offset


class QuerySyntaxError(DomainError):
    """The user's query string could not be parsed."""

    def __init__(self, message: str, token: str = ""):
        super().__init__(message)
        self.token = token


class OperationCancelled(DomainError):
    """A long-running operation was cancelled by the user."""


class ReassemblyError(DomainError):
    """ACL fragments could not be reassembled into a complete PDU."""
