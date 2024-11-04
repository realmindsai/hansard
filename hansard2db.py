#!/usr/bin/env python3
"""
Backward compatibility wrapper for hansard2db_hybrid.py
Redirects to the new modular CLI system.
"""
import sys
import argparse
from src.hansard.core.config import Config
from src.hansard.cli.batch_processor import BatchProcessor
from src.hansard.cli.analyzers import PerformanceAnalyzer, FileListAnalyzer

<<<<<<< HEAD
=======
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

    def parse_text(self, text):
        utterances = []
        lines = text.split('\n')
        start_processing = False
        sequence_id = 1
        current_speaker = None
        current_utterance = ''

        # Base patterns
        honorifics = r'(?:Mr|Mrs|Ms|Dr)'
        fc_word = r'[A-Z][A-Za-z\-]+'
        uc_word = r'[A-Z]+'
        sc_word = f'(?:{fc_word}|{uc_word})'
        multi_cap_words = f'{sc_word}(?:[\\s|-]+{sc_word})*'
        acting_prefix = r'(?:DEPUTY\s+|ACTING\s+)?'
        roles = r'(?:SPEAKER|PRESIDENT|CHAIR)'
        bracket_set = r'\([^)]+\)'
        optional_brackets = f'(?:\\s*{bracket_set})*'
        unclosed_left_bracket = f'{optional_brackets}\\([^)]*$'
        line_end = f'(?:[:—]|{unclosed_left_bracket})\\s*(?P<speech>.*)'

        # Pattern 1: The Acting Speaker etc
        speaker_role = re.compile(
            f'^(?P<speaker>The\\s+{acting_prefix}{roles}{optional_brackets})\\s*{line_end}'
        )

        # Pattern 2: Mr Smith etc
        speaker_name = re.compile(
            f'^(?P<speaker>{honorifics}\\s+{multi_cap_words}{optional_brackets})\\s*{line_end}'
        )

        # Pattern 3: Dennis WOLLERSHEIM: 
        speaker_name_informal = re.compile(
            f'^(?P<speaker>{fc_word}(?:[\\s|-]+{uc_word})+{optional_brackets})\\s*{line_end}'
        )

        start_after_re = re.compile(
            r'^(BUSINESS OF THE HOUSE|ACKNOWLEDGEMENT OF COUNTRY|The (DEPUTY |ACTING )?SPEAKER.*took.*|The (DEPUTY |ACTING )?PRESIDENT.*took.*)$'
        )

        for line in lines:
            line = line.strip()

            # Start processing after specific headers
            if not start_processing:
                if start_after_re.match(line):
                    start_processing = True
                continue

            if not line:
                continue

            # Check for a new speaker using our simplified patterns
            match = None
            for pattern in [speaker_role, speaker_name, speaker_name_informal]:
                match = pattern.match(line)
                if match:
                    # Save previous utterance if it exists
                    if current_utterance and current_speaker:
                        utterances.append({
                            'speaker': current_speaker,
                            'utterance': current_utterance.strip(),
                            'sequence_id': sequence_id
                        })
                        sequence_id += 1
                    
                    current_speaker = match.group('speaker')
                    current_utterance = match.group('speech')
                    break

            if match is None:
                current_utterance=f'{current_utterance}\n{line}'

        # Add the last utterance
        if current_utterance and current_speaker:
            utterances.append({
                'speaker': current_speaker,
                'utterance': current_utterance.strip(),
                'sequence_id': sequence_id
            })

        return utterances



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
>>>>>>> 2d506f4 (🎉 Revamped Code and Added Patterns! 🚀)

def main():
    """Main entry point maintaining backward compatibility."""
    parser = argparse.ArgumentParser(
        description='Parse parliamentary proceedings JSON and store in SQLite database'
    )
    parser.add_argument(
        'files',
        nargs='*',
        help='One or more JSON files to process'
    )
    parser.add_argument(
        '--db',
        default='parliament.db',
        help='Database file path (default: parliament.db)'
    )
    parser.add_argument(
        '--no-hybrid',
        action='store_true',
        help='Disable hybrid approach and use LLM for all decisions'
    )
    parser.add_argument(
        '--force',
        action='store_true',
        help='Force reprocessing of files even if they have been processed before'
    )
    parser.add_argument(
        '--list',
        action='store_true',
        help='List processed files'
    )
    parser.add_argument(
        '--analyze',
        action='store_true',
        help='Analyze hybrid approach performance'
    )

    args = parser.parse_args()
    
    # Create config from arguments
    config = Config.from_args(args)
    config.validate()
    
    # Handle list command
    if args.list:
        analyzer = FileListAnalyzer(config)
        analyzer.show_processed_files()
    
    # Handle analyze command
    if args.analyze:
        analyzer = PerformanceAnalyzer(config)
        analyzer.run_analysis()
        
    # Handle file processing
    if args.files:
        processor = BatchProcessor(config)
        success_count, failure_count, total_records = processor.process_files(args.files)
        
        print(f"\nProcessing complete!")
        print(f"Successfully processed: {success_count} files")
        print(f"Total records processed: {total_records}")
        if failure_count > 0:
            print(f"Failed to process: {failure_count} files")
        if success_count == 0 and not args.force:
            print("All files were already processed. Use --force to reprocess.")


if __name__ == "__main__":
    main()
