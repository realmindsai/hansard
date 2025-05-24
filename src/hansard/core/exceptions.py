"""
Custom exceptions for the hansard package.
"""


class HansardError(Exception):
    """Base exception for hansard package."""
    pass


class DatabaseError(HansardError):
    """Database operation errors."""
    pass


class ParsingError(HansardError):
    """File parsing errors."""
    pass


class LLMError(HansardError):
    """LLM processing errors."""
    pass


class ConfigurationError(HansardError):
    """Configuration errors."""
    pass
