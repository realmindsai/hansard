# Hansard Processing System

A modular Python package for processing parliamentary Hansard documents. Converts PDF documents to structured data and stores them in a SQLite database with speaker identification and intelligent text classification.

## Features

- **Modular Architecture**: Clean separation of concerns across focused modules
- **Hybrid Decision Engine**: Combines rule-based and LLM classification for optimal performance
- **Speaker Recognition**: Advanced pattern matching for parliamentary speaker identification  
- **Batch Processing**: Efficient processing of large document collections
- **Performance Analytics**: Detailed analysis of processing performance and decision statistics
- **CLI Interface**: User-friendly command-line tools using Click
- **Comprehensive Testing**: Unit and integration tests with pytest

## Installation

### Development Installation

```bash
# Clone the repository
git clone <repository-url>
cd hansard

# Install in development mode
pip install -e .

# Install development dependencies
pip install -e ".[dev]"
```

### Dependencies

- Python 3.7+
- click >= 8.0.0
- tqdm >= 4.67.1
- llm >= 0.19
- pdfminer-six >= 20240706

## Usage

### Command Line Interface

The package provides a main CLI command `hansard` with several subcommands:

```bash
# Process individual files
hansard process file1.json file2.json --db results.db

# Process all files in a directory
hansard batch /path/to/json/files --db results.db

# List processed files
hansard list-files --db results.db

# Analyze processing performance
hansard analyze --db results.db

# Get help
hansard --help
hansard process --help
```

### Processing Options

```bash
# Use rule-only approach (disable LLM)
hansard process files.json --no-hybrid

# Force reprocessing of already processed files
hansard process files.json --force

# Custom batch size for large collections
hansard batch /data/json --batch-size 100

# Limit files for testing
hansard batch /data/json --max-files 10
```

### Backward Compatibility

The original scripts are still available as compatibility wrappers:

```bash
# Original interface still works
python hansard2db_hybrid.py file.json --db results.db
python run_hansard2db_hybrid.py --process --analyze
```

## Architecture

The system is organized into focused modules:

```
src/hansard/
├── core/                   # Core infrastructure
│   ├── config.py          # Configuration management
│   ├── database.py        # Database operations
│   └── exceptions.py      # Custom exceptions
├── parsers/               # Document parsing
│   ├── base_parser.py     # Main parser orchestrator
│   ├── text_processor.py  # Text processing utilities
│   └── header_processor.py # Header management
├── pattern_matching/      # Speaker identification
│   ├── speaker_matcher.py # Main pattern matcher
│   ├── patterns.py        # Pattern definitions
│   └── validators.py      # Context validators
├── llm/                   # Decision engine
│   ├── decision_engine.py # Hybrid rule+LLM engine
│   ├── rules.py          # Rule-based classification
│   └── prompts.py        # LLM prompt templates
├── storage/               # Data persistence
│   ├── text_store.py     # Text storage operations
│   ├── decision_store.py # Decision tracking
│   └── file_tracker.py   # File processing tracking
├── cli/                   # Command line interface
│   ├── commands.py       # CLI command definitions
│   ├── batch_processor.py # Batch processing logic
│   └── analyzers.py      # Analysis utilities
└── utils/                 # Utilities
    └── statistics.py     # Statistics tracking
```

## Key Components

### HansardParser

The main parser class that orchestrates document processing:

```python
from hansard import HansardParser, Config

config = Config(db_path="results.db", use_hybrid=True)
parser = HansardParser(config)
success, record_count = parser.parse_file("document.json")
```

### Speaker Pattern Matcher

Advanced pattern matching for parliamentary speakers:

```python
from hansard import HansardPatternMatcher

matcher = HansardPatternMatcher()
speaker = matcher.find_speaker("Hon. JOHN SMITH (Minister) - I rise to speak")
# Returns: "Hon. JOHN SMITH"
```

### Decision Engine

Hybrid rule-based and LLM classification:

```python
from hansard.llm.decision_engine import DecisionEngine

engine = DecisionEngine(use_hybrid=True)
is_speech = engine.is_likely_speech("Previous text", "Current text")
```

### Configuration

Centralized configuration management:

```python
from hansard import Config

config = Config(
    db_path="parliament.db",
    use_hybrid=True,
    force_reprocess=False,
    batch_size=50
)
```

## Testing

Run the test suite:

```bash
# Run all tests
pytest

# Run with coverage
pytest --cov=hansard --cov-report=html

# Run specific test categories
pytest tests/unit/
pytest tests/integration/

# Run specific test file
pytest tests/unit/test_pattern_matching.py
```

## Database Schema

The system creates three main tables:

### texts
Stores processed text content with metadata:
- `id`: Primary key
- `text`: Text content
- `current_speaker`: Identified speaker
- `page_header`: Page header context
- `date`: Document date
- `filename`: Source file
- `label`: Text classification
- `page_no`: Page number
- `sequence_id`: Order within document
- `section_header`: Section context
- `external_page`: External page reference

### processed_files
Tracks processing metadata:
- `filename`: Processed file name
- `processed_date`: When processed
- `record_count`: Number of records
- `processing_time`: Time taken

### llm_decisions
Logs classification decisions:
- `last_text`: Previous text context
- `current_text`: Text being classified
- `response`: Decision response
- `is_speech`: Classification result
- `rule_based`: Whether rule-based or LLM
- `processing_time`: Decision time

## Performance

The hybrid approach provides significant performance improvements:

- **Rule-based decisions**: ~0.000001 seconds average
- **LLM decisions**: ~2-5 seconds average
- **Typical rule efficiency**: 70-90% of decisions handled by rules
- **Overall speedup**: 10-100x faster than LLM-only approach

Use `hansard analyze` to see detailed performance metrics for your data.

## Migration from Old System

If you're migrating from the monolithic system:

1. **Backup your current setup**:
   ```bash
   cp -r . ../hansard_backup
   ```

2. **Run the migration script**:
   ```bash
   python migrate_to_modular.py
   ```

3. **Install the new package**:
   ```bash
   pip install -e .
   ```

4. **Test the migration**:
   ```bash
   hansard --help
   pytest
   ```

5. **Update your scripts** to use the new CLI or import the new modules

## Development

### Adding New Features

1. **New parsers**: Add to `src/hansard/parsers/`
2. **New pattern types**: Extend `src/hansard/pattern_matching/patterns.py`
3. **New rules**: Add to `src/hansard/llm/rules.py`
4. **New CLI commands**: Extend `src/hansard/cli/commands.py`

### Code Standards

- **Function size**: Keep functions under 100 lines
- **Module size**: Keep modules focused and under 200 lines
- **Testing**: Add tests for all new functionality
- **Documentation**: Document all public interfaces

### Contributing

1. Fork the repository
2. Create a feature branch
3. Add tests for new functionality
4. Ensure all tests pass
5. Submit a pull request

## Troubleshooting

### Common Issues

**Import errors after migration**:
```bash
# Reinstall the package
pip install -e .
```

**Database lock errors**:
```bash
# Ensure no other processes are using the database
# Use absolute paths for database files
```

**LLM model not found**:
```bash
# Install the required LLM model
llm install model-name
```

**Performance issues**:
```bash
# Use hybrid mode (default)
hansard process files.json --hybrid

# Check decision statistics
hansard analyze --db results.db
```

### Debug Mode

Enable detailed logging for troubleshooting:

```python
import logging
logging.basicConfig(level=logging.DEBUG)

from hansard import HansardParser, Config
# Parser will now show detailed debug output
```

## License

[Add your license information here]

## Contributing

[Add contributing guidelines here]

## Support

[Add support information here]