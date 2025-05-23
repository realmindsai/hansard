#!/usr/bin/env python3
"""
Speaker Matcher Comparison Tool

Compares the old HansardPatternMatcher with the new ImprovedSpeakerMatcher
on a single JSON input file to see the differences in speaker identification.
"""

import json
import sys
from pathlib import Path
from typing import Dict, List, Tuple, Optional
from dataclasses import dataclass
import re

# Import your existing matcher
sys.path.append('src')
from hansard.hansard_pattern_matcher import HansardPatternMatcher

# Import the new improved matcher (assuming it's in the same directory)
from improved_speaker_matcher import ImprovedSpeakerMatcher

@dataclass
class ComparisonResult:
    """Results of comparing old vs new matcher on a single text"""
    text: str
    old_result: Optional[str]
    new_result: Optional[str]
    sequence_id: int
    label: str
    page_no: int
    
    @property
    def status(self) -> str:
        """Classification of the comparison result"""
        if self.old_result and self.new_result:
            if self.old_result == self.new_result:
                return "SAME_MATCH"
            else:
                return "DIFFERENT_MATCH"
        elif self.old_result and not self.new_result:
            return "OLD_ONLY"
        elif not self.old_result and self.new_result:
            return "NEW_ONLY"
        else:
            return "NO_MATCH"

class SpeakerMatcherComparison:
    def __init__(self, json_file_path: str):
        self.json_file = Path(json_file_path)
        self.old_matcher = HansardPatternMatcher()
        self.new_matcher = ImprovedSpeakerMatcher()
        
        if not self.json_file.exists():
            raise FileNotFoundError(f"JSON file not found: {json_file_path}")
    
    def load_data(self) -> List[Dict]:
        """Load the JSON data from the file"""
        with open(self.json_file, 'r', encoding='utf-8') as f:
            data = json.load(f)
        return data.get('texts', [])
    
    def compare_file(self) -> Dict:
        """Compare both matchers on the entire file"""
        texts = self.load_data()
        results = []
        
        print(f"Processing {len(texts)} text entries from {self.json_file.name}...")
        
        for i, text_obj in enumerate(texts):
            if i % 1000 == 0:
                print(f"  Progress: {i}/{len(texts)}")
                
            text = text_obj.get("text", "")
            if not text.strip():
                continue
                
            # Get results from both matchers
            old_result = self.old_matcher.find_speaker(text)
            new_result = self.new_matcher.find_speaker(text)
            
            # Only store if at least one matcher found something
            if old_result or new_result:
                result = ComparisonResult(
                    text=text,
                    old_result=old_result,
                    new_result=new_result,
                    sequence_id=text_obj.get("sequence_id", i),
                    label=text_obj.get("label", "unknown"),
                    page_no=text_obj.get("prov", [{}])[0].get("page_no", 0)
                )
                results.append(result)
        
        return self.analyze_results(results)
    
    def analyze_results(self, results: List[ComparisonResult]) -> Dict:
        """Analyze the comparison results and generate statistics"""
        stats = {
            "total_texts_processed": len(results),
            "old_matcher_found": sum(1 for r in results if r.old_result),
            "new_matcher_found": sum(1 for r in results if r.new_result),
            "same_matches": sum(1 for r in results if r.status == "SAME_MATCH"),
            "different_matches": sum(1 for r in results if r.status == "DIFFERENT_MATCH"),
            "old_only": sum(1 for r in results if r.status == "OLD_ONLY"),
            "new_only": sum(1 for r in results if r.status == "NEW_ONLY"),
            "categories": {
                "SAME_MATCH": [r for r in results if r.status == "SAME_MATCH"],
                "DIFFERENT_MATCH": [r for r in results if r.status == "DIFFERENT_MATCH"],
                "OLD_ONLY": [r for r in results if r.status == "OLD_ONLY"],
                "NEW_ONLY": [r for r in results if r.status == "NEW_ONLY"]
            }
        }
        
        # Calculate percentages
        if stats["total_texts_processed"] > 0:
            stats["old_match_rate"] = stats["old_matcher_found"] / stats["total_texts_processed"] * 100
            stats["new_match_rate"] = stats["new_matcher_found"] / stats["total_texts_processed"] * 100
        else:
            stats["old_match_rate"] = 0
            stats["new_match_rate"] = 0
            
        return stats
    
    def print_summary(self, stats: Dict):
        """Print a summary of the comparison results"""
        print("\n" + "="*60)
        print(f"SPEAKER MATCHER COMPARISON SUMMARY")
        print(f"File: {self.json_file.name}")
        print("="*60)
        
        print(f"Total text entries with speaker matches: {stats['total_texts_processed']:,}")
        print()
        
        print("MATCH RATES:")
        print(f"  Old matcher found speakers: {stats['old_matcher_found']:,} ({stats['old_match_rate']:.1f}%)")
        print(f"  New matcher found speakers: {stats['new_matcher_found']:,} ({stats['new_match_rate']:.1f}%)")
        print()
        
        print("COMPARISON BREAKDOWN:")
        print(f"  Same matches:       {stats['same_matches']:,}")
        print(f"  Different matches:  {stats['different_matches']:,}")
        print(f"  Old matcher only:   {stats['old_only']:,}")
        print(f"  New matcher only:   {stats['new_only']:,}")
        print()
        
        # Show improvement metrics
        improvement = stats['new_matcher_found'] - stats['old_matcher_found']
        improvement_pct = (improvement / max(stats['old_matcher_found'], 1)) * 100
        
        if improvement > 0:
            print(f"🎉 NEW MATCHER IMPROVEMENT: +{improvement:,} speakers ({improvement_pct:+.1f}%)")
        elif improvement < 0:
            print(f"⚠️  NEW MATCHER REGRESSION: {improvement:,} speakers ({improvement_pct:+.1f}%)")
        else:
            print("📊 Same number of speakers found")
    
    def print_examples(self, stats: Dict, max_examples: int = 5):
        """Print examples from each category"""
        print("\n" + "="*60)
        print("EXAMPLES BY CATEGORY")
        print("="*60)
        
        for category, items in stats["categories"].items():
            if not items:
                continue
                
            print(f"\n{category} ({len(items)} total):")
            print("-" * 40)
            
            for i, result in enumerate(items[:max_examples]):
                print(f"{i+1}. Text: {result.text[:100]}{'...' if len(result.text) > 100 else ''}")
                print(f"   Old: {result.old_result or 'None'}")
                print(f"   New: {result.new_result or 'None'}")
                print(f"   [Seq: {result.sequence_id}, Label: {result.label}]")
                print()
            
            if len(items) > max_examples:
                print(f"   ... and {len(items) - max_examples} more examples")
                print()
    
    def save_detailed_report(self, stats: Dict, output_file: str = None):
        """Save detailed results to a file"""
        if output_file is None:
            output_file = f"speaker_comparison_{self.json_file.stem}.txt"
        
        with open(output_file, 'w', encoding='utf-8') as f:
            f.write(f"DETAILED SPEAKER MATCHER COMPARISON\n")
            f.write(f"File: {self.json_file.name}\n")
            f.write(f"Generated: {json.dumps(stats, indent=2, default=str)}\n\n")
            
            for category, items in stats["categories"].items():
                f.write(f"\n{category} ({len(items)} items):\n")
                f.write("="*50 + "\n")
                
                for i, result in enumerate(items):
                    f.write(f"{i+1}. Sequence ID: {result.sequence_id}\n")
                    f.write(f"   Text: {result.text}\n")
                    f.write(f"   Old result: {result.old_result}\n")
                    f.write(f"   New result: {result.new_result}\n")
                    f.write(f"   Label: {result.label}\n")
                    f.write(f"   Page: {result.page_no}\n")
                    f.write("\n")
        
        print(f"\nDetailed report saved to: {output_file}")
    
    def find_problematic_patterns(self, stats: Dict) -> Dict:
        """Identify patterns in texts that the old matcher missed but new matcher caught"""
        new_only = stats["categories"]["NEW_ONLY"]
        old_only = stats["categories"]["OLD_ONLY"]
        
        print("\n" + "="*60)
        print("PATTERN ANALYSIS")
        print("="*60)
        
        if new_only:
            print(f"\nPatterns the NEW matcher caught ({len(new_only)} cases):")
            print("-" * 40)
            
            # Group by common patterns
            pattern_groups = {}
            for result in new_only[:20]:  # Analyze first 20
                # Try to identify the pattern
                text = result.text
                speaker = result.new_result
                
                # Extract the speaker pattern from the text
                pattern_key = self._extract_pattern(text, speaker)
                if pattern_key not in pattern_groups:
                    pattern_groups[pattern_key] = []
                pattern_groups[pattern_key].append(result)
            
            for pattern, examples in pattern_groups.items():
                print(f"  Pattern: {pattern} ({len(examples)} examples)")
                example = examples[0]
                print(f"    Example: {example.text[:80]}...")
                print(f"    Speaker: {example.new_result}")
                print()
        
        if old_only:
            print(f"\nPatterns the OLD matcher caught but NEW missed ({len(old_only)} cases):")
            print("-" * 40)
            for result in old_only[:5]:
                print(f"  Text: {result.text[:80]}...")
                print(f"  Old result: {result.old_result}")
                print()
    
    def _extract_pattern(self, text: str, speaker: str) -> str:
        """Extract a general pattern from text/speaker combination"""
        # Simple pattern extraction
        if text.startswith("Hon."):
            return "Hon. + Name"
        elif text.startswith("Mr ") or text.startswith("Ms ") or text.startswith("Dr "):
            return "Title + Name"
        elif "PRESIDENT" in text or "SPEAKER" in text:
            return "Parliamentary Role"
        elif "(" in text and ")" in text:
            return "Name with Parentheses"
        else:
            return "Other"

def main():
    """Main function to run the comparison"""
    if len(sys.argv) != 2:
        print("Usage: python speaker_comparison.py <path_to_json_file>")
        print("Example: python speaker_comparison.py /path/to/2004-03-30_Legislative_Council_Final.json")
        sys.exit(1)
    
    json_file = sys.argv[1]
    
    try:
        comparison = SpeakerMatcherComparison(json_file)
        stats = comparison.compare_file()
        
        comparison.print_summary(stats)
        comparison.print_examples(stats)
        comparison.find_problematic_patterns(stats)
        
        # Ask if user wants detailed report
        save_report = input("\nSave detailed report to file? (y/n): ").lower().strip()
        if save_report == 'y':
            comparison.save_detailed_report(stats)
        
    except Exception as e:
        print(f"Error: {e}")
        sys.exit(1)

if __name__ == "__main__":
    main()
