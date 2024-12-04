import sqlite3
from pathlib import Path
import argparse
import sys
import json
import re
from datetime import datetime
from src.hansard.hansard_pattern_matcher import HansardPatternMatcher
from tqdm import tqdm

LOG_OUTPUT=sys.stderr
###############################################################################
class ParliamentParser:

    def __init__(self, db_path="parliament.db"):
        self.db_path = db_path
        self.setup_database()
        self.pattern_matcher = HansardPatternMatcher()

    def _find_speaker(self, text):
        """Find the speaker in the text"""
        speaker = self.pattern_matcher.find_speaker(text)
        if speaker:
            self.running_current_speaker = speaker

    def _initialise_running_headers(self):
        self.running_section_header = ""
        self.running_page_header_list = []
        self.running_page_header = ""
        self.running_date = None
        self.running_external_page = None
        self.non_header_count = 0
        self.last_was_header = False
        self.running_current_speaker = None

    def setup_database(self):
        with sqlite3.connect(self.db_path) as conn:
            c = conn.cursor()
            c.execute('''CREATE TABLE IF NOT EXISTS texts
                        (id INTEGER PRIMARY KEY,
                         text TEXT,
                         current_speaker TEXT,
                         page_header TEXT,
                         date TEXT,
                         filename TEXT,
                         label TEXT,
                         page_no INTEGER,
                         sequence_id INTEGER,
                         section_header TEXT,
                          external_page INTEGER)''')
            c.execute('delete from texts')
            c.execute('CREATE INDEX IF NOT EXISTS idx_filename ON texts(filename)')
            conn.commit()

    def update_running_headers(self, text_obj):
        """Update running headers based on text object"""
        text = text_obj["text"]
        label = text_obj["label"]

        if text_obj["prov"][0]["bbox"]["t"] >= 734:
            label = "page_header"
        
        self._find_speaker(text)

        if label == "section_header":
            self.non_header_count += 1
            self.running_current_speaker = None
            self.last_was_header = False
            return True

        elif label in ["page_header", "page_footer"]:
            self._process_header_text(text)
            self.non_header_count = 0
            self.last_was_header = True
            return False
        else:
            if (self.last_was_header and
                text.upper() == text and
                not text.isspace() and
                len(text.strip()) > 0):
                self.last_was_header = False
                self._process_header_text(text)
                return False
            else:
                # standard text
                self.last_was_header = False
                self.non_header_count += 1
        return True
    
    def _process_header_text(self, text):
        """Process text that should be treated as a header"""
        text = text.strip()
        # Try parsing as simple date format
        try:
            datetime.strptime(text, '%d %B %Y')
            self.running_date = text
            return
        except ValueError:
            pass

        # Try parsing as extended date format (e.g., "Wednesday 15 May 2024")
        match = re.match(r'\w+ (\d{1,2} \w+ \d{4})', text)
        if match:
            date_str = match.group(1)
            try:
                datetime.strptime(date_str, '%d %B %Y')
                self.running_date = date_str
                return
            except ValueError:
                pass

        # Handle page numbers
        if text.isdigit():
            self.running_external_page = int(text)
            return

        # Handle page headers
        if self.non_header_count >= 2:
            self.running_page_header_list = []
            
        if text not in self.running_page_header_list:
            self.running_page_header_list.append(text)

    def parse_file(self, file_path):
        file_id = Path(file_path).name
        self._initialise_running_headers()

        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                data = json.load(f)
                for sequence_id, text_obj in tqdm( enumerate(data.get('texts', []), 1)):
                    if self.update_running_headers(text_obj):
                        self.store_text(text_obj, file_id, sequence_id)
            print(f"Successfully processed {file_path}", file=LOG_OUTPUT)
            return True

        except Exception as e:
            print(f"Error processing {file_path}: {str(e)}", file=LOG_OUTPUT)
            return False

    def store_text(self, text_obj, file_id, sequence_id):
        """Store single text record in database"""

        headers_text = "\n".join(self.running_page_header_list) if self.running_page_header_list else None
        with sqlite3.connect(self.db_path) as conn:
            c = conn.cursor()
            c.execute('''INSERT INTO texts
                        (text, filename, label, page_no, sequence_id,
                            section_header, page_header, date, external_page, current_speaker)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
                        (text_obj["text"],
                        file_id,
                        text_obj["label"],
                        text_obj["prov"][0]["page_no"],
                        sequence_id,
                        self.running_section_header,
                        headers_text,
                        self.running_date,
                        self.running_external_page,
                        self.running_current_speaker))
            conn.commit()

def process_files(files, args):
    """Process multiple files and report results"""
    parser = ParliamentParser(db_path=args.db)
    success_count = 0
    failure_count = 0

    for file_path in files:
        if parser.parse_file(file_path):
            success_count += 1
        else:
            failure_count += 1
    print("\nProcessing complete!", file=LOG_OUTPUT)
    print(f"Successfully processed: {success_count} files", file=LOG_OUTPUT)
    if failure_count > 0:
        print(f"Failed to process: {failure_count} files", file=LOG_OUTPUT)

def main():
    parser = argparse.ArgumentParser(
        description='Parse parliamentary proceedings JSON and store in SQLite database'
    )
    parser.add_argument(
        'files',
        nargs='+',
        help='One or more JSON files to process'
    )
    parser.add_argument(
        '--db',
        default='parliament.db',
        help='Database file path (default: parliament.db)'
    )

    args = parser.parse_args()
    process_files(args.files, args)

if __name__ == "__main__":
    main()
