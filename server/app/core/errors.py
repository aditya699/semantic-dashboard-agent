"""Exceptions the app raises on purpose, so the API and the agent can show clear messages."""


class AppError(Exception):
    """Base class for expected, user-facing failures."""


class SemanticQueryError(AppError):
    """The query asks for something the semantic layer does not define."""


class AccessDeniedError(SemanticQueryError):
    """The query reaches outside the rows this user is allowed to see."""


class SpecError(AppError):
    """A dashboard spec (or a patch to one) is not valid."""


class LLMError(AppError):
    """The language model could not be reached or returned something unusable."""


class WarehouseMissingError(AppError):
    """The DuckDB warehouse has not been generated yet."""
