#!/usr/bin/env python3
"""
Migration script to transition from old monolithic system to new modular system.
"""
import shutil
import sys
from pathlib import Path


def backup_old_files():
    """Backup existing files before migration."""
    backup_dir = Path('backup_old_system')
    backup_dir.mkdir(exist_ok=True)
    
    files_to_backup = [
        'hansard2db.py',
        'hansard2db_hybrid.py', 
        'run_hansard2db_hybrid.py',
        'src/hansard/improved_hansard_pattern_matcher.py'
    ]
    
    print("Backing up old files...")
    for file_path in files_to_backup:
        if Path(file_path).exists():
            shutil.copy2(file_path, backup_dir / Path(file_path).name)
            print(f"  Backed up {file_path}")
    
    print(f"Old files backed up to {backup_dir}")


def write_new_files():
    """Write all the new modular files."""
    
    # Dictionary of all files to create
    files_to_create = {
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
]''',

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
]''',

        'src/hansard/parsers/__init__.py': '''"""Parsing components for hansard documents."""

from .base_parser import HansardParser
from .text_processor import TextProcessor
from .header_processor import HeaderProcessor

__all__ = [
    'HansardParser',
    'TextProcessor',
    'HeaderProcessor'
]''',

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
]''',

        'src/hansard/llm/__init__.py': '''"""LLM and rule-based decision components."""

from .decision_engine import DecisionEngine
from .rules import RuleEngine
from .prompts import PromptTemplates

__all__ = [
    'DecisionEngine',
    'RuleEngine', 
    'PromptTemplates'
]''',

        'src/hansard/storage/__init__.py': '''"""Storage and data persistence components."""

from .text_store import TextStore
from .decision_store import DecisionStore
from .file_tracker import FileTracker

__all__ = [
    'TextStore',
    'DecisionStore',
    'FileTracker'
]''',

        'src/hansard/cli/__init__.py': '''"""Command line interface components."""

from .commands import cli
from .batch_processor import BatchProcessor
from .analyzers import PerformanceAnalyzer, FileListAnalyzer

__all__ = [
    'cli',
    'BatchProcessor',
    'PerformanceAnalyzer',
    'FileListAnalyzer'
]''',

        'src/hansard/utils/__init__.py': '''"""Utility functions and classes."""

from .statistics import ProcessingStats

__all__ = [
    'ProcessingStats'
]''',

        'tests/__init__.py': '# Test package',
        'tests/unit/__init__.py': '# Unit tests',
        'tests/integration/__init__.py': '# Integration tests',
    }
    
    print("Creating new modular structure...")
    for file_path, content in files_to_create.items():
        path = Path(file_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
        print(f"  Created {file_path}")


def create_test_directories():
    """Create test directory structure."""
    test_dirs = [
        'tests',
        'tests/unit', 
        'tests/integration',
        'tests/fixtures'
    ]
    
    for dir_path in test_dirs:
        Path(dir_path).mkdir(exist_ok=True)
        print(f"  Created {dir_path}/")


def update_imports():
    """Create import compatibility layer."""
    
    # Create compatibility imports in the old location
    old_hansard_dir = Path('src/hansard')
    if old_hansard_dir.exists():
        # Move old pattern matcher if it exists
        old_pattern_file = old_hansard_dir / 'improved_hansard_pattern_matcher.py'
        if old_pattern_file.exists():
            new_location = old_hansard_dir / 'pattern_matching' / 'legacy_pattern_matcher.py'
            new_location.parent.mkdir(exist_ok=True)
            shutil.move(str(old_pattern_file), str(new_location))
            print(f"  Moved {old_pattern_file} to {new_location}")


def verify_migration():
    """Verify that migration was successful."""
    print("\nVerifying migration...")
    
    required_files = [
        'src/hansard/__init__.py',
        'src/hansard/core/database.py',
        'src/hansard/parsers/base_parser.py',
        'src/hansard/pattern_matching/speaker_matcher.py',
        'src/hansard/cli/commands.py',
    ]
    
    missing_files = []
    for file_path in required_files:
        if not Path(file_path).exists():
            missing_files.append(file_path)
    
    if missing_files:
        print("❌ Migration incomplete. Missing files:")
        for file_path in missing_files:
            print(f"  - {file_path}")
        return False
    else:
        print("✅ Migration completed successfully!")
        print("\nNext steps:")
        print("1. Install the package in development mode: pip install -e .")
        print("2. Run tests: pytest")
        print("3. Test CLI: python -m hansard.cli.main --help")
        print("4. Use new CLI: hansard process file.json")
        return True


def main():
    """Main migration function."""
    print("🔄 Starting migration to modular hansard system...")
    
    try:
        backup_old_files()
        write_new_files()
        create_test_directories() 
        update_imports()
        
        if verify_migration():
            print("\n🎉 Migration completed successfully!")
            print("Old files have been backed up to backup_old_system/")
        else:
            print("\n❌ Migration had issues. Check the output above.")
            sys.exit(1)
            
    except Exception as e:
        print(f"\n❌ Migration failed: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
