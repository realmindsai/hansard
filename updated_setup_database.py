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
                c.execute("ALTER TABLE llm_decisions ADD COLUMN rule_based BOOLEAN DEFAULT 0")
            
            if 'processing_time' not in columns:
                print("Adding processing_time column to llm_decisions table...")
                c.execute("ALTER TABLE llm_decisions ADD COLUMN processing_time REAL")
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
            c.execute('CREATE INDEX IF NOT EXISTS idx_rule_based ON llm_decisions(rule_based)')
        except sqlite3.OperationalError:
            print("Warning: Could not create index on rule_based column")
            
        conn.commit()
