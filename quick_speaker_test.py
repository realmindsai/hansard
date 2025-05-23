#!/usr/bin/env python3
"""
Quick test of speaker matchers on sample lines
"""

import sys
sys.path.append('src')

from hansard.hansard_pattern_matcher import HansardPatternMatcher as OldMatcher
from hansard.improved_hansard_pattern_matcher import ImprovedHansardPatternMatcher as NewMatcher

def quick_test():
    old_matcher = OldMatcher()
    new_matcher = NewMatcher()
    
    # Test lines from the problematic document
    test_lines = [
        "Hon. T. C. THEOPHANOUS (Minister for Energy Industries) - I wish to add my support",
        "Hon. PHILIP DAVIS (Gippsland) - It is with regret that I join",
        "Hon. P. R. HALL (Gippsland) - The Nationals today join",
        "The PRESIDENT (Hon. M. M. Gould) took the chair at 2.03 p.m.",
        "Hon. ANDREA COOTE (Monash) - This morning, together with over 1000",
        "Ms HADDEN (Ballarat) presented petition from certain citizens",
        "The ACTING SPEAKER (Paul Hamer) : What is your point of order?",
        "Hon. D. McL. DAVIS (East Yarra) - It is a great pleasure to be associated",
        "Hon. BILL FORWOOD (Templestowe) - Dick Hamer made a difference.",
        "Mr GAVIN JENNINGS (Minister for Aged Care) - Today the Parliament of Victoria",
        "Privileges Committee - The Honourables W. R. Baxter, Andrew Brideson",  # Should NOT match
        "Motion agreed to in silence, honourable members showing unanimous",      # Should NOT match
        "Australian Broadcasting Corporation: Victorian sport",                   # Should NOT match
    ]
    
    print("QUICK SPEAKER MATCHER COMPARISON")
    print("="*60)
    
    improvements = 0
    regressions = 0
    
    for i, line in enumerate(test_lines, 1):
        old_result = old_matcher.find_speaker(line)
        new_result = new_matcher.find_speaker(line)
        
        status = "✓" if new_result else "✗"
        improvement = "🆕" if (new_result and not old_result) else ""
        regression = "⚠️" if (old_result and not new_result) else ""
        
        if improvement:
            improvements += 1
        if regression:
            regressions += 1
        
        print(f"{i:2}. {status} {improvement}{regression}")
        print(f"    Old: {old_result or 'None'}")
        print(f"    New: {new_result or 'None'}")
        print(f"    Line: {line[:70]}{'...' if len(line) > 70 else ''}")
        print()
    
    print(f"SUMMARY:")
    print(f"  Improvements: {improvements}")
    print(f"  Regressions: {regressions}")
    print(f"  Net gain: {improvements - regressions}")

def test_specific_problematic_cases():
    """Test the specific cases that were failing"""
    print("\n" + "="*60)
    print("TESTING SPECIFIC PROBLEMATIC CASES FROM YOUR DATA")
    print("="*60)
    
    new_matcher = NewMatcher()
    
    # These are the cases that the old matcher caught but new missed initially
    problem_cases = [
        "Hon. T. C. THEOPHANOUS (Minister for Energy Industries) - I wish to add my support to this condolence motion",
        "Hon. ANDREA COOTE (Monash) - This morning, together with over 1000 Victorians, I attended a memorable state funeral",
        "Hon. D. McL. DAVIS (East Yarra) - It is a great pleasure to be associated with this motion to honour the life",
        "Hon. BILL FORWOOD (Templestowe) - Dick Hamer made a difference. He made a difference to people's lives",
        "Mr GAVIN JENNINGS (Minister for Aged Care) - Today the Parliament of Victoria is honouring the life",
        "Hon. RICHARD DALLA-RIVA (East Yarra) - It is a great privilege to rise today to make a contribution",
        "Hon. M. R. THOMSON (Minister for Small Business) - I consider it an honour to be able to rise and speak",
        "Hon. B. W. BISHOP (North Western) - It is with regret and sadness that I rise today to join",
        "The PRESIDENT - I also wish to join the condolence motion before the house",
        "Hon. PHILIP DAVIS (Gippsland) - Again it is with sadness that I join today in the condolence motion",
        "Hon. W. R. BAXTER (North Eastern) - I am privileged on behalf of The Nationals to contribute",
        "Hon. P. R. HALL (Gippsland) - The Nationals readily join the government and the opposition",
        "Hon. B. N. ATKINSON - The trust fund is unlikely to be an adequate amount to fund adjustment",
        "Hon. A. P. Olexander - Why?",
        "Hon. KAYE DARVENIZA (Melbourne West) - I inform the house of how delighted I was to attend",
        "Hon. DAVID KOCH (Western) - I bring to the attention of members the unveiling of a memorial quilt",
    ]
    
    successful = 0
    for i, case in enumerate(problem_cases, 1):
        result = new_matcher.find_speaker(case)
        status = "✓" if result else "✗ FAILED"
        if result:
            successful += 1
            
        print(f"{i:2}. {status} {result or 'NO MATCH'}")
        print(f"    {case[:80]}{'...' if len(case) > 80 else ''}")
        print()
    
    print(f"SUCCESS RATE: {successful}/{len(problem_cases)} ({successful/len(problem_cases)*100:.1f}%)")

if __name__ == "__main__":
    quick_test()
    test_specific_problematic_cases()
