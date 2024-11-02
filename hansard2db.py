import re
import sqlite3
from pathlib import Path
import argparse
import sys
import glob
from io import StringIO
from typing import Optional
import traceback
import json

# For PDF conversion
from pdfminer.pdfinterp import PDFResourceManager, PDFPageInterpreter
from pdfminer.converter import TextConverter
from pdfminer.layout import LAParams
from pdfminer.pdfpage import PDFPage

LOG_OUTPUT=sys.stderr

class ParliamentParser:
    def __init__(self, db_path="parliament.db"):
        self.db_path = db_path
        self.setup_database()

    def setup_database(self):
        """Create the database and tables if they don't exist"""
        with sqlite3.connect(self.db_path) as conn:
            c = conn.cursor()
            c.execute('''CREATE TABLE IF NOT EXISTS utterances
                        (id INTEGER PRIMARY KEY,
                         mp_name TEXT,
                         utterance TEXT,
                         sequence_id INTEGER,
                         paragraph_id INTEGER,
                         file_id TEXT)''')
            c.execute('CREATE INDEX IF NOT EXISTS idx_mp_name ON utterances(mp_name)')
            c.execute('CREATE INDEX IF NOT EXISTS idx_file_id ON utterances(file_id)')
            c.execute('CREATE INDEX IF NOT EXISTS idx_paragraph ON utterances(paragraph_id)')
            conn.commit()

    def convert_pdf_to_text(self, pdf_path: str) -> Optional[str]:
        """Convert PDF file to text"""
        try:
            resource_manager = PDFResourceManager()
            output_string = StringIO()
            codec = 'utf-8'
            laparams = LAParams()
            converter = TextConverter(resource_manager, output_string, codec=codec, laparams=laparams)
            interpreter = PDFPageInterpreter(resource_manager, converter)

            with open(pdf_path, 'rb') as fh:
                for page in PDFPage.get_pages(fh, caching=True, check_extractable=True):
                    interpreter.process_page(page)

            text = output_string.getvalue()

            converter.close()
            output_string.close()

            return text
        except Exception as e:
            print("Stack trace:", file=LOG_OUTPUT)
            traceback.print_exc(file=LOG_OUTPUT)
            print(f"Error converting PDF {pdf_path}: {str(e)}", file=LOG_OUTPUT)
            return None

    def parse_file(self, file_path, output_to_terminal=False, filter_speaker=None):
        """Parse a single file and store utterances in database"""
        file_id = Path(file_path).name

        try:
            # Handle different file types
            if file_path.lower().endswith('.pdf'):
                print(f"Converting PDF {file_path}...", file=LOG_OUTPUT)
                text = self.convert_pdf_to_text(file_path)
                if text is None:
                    return False
            else:
                with open(file_path, 'r', encoding='utf-8') as f:
                    text = f.read()

            print(f"Processing {file_path}...", file=LOG_OUTPUT)
            utterances = self.parse_text(text)

            # Filter by speaker if requested
            if filter_speaker:
                utterances = [u for u in utterances if filter_speaker.lower() in u['speaker'].lower()]

            # Output to terminal if requested
            if output_to_terminal:
                self.print_utterances(utterances, file_id)
            else:
                self.store_utterances(utterances, file_id)
                print(f"Successfully processed {file_path}: {len(utterances)} utterances found", file=LOG_OUTPUT)

        except Exception as e:
            print(f"Error processing {file_path}: {str(e)}", file=LOG_OUTPUT)
            print("Stack trace:", file=LOG_OUTPUT)
            traceback.print_exc(file=LOG_OUTPUT)
            return False

        return True

    def print_utterances(self, utterances, file_id):
        """Print utterances to terminal in a formatted way"""
        for u in utterances:
            print(f"\nFile: {file_id}")
            print(f"Speaker: {u['speaker']}")
            print(f"Sequence: {u['sequence_id']}")
            print(f"Paragraph: {u['paragraph_id']}")
            print("Utterance:")
            print("-" * 80)
            print(u['utterance'])
            print("-" * 80)

# ... existing code ...

    def parse_text(self, text):
        """Parse text into list of utterances"""
        if text is None:
            print("ERROR: Input text is None", file=LOG_OUTPUT)
            raise ValueError("Input text is None")

        speaker_pattern = r'^((?:Mr|Mrs|Ms|Dr)\s+[A-Z]+ )|The SPEAKER '
        speaker_pattern = r'^(Mr|Mrs|Ms|Dr)\s+[A-Z][A-Za-z]+\s|The SPEAKER '

        # Validate input type
        if not isinstance(text, str):
            print(f"ERROR: Expected string input, got {type(text)}", file=LOG_OUTPUT)
            raise ValueError(f"Expected string input, got {type(text)}")

        # Debug input text
        print(f"DEBUG: Input text length: {len(text)}", file=LOG_OUTPUT)
        print(f"DEBUG: Text starts with: {text[:200].replace('\n', '\\n')}", file=LOG_OUTPUT)

        try:
            paragraphs = [p.strip() for p in re.split(r'\n\s*\n', text) if p and p.strip()]
        except Exception as e:
            print(f"ERROR: Failed to split paragraphs: {str(e)}", file=LOG_OUTPUT)
            print("Stack trace:", file=LOG_OUTPUT)
            traceback.print_exc(file=LOG_OUTPUT)
            raise

        # Debug paragraph count
        print(f"DEBUG: Found {len(paragraphs)} paragraphs", file=LOG_OUTPUT)
        if len(paragraphs) == 0:
            print("ERROR: No paragraphs found in input text", file=LOG_OUTPUT)
            raise ValueError("No paragraphs found in input text")

        utterances = []
        sequence_id = 0
        current_speaker = None
        current_utterance = []

        # Process each paragraph
        for paragraph_id, paragraph in enumerate(paragraphs, 1):
            if paragraph is None:
                print(f"WARNING: Paragraph {paragraph_id} is None, skipping", file=LOG_OUTPUT)
                continue

            try:
                #multiline match
                speaker_match = re.match(speaker_pattern, paragraph, flags=re.MULTILINE)

                # If we find a new speaker
                if speaker_match:
                    # Save the previous speaker's accumulated utterance if it exists
                    if current_speaker and current_utterance:
                        utterances.append({
                            'speaker': current_speaker,
                            'utterance': ' '.join(current_utterance),
                            'sequence_id': sequence_id,
                            'paragraph_id': paragraph_id - 1
                        })
                        sequence_id += 1
                        current_utterance = []

                    # Set the new current speaker
                    current_speaker = speaker_match.group(0).replace('—','').strip()
                    # Add the first utterance for this speaker
                    utterance = re.sub(speaker_pattern, '', paragraph).strip()
                    if utterance:
                        current_utterance.append(utterance)

                # If no new speaker is found, append to current utterance
                elif current_speaker:
                    current_utterance.append(paragraph.strip())

            except Exception as e:
                print(f"ERROR: Failed processing paragraph {paragraph_id}: {str(e)}", file=LOG_OUTPUT)
                print(f"DEBUG: Problematic paragraph content: {paragraph[:200]}", file=LOG_OUTPUT)
                print("Stack trace:", file=LOG_OUTPUT)
                traceback.print_exc(file=LOG_OUTPUT)
                raise

        # Don't forget to add the last speaker's utterance
        if current_speaker and current_utterance:
            utterances.append({
                'speaker': current_speaker,
                'utterance': ' '.join(current_utterance),
                'sequence_id': sequence_id,
                'paragraph_id': len(paragraphs)
            })

        print(f"DEBUG: Successfully extracted {len(utterances)} utterances", file=LOG_OUTPUT)
        return utterances


    def store_utterances(self, utterances, file_id):
        """Store utterances in SQLite database"""
        with sqlite3.connect(self.db_path) as conn:
            c = conn.cursor()

            # Check if file has already been processed
            c.execute('SELECT COUNT(*) FROM utterances WHERE file_id = ?', (file_id,))
            if c.fetchone()[0] > 0:
                print(f"Warning: {file_id} has already been processed. Skipping...", file=LOG_OUTPUT)
                return

            # Store new utterances
            for u in utterances:
                c.execute('''INSERT INTO utterances
                            (mp_name, utterance, sequence_id, paragraph_id, file_id)
                            VALUES (?, ?, ?, ?, ?)''',
                         (u['speaker'], u['utterance'], u['sequence_id'], u['paragraph_id'], file_id))
            conn.commit()

def process_files(files, args):
    """Process multiple files and report results"""
    parser = ParliamentParser(db_path=args.db)
    success_count = 0
    failure_count = 0

    for file_pattern in files:
        # Handle wildcard patterns
        for file_path in glob.glob(file_pattern):
            if parser.parse_file(file_path,
                              output_to_terminal=args.terminal,
                              filter_speaker=args.speaker):
                success_count += 1
            else:
                failure_count += 1

    if not args.terminal:
        print("\nProcessing complete!", file=LOG_OUTPUT)
        print(f"Successfully processed: {success_count} files", file=LOG_OUTPUT)
        if failure_count > 0:
            print(f"Failed to process: {failure_count} files", file=LOG_OUTPUT)

def main():
    parser = argparse.ArgumentParser(
        description='Parse parliamentary proceedings and store in SQLite database'
    )
    parser.add_argument(
        'files',
        nargs='+',
        help='One or more files to process (wildcards supported). Accepts both PDF and text files.'
    )
    parser.add_argument(
        '--db',
        default='parliament.db',
        help='Database file path (default: parliament.db)'
    )
    parser.add_argument(
        '--terminal',
        action='store_true',
        help='Output to terminal instead of database'
    )
    parser.add_argument(
        '--speaker',
        help='Filter results to include only speeches by this speaker (case insensitive partial match)'
    )

    args = parser.parse_args()

    process_files(args.files, args)

if __name__ == "__main__":
    main()

