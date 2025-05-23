def analyze_performance(db_file):
    """Analyze the performance of the hybrid approach"""
    print("\nAnalyzing hybrid approach performance...")
    
    # Connect to the database
    conn = sqlite3.connect(db_file)
    c = conn.cursor()
    
    # Check if rule_based column exists
    c.execute("PRAGMA table_info(llm_decisions)")
    columns = [column[1] for column in c.fetchall()]
    has_rule_based = 'rule_based' in columns
    has_processing_time = 'processing_time' in columns
    
    # Get total counts
    c.execute("SELECT COUNT(*) FROM llm_decisions")
    total_count = c.fetchone()[0]
    
    if total_count == 0:
        print("No decisions found in the database.")
        conn.close()
        return
        
    # Only perform rule-based analysis if the column exists
    if has_rule_based:
        c.execute("SELECT COUNT(*) FROM llm_decisions WHERE rule_based = 1")
        rule_count = c.fetchone()[0]
        
        if rule_count == 0:
            print("No rule-based decisions found in the database. Did you run with the hybrid approach enabled?")
        else:
            c.execute("SELECT COUNT(*) FROM llm_decisions WHERE rule_based = 0")
            llm_count = c.fetchone()[0]
            
            # Calculate percentages
            rule_percent = (rule_count / total_count) * 100 if total_count > 0 else 0
            llm_percent = (llm_count / total_count) * 100 if total_count > 0 else 0
            
            print(f"Total decisions: {total_count}")
            print(f"Rule-based decisions: {rule_count} ({rule_percent:.2f}%)")
            print(f"LLM decisions: {llm_count} ({llm_percent:.2f}%)")
            
            # Get processing time statistics if column exists
            if has_processing_time:
                c.execute("SELECT AVG(processing_time) FROM llm_decisions WHERE rule_based = 1")
                avg_rule_time = c.fetchone()[0] or 0
                
                c.execute("SELECT AVG(processing_time) FROM llm_decisions WHERE rule_based = 0")
                avg_llm_time = c.fetchone()[0] or 0
                
                print(f"\nAverage processing time:")
                print(f"Rule-based decisions: {avg_rule_time:.4f} seconds")
                print(f"LLM decisions: {avg_llm_time:.4f} seconds")
                
                if avg_rule_time > 0 and avg_llm_time > 0:
                    speedup = avg_llm_time / avg_rule_time
                    print(f"Speedup factor: {speedup:.2f}x faster with rules")
                
                # Estimate time saved
                if avg_rule_time > 0 and avg_llm_time > 0:
                    time_saved = rule_count * (avg_llm_time - avg_rule_time)
                    print(f"Estimated time saved: {time_saved:.2f} seconds ({time_saved/60:.2f} minutes)")
            
            # Get most common rule-based patterns
            c.execute("""
                SELECT response, COUNT(*) as count
                FROM llm_decisions
                WHERE rule_based = 1
                GROUP BY response
                ORDER BY count DESC
                LIMIT 10
            """)
            
            print("\nMost common rule-based patterns:")
            for response, count in c.fetchall():
                print(f"  {response}: {count} occurrences")
    else:
        print("Database doesn't have rule_based column. Running basic analysis...")
        
    # Basic analysis that works without rule_based column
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
