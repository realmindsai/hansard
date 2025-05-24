# src/hansard/__init__.py
"""
Hansard parliamentary document processing package.
"""

__version__ = "0.0.1"

from .parsers.base_parser import HansardParser
from .pattern_matching.speaker_matcher import HansardPatternMatcher
from .core.database import DatabaseManager
from .core.config import Config

__all__ = [
    'HansardParser',
    'HansardPatternMatcher', 
    'DatabaseManager',
    'Config'
]

# src/hansard/core/__init__.py
"""Core functionality for hansard processing."""

from .config import Config
from .database import DatabaseManager
from .exceptions import HansardError, DatabaseError, ParsingError, LLMError, ConfigurationError

__all__ = [
    'Config',
    'DatabaseManager',
    'HansardError',
    'DatabaseError', 
    'ParsingError',
    'LLMError',
    'ConfigurationError'
]

# src/hansard/parsers/__init__.py
"""Parsing components for hansard documents."""

from .base_parser import HansardParser
from .text_processor import TextProcessor
from .header_processor import HeaderProcessor

__all__ = [
    'HansardParser',
    'TextProcessor',
    'HeaderProcessor'
]

# src/hansard/pattern_matching/__init__.py
"""Pattern matching for speaker identification."""

from .speaker_matcher import HansardPatternMatcher, ImprovedHansardPatternMatcher
from .patterns import SpeakerPatterns, SpeakerTemplate
from .validators import ContextValidators

__all__ = [
    'HansardPatternMatcher',
    'ImprovedHansardPatternMatcher',
    'SpeakerPatterns',
    'SpeakerTemplate',
    'ContextValidators'
]

# src/hansard/llm/__init__.py
"""LLM and rule-based decision components."""

from .decision_engine import DecisionEngine
from .rules import RuleEngine
from .prompts import PromptTemplates

__all__ = [
    'DecisionEngine',
    'RuleEngine', 
    'PromptTemplates'
]

# src/hansard/storage/__init__.py
"""Storage and data persistence components."""

from .text_store import TextStore
from .decision_store import DecisionStore
from .file_tracker import FileTracker

__all__ = [
    'TextStore',
    'DecisionStore',
    'FileTracker'
]

# src/hansard/cli/__init__.py
"""Command line interface components."""

from .commands import cli
from .batch_processor import BatchProcessor
from .analyzers import PerformanceAnalyzer, FileListAnalyzer

__all__ = [
    'cli',
    'BatchProcessor',
    'PerformanceAnalyzer',
    'FileListAnalyzer'
]

# src/hansard/utils/__init__.py
"""Utility functions and classes."""

from .statistics import ProcessingStats

__all__ = [
    'ProcessingStats'
]