def setup_database(self):
    with sqlite3.connect(self.db_path) as conn:
        c = conn.cursor()
        # Create main texts table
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
        
        # Create table for decisions with rule-based flag
        c.execute('''CREATE TABLE IF NOT EXISTS llm_decisions
                    (id INTEGER PRIMARY KEY,
                     last_text TEXT,
                     current_text TEXT,
                     prompt TEXT,
                     response TEXT,
                     is_speech BOOLEAN,
                     rule_based BOOLEAN DEFAULT 0,
                     timestamp DATETIME DEFAULT CURRENT_TIMESTAMP)''')
        
        # Add indices for efficient querying
        c.execute('CREATE INDEX IF NOT EXISTS idx_filename ON texts(filename)')
        c.execute('CREATE INDEX IF NOT EXISTS idx_is_speech ON llm_decisions(is_speech)')
        c.execute('CREATE INDEX IF NOT EXISTS idx_rule_based ON llm_decisions(rule_based)')
        conn.commit()
