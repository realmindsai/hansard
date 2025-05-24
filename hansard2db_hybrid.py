import sqlite3
from pathlib import Path
import argparse
import sys
import json
import re
import time
from datetime import datetime
from src.hansard.improved_hansard_pattern_matcher import HansardPatternMatcher
from tqdm import tqdm
import llm

LOG_OUTPUT=sys.stderr
###############################################################################
class ParliamentParser:

    def __init__(self, db_path="parliament.db", use_hybrid=True):
        self.db_path = db_path
        self.use_hybrid = use_hybrid
        self.setup_database()
        self.pattern_matcher = HansardPatternMatcher()
        self.model = llm.get_model("qwen2.5:7b")
        # Statistics tracking
        self.rule_decisions = 0
        self.llm_decisions = 0
        self.speech_decisions = 0
        self.header_decisions = 0

    def _find_speaker(self, text):
        """Find the speaker in the text"""
        speaker = self.pattern_matcher.find_speaker(text)
        if speaker:
            self.running_current_speaker = speaker
        return speaker

    def _initialise_running_headers(self):
        self.running_section_header = ""
        self.running_page_header_list = []
        self.running_page_header = ""
        self.running_date = None
        self.running_external_page = None
        self.non_header_count = 0
        self.last_was_header = False
        self.running_current_speaker = None
        self.last_text = None
    
    def _is_likely_speech(self, last_text, text):
        """
        Hybrid approach to determine if text is likely speech using rules first,
        falling back to LLM only for ambiguous cases.
        """
        start_time = time.time()
        
        # Record the original text for logging
        original_last_text = last_text
        original_text = text
        
        # Initialize result variables
        is_speech = False
        response_text = ""
        rule_based = False
        
        # If hybrid approach is disabled, use LLM directly
        if not self.use_hybrid:
            prompt = self._create_llm_prompt(original_last_text, original_text)
            response = self.model.prompt(prompt)
            response_text = response.text().strip()
            is_speech = "YES" in response_text.upper()
            self.llm_decisions += 1
        else:
            # Normalize text for rule processing
            last_text_norm = last_text.strip() if last_text else ""
            text_norm = text.strip()
            
            # RULE SET 1: Clear cases where text is NOT speech (return False)
            if any([
                # Common procedural phrases that are always headers
                text_norm in ["Motion agreed to.", "Leave refused.", "Debate adjourned.", 
                            "Question agreed to.", "Debate resumed.", "Bills", "Royal assent"],
                
                # Titles and headings patterns
                text_norm.startswith("The ") and len(text_norm.split()) <= 4 and not last_text_norm.endswith((":", "-", "–", ",")),
                
                # All uppercase text is likely a header (unless it's very short which might be an abbreviation)
                text_norm == text_norm.upper() and len(text_norm) > 5 and len(text_norm.split()) > 1,
                
                # Very short text that doesn't connect grammatically (likely a heading)
                len(text_norm.split()) <= 2 and not text_norm.lower().startswith(("and", "or", "but", "so", "as", "if", "the", "a", "an")),
                
                # Text that matches specific patterns
                text_norm.startswith(("Part ", "Chapter ", "Division ")),
                
                # Ayes/Noes vote counts
                re.match(r"^(Ayes|Noes),? \d+$", text_norm)
            ]):
                is_speech = False
                response_text = "NO (Rule-based)"
                rule_based = True
                self.rule_decisions += 1
                self.header_decisions += 1
                
            # RULE SET 2: Clear cases where text IS speech (return True)
            elif any([
                # Continuations that complete sentences
                last_text_norm.endswith(("and", "or", "the", "a", "an", "-", "–", ",", ":")),
                
                # Interjections are always part of the debate
                text_norm in ["A member interjected.", "An honourable member interjected.", 
                            "Members interjected.", "Honourable members interjected."],
                
                # Quoted continuations
                last_text_norm.count('"') % 2 == 1 and '"' in text_norm,
                
                # Continuations of lists
                last_text_norm.endswith(("-", "–", ";", ":")) and not text_norm.startswith(("The", "Mr", "Mrs", "Dr", "Hon")),
                
                # Grammatical continuations
                last_text_norm.endswith(("of", "by", "with", "for", "from", "to", "in", "on", "at")) and len(text_norm.split()) > 1,
                
                # Motion outcomes following motion descriptions
                last_text_norm.startswith("That ") and text_norm in ["Motion agreed to.", "Motion agreed to and debate adjourned."]
            ]):
                is_speech = True
                response_text = "YES (Rule-based)"
                rule_based = True
                self.rule_decisions += 1
                self.speech_decisions += 1
            
            # AMBIGUOUS CASE: Use LLM for complex decisions
            else:
                prompt = self._create_llm_prompt(original_last_text, original_text)
                response = self.model.prompt(prompt)
                response_text = response.text().strip()
                is_speech = "YES" in response_text.upper()
                rule_based = False
                self.llm_decisions += 1
                
                if is_speech:
                    self.speech_decisions += 1
                else:
                    self.header_decisions += 1
        
        # Calculate processing time
        processing_time = time.time() - start_time
        
        # Store the decision
        self._store_decision(original_last_text, original_text, response_text, is_speech, rule_based, processing_time)
        
        if is_speech:
            print(f"--------------------------\n{response_text}:{original_last_text}\n{original_text}")
        
        return is_speech

    def _create_llm_prompt(self, last_text, text):
        """Create the prompt for the LLM"""
        return f"""You are an expert in English parliamentary proceedings, and English grammar in general.
             The following are 2 pieces of text, from parliamentary proceedings.  
            Your job is to determine if the potential sentence continuation
            is a logical continuation of the sentence of the text, or if it is in fact a section header.  
            It is likely a section header if the previous sentence finishes, 
            and there is no grammatical sense having the potential sentence continuation appended to it.
            <text>
            {last_text}
            </text>
             <potential_sentence_continuation>
            {text}
            </potential_sentence_continuation>
            Is the potential_sentence_continuation a continuation of the sentence in the previous text? Answer with YES or NO only: 
            {text}"""

    def _store_decision(self, last_text, current_text, response, is_speech, rule_based, processing_time):
        """Store the decision in the database with additional metadata"""
        with sqlite3.connect(self.db_path) as conn:
            c = conn.cursor()
            
            # Check if rule_based column exists
            try:
                c.execute('''INSERT INTO llm_decisions
                            (last_text, current_text, prompt, response, is_speech, rule_based, processing_time)
                            VALUES (?, ?, ?, ?, ?, ?, ?)''',
                            (last_text, current_text, "", response, is_speech, rule_based, processing_time))
            except sqlite3.OperationalError:
                # Fall back to original structure if rule_based column doesn't exist
                c.execute('''INSERT INTO llm_decisions
                            (last_text, current_text, prompt, response, is_speech)
                            VALUES (?, ?, ?, ?, ?)''',
                            (last_text, current_text, "", response, is_speech))
            
            conn.commit()

    def setup_database(self):
        with sqlite3.connect(self.db_path) as conn:
            c = conn.cursor()
            
            # Create main texts table if it doesn't exist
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
            
            # Create processed_files table to track which files have been processed
            c.execute('''CREATE TABLE IF NOT EXISTS processed_files
                        (id INTEGER PRIMARY KEY,
                         filename TEXT UNIQUE,
                         processed_date DATETIME DEFAULT CURRENT_TIMESTAMP,
                         record_count INTEGER,
                         processing_time REAL)''')
            
            # Check if llm_decisions table exists
            c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='llm_decisions'")
            table_exists = c.fetchone() is not None
            
            if table_exists:
                # Table exists, check if it has rule_based column
                c.execute("PRAGMA table_info(llm_decisions)")
                columns = [column[1] for column in c.fetchall()]
                
                # Add missing columns if needed
                if 'rule_based' not in columns:
                    print("Adding rule_based column to llm_decisions table...")
                    try:
                        c.execute("ALTER TABLE llm_decisions ADD COLUMN rule_based BOOLEAN DEFAULT 0")
                    except sqlite3.OperationalError:
                        print("Warning: Could not add rule_based column")
                
                if 'processing_time' not in columns:
                    print("Adding processing_time column to llm_decisions table...")
                    try:
                        c.execute("ALTER TABLE llm_decisions ADD COLUMN processing_time REAL")
                    except sqlite3.OperationalError:
                        print("Warning: Could not add processing_time column")
            else:
                # Create table for decisions with rule-based flag
                c.execute('''CREATE TABLE IF NOT EXISTS llm_decisions
                            (id INTEGER PRIMARY KEY,
                             last_text TEXT,
                             current_text TEXT,
                             prompt TEXT,
                             response TEXT,
                             is_speech BOOLEAN,
                             rule_based BOOLEAN DEFAULT 0,
                             processing_time REAL,
                             timestamp DATETIME DEFAULT CURRENT_TIMESTAMP)''')
            
            # Add indices for efficient querying
            c.execute('CREATE INDEX IF NOT EXISTS idx_filename ON texts(filename)')
            c.execute('CREATE INDEX IF NOT EXISTS idx_is_speech ON llm_decisions(is_speech)')
            
            # Only create rule_based index if the column exists
            try:
                c.execute("PRAGMA table_info(llm_decisions)")
                columns = [column[1] for column in c.fetchall()]
                if 'rule_based' in columns:
                    c.execute('CREATE INDEX IF NOT EXISTS idx_rule_based ON llm_decisions(rule_based)')
            except sqlite3.OperationalError:
                print("Warning: Could not create index on rule_based column")
                
            conn.commit()

    def check_if_processed(self, filename):
        """Check if a file has already been processed"""
        with sqlite3.connect(self.db_path) as conn:
            c = conn.cursor()
            c.execute("SELECT filename FROM processed_files WHERE filename = ?", (filename,))
            return c.fetchone() is not None

    def mark_as_processed(self, filename, record_count, processing_time):
        """Mark a file as processed"""
        with sqlite3.connect(self.db_path) as conn:
            c = conn.cursor()
            c.execute('''INSERT OR REPLACE INTO processed_files 
                        (filename, record_count, processing_time, processed_date) 
                        VALUES (?, ?, ?, CURRENT_TIMESTAMP)''', 
                        (filename, record_count, processing_time))
            conn.commit()

    def update_running_headers(self, text_obj):
        """Update running headers based on text object"""
        text = text_obj["text"]
        label = text_obj["label"]

        # if text_obj["prov"][0]["bbox"]["t"] >= 734:
        #     label = "page_header"
        
        speaker = self._find_speaker(text)
        if speaker:
            self.last_was_header = False
            self.non_header_count += 1
            return True
 
        if label == "section_header":
            if text == text.upper() or not self._is_likely_speech(self.last_text, text):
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
                len(text.strip()) > 0):
                self.last_was_header = True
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

    def parse_file(self, file_path, force=False):
        """
        Parse a file and store its contents in the database.
        
        Args:
            file_path: Path to the JSON file
            force: If True, process the file even if it has been processed before
            
        Returns:
            bool: True if successful, False otherwise
            int: Number of records processed
        """
        file_id = Path(file_path).name
        
        # Check if file has already been processed
        if not force and self.check_if_processed(file_id):
            print(f"Skipping {file_id} (already processed)", file=LOG_OUTPUT)
            return True, 0
        
        self._initialise_running_headers()
        
        # Reset statistics for this file
        self.rule_decisions = 0
        self.llm_decisions = 0
        self.speech_decisions = 0
        self.header_decisions = 0
        record_count = 0
        
        start_time = time.time()

        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                data = json.load(f)
                total_texts = len(data.get('texts', []))
                
                for sequence_id, text_obj in tqdm(enumerate(data.get('texts', []), 1), 
                                                total=total_texts, 
                                                desc=f"Processing {file_id}"):
                    if self.update_running_headers(text_obj):
                        self.last_text = text_obj["text"]
                        self.store_text(text_obj, file_id, sequence_id)
                        record_count += 1
            
            # Calculate processing time
            processing_time = time.time() - start_time
            
            # Mark file as processed
            self.mark_as_processed(file_id, record_count, processing_time)
            
            # Report statistics for this file
            print(f"\nFile: {file_path}", file=LOG_OUTPUT)
            print(f"Records processed: {record_count}", file=LOG_OUTPUT)
            print(f"Processing time: {processing_time:.2f} seconds", file=LOG_OUTPUT)
            print(f"Total decisions: {self.rule_decisions + self.llm_decisions}", file=LOG_OUTPUT)
            if self.use_hybrid:
                print(f"Rule-based: {self.rule_decisions}, LLM: {self.llm_decisions}", file=LOG_OUTPUT)
                if self.rule_decisions + self.llm_decisions > 0:
                    rule_percent = (self.rule_decisions / (self.rule_decisions + self.llm_decisions)) * 100
                    print(f"Rule efficiency: {rule_percent:.2f}% decisions handled by rules", file=LOG_OUTPUT)
            print(f"Speech (YES): {self.speech_decisions}, Header (NO): {self.header_decisions}", file=LOG_OUTPUT)
            
            return True, record_count

        except Exception as e:
            print(f"Error processing {file_path}: {str(e)}", file=LOG_OUTPUT)
            return False, 0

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
    parser = ParliamentParser(db_path=args.db, use_hybrid=not args.no_hybrid)
    success_count = 0
    failure_count = 0
    total_rule_decisions = 0
    total_llm_decisions = 0
    total_records_processed = 0
    
    # Get list of already processed files if not forcing reprocessing
    if not args.force:
        with sqlite3.connect(args.db) as conn:
            c = conn.cursor()
            c.execute("SELECT filename FROM processed_files")
            processed_files = [row[0] for row in c.fetchall()]
            print(f"Found {len(processed_files)} already processed files", file=LOG_OUTPUT)
    else:
        processed_files = []

    for file_path in files:
        file_id = Path(file_path).name
        
        # Skip already processed files unless force is True
        if not args.force and file_id in processed_files:
            print(f"Skipping {file_id} (already processed)", file=LOG_OUTPUT)
            continue
            
        success, record_count = parser.parse_file(file_path, force=args.force)
        if success:
            success_count += 1
            total_rule_decisions += parser.rule_decisions
            total_llm_decisions += parser.llm_decisions
            total_records_processed += record_count
        else:
            failure_count += 1
    
    print("\nProcessing complete!", file=LOG_OUTPUT)
    print(f"Successfully processed: {success_count} files", file=LOG_OUTPUT)
    print(f"Total records processed: {total_records_processed}", file=LOG_OUTPUT)
    if failure_count > 0:
        print(f"Failed to process: {failure_count} files", file=LOG_OUTPUT)
    if success_count == 0 and not args.force:
        print("All files were already processed. Use --force to reprocess.", file=LOG_OUTPUT)
    
    # Report overall efficiency
    total_decisions = total_rule_decisions + total_llm_decisions
    if not args.no_hybrid and total_decisions > 0:
        rule_percent = (total_rule_decisions / total_decisions) * 100
        print(f"\nOverall rule efficiency: {rule_percent:.2f}%", file=LOG_OUTPUT)
        print(f"Total decisions: {total_decisions}", file=LOG_OUTPUT)
        print(f"Rule-based: {total_rule_decisions}, LLM: {total_llm_decisions}", file=LOG_OUTPUT)

def list_processed_files(db_file):
    """List all processed files in the database"""
    print("\nProcessed Files:")
    with sqlite3.connect(db_file) as conn:
        c = conn.cursor()
        # Check if processed_files table exists
        c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='processed_files'")
        if c.fetchone() is None:
            print("No processed_files table found in the database.")
            # Count distinct filenames in texts table as fallback
            c.execute("SELECT DISTINCT filename FROM texts")
            files = c.fetchall()
            print(f"Found {len(files)} distinct filenames in texts table:")
            for i, (filename,) in enumerate(files, 1):
                print(f"  {i}. {filename}")
            return
            
        c.execute("""
            SELECT filename, processed_date, record_count, processing_time 
            FROM processed_files 
            ORDER BY processed_date DESC
        """)
        
        files = c.fetchall()
        if not files:
            print("No processed files found in the database.")
            return
            
        print(f"Found {len(files)} processed files:")
        for i, (filename, processed_date, record_count, processing_time) in enumerate(files, 1):
            processing_time_str = f"{processing_time:.2f}s" if processing_time else "N/A"
            print(f"  {i}. {filename} - {processed_date} - {record_count} records - {processing_time_str}")

def analyze_performance(db_file):
    """Analyze the performance of the hybrid approach"""
    print("\nAnalyzing hybrid approach performance...")
    
    # Connect to the database
    conn = sqlite3.connect(db_file)
    c = conn.cursor()
    
    # Check if the rule_based column exists
    c.execute("PRAGMA table_info(llm_decisions)")
    columns = [column[1] for column in c.fetchall()]
    has_rule_based = 'rule_based' in columns
    has_processing_time = 'processing_time' in columns
    
    # Get total decisions
    c.execute("SELECT COUNT(*) FROM llm_decisions")
    total_count = c.fetchone()[0]
    
    if total_count == 0:
        print("No decisions found in the database.")
        conn.close()
        return
    
    # Analysis with rule-based column
    if has_rule_based:
        # Get counts by rule-based vs LLM
        c.execute("SELECT COUNT(*) FROM llm_decisions WHERE rule_based = 1")
        rule_count = c.fetchone()[0]
        
        c.execute("SELECT COUNT(*) FROM llm_decisions WHERE rule_based = 0")
        llm_count = c.fetchone()[0]
        
        rule_percent = (rule_count / total_count) * 100 if total_count > 0 else 0
        llm_percent = (llm_count / total_count) * 100 if total_count > 0 else 0
        
        print(f"Total decisions: {total_count}")
        print(f"Rule-based decisions: {rule_count} ({rule_percent:.2f}%)")
        print(f"LLM decisions: {llm_count} ({llm_percent:.2f}%)")
        
        # Processing time analysis if available
        if has_processing_time:
            try:
                c.execute("SELECT AVG(processing_time) FROM llm_decisions WHERE rule_based = 1 AND processing_time IS NOT NULL")
                avg_rule_time = c.fetchone()[0] or 0
                
                c.execute("SELECT AVG(processing_time) FROM llm_decisions WHERE rule_based = 0 AND processing_time IS NOT NULL")
                avg_llm_time = c.fetchone()[0] or 0
                
                print(f"\nAverage processing time:")
                print(f"Rule-based decisions: {avg_rule_time:.6f} seconds")
                print(f"LLM decisions: {avg_llm_time:.2f} seconds")
                
                if avg_rule_time > 0 and avg_llm_time > 0:
                    speedup = avg_llm_time / avg_rule_time
                    print(f"Speedup factor: {speedup:.2f}x faster with rules")
                
                # Estimate time saved
                if avg_rule_time > 0 and avg_llm_time > 0:
                    time_saved = rule_count * (avg_llm_time - avg_rule_time)
                    print(f"Estimated time saved: {time_saved:.2f} seconds ({time_saved/60:.2f} minutes)")
            except Exception as e:
                print(f"Error analyzing processing time: {e}")
    else:
        print("Database doesn't have rule_based column. Basic analysis only.")
    
    # Basic analysis (works without rule_based column)
    c.execute("SELECT COUNT(*) FROM llm_decisions WHERE is_speech = 1")
    speech_count = c.fetchone()[0]
    
    c.execute("SELECT COUNT(*) FROM llm_decisions WHERE is_speech = 0")
    header_count = c.fetchone()[0]
    
    speech_percent = (speech_count / total_count) * 100 if total_count > 0 else 0
    header_percent = (header_count / total_count) * 100 if total_count > 0 else 0
    
    print(f"\nSpeech (YES) decisions: {speech_count} ({speech_percent:.2f}%)")
    print(f"Header (NO) decisions: {header_count} ({header_percent:.2f}%)")
    
    # Show some example decisions
    print("\nExample YES decisions:")
    c.execute("SELECT last_text, current_text, response FROM llm_decisions WHERE is_speech = 1 LIMIT 3")
    for last_text, current_text, response in c.fetchall():
        print(f"  Previous: \"{last_text}\"")
        print(f"  Current: \"{current_text}\"")
        print(f"  Response: {response}\n")
    
    print("Example NO decisions:")
    c.execute("SELECT last_text, current_text, response FROM llm_decisions WHERE is_speech = 0 LIMIT 3")
    for last_text, current_text, response in c.fetchall():
        print(f"  Previous: \"{last_text}\"")
        print(f"  Current: \"{current_text}\"")
        print(f"  Response: {response}\n")
    
    conn.close()

def main():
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
    
    if args.list:
        list_processed_files(args.db)
    
    if args.analyze:
        analyze_performance(args.db)
        
    if args.files:
        process_files(args.files, args)

if __name__ == "__main__":
    main()
