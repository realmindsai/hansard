# ABOUTME: Generates an HTML report showing errors from gpt-4o-mini and gpt-4.1-nano
# ABOUTME: on the hansard speech/header classification task.

import sqlite3
import json
import time
import re
import subprocess
import html
import sys

DB_PATH = "parliament_hansard.db"
SAMPLE_SIZE = 50  # per class
OUTPUT = "benchmark_errors.html"

PROMPT_TEMPLATE = """Classify: does TEXT B start a new section, or continue the speech from TEXT A?

TEXT A: {last_text}

TEXT B: {current_text}

New section? Answer YES or NO only:"""

MODELS = ["gpt-4o-mini", "gpt-4.1-nano"]


def get_samples(db_path, sample_size):
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    cur.execute("""
        SELECT last_text, current_text, is_speech
        FROM llm_decisions WHERE rule_based=0 AND is_speech=1
        ORDER BY RANDOM() LIMIT ?
    """, (sample_size,))
    speech = cur.fetchall()
    cur.execute("""
        SELECT last_text, current_text, is_speech
        FROM llm_decisions WHERE rule_based=0 AND is_speech=0
        ORDER BY RANDOM() LIMIT ?
    """, (sample_size,))
    headers = cur.fetchall()
    conn.close()
    return speech + headers


def query_llm(model, prompt):
    start = time.time()
    try:
        result = subprocess.run(
            ["uv", "run", "llm", "-m", model, "--no-log", prompt],
            capture_output=True, text=True, timeout=30,
        )
        return result.stdout.strip(), time.time() - start
    except Exception as e:
        return f"ERROR: {e}", time.time() - start


def clean(response):
    cleaned = re.sub(r'<think>.*?</think>', '', response, flags=re.DOTALL)
    if '</think>' in cleaned:
        cleaned = cleaned.split('</think>')[-1]
    cleaned = re.sub(r'<[^>]+>', '', cleaned)
    return cleaned.strip().upper()


def extract_answer(response):
    c = clean(response)
    has_yes = "YES" in c
    has_no = "NO" in c
    if has_yes and not has_no:
        return True
    elif has_no and not has_yes:
        return False
    elif has_yes and has_no:
        return c.index("YES") < c.index("NO")
    return None


def main():
    samples = get_samples(DB_PATH, SAMPLE_SIZE)
    print(f"Got {len(samples)} samples")

    results = []
    for i, (last_text, current_text, is_speech) in enumerate(samples):
        expected_is_break = not bool(is_speech)
        ground_truth = "BREAK" if expected_is_break else "CONTINUATION"
        prompt = PROMPT_TEMPLATE.format(last_text=last_text or "", current_text=current_text)

        row = {
            "idx": i,
            "last_text": last_text or "",
            "current_text": current_text,
            "ground_truth": ground_truth,
            "expected_is_break": expected_is_break,
            "models": {},
        }

        for model in MODELS:
            response, elapsed = query_llm(model, prompt)
            answer = extract_answer(response)
            correct = answer == expected_is_break if answer is not None else False
            row["models"][model] = {
                "response": response,
                "answer": "YES" if answer else ("NO" if answer is not None else "UNCLEAR"),
                "correct": correct,
                "time": elapsed,
            }

        results.append(row)
        done = i + 1
        if done % 10 == 0:
            errs = {m: sum(1 for r in results if not r["models"][m]["correct"]) for m in MODELS}
            print(f"  [{done}/{len(samples)}] errors: {errs}")

    # Build HTML
    errors_only = [r for r in results if any(not r["models"][m]["correct"] for m in MODELS)]
    correct_all = [r for r in results if all(r["models"][m]["correct"] for m in MODELS)]

    totals = {}
    for m in MODELS:
        correct = sum(1 for r in results if r["models"][m]["correct"])
        totals[m] = {"correct": correct, "total": len(results), "accuracy": correct / len(results) * 100}

    h = []
    h.append("<!DOCTYPE html><html><head><meta charset='utf-8'>")
    h.append("<title>Hansard Model Benchmark Errors</title>")
    h.append("""<style>
        body { font-family: system-ui, sans-serif; max-width: 1200px; margin: 0 auto; padding: 20px; background: #f5f5f5; }
        h1 { color: #333; }
        .summary { display: flex; gap: 20px; margin-bottom: 30px; }
        .summary-card { background: white; padding: 20px; border-radius: 8px; box-shadow: 0 1px 3px rgba(0,0,0,0.1); flex: 1; }
        .summary-card h3 { margin-top: 0; }
        .accuracy { font-size: 2em; font-weight: bold; }
        .good { color: #2d7d2d; }
        .ok { color: #b8860b; }
        .bad { color: #c33; }
        table { width: 100%; border-collapse: collapse; margin-bottom: 10px; }
        th { background: #333; color: white; padding: 8px 12px; text-align: left; }
        td { padding: 8px 12px; border-bottom: 1px solid #ddd; vertical-align: top; }
        .error-card { background: white; margin-bottom: 20px; border-radius: 8px; box-shadow: 0 1px 3px rgba(0,0,0,0.1); overflow: hidden; }
        .error-header { padding: 12px 16px; font-weight: bold; display: flex; justify-content: space-between; }
        .error-header.fp { background: #fee; border-left: 4px solid #c33; }
        .error-header.fn { background: #ffefd5; border-left: 4px solid #b8860b; }
        .error-body { padding: 16px; }
        .text-block { background: #f8f8f8; padding: 10px; border-radius: 4px; margin: 6px 0; font-family: monospace; font-size: 13px; white-space: pre-wrap; word-break: break-word; }
        .text-a { border-left: 3px solid #666; }
        .text-b { border-left: 3px solid #0066cc; }
        .model-results { display: flex; gap: 10px; margin-top: 10px; }
        .model-result { flex: 1; padding: 8px; border-radius: 4px; }
        .model-result.wrong { background: #fee; }
        .model-result.right { background: #efe; }
        .label { font-size: 11px; color: #666; text-transform: uppercase; margin-bottom: 4px; }
        .badge { display: inline-block; padding: 2px 8px; border-radius: 4px; font-size: 12px; font-weight: bold; }
        .badge-yes { background: #c33; color: white; }
        .badge-no { background: #2d7d2d; color: white; }
        .badge-gt { background: #333; color: white; }
        .filter-bar { margin-bottom: 20px; }
        .filter-bar button { padding: 8px 16px; margin-right: 8px; border: 1px solid #ccc; border-radius: 4px; cursor: pointer; background: white; }
        .filter-bar button.active { background: #333; color: white; }
    </style>""")
    h.append("""<script>
    function filter(type) {
        document.querySelectorAll('.error-card').forEach(el => {
            if (type === 'all') { el.style.display = ''; }
            else if (type === 'both-wrong') { el.style.display = el.dataset.bothWrong === 'true' ? '' : 'none'; }
            else { el.style.display = el.dataset.wrongModel === type || el.dataset.bothWrong === 'true' ? '' : 'none'; }
        });
        document.querySelectorAll('.filter-bar button').forEach(b => b.classList.remove('active'));
        event.target.classList.add('active');
    }
    </script>""")
    h.append("</head><body>")
    h.append("<h1>Hansard Model Benchmark: Error Analysis</h1>")

    # Summary cards
    h.append("<div class='summary'>")
    for m in MODELS:
        t = totals[m]
        cls = "good" if t["accuracy"] >= 80 else "ok" if t["accuracy"] >= 60 else "bad"
        h.append(f"""<div class='summary-card'>
            <h3>{html.escape(m)}</h3>
            <div class='accuracy {cls}'>{t['accuracy']:.0f}%</div>
            <div>{t['correct']}/{t['total']} correct</div>
        </div>""")
    h.append(f"""<div class='summary-card'>
        <h3>Dataset</h3>
        <div class='accuracy'>{len(results)}</div>
        <div>samples ({SAMPLE_SIZE} speech + {SAMPLE_SIZE} header)</div>
        <div style='margin-top:8px'>{len(errors_only)} with at least one error</div>
    </div>""")
    h.append("</div>")

    # Filter bar
    h.append("<div class='filter-bar'>")
    h.append("<button class='active' onclick='filter(\"all\")'>All Errors</button>")
    h.append("<button onclick='filter(\"both-wrong\")'>Both Wrong</button>")
    for m in MODELS:
        h.append(f"<button onclick='filter(\"{html.escape(m)}\")'>{html.escape(m)} Only</button>")
    h.append("</div>")

    # Error cards
    h.append(f"<h2>Errors ({len(errors_only)} samples)</h2>")
    for r in errors_only:
        wrong_models = [m for m in MODELS if not r["models"][m]["correct"]]
        both_wrong = len(wrong_models) == len(MODELS)
        wrong_model_name = wrong_models[0] if len(wrong_models) == 1 else ""

        is_fp = any(r["models"][m]["answer"] == "YES" and not r["expected_is_break"] for m in wrong_models)
        err_type = "fp" if is_fp else "fn"
        err_label = "False Positive (said BREAK, was CONTINUATION)" if is_fp else "False Negative (said CONTINUATION, was BREAK)"

        h.append(f"<div class='error-card' data-both-wrong='{str(both_wrong).lower()}' data-wrong-model='{html.escape(wrong_model_name)}'>")
        h.append(f"<div class='error-header {err_type}'>")
        h.append(f"<span>#{r['idx']+1} — {err_label}</span>")
        h.append(f"<span class='badge badge-gt'>Ground Truth: {r['ground_truth']}</span>")
        h.append("</div>")
        h.append("<div class='error-body'>")
        h.append("<div class='label'>Text A (end of previous page)</div>")
        h.append(f"<div class='text-block text-a'>{html.escape(r['last_text'][:500])}</div>")
        h.append("<div class='label'>Text B (start of next page)</div>")
        h.append(f"<div class='text-block text-b'>{html.escape(r['current_text'][:500])}</div>")
        h.append("<div class='model-results'>")
        for m in MODELS:
            mr = r["models"][m]
            cls = "wrong" if not mr["correct"] else "right"
            badge_cls = "badge-yes" if mr["answer"] == "YES" else "badge-no"
            h.append(f"""<div class='model-result {cls}'>
                <div class='label'>{html.escape(m)}</div>
                <span class='badge {badge_cls}'>{mr['answer']}</span>
                {"<b> WRONG</b>" if not mr["correct"] else " correct"}
                <div style='font-size:11px;color:#999;margin-top:4px'>{mr['time']:.2f}s</div>
            </div>""")
        h.append("</div></div></div>")

    h.append("</body></html>")

    with open(OUTPUT, "w") as f:
        f.write("\n".join(h))
    print(f"\nWrote {OUTPUT} with {len(errors_only)} error cases")


if __name__ == "__main__":
    main()
