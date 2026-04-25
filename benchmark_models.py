# ABOUTME: Benchmark script comparing LLM models for hansard speech/header classification.
# ABOUTME: Tests ollama and OpenAI models against existing ground truth data.

import sqlite3
import json
import time
import re
import urllib.request
import os
import sys

DB_PATH = "parliament_hansard.db"
SAMPLE_SIZE = 50  # per class (speech / not-speech)
OLLAMA_URL = "http://localhost:11434/api/generate"
OPENAI_URL = "https://api.openai.com/v1/chat/completions"

# Models to benchmark: (name, backend)
MODELS = [
    ("gpt-4o-mini", "openai"),
    ("gpt-4.1-nano", "openai"),
]

PROMPT_TEMPLATE = """Classify: does TEXT B start a new section, or continue the speech from TEXT A?

TEXT A: {last_text}

TEXT B: {current_text}

New section? Answer YES or NO only:"""

PROMPT_FEWSHOT = """Classify: does TEXT B start a new section, or continue the speech from TEXT A?

Example 1:
TEXT A: and I believe this policy will benefit all Victorians in the long
TEXT B: term, particularly those in regional areas who have been
Answer: NO

Example 2:
TEXT A: the motion was agreed to without amendment.
TEXT B: BUSINESS OF THE HOUSE
Answer: YES

Example 3:
TEXT A: we must ensure that these standards are maintained across
TEXT B: all government departments. The Minister for Health has
Answer: NO

Example 4:
TEXT A: I commend the bill to the house.
TEXT B: ADJOURNMENT
Answer: YES

Now classify:
TEXT A: {last_text}

TEXT B: {current_text}

New section? Answer YES or NO only:"""

PROMPT_TEMPLATES = {
    "zero_shot": PROMPT_TEMPLATE,
    "few_shot": PROMPT_FEWSHOT,
}


def get_samples(db_path, sample_size):
    """Get balanced ground truth samples from llm_decisions table."""
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    cur.execute("""
        SELECT last_text, current_text, is_speech
        FROM llm_decisions
        WHERE rule_based=0 AND is_speech=1
        ORDER BY RANDOM()
        LIMIT ?
    """, (sample_size,))
    speech_samples = cur.fetchall()
    cur.execute("""
        SELECT last_text, current_text, is_speech
        FROM llm_decisions
        WHERE rule_based=0 AND is_speech=0
        ORDER BY RANDOM()
        LIMIT ?
    """, (sample_size,))
    header_samples = cur.fetchall()
    conn.close()
    return speech_samples + header_samples


def query_ollama(model, prompt):
    """Query ollama HTTP API."""
    start = time.time()
    try:
        max_tokens = 1500 if "qwen3" in model.lower() else 50
        body = {
            "model": model,
            "prompt": prompt,
            "stream": False,
            "options": {
                "num_predict": max_tokens,
                "temperature": 0,
            }
        }
        payload = json.dumps(body).encode()
        req = urllib.request.Request(
            OLLAMA_URL,
            data=payload,
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=120) as resp:
            result = json.loads(resp.read())
        elapsed = time.time() - start
        return result.get("response", "").strip(), elapsed
    except Exception as e:
        return f"ERROR: {e}", time.time() - start


def query_openai(model, prompt):
    """Query OpenAI-compatible model via llm library (has stored API keys)."""
    start = time.time()
    try:
        import subprocess
        result = subprocess.run(
            ["uv", "run", "llm", "-m", model, "--no-log", prompt],
            capture_output=True, text=True, timeout=30,
        )
        elapsed = time.time() - start
        return result.stdout.strip(), elapsed
    except Exception as e:
        return f"ERROR: {e}", time.time() - start


def query_model(model, backend, prompt):
    """Route to correct backend."""
    if backend == "openai":
        return query_openai(model, prompt)
    return query_ollama(model, prompt)


def clean_response(response):
    """Clean response, stripping think tags etc."""
    cleaned = re.sub(r'<think>.*?</think>', '', response, flags=re.DOTALL)
    if '</think>' in cleaned:
        cleaned = cleaned.split('</think>')[-1]
    cleaned = re.sub(r'<[^>]+>', '', cleaned)
    return cleaned.strip().upper()


def extract_answer(response):
    """Extract YES/NO from response. Returns None if unclear."""
    cleaned = clean_response(response)
    has_yes = "YES" in cleaned
    has_no = "NO" in cleaned
    if has_yes and not has_no:
        return True
    elif has_no and not has_yes:
        return False
    elif has_yes and has_no:
        yes_pos = cleaned.index("YES")
        no_pos = cleaned.index("NO")
        return yes_pos < no_pos
    return None


def benchmark_model(model, backend, samples, prompt_style="zero_shot"):
    """Run benchmark for a single model."""
    label = f"{model} ({prompt_style})"
    print(f"\n{'='*60}")
    print(f"Benchmarking: {label}")
    print(f"{'='*60}")

    correct = 0
    total = 0
    unclear = 0
    times = []
    false_positives = 0
    false_negatives = 0
    errors = []
    template = PROMPT_TEMPLATES[prompt_style]

    for i, (last_text, current_text, is_speech) in enumerate(samples):
        prompt = template.format(last_text=last_text or "", current_text=current_text)
        expected_is_break = not bool(is_speech)

        response, elapsed = query_model(model, backend, prompt)
        times.append(elapsed)

        answer = extract_answer(response)

        if answer is None:
            unclear += 1
            errors.append((i, response[:100]))
        else:
            total += 1
            if answer == expected_is_break:
                correct += 1
            else:
                if answer and not expected_is_break:
                    false_positives += 1
                elif not answer and expected_is_break:
                    false_negatives += 1

        done = i + 1
        if done % 10 == 0:
            acc = correct / total * 100 if total > 0 else 0
            avg_t = sum(times) / len(times)
            print(f"  [{done}/{len(samples)}] accuracy={acc:.1f}% avg_time={avg_t:.2f}s")

    accuracy = correct / total * 100 if total > 0 else 0
    avg_time = sum(times) / len(times) if times else 0
    median_time = sorted(times)[len(times)//2] if times else 0

    results = {
        "model": label,
        "total_evaluated": total,
        "correct": correct,
        "accuracy": accuracy,
        "false_positives": false_positives,
        "false_negatives": false_negatives,
        "unclear_responses": unclear,
        "avg_time_s": avg_time,
        "median_time_s": median_time,
        "total_time_s": sum(times),
    }

    print(f"\n  Results for {label}:")
    print(f"  Accuracy:         {accuracy:.1f}% ({correct}/{total})")
    print(f"  False positives:  {false_positives} (said BREAK when actually speech)")
    print(f"  False negatives:  {false_negatives} (said NOT BREAK when actually header)")
    print(f"  Unclear:          {unclear}")
    print(f"  Avg time:         {avg_time:.2f}s")
    print(f"  Median time:      {median_time:.2f}s")
    print(f"  Total time:       {sum(times):.1f}s")

    if errors:
        print(f"  Unclear responses (first 3):")
        for idx, resp in errors[:3]:
            print(f"    [{idx}] {resp}")

    return results


def main():
    model_names = [m[0] for m in MODELS]
    print("Hansard Model Benchmark")
    print(f"Testing models: {', '.join(model_names)}")
    print(f"Sample size: {SAMPLE_SIZE} per class ({SAMPLE_SIZE*2} total)")

    samples = get_samples(DB_PATH, SAMPLE_SIZE)
    print(f"Got {len(samples)} samples ({sum(1 for s in samples if s[2]==1)} speech, {sum(1 for s in samples if s[2]==0)} header)")

    all_results = []
    for model, backend in MODELS:
        for prompt_style in PROMPT_TEMPLATES:
            results = benchmark_model(model, backend, samples, prompt_style)
            all_results.append(results)

    print(f"\n{'='*60}")
    print("SUMMARY COMPARISON")
    print(f"{'='*60}")
    print(f"{'Model':<35} {'Accuracy':>10} {'FP':>5} {'FN':>5} {'Unclear':>8} {'Avg(s)':>8} {'Total(s)':>9}")
    print("-" * 85)
    for r in all_results:
        print(f"{r['model']:<35} {r['accuracy']:>9.1f}% {r['false_positives']:>5} {r['false_negatives']:>5} {r['unclear_responses']:>8} {r['avg_time_s']:>8.2f} {r['total_time_s']:>9.1f}")

    with open("benchmark_results.json", "w") as f:
        json.dump(all_results, f, indent=2)
    print(f"\nDetailed results saved to benchmark_results.json")


if __name__ == "__main__":
    main()
