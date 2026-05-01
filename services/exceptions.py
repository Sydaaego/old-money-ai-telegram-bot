from __future__ import annotations


class UserNotFoundError(Exception):
    """Raised when a user cannot be found in the database."""


class InsufficientBalanceError(Exception):
    """Raised when generation balance is not enough for a debit operation."""


class GenerationNotFoundError(Exception):
    """Raised when a generation record cannot be found."""


class GenerationAlreadyRunningError(Exception):
    """Raised when user already has an active generation in progress."""


class GenerationAlreadyProcessingError(Exception):
    """Raised when generation is already being processed by another worker."""
