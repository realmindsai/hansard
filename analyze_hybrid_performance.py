#!/usr/bin/env python3
"""
Analysis script to evaluate the performance of the hybrid approach
"""

import sqlite3
import argparse
import pandas as pd
import matplotlib.pyplot as plt
from tabulate import tabulate

def analyze_hybrid_performance(db_path):
    """Analyze the performance of the hybrid approach"""
    conn = sqlite3.connect(db_path)
    
    # Get rule-based vs LLM decision counts
    query = """
    SELECT 
        rule_based,
        is_speech,
        COUNT(*) as count
    FROM 
        llm_decisions
    GROUP BY 
        rule_based, is_speech
    """
    
    df = pd.read_sql_query(query, conn)
    
    # Overall stats
    total_decisions = df['count'].sum()
    rule_based_count = df[df['rule_based'] == 1]['count'].sum()
    llm_count = df[df['rule_based'] == 0]['count'].sum()
    
    rule_based_percent = (rule_based_count / total_decisions) * 100 if total_decisions > 0 else 0
    llm_percent = (llm_count / total_decisions) * 100 if total_decisions > 0 else 0
    
    print("\n===== HYBRID APPROACH PERFORMANCE =====")
    print(f"Total decisions: {total_decisions}")
    print(f"Rule-based decisions: {rule_based_count} ({rule_based_percent:.2f}%)")
    print(f"LLM decisions: {llm_count} ({llm_percent:.2f}%)")
    
    # Create breakdown table
    table_data = []
    for _, row in df.iterrows():
        decision_type = "Speech (YES)" if row['is_speech'] == 1 else "Header (NO)"
        mechanism = "Rule-based" if row['rule_based'] == 1 else "LLM"
        count = row['count']
        percentage = (count / total_decisions) * 100
        table_data.append([decision_type, mechanism, count, f"{percentage:.2f}%"])
    
    print("\n===== DECISION BREAKDOWN =====")
    print(tabulate(table_data, headers=["Decision Type", "Mechanism", "Count", "Percentage"], tablefmt="grid"))
    
    # Analyze processing time (if available)
    try:
        time_query = """
        SELECT 
            rule_based,
            AVG(processing_time) as avg_time,
            MIN(processing_time) as min_time,
            MAX(processing_time) as max_time
        FROM 
            llm_decisions
        GROUP BY 
            rule_based
        """
        
        time_df = pd.read_sql_query(time_query, conn)
        
        print("\n===== PROCESSING TIME (seconds) =====")
        for _, row in time_df.iterrows():
            mechanism = "Rule-based" if row['rule_based'] == 1 else "LLM"
            print(f"{mechanism}: Avg = {row['avg_time']:.4f}s, Min = {row['min_time']:.4f}s, Max = {row['max_time']:.4f}s")
    except:
        print("\nProcessing time data not available")
    
    # Look at the most common patterns for rule-based decisions
    pattern_query = """
    SELECT 
        current_text,
        is_speech,
        COUNT(*) as count
    FROM 
        llm_decisions
    WHERE 
        rule_based = 1
    GROUP BY 
        current_text, is_speech
    ORDER BY 
        count DESC
    LIMIT 15
    """
    
    pattern_df = pd.read_sql_query(pattern_query, conn)
    
    print("\n===== MOST COMMON RULE-BASED PATTERNS =====")
    for _, row in pattern_df.iterrows():
        decision = "Speech (YES)" if row['is_speech'] == 1 else "Header (NO)"
        print(f"'{row['current_text']}' → {decision} ({row['count']} occurrences)")
    
    # Visualize the results
    try:
        # Create a pie chart for rule-based vs LLM
        mechanism_counts = df.groupby('rule_based')['count'].sum().reset_index()
        mechanism_counts['mechanism'] = mechanism_counts['rule_based'].apply(lambda x: "Rule-based" if x == 1 else "LLM")
        plt.figure(figsize=(12, 5))
        plt.subplot(1, 2, 1)
        plt.pie(mechanism_counts['count'], labels=mechanism_counts['mechanism'], autopct='%1.1f%%', startangle=90)
        plt.title('Decision Mechanism')
        
        # Create a pie chart for yes vs no
        decision_counts = df.groupby('is_speech')['count'].sum().reset_index()
        decision_counts['decision'] = decision_counts['is_speech'].apply(lambda x: "Speech (YES)" if x == 1 else "Header (NO)")
        plt.subplot(1, 2, 2)
        plt.pie(decision_counts['count'], labels=decision_counts['decision'], autopct='%1.1f%%', startangle=90)
        plt.title('Decision Type')
        
        plt.tight_layout()
        plt.savefig('hybrid_performance.png')
        print("\nVisualization saved to 'hybrid_performance.png'")
    except:
        print("\nVisualization could not be generated")
    
    conn.close()

def main():
    parser = argparse.ArgumentParser(description='Analyze hybrid approach performance')
    parser.add_argument('--db', default='parliament_hansard.db', help='Database file path')
    args = parser.parse_args()
    
    analyze_hybrid_performance(args.db)

if __name__ == "__main__":
    main()
