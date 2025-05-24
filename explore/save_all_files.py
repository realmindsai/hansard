#!/usr/bin/env python3
"""
Script to save all the modular files to their proper locations.
Run this after creating the artifacts to populate the file system.
"""

import os
from pathlib import Path

# All the file contents from the artifacts
files_to_create = {
    # Core exceptions
    'src/hansard/core/exceptions.py': '''"""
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
''',

    # Core config  
    'src/hansard/core/config.py': '''"""
Configuration management for hansard processing.
"""
from dataclasses import dataclass
from typing import Optional
from .exceptions import ConfigurationError


@dataclass
class Config:
    """Configuration settings for hansard processing."""
    
    # Database settings
    db_path: str = "parliament.db"
    
    # LLM settings
    llm_model: str = "qwen2.5:7b"
    use_hybrid: bool = True
    
    # Processing settings
    batch_size: int = 50
    force_reprocess: bool = False
    
    # Logging
    log_output_stderr: bool = True
    
    @classmethod
    def from_args(cls, args) -> 'Config':
        """Create config from command line arguments."""
        return cls(
            db_path=getattr(args, 'db', cls.db_path),
            use_hybrid=not getattr(args, 'no_hybrid', False),
            force_reprocess=getattr(args, 'force', False),
            batch_size=getattr(args, 'batch_size', cls.batch_size),
        )
    
    def validate(self) -> None:
        """Validate configuration settings."""
        if not self.db_path:
            raise ConfigurationError("Database path cannot be empty")
        
        if self.batch_size <= 0:
            raise ConfigurationError("Batch size must be positive")
        
        if not self.llm_model:
            raise ConfigurationError("LLM model cannot be empty")
''',

    # __init__.py files
    'src/hansard/__init__.py': '''"""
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
''',

    'src/hansard/core/__init__.py': '''"""Core functionality for hansard processing."""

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
''',

    'src/hansard/parsers/__init__.py': '''"""Parsing components for hansard documents."""

from .base_parser import HansardParser
from .text_processor import TextProcessor
from .header_processor import HeaderProcessor

__all__ = [
    'HansardParser',
    'TextProcessor',
    'HeaderProcessor'
]
''',

    'src/hansard/pattern_matching/__init__.py': '''"""Pattern matching for speaker identification."""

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
''',

    'src/hansard/llm/__init__.py': '''"""LLM and rule-based decision components."""

from .decision_engine import DecisionEngine
from .rules import RuleEngine
from .prompts import PromptTemplates

__all__ = [
    'DecisionEngine',
    'RuleEngine', 
    'PromptTemplates'
]
''',

    'src/hansard/storage/__init__.py': '''"""Storage and data persistence components."""

from .text_store import TextStore
from .decision_store import DecisionStore
from .file_tracker import FileTracker

__all__ = [
    'TextStore',
    'DecisionStore',
    'FileTracker'
]
''',

    'src/hansard/cli/__init__.py': '''"""Command line interface components."""

from .commands import cli
from .batch_processor import BatchProcessor
from .analyzers import PerformanceAnalyzer, FileListAnalyzer

__all__ = [
    'cli',
    'BatchProcessor',
    'PerformanceAnalyzer',
    'FileListAnalyzer'
]
''',

    'src/hansard/utils/__init__.py': '''"""Utility functions and classes."""

from .statistics import ProcessingStats

__all__ = [
    'ProcessingStats'
]
''',

    'tests/__init__.py': '# Test package',
    'tests/unit/__init__.py': '# Unit tests', 
    'tests/integration/__init__.py': '# Integration tests',
    'tests/fixtures/__init__.py': '# Test fixtures',

}

def main():
    """Create all the files."""
    print("Creating modular hansard file structure...")
    
    created_count = 0
    for file_path, content in files_to_create.items():
        path = Path(file_path)
        
        # Create directory if it doesn't exist
        path.parent.mkdir(parents=True, exist_ok=True)
        
        # Write the file
        try:
            path.write_text(content)
            print(f"✓ Created {file_path}")
            created_count += 1
        except Exception as e:
            print(f"✗ Failed to create {file_path}: {e}")
    
    print(f"\nCreated {created_count} files successfully!")
    print("\nNext steps:")
    print("1. Copy the remaining module files from the artifacts")
    print("2. Install in development mode: pip install -e .")
    print("3. Run tests: pytest")
    print("4. Test CLI: hansard --help")

if __name__ == "__main__":
    main()
