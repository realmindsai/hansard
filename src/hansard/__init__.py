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
