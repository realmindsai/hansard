# Hansard Parliamentary Proceedings Parser

A Python package for parsing Victorian parliamentary proceedings (Hansard documents) from JSON format into a structured SQLite database. The software extracts speakers, dates, and text content while maintaining document structure and context.

## Overview

This tool processes parliamentary Hansard documents that have been converted from PDF to JSON format, identifying speakers, tracking context, and storing the structured data for analysis. It handles the complex formatting of parliamentary proceedings, including speaker identification, date tracking, and content classification.

## Features

- **Smart Speaker Recognition**: Uses regex patterns to identify various speaker formats in parliamentary text
- **Context Preservation**: Maintains running state for dates, page headers, section headers, and current speakers
- **AI-Enhanced Classification**: Uses LLM integration to distinguish between speech content and structural elements
- **Flexible Pattern Matching**: Handles diverse parliamentary naming conventions and formats
- **Comprehensive Storage**: Stores processed data with full metadata in SQLite database

## Installation

```bash
# Clone the repository
git clone <repository-url>
cd hansard

# Install dependencies
pip install -e .
```

## Dependencies

- `pdfminer-six>=20240706` - PDF processing
- `tqdm>=4.67.1` - Progress bars
- `llm>=0.19` - LLM integration for text classification

## Usage

### Basic Usage

Process JSON files containing parliamentary proceedings:

```bash
python hansard2db.py file1.json file2.json --db parliament.db
```

### Command Line Options

- `files`: One or more JSON files to process (required)
- `--db`: Database file path (default: `parliament.db`)

## Input Format

The software expects JSON files with parliamentary text structured as:
```json
{
  "texts": [
    {
      "text": "Speaker content",
      "label": "text|section_header|page_header|etc",
      "prov": [{"page_no": 1, "bbox": {...}}]
    }
  ]
}
```

## Speaker Pattern Recognition

The `HansardPatternMatcher` identifies various speaker formats:

- **Full Names with Titles**: `Mary-Anne THOMAS (Macedon - Leader of the House) (09:39): Speech`
- **Role-based Speakers**: `The SPEAKER: Order!`
- **Honorifics**: `Ms D'AMBROSIO (Mill Park): Statement`
- **Simple Names**: `Dr READ: Comment`
- **Mixed Case**: `Tim McCURDY (Ovens Valley): Question`

## Database Schema

The `texts` table contains:

| Column | Type | Description |
|--------|------|-------------|
| `id` | INTEGER | Primary key |
| `text` | TEXT | The actual content |
| `current_speaker` | TEXT | Who is speaking |
| `page_header` | TEXT | Page headers from document |
| `date` | TEXT | Session date |
| `filename` | TEXT | Source JSON file |
| `label` | TEXT | Content type classification |
| `page_no` | INTEGER | Source page number |
| `sequence_id` | INTEGER | Order within document |
| `section_header` | TEXT | Section context |
| `external_page` | INTEGER | External page reference |

## Processing Logic

1. **Header Processing**: Identifies and tracks dates, page numbers, and section headers
2. **Speaker Detection**: Uses pattern matching to determine who is speaking
3. **Content Classification**: Distinguishes between speeches, headers, and structural elements
4. **Context Maintenance**: Preserves running state across document sections
5. **AI Classification**: Uses LLM to resolve ambiguous text classifications
6. **Database Storage**: Saves structured data with complete metadata

## Testing

Run the test suite:

```bash
pytest tests/
```

The tests cover speaker pattern recognition across various parliamentary formats and edge cases.

## Data Volume

The current database contains 910,755 records from Victorian parliamentary proceedings, spanning from 2000 onwards, covering both Legislative Assembly and Legislative Council sessions.

## Development

### Project Structure

```
hansard/
├── src/hansard/                 # Main package
│   ├── hansard_pattern_matcher.py  # Speaker recognition patterns
│   └── __init__.py
├── tests/                       # Test files
├── hansard2db.py               # Main processing script
├── patterns.py                 # Pattern utilities
└── parliament_hansard.db       # SQLite database
```

### Key Components

- **`HansardPatternMatcher`**: Regex-based speaker identification
- **`ParliamentParser`**: Main processing engine with LLM integration
- **Database Layer**: SQLite storage with indexing

## Contributing

1. Fork the repository
2. Create a feature branch
3. Add tests for new functionality
4. Run the test suite
5. Submit a pull request

## License

[Add your license information here]

## Contact

Dennis Wollersheim - dewoller@gmail.com
