#!/usr/bin/env python3
"""
Test script to verify the modular hansard installation.
"""
import sys
import subprocess

def test_imports():
    """Test that all modules can be imported."""
    print("Testing imports...")
    
    try:
        from hansard.core.config import Config
        print("✓ Config import successful")
    except ImportError as e:
        print(f"✗ Config import failed: {e}")
        return False
    
    try:
        from hansard.core.database import DatabaseManager
        print("✓ DatabaseManager import successful")
    except ImportError as e:
        print(f"✗ DatabaseManager import failed: {e}")
        return False
    
    try:
        from hansard.pattern_matching.speaker_matcher import HansardPatternMatcher
        print("✓ HansardPatternMatcher import successful")
    except ImportError as e:
        print(f"✗ HansardPatternMatcher import failed: {e}")
        return False
    
    try:
        from hansard.cli.commands import cli
        print("✓ CLI commands import successful")
    except ImportError as e:
        print(f"✗ CLI commands import failed: {e}")
        return False
    
    try:
        from hansard.parsers.base_parser import HansardParser
        print("✓ HansardParser import successful")
    except ImportError as e:
        print(f"✗ HansardParser import failed: {e}")
        return False
    
    return True

def test_cli():
    """Test CLI functionality."""
    print("\nTesting CLI...")
    
    try:
        result = subprocess.run(['hansard', '--help'], 
                              capture_output=True, text=True, timeout=10)
        if result.returncode == 0:
            print("✓ CLI --help works")
            print("CLI Output:")
            print(result.stdout[:500] + "..." if len(result.stdout) > 500 else result.stdout)
            return True
        else:
            print(f"✗ CLI failed with return code {result.returncode}")
            print(f"Error: {result.stderr}")
            return False
    except subprocess.TimeoutExpired:
        print("✗ CLI test timed out")
        return False
    except FileNotFoundError:
        print("✗ hansard command not found")
        return False

def test_basic_functionality():
    """Test basic functionality."""
    print("\nTesting basic functionality...")
    
    try:
        from hansard.core.config import Config
        from hansard.pattern_matching.speaker_matcher import HansardPatternMatcher
        
        # Test config creation
        config = Config(db_path="test.db")
        print("✓ Config creation works")
        
        # Test pattern matcher
        matcher = HansardPatternMatcher()
        speaker = matcher.find_speaker("Hon. JOHN SMITH (Minister) - I rise to speak")
        if speaker and "JOHN SMITH" in speaker:
            print("✓ Pattern matching works")
            print(f"  Found speaker: {speaker}")
        else:
            print("✗ Pattern matching failed")
            return False
        
        return True
    except Exception as e:
        print(f"✗ Basic functionality test failed: {e}")
        return False

def main():
    """Run all tests."""
    print("🧪 Testing modular hansard installation\n")
    
    success = True
    
    if not test_imports():
        success = False
    
    if not test_cli():
        success = False
    
    if not test_basic_functionality():
        success = False
    
    if success:
        print("\n🎉 All tests passed! The modular hansard system is working correctly.")
        print("\nYou can now use:")
        print("  hansard --help")
        print("  hansard process file.json")
        print("  hansard batch /path/to/json/files")
        print("  hansard analyze")
    else:
        print("\n❌ Some tests failed. Check the output above for details.")
        sys.exit(1)

if __name__ == "__main__":
    main()
