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
                         file_id TEXT)''')
            c.execute('CREATE INDEX IF NOT EXISTS idx_mp_name ON utterances(mp_name)')
            c.execute('CREATE INDEX IF NOT EXISTS idx_file_id ON utterances(file_id)')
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

    def preprocess_text(self, text):
        """Remove page boundaries and replace with single blank line"""
        # Regular expressions for different page boundary patterns
        


        HEADER_TYPES = r'(?:[A-Z ()]+ BILL||QUESTIONS WITHOUT NOTICE|MATTER OF PUBLIC IMPORTANCE|MEMBERS STATEMENTS|GOVERNOR’S SPEECH|QUESTIONS WITHOUT NOTICE|BUSINESS OF THE HOUSE|APPROPRIATION.*?BILL)'

        patterns = [
            # Pattern for date-based headers
            rf'\f{HEADER_TYPES}\s*\n[A-Za-z]+,\s+\d+\s+[A-Za-z]+\s+\d{{4}}\s*\nASSEMBLY',
            
            
            # Pattern for number-based headers  
            rf'\f{HEADER_TYPES}\s+\d+\s+ASSEMBLY',
            
            # Pattern for headers with date and number
            rf'\f{HEADER_TYPES}\s+[A-Za-z]+,\s+\d+\s+[A-Za-z]+\s+\d{4}\s+ASSEMBLY\s+\d+',

             # Dates only 
            r'^[A-Za-z]+,\s+\d+\s+[A-Za-z]+\s+\d{{4}}$',

             # page numbers only 
            rf'^\d{{4}}$',

            r'(?:Mr|Mrs|Ms|Dr)\s+[A-Z][A-Za-z\s]+interjected\.$',
            r'An honourable member interjected\.$',
            r'Honourable members interjecting.$',
            r'ADJOURNMENT|BUSINESS OF THE HOUSE|Legislative Council',
            
        ]
        
        # Combine all patterns
        combined_pattern = '|'.join(patterns)
        
        # Replace all matching patterns with a single newline
        processed_text = re.sub(combined_pattern, '\n', text, flags=re.MULTILINE)
        
        # Remove any multiple consecutive newlines
        processed_text = re.sub(r'\n\s*\n', '\n\n', processed_text)
        
        return processed_text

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

            # Preprocess the text to handle page boundaries
            text = self.preprocess_text(text)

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
            print("Utterance:")
            print("-" * 80)
            print(u['utterance'])
            print("-" * 80)

    def parse_text(self, text):
        utterances = []
        lines = text.split('\n')
        start_processing = False
        sequence_id = 1
        current_speaker = None
        current_utterance = ''
        buffer_lines = []

    # Updated regular expressions to identify speaker lines
        speaker_line_re = re.compile(
            r'^(?P<speaker>(?:Mr|Mrs|Ms|Dr)?\s*[A-Z][A-Za-z\-]+(?:\s+[A-Z][A-Za-z\-]+)*(?:\s*\([^)]+\))*|The\s+(DEPUTY\s+|ACTING\s+)?(?:SPEAKER|PRESIDENT|CHAIR)(?:\s+\([^)]+\))?)\s*[:—]\s*(?P<speech>.*)'
        )

        # Updated pattern for complete speaker line including time
        complete_speaker_line_re = re.compile(
            r'^(?P<speaker>(?:Mr|Mrs|Ms|Dr)?\s*[A-Z][A-Za-z\-]+(?:\s+[A-Z][A-Za-z\-]+)*)\s*\((?:[A-Za-z\s,]+)\)\s*\((?:\d{1,2}:\d{2})\)[:—]\s*(?P<speech>.*)'
        )

        # Additional pattern for role-based speakers with names in parentheses
        role_speaker_re = re.compile(
            r'^(?P<speaker>The\s+(?:DEPUTY\s+|ACTING\s+)?(?:SPEAKER|PRESIDENT|CHAIR)(?:\s+\([^)]+\))?)\s*[:—]\s*(?P<speech>.*)'
        )

        # Updated pattern for split speaker lines - first part
        split_speaker_start_re = re.compile(
            r'^(?P<speaker>(?:Mr|Mrs|Ms|Dr)?\s*[A-Z][A-Za-z\-]+(?:\s+[A-Z][A-Za-z\-]+)*)\s*\((?:[A-Za-z\s]+(?:Victoria|Metropolitan|Eastern|Western|Northern|Southern|[A-Za-z]+)[^)]*(?:—[A-Za-z\s,]+)?)?$'
        )

        # Updated pattern for adjournment matter format
        adjournment_re = re.compile(
            r'^(?P<speaker>[A-Za-z\-]+(?:\s+[A-Z][A-Za-z\-]+)*)\s*\([^)]+\)\s*\(\d{1,2}:\d{2}\):\s*\(\d+\)\s*(?P<speech>.*)'
        )


        # Updated regular expressions to identify speaker lines
        speaker_line_re = re.compile(
            r'^(?P<speaker>(?:Mr|Mrs|Ms|Dr)\s+[A-Z][A-Za-z\-]+(?:\s+[A-Z][A-Za-z\-]+)*(?:\s*\([^)]+\))*|The\s+(DEPUTY\s+|ACTING\s+)?(?:SPEAKER|PRESIDENT|CHAIR))\s*[:—]\s*(?P<speech>.*)'
        )

        # Updated pattern for complete speaker line including time
        complete_speaker_line_re = re.compile(
            r'^(?P<speaker>(?:Mr|Mrs|Ms|Dr)\s+[A-Z][A-Za-z\-]+)\s*\((?:[A-Za-z\s,]+)\)\s*\(\d{1,2}:\d{2}\)[:—]\s*(?P<speech>.*)'
        )

        # Additional pattern for simple role-based speakers
        role_speaker_re = re.compile(
            r'^(?P<speaker>The\s+(?:DEPUTY\s+|ACTING\s+)?(?:SPEAKER|PRESIDENT|CHAIR))[:—]\s*(?P<speech>.*)'
        )


        # Updated pattern for split speaker lines - first part
        split_speaker_start_re = re.compile(
            r'^(?P<speaker>(?:Mr|Mrs|Ms|Dr)\s+[A-Z][A-Za-z\-]+)\s*\((?:[A-Za-z\s]+(?:Victoria|Metropolitan|Eastern|Western|Northern|Southern)[^)]*(?:—[A-Za-z\s,]+)?)?$'
        )
        
        # Updated pattern for ministerial title continuation
        split_speaker_middle_re = re.compile(
            r'^(?:Development|Minister for[^)]+)$'
        )
        
        # Updated pattern for split speaker continuation with time
        split_speaker_cont_re = re.compile(
            r'^\s*(?:[A-Za-z\s,]+\))?\s*\(\d{1,2}:\d{2}\)[:—]\s*(?P<speech>.*)'
        )
        
        start_after_re = re.compile(
            r'^(BUSINESS OF THE HOUSE|ACKNOWLEDGEMENT OF COUNTRY|The (DEPUTY |ACTING )?SPEAKER.*took.*|The (DEPUTY |ACTING )?PRESIDENT.*took.*)$'
        )

        for line in lines:
            line = line.strip()

            # Start processing after 'BUSINESS OF THE HOUSE'
            if not start_processing:
                if start_after_re.match(line):
                    start_processing = True
                continue

            if not line:
                buffer_lines = []  # Clear buffer on empty lines
                continue

            # First check for simple role-based speakers
            match = role_speaker_re.match(line)
            if match:
                if current_utterance and current_speaker:
                    utterances.append({
                        'speaker': current_speaker,
                        'utterance': current_utterance.strip(),
                        'sequence_id': sequence_id
                    })
                    sequence_id += 1
                
                current_speaker = match.group('speaker')
                current_utterance = match.group('speech')
                buffer_lines = []
                continue

            # next try to match a complete speaker line
            match = speaker_line_re.match(line)
            if match:
                # Save the previous utterance if it exists
                if current_utterance and current_speaker:
                    utterances.append({
                        'speaker': current_speaker,
                        'utterance': current_utterance.strip(),
                        'sequence_id': sequence_id
                    })
                    sequence_id += 1

                # Start a new utterance
                current_speaker = match.group('speaker')
                current_utterance = match.group('speech')
                buffer_lines = []  # Clear buffer
                continue

            # Check for split speaker pattern
            split_start_match = split_speaker_start_re.match(line)
            if split_start_match:
                buffer_lines = [line]  # Start collecting split lines
                continue

        # Check if we're in the middle of a split speaker declaration
            if buffer_lines:
                # Check if this is a ministerial title continuation
                if split_speaker_middle_re.match(line):
                    buffer_lines.append(line)
                    continue
                    
                # Try to match the end of a split speaker pattern
                split_end_match = split_speaker_cont_re.match(line)
                if split_end_match:
                    # Save previous utterance if it exists
                    if current_utterance and current_speaker:
                        utterances.append({
                            'speaker': current_speaker,
                            'utterance': current_utterance.strip(),
                            'sequence_id': sequence_id
                        })
                        sequence_id += 1

                    # Combine the split lines to form the complete speaker and speech
                    current_speaker = ' '.join(buffer_lines)
                    current_utterance = split_end_match.group('speech')
                    buffer_lines = []
                    continue
                else:
                    buffer_lines.append(line)
                    continue

            # Continue the current utterance
            if current_utterance:
                current_utterance += '\n' + line

        # Add the last utterance
        if current_utterance and current_speaker:
            utterances.append({
                'speaker': current_speaker,
                'utterance': current_utterance.strip(),
                'sequence_id': sequence_id
            })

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
                            (mp_name, utterance, sequence_id,  file_id)
                            VALUES (?, ?, ?, ?)''',
                         (u['speaker'], u['utterance'], u['sequence_id'],  file_id))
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


