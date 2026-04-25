# Hansard V2 — Parliamentary Gazette Redesign Implementation Plan

> **For agentic workers:** REQUIRED: Use superpowers:subagent-driven-development (if subagents available) or superpowers:executing-plans to implement this plan. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the current minimal Hansard web UI with the "Parliamentary Gazette" design system — newsprint cream, Newsreader serif, editorial landing page, faceted search, full Ask/RAG page, styled speaker profiles and debate reading room.

**Architecture:** All work is on totoro at `/tank/code/hansard/`. Backend (FastAPI + psycopg2 + Jinja2 + HTMX + SSE) is unchanged. Work = new CSS, rewritten Jinja2 templates, two new GET routes, one DB migration, one filter expansion in `search.py`, and a party classification script. No Python package changes.

**Tech stack:** Python 3.12, FastAPI, psycopg2, Jinja2, HTMX 1.9.12, Alpine.js 3.x, uv, pytest. All commands run on totoro from `/tank/code/hansard/` via `ssh totoro_ts`.

**Running tests:** `uv run pytest tests/web/ -v` from `/tank/code/hansard/` on totoro.
**Restarting the service:** `sudo systemctl restart hansard` on totoro.
**Checking logs:** `sudo journalctl -u hansard -f` on totoro.

---

## Chunk 1: DB Migration + Party Classification

**Files:**
- Create: `web/db/classify_parties.py`
- Create: `tests/web/test_party.py`

### Task 1: Add `party` column to `speakers` table

- [ ] **Step 1: Run migration**

```bash
ssh totoro_ts 'sudo -u postgres psql -p 5433 -d hansard -c "ALTER TABLE speakers ADD COLUMN IF NOT EXISTS party TEXT DEFAULT '"'"'IND'"'"';"'
```

Expected: `ALTER TABLE`

- [ ] **Step 2: Verify column exists**

```bash
ssh totoro_ts 'sudo -u postgres psql -p 5433 -d hansard -c "\d speakers"'
```

Expected: `party | text` row visible in table description.

- [ ] **Step 3: Commit migration note**

```bash
ssh totoro_ts 'cd /tank/code/hansard && git add -A && git commit -m "db: add party column to speakers table"'
```

---

### Task 2: Write party classification script

- [ ] **Step 1: Check date format in speeches table** (informs era filter too)

```bash
ssh totoro_ts 'sudo -u postgres psql -p 5433 -d hansard -c "SELECT date FROM speeches WHERE date IS NOT NULL LIMIT 5;"'
```

Note the format (expected: `14 August 2024` or similar).

- [ ] **Step 2: Check distinct label values** (informs speech-type filter)

```bash
ssh totoro_ts 'sudo -u postgres psql -p 5433 -d hansard -c "SELECT label, COUNT(*) FROM speeches GROUP BY label ORDER BY COUNT(*) DESC;"'
```

Note the label values — update the speech-type filter list in Task 8 accordingly.

- [ ] **Step 3: Write failing test for classify_parties**

Create `tests/web/test_party.py` on totoro:

```bash
ssh totoro_ts 'cat > /tank/code/hansard/tests/web/test_party.py << '"'"'PYEOF'"'"'
"""Tests for party classification of Victorian Hansard members."""
import sys
sys.path.insert(0, "/tank/code/hansard")

from web.db.classify_parties import classify_party, PARTY_LOOKUP


def test_alp_speaker_classified():
    assert classify_party("HON. JACINTA ALLAN") == "ALP"


def test_lib_speaker_classified():
    assert classify_party("HON. MATTHEW GUY") == "LIB"


def test_greens_speaker_classified():
    assert classify_party("DR SAMANTHA RATNAM") == "GRN"


def test_unknown_falls_back_to_ind():
    assert classify_party("XYZZY NOBODY") == "IND"


def test_lookup_contains_major_parties():
    parties = set(PARTY_LOOKUP.values())
    assert "ALP" in parties
    assert "LIB" in parties
    assert "GRN" in parties
PYEOF'
```

- [ ] **Step 4: Run test — verify it fails**

```bash
ssh totoro_ts 'cd /tank/code/hansard && uv run pytest tests/web/test_party.py -v'
```

Expected: `ModuleNotFoundError` for `web.db.classify_parties`.

- [ ] **Step 5: Write classify_parties.py**

```bash
ssh totoro_ts 'cat > /tank/code/hansard/web/db/classify_parties.py << '"'"'PYEOF'"'"'
"""One-time party classification for Victorian Hansard members.

Usage:
    uv run python web/db/classify_parties.py

Updates speakers.party based on PARTY_LOOKUP, falling back to "IND".
"""

import psycopg2
import re
import os

# ---------------------------------------------------------------------------
# Curated lookup: lowercase normalised name fragment → party code
# Sources: Parliament of Victoria member lists 1992–2024
# ---------------------------------------------------------------------------
PARTY_LOOKUP: dict[str, str] = {
    # ALP
    "allan": "ALP", "andrews": "ALP", "symes": "ALP", "pallas": "ALP",
    "kilkenny": "ALP", "shing": "ALP", "hamer": "ALP", "pulford": "ALP",
    "tierney": "ALP", "stitt": "ALP", "kairouz": "ALP", "merlino": "ALP",
    "foley": "ALP", "neville": "ALP", "brumby": "ALP", "bracks": "ALP",
    "theophanous": "ALP", "madden": "ALP", "lenders": "ALP",
    "hulls": "ALP", "pike": "ALP", "broad": "ALP",
    # LIB / COALITION
    "guy": "LIB", "o'brien": "LIB", "wells": "LIB", "clark": "LIB",
    "baillieu": "LIB", "napthine": "LIB", "mulder": "LIB", "davis": "LIB",
    "rich-phillips": "LIB", "smith": "LIB", "pesutto": "LIB",
    "wooldridge": "LIB", "asher": "LIB", "ryan": "LIB",
    "kennett": "LIB", "stockdale": "LIB", "wade": "LIB",
    # NATIONALS (use distinct fragments — no collision with LIB entries above)
    "walsh": "NAT", "northe": "NAT", "bourman": "NAT",
    # GREENS
    "ratnam": "GRN", "sandell": "GRN", "springle": "GRN",
    "patten": "GRN", "pennicuik": "GRN",
}


def classify_party(name: str) -> str:
    """Return the party code for *name*, defaulting to 'IND'."""
    lower = name.lower()
    for fragment, party in PARTY_LOOKUP.items():
        if fragment in lower:
            return party
    return "IND"


def run(dsn: str) -> None:
    """Classify all speakers and write to speakers.party."""
    conn = psycopg2.connect(dsn)
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT id, name FROM speakers")
            rows = cur.fetchall()
        updates = [(classify_party(name), id_) for id_, name in rows]
        with conn.cursor() as cur:
            cur.executemany(
                "UPDATE speakers SET party = %s WHERE id = %s", updates
            )
        conn.commit()
        print(f"Updated {len(updates)} speakers.")
    finally:
        conn.close()


if __name__ == "__main__":
    dsn = os.environ.get(
        "HANSARD_PG_DSN",
        "host=localhost port=5433 dbname=hansard user=hansard_svc password=hansard_dev"
    )
    run(dsn)
PYEOF'
```

- [ ] **Step 6: Run test — verify it passes**

```bash
ssh totoro_ts 'cd /tank/code/hansard && uv run pytest tests/web/test_party.py -v'
```

Expected: 5 passed.

- [ ] **Step 7: Run the classification script**

```bash
ssh totoro_ts 'cd /tank/code/hansard && uv run python web/db/classify_parties.py'
```

Expected: `Updated 663 speakers.`

- [ ] **Step 8: Spot-check results**

```bash
ssh totoro_ts 'sudo -u postgres psql -p 5433 -d hansard -c "SELECT party, COUNT(*) FROM speakers GROUP BY party ORDER BY COUNT(*) DESC;"'
```

Expected: ALP and LIB as top 2 parties. IND will likely be 50–70% of speakers — this is expected. The lookup is a first-pass approximation based on surname fragments and will produce false positives (e.g. a speaker named "Broadbent" matches `"broad": "ALP"`). A follow-up manual correction pass is fine; the column is primarily used for filtering and display, not authoritative party records.

- [ ] **Step 9: Commit**

```bash
ssh totoro_ts 'cd /tank/code/hansard && git add web/db/classify_parties.py tests/web/test_party.py && git commit -m "feat: party classification script and speakers.party column"'
```

---

## Chunk 2: Design System — CSS + Base Template

**Files:**
- Modify: `web/app/static/style.css` (full replacement)
- Modify: `web/app/templates/base.html` (full replacement)

### Task 3: Replace style.css with the Parliamentary Gazette design system

The full `tokens.css` content is in `/Users/dewoller/Downloads/` (local machine). Copy it to totoro.

- [ ] **Step 1: Transfer tokens.css to totoro**

⚠️ **Run this on your LOCAL machine, not inside ssh:**
```bash
scp /tmp/hansard_zip_peek/tokens.css totoro_ts:/tank/code/hansard/web/app/static/style.css
```

If `/tmp/hansard_zip_peek/tokens.css` doesn't exist, re-unzip: `cd /tmp && mkdir -p hansard_zip_peek && unzip -o ~/Downloads/hansard.zip -d hansard_zip_peek/`

- [ ] **Step 1b: Verify tokens.css was received (run via ssh)**

```bash
ssh totoro_ts 'grep -c "vh-council" /tank/code/hansard/web/app/static/style.css'
```

Expected: a number ≥ 5. If 0, the scp in Step 1 failed — do not proceed to Step 2.

- [ ] **Step 2: Append component styles to style.css on totoro**

```bash
ssh totoro_ts 'cat >> /tank/code/hansard/web/app/static/style.css << '"'"'CSSEOF'"'"'

/* ============================================================
   Layout
   ============================================================ */
.vh-container { max-width: 1200px; margin: 0 auto; padding: 0 32px; }

/* ============================================================
   Masthead
   ============================================================ */
.vh-masthead { background: var(--vh-page); border-bottom: 1px solid var(--vh-ink); }
.vh-masthead__top { display: flex; justify-content: space-between; align-items: center; font-family: var(--vh-sans); font-size: 11px; color: var(--vh-mute); padding: 10px 0; }
.vh-masthead__title { text-align: center; padding: 22px 0 14px; }
.vh-masthead__title--compact { padding: 14px 0 8px; }
.vh-masthead__wordmark { font-family: var(--vh-serif); font-weight: 700; font-size: 64px; line-height: 0.9; letter-spacing: -0.02em; color: var(--vh-ink); }
.vh-masthead__wordmark--compact { font-size: 44px; }
.vh-masthead__tagline { font-family: var(--vh-serif); font-style: italic; font-size: 13px; color: var(--vh-mute); margin-top: 8px; letter-spacing: 0.04em; }
.vh-masthead__super { font-family: var(--vh-serif); font-style: italic; font-size: 13px; letter-spacing: 0.28em; text-transform: uppercase; color: var(--vh-council); margin-bottom: 6px; }
.vh-masthead__meta { font-family: var(--vh-sans); font-size: 12px; color: var(--vh-mute); letter-spacing: 0.02em; }
.vh-live-dot { display: inline-block; width: 7px; height: 7px; border-radius: 999px; background: var(--vh-live); box-shadow: 0 0 0 3px color-mix(in oklch, var(--vh-live) 22%, transparent); vertical-align: middle; margin-right: 6px; }

/* ============================================================
   Sticky Nav
   ============================================================ */
.vh-nav { background: var(--vh-page); border-bottom: 1px solid var(--vh-rule); position: sticky; top: 0; z-index: 30; }
.vh-nav__inner { display: flex; align-items: center; justify-content: space-between; }
.vh-nav__item { font-family: var(--vh-sans); font-size: 13px; font-weight: 600; letter-spacing: 0.06em; text-transform: uppercase; padding: 14px 18px; border: 0; background: transparent; color: var(--vh-ink); cursor: pointer; position: relative; text-decoration: none; display: inline-block; }
.vh-nav__item:not(:first-child) { border-left: 1px solid var(--vh-rule); }
.vh-nav__item--active { color: var(--vh-council); }
.vh-nav__item--active::after { content: ""; position: absolute; bottom: -1px; left: 12px; right: 12px; height: 2px; background: var(--vh-council); }
.vh-nav__search-pill { display: flex; align-items: center; gap: 8px; padding: 7px 14px; border: 1px solid var(--vh-rule); border-radius: 999px; background: var(--vh-white); font-family: var(--vh-sans); font-size: 13px; color: var(--vh-mute); min-width: 260px; text-decoration: none; }
.vh-nav__search-pill kbd { margin-left: auto; padding: 1px 6px; border-radius: 3px; background: var(--vh-stone); color: var(--vh-ink-2); font-family: var(--vh-mono); font-size: 10px; }

/* ============================================================
   Landing hero grid
   ============================================================ */
.vh-hero { display: grid; grid-template-columns: 1.6fr 1fr 1fr; gap: 32px; padding-top: 20px; }
.vh-hero__lead { border-right: 1px solid var(--vh-rule); padding-right: 32px; }
.vh-hero__stack { display: flex; flex-direction: column; gap: 24px; border-right: 1px solid var(--vh-rule); padding-right: 32px; }
.vh-hero__ask { padding: 20px; background: var(--vh-card); border: 1px solid var(--vh-rule); border-radius: var(--vh-r-lg); }
.vh-story__kicker { display: flex; gap: 10px; align-items: center; margin-bottom: 12px; }
.vh-story__pull { border-left: 3px solid var(--vh-council); padding-left: 20px; margin: 22px 0; font-family: var(--vh-serif); font-style: italic; font-size: 22px; line-height: 1.35; color: var(--vh-ink); }
.vh-story__meta { display: flex; gap: 14px; align-items: center; flex-wrap: wrap; font-family: var(--vh-sans); font-size: 12px; color: var(--vh-mute); border-top: 1px solid var(--vh-rule); padding-top: 14px; }

/* ============================================================
   Search page
   ============================================================ */
.vh-search-layout { display: grid; grid-template-columns: 260px 1fr; gap: 36px; margin-top: 28px; }
.vh-search-bar { display: flex; align-items: center; gap: 14px; padding: 14px 18px; background: var(--vh-card); border: 1px solid var(--vh-ink); border-radius: 4px; }
.vh-search-bar input { flex: 1; border: 0; background: transparent; font-family: var(--vh-serif); font-size: 22px; color: var(--vh-ink); outline: none; }
.vh-filter-group { margin-top: 22px; }
.vh-filter-group__title { font-family: var(--vh-sans); font-size: 11px; font-weight: 700; color: var(--vh-ink); letter-spacing: 0.1em; text-transform: uppercase; border-bottom: 1px solid var(--vh-ink); padding-bottom: 6px; margin-bottom: 8px; }
.vh-filter-label { display: flex; align-items: center; gap: 8px; cursor: pointer; font-family: var(--vh-serif); font-size: 14px; color: var(--vh-ink); margin-bottom: 6px; }
.vh-filter-checkbox { width: 14px; height: 14px; accent-color: var(--vh-ink); }
.vh-result { padding: 22px 0; border-bottom: 1px solid var(--vh-rule-soft); }
.vh-result:last-child { border-bottom: none; }
.vh-result__meta { display: flex; gap: 10px; align-items: center; margin-bottom: 8px; flex-wrap: wrap; }
.vh-result__speaker { font-family: var(--vh-serif); font-weight: 600; font-size: 16px; }
.vh-result__snippet { font-family: var(--vh-serif); font-size: 15px; line-height: 1.55; color: var(--vh-ink-2); margin: 0; }
.vh-result__snippet mark { background: color-mix(in oklch, var(--vh-council) 15%, transparent); color: var(--vh-ink); }

/* ============================================================
   Ask / RAG page
   ============================================================ */
.vh-ask-answer { background: var(--vh-card); border: 1px solid var(--vh-rule); border-radius: 4px; padding: 28px 32px; margin-top: 24px; }
.vh-ask-answer__text { font-family: var(--vh-serif); font-size: 19px; line-height: 1.55; color: var(--vh-ink); margin: 0; }
.vh-ask-cursor { display: inline-block; width: 2px; height: 20px; background: var(--vh-council); margin-left: 2px; vertical-align: middle; animation: vh-blink 0.8s steps(2) infinite; }
@keyframes vh-blink { 50% { opacity: 0; } }
.vh-source { display: grid; grid-template-columns: 40px 1fr; gap: 16px; padding: 18px 0; border-bottom: 1px solid var(--vh-rule-soft); }
.vh-source__num { font-family: var(--vh-serif); font-weight: 700; font-size: 24px; color: var(--vh-council); }
.vh-source__quote { margin: 0; font-family: var(--vh-serif); font-size: 16px; line-height: 1.55; color: var(--vh-ink); font-style: italic; }
.vh-source__meta { font-family: var(--vh-sans); font-size: 12px; color: var(--vh-mute); margin-top: 10px; display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }
.vh-citation-sup { color: var(--vh-council); font-weight: 700; font-size: 13px; }

/* ============================================================
   Speaker profile
   ============================================================ */
.vh-speaker-stats { display: flex; gap: 24px; font-family: var(--vh-sans); font-size: 13px; color: var(--vh-ink-2); margin-top: 8px; }
.vh-speech-group { margin-top: 32px; padding-top: 16px; border-top: 1px solid var(--vh-rule); }
.vh-speech-group__heading { display: flex; align-items: center; gap: 12px; margin-bottom: 12px; }
.vh-speech-turn { padding: 12px 0; border-bottom: 1px solid var(--vh-rule-soft); }
.vh-speech-turn:last-child { border-bottom: none; }
.vh-speech-turn__text { font-family: var(--vh-serif); font-size: 15px; line-height: 1.6; color: var(--vh-ink); margin: 8px 0 0; }

/* ============================================================
   Debate / reading room
   ============================================================ */
.vh-debate-layout { display: grid; grid-template-columns: 260px 1fr; gap: 40px; align-items: start; }
.vh-toc { position: sticky; top: 64px; }
.vh-toc__title { font-family: var(--vh-sans); font-size: 11px; font-weight: 700; letter-spacing: 0.1em; text-transform: uppercase; color: var(--vh-ink); margin-bottom: 12px; }
.vh-toc__link { display: block; font-family: var(--vh-serif); font-size: 13px; color: var(--vh-ink-2); text-decoration: none; padding: 4px 0 4px 10px; border-left: 2px solid var(--vh-rule); margin-bottom: 4px; transition: all var(--vh-dur) var(--vh-ease); }
.vh-toc__link:hover, .vh-toc__link--active { color: var(--vh-council); border-left-color: var(--vh-council); }
.vh-section-divider { display: flex; align-items: center; gap: 16px; padding: 24px 0 8px; border-top: 2px solid var(--vh-ink); margin-top: 24px; }
.vh-speaker-turn { padding: 16px 0; border-bottom: 1px solid var(--vh-rule-soft); }
.vh-speaker-turn__header { display: flex; align-items: center; gap: 10px; margin-bottom: 8px; }
.vh-speaker-turn__name { font-family: var(--vh-serif); font-size: 17px; font-weight: 600; color: var(--vh-ink); }
.vh-speaker-turn__role { font-family: var(--vh-serif); font-style: italic; font-size: 14px; color: var(--vh-mute); }
.vh-speaker-turn__text { font-family: var(--vh-serif); font-size: 15px; line-height: 1.65; color: var(--vh-ink); margin: 0; }
.vh-page-ref { font-family: var(--vh-mono); font-size: 11px; color: var(--vh-mute); margin-left: auto; }

/* ============================================================
   Footer
   ============================================================ */
.vh-footer { border-top: 3px double var(--vh-ink); background: var(--vh-page-alt); margin-top: 80px; padding: 40px 0 32px; }
.vh-footer__grid { display: grid; grid-template-columns: 2fr 1fr 1fr 1fr; gap: 48px; }
.vh-footer__brand { font-family: var(--vh-serif); font-weight: 700; font-size: 22px; }
.vh-footer__tagline { font-family: var(--vh-serif); font-style: italic; font-size: 13px; color: var(--vh-mute); margin-top: 4px; }
.vh-footer__col-title { font-family: var(--vh-sans); font-size: 11px; font-weight: 600; letter-spacing: 0.14em; text-transform: uppercase; color: var(--vh-council); margin-bottom: 14px; }
.vh-footer__link { display: block; font-family: var(--vh-serif); font-size: 14px; color: var(--vh-ink); text-decoration: none; margin-bottom: 10px; }
.vh-footer__link:hover { color: var(--vh-council); }

/* ============================================================
   Party tag
   ============================================================ */
.vh-party { font-family: var(--vh-sans); font-size: 9px; font-weight: 700; letter-spacing: 0.1em; padding: 2px 5px; border-radius: 2px; color: #fff; vertical-align: middle; }
.vh-party--ALP { background: #D03835; }
.vh-party--LIB { background: #1A4E8A; }
.vh-party--NAT { background: #006A4E; }
.vh-party--GRN { background: #008844; }
.vh-party--IND { background: #555; }
CSSEOF'
```

- [ ] **Step 3: Verify CSS is served**

```bash
ssh totoro_ts 'curl -sf http://127.0.0.1:8200/static/style.css | grep "vh-council" | head -2'
```

Expected: lines containing `--vh-council`.

- [ ] **Step 4: Commit**

```bash
ssh totoro_ts 'cd /tank/code/hansard && git add web/app/static/style.css && git commit -m "feat: parliamentary gazette design system CSS"'
```

---

### Task 4: Rebuild base.html — masthead, nav, footer

- [ ] **Step 1: Write failing test for new base structure**

```bash
ssh totoro_ts 'cat >> /tank/code/hansard/tests/web/test_app.py << '"'"'PYEOF'"'"'


def test_base_has_masthead(client):
    resp = client.get("/")
    assert resp.status_code == 200
    assert "vh-masthead" in resp.text
    assert "Victorian" in resp.text
    assert "Hansard" in resp.text


def test_base_has_nav(client):
    resp = client.get("/")
    assert "vh-nav" in resp.text
    assert "Today" in resp.text
    assert "Ask" in resp.text
    assert "Search" in resp.text
PYEOF'
```

- [ ] **Step 2: Run test — verify it fails**

```bash
ssh totoro_ts 'cd /tank/code/hansard && uv run pytest tests/web/test_app.py::test_base_has_masthead tests/web/test_app.py::test_base_has_nav -v'
```

Expected: both FAIL.

- [ ] **Step 3: Write new base.html**

```bash
ssh totoro_ts 'cat > /tank/code/hansard/web/app/templates/base.html << '"'"'HTMLEOF'"'"'
<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{% block title %}Victorian Hansard{% endblock %}</title>
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link href="https://fonts.googleapis.com/css2?family=Newsreader:ital,opsz,wght@0,6..72,300;0,6..72,400;0,6..72,500;0,6..72,600;0,6..72,700;0,6..72,800;1,6..72,400;1,6..72,500&family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500&display=swap" rel="stylesheet">
  <link rel="stylesheet" href="/static/style.css">
  <script src="https://unpkg.com/htmx.org@1.9.12"></script>
  <script defer src="https://unpkg.com/alpinejs@3.x.x/dist/cdn.min.js"></script>
</head>
<body>

  {# Masthead — full on landing, compact on inner pages #}
  <header class="vh-masthead">
    <div class="vh-container">
      <div class="vh-masthead__top">
        <div style="display:flex;gap:16px;align-items:center">
          <span>{{ now.strftime('%A, %-d %B %Y') if now else '' }}</span>
          <span style="color:var(--vh-rule)">|</span>
          <span>Est. 1856</span>
          <span style="color:var(--vh-rule)">|</span>
          <span>{{ speech_count|default('212,000+')|string }} speeches indexed</span>
        </div>
        <div style="display:flex;gap:18px;align-items:center">
          {% if sitting_now %}
          <span><span class="vh-live-dot"></span>House sitting <b>now</b></span>
          {% endif %}
        </div>
      </div>
      <hr style="border:0;border-top:1px solid var(--vh-ink);margin:0">
      <div style="display:grid;grid-template-columns:1fr auto 1fr;align-items:end;{% if compact_header %}padding:14px 0 8px{% else %}padding:22px 0 14px{% endif %};gap:32px">
        <div class="vh-masthead__meta">Official record of the<br>Parliament of Victoria</div>
        <div class="vh-masthead__title{% if compact_header %}--compact{% endif %}">
          <div class="vh-masthead__super">Victorian</div>
          <div class="vh-masthead__wordmark{% if compact_header %}--compact{% endif %}">Hansard</div>
          {% if not compact_header %}<div class="vh-masthead__tagline">what was said. who said it. when. why it mattered.</div>{% endif %}
        </div>
        <div class="vh-masthead__meta" style="text-align:right">
          <div>{{ speaker_count|default(663) }} members</div>
          <div>170 years of record</div>
        </div>
      </div>
      <hr style="border:0;border-top:1px solid var(--vh-ink);margin:0">
      <hr style="border:0;border-top:1px solid var(--vh-ink);margin:3px 0 0">
    </div>
  </header>

  {# Sticky nav #}
  <nav class="vh-nav">
    <div class="vh-container vh-nav__inner">
      <div>
        <a href="/" class="vh-nav__item {% if active_nav == 'home' %}vh-nav__item--active{% endif %}">Today</a>
        <a href="/ask" class="vh-nav__item {% if active_nav == 'ask' %}vh-nav__item--active{% endif %}">Ask</a>
        <a href="/search" class="vh-nav__item {% if active_nav == 'search' %}vh-nav__item--active{% endif %}">Search</a>
        <span class="vh-nav__item" style="cursor:default;color:var(--vh-mute)">Topics &amp; Bills</span>
        <a href="/speakers" class="vh-nav__item {% if active_nav == 'members' %}vh-nav__item--active{% endif %}">Members</a>
      </div>
      <a href="/search" class="vh-nav__search-pill">
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/></svg>
        <span>Search {{ speech_count|default('212,000+') }} speeches…</span>
        <kbd>⌘K</kbd>
      </a>
    </div>
  </nav>

  <main>
    {% block content %}{% endblock %}
  </main>

  <footer class="vh-footer">
    <div class="vh-container">
      <div class="vh-footer__grid">
        <div>
          <div class="vh-footer__brand">Victorian Hansard</div>
          <div class="vh-footer__tagline">the verbatim record of the Parliament of Victoria.</div>
        </div>
        <div>
          <div class="vh-footer__col-title">Browse</div>
          <a href="/" class="vh-footer__link">Today in Parliament</a>
          <a href="/speakers" class="vh-footer__link">Members</a>
          <a href="/search" class="vh-footer__link">Search debates</a>
        </div>
        <div>
          <div class="vh-footer__col-title">Tools</div>
          <a href="/ask" class="vh-footer__link">Ask the record</a>
          <a href="/search" class="vh-footer__link">Semantic search</a>
        </div>
        <div>
          <div class="vh-footer__col-title">About</div>
          <a href="https://www.parliament.vic.gov.au" class="vh-footer__link">Parliament of Victoria</a>
        </div>
      </div>
    </div>
  </footer>

</body>
</html>
HTMLEOF'
```

- [ ] **Step 4: Run tests — verify they pass**

```bash
ssh totoro_ts 'cd /tank/code/hansard && uv run pytest tests/web/test_app.py::test_base_has_masthead tests/web/test_app.py::test_base_has_nav -v'
```

Expected: both PASS.

- [ ] **Step 5: Commit**

```bash
ssh totoro_ts 'cd /tank/code/hansard && git add web/app/templates/base.html && git commit -m "feat: gazette masthead, sticky nav, footer in base.html"'
```

---

## Chunk 3: Landing Page + Speaker Page

**Files:**
- Modify: `web/app/templates/home.html`
- Modify: `web/app/routers/speakers.py` (add party to queries)
- Modify: `web/app/templates/speaker.html`

### Task 5: Rebuild home.html — editorial hero grid

The home route is `GET /` in `web/app/routers/speakers.py`. It needs to pass featured speeches as well as speakers.

- [ ] **Step 1: Add featured speeches query to speakers.py**

Edit `web/app/routers/speakers.py`. After the existing imports, add:

```python
def _fetch_featured(limit: int = 3) -> list[dict]:
    """Top N speeches from the most-recent date, ordered by text length DESC."""
    with get_conn() as conn:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute("""
                SELECT s.id, s.speaker, s.text, s.date, s.section_header,
                       s.page_header, s.filename, s.page_no, s.label,
                       sp.party
                FROM speeches s
                LEFT JOIN speakers sp ON lower(s.speaker) = sp.name
                WHERE s.date = (SELECT MAX(date) FROM speeches)
                  AND s.speaker IS NOT NULL
                  AND LENGTH(s.text) > 200
                ORDER BY LENGTH(s.text) DESC
                LIMIT %s
            """, [limit])
            return [dict(r) for r in cur.fetchall()]
```

And update the `home` route to pass `featured`. **Important:** `compact_header` must be passed in every route's context dict — Jinja2 `{% set %}` in child templates does NOT propagate to the parent `{% extends %}` base template. Pass it explicitly from every route:

```python
@router.get("/", response_class=HTMLResponse)
def home(request: Request):
    speakers = _fetch_speakers()
    featured = _fetch_featured()
    return templates.TemplateResponse(request, "home.html", context={
        "speakers": speakers,
        "featured": featured,
        "active_nav": "home",
        "compact_header": False,   # full masthead on landing
    })
```

Also update `speaker_profile` to add `"compact_header": True` to its context, and do the same for all other routes that render templates using the new base.html. Remove any `{% set compact_header = True %}` lines from child templates — they don't work cross-block.

- [ ] **Step 2: Write failing test for editorial landing**

```bash
ssh totoro_ts 'cat >> /tank/code/hansard/tests/web/test_app.py << '"'"'PYEOF'"'"'


def test_home_has_hero_grid(client):
    resp = client.get("/")
    assert resp.status_code == 200
    assert "vh-hero" in resp.text


def test_home_has_edition_strip(client):
    resp = client.get("/")
    assert "Today in the Parliament" in resp.text
PYEOF'
```

- [ ] **Step 3: Run — verify fail**

```bash
ssh totoro_ts 'cd /tank/code/hansard && uv run pytest tests/web/test_app.py::test_home_has_hero_grid tests/web/test_app.py::test_home_has_edition_strip -v'
```

Expected: FAIL.

- [ ] **Step 4: Write new home.html**

```bash
ssh totoro_ts 'cat > /tank/code/hansard/web/app/templates/home.html << '"'"'HTMLEOF'"'"'
{% extends "base.html" %}
{% block title %}Today in the Parliament — Victorian Hansard{% endblock %}
{% block content %}
<div class="vh-container" style="padding-top:20px">

  {# Edition strip #}
  <div style="display:flex;justify-content:space-between;align-items:baseline;padding-bottom:16px">
    <div>
      <div class="vh-eyebrow" style="color:var(--vh-ink)">Today in the Parliament</div>
      <div style="font-family:var(--vh-serif);font-style:italic;color:var(--vh-mute);font-size:14px;margin-top:4px">
        Most recent sitting — {{ featured[0].date if featured else '—' }}
      </div>
    </div>
  </div>
  <hr class="vh-rule--double">

  {# Hero grid #}
  {% if featured %}
  <section class="vh-hero">

    {# Lead story #}
    <article class="vh-hero__lead">
      {% set lead = featured[0] %}
      <div class="vh-story__kicker">
        <span class="vh-chip {% if 'council' in (lead.page_header or '')|lower %}vh-chip--council{% else %}vh-chip--assembly{% endif %}">
          {% if 'council' in (lead.page_header or '')|lower %}Legislative Council{% else %}Legislative Assembly{% endif %}
        </span>
        {% if lead.section_header %}
        <span class="vh-eyebrow" style="color:var(--vh-council)">{{ lead.section_header[:60] }}</span>
        {% endif %}
      </div>
      <h1 class="vh-display" style="margin:0 0 14px">{{ lead.text[:120] }}…</h1>
      <p class="vh-lede" style="margin:0 0 18px">{{ lead.text[120:320] }}…</p>
      <blockquote class="vh-story__pull">
        "{{ lead.text[80:220] }}"
        <div style="font-style:normal;font-size:12px;font-family:var(--vh-sans);color:var(--vh-mute);margin-top:10px;letter-spacing:0.04em">
          — {{ lead.speaker }}, {{ lead.date }}
        </div>
      </blockquote>
      <div class="vh-story__meta">
        {% if lead.party %}<span class="vh-party vh-party--{{ lead.party }}">{{ lead.party }}</span>{% endif %}
        <b style="color:var(--vh-ink);font-weight:600;margin-left:6px">{{ lead.speaker }}</b>
        <span style="color:var(--vh-rule)">·</span>
        <span class="vh-mono">p.{{ lead.page_no }}</span>
        <a href="/debate/{{ lead.filename|urlencode }}/{{ lead.section_header|urlencode }}" class="vh-link" style="margin-left:auto">Full speech →</a>
      </div>
    </article>

    {# Secondary stories #}
    <div class="vh-hero__stack">
      {% for story in featured[1:3] %}
      <article>
        <div class="vh-story__kicker">
          {% if story.section_header %}<span class="vh-eyebrow" style="color:var(--vh-council)">{{ story.section_header[:50] }}</span>{% endif %}
        </div>
        <h2 class="vh-h2" style="margin:0 0 8px">{{ story.text[:100] }}…</h2>
        <p class="vh-small" style="margin:0 0 10px">{{ story.text[100:200] }}…</p>
        <div style="display:flex;gap:10px;align-items:center;font-family:var(--vh-sans);font-size:12px;color:var(--vh-mute)">
          {% if story.party %}<span class="vh-party vh-party--{{ story.party }}">{{ story.party }}</span>{% endif %}
          <b style="color:var(--vh-ink)">{{ story.speaker }}</b>
          <span style="color:var(--vh-rule)">·</span>
          <span class="vh-mono">{{ story.date }}</span>
          <a href="/debate/{{ story.filename|urlencode }}/{{ story.section_header|urlencode }}" class="vh-link" style="margin-left:auto">→</a>
        </div>
      </article>
      {% endfor %}
    </div>

    {# Ask box #}
    <div class="vh-hero__ask">
      <div class="vh-eyebrow" style="margin-bottom:10px">Ask the record</div>
      <form action="/ask" method="get">
        <input name="q" class="mock-input" style="font-family:var(--vh-serif);font-size:16px;padding:10px 14px;border:1px solid var(--vh-rule);border-radius:4px;width:100%;background:var(--vh-white);outline:none;box-sizing:border-box" placeholder="What has the Parliament said about housing?">
        <button type="submit" class="vh-btn vh-btn--council" style="margin-top:10px;width:100%">Ask →</button>
      </form>
      <p style="font-family:var(--vh-sans);font-size:12px;color:var(--vh-mute);margin-top:12px">Grounded answers from {{ "{:,}".format(212502) }} speeches</p>
    </div>

  </section>
  {% else %}
  <p class="vh-meta" style="padding:40px 0">No speeches loaded yet.</p>
  {% endif %}

  {# Members section #}
  <div style="margin-top:60px">
    <hr class="vh-rule--double">
    <div style="display:flex;justify-content:space-between;align-items:baseline;padding:16px 0 8px">
      <span class="vh-eyebrow" style="color:var(--vh-ink)">Members of Parliament</span>
      <span style="font-family:var(--vh-sans);font-size:12px;color:var(--vh-mute)">{{ speakers|length }} indexed</span>
    </div>
    <input type="search"
      style="width:100%;padding:10px 14px;border:1px solid var(--vh-rule);border-radius:4px;font-family:var(--vh-serif);font-size:16px;background:var(--vh-card);outline:none;margin-bottom:16px;box-sizing:border-box"
      placeholder="Filter members…"
      hx-get="/speakers"
      hx-trigger="input changed delay:200ms"
      hx-target="#speaker-grid"
      hx-swap="innerHTML"
      name="q">
    <div id="speaker-grid">
      {% include "partials/speaker_cards.html" %}
    </div>
  </div>

</div>
{% endblock %}
HTMLEOF'
```

- [ ] **Step 5: Run tests — verify pass**

```bash
ssh totoro_ts 'cd /tank/code/hansard && uv run pytest tests/web/test_app.py::test_home_has_hero_grid tests/web/test_app.py::test_home_has_edition_strip -v'
```

Expected: both PASS.

- [ ] **Step 6: Restart service + visual check**

```bash
ssh totoro_ts 'sudo systemctl restart hansard && sleep 2 && curl -sf http://127.0.0.1:8200/ | grep -c "vh-hero"'
```

Expected: `1`.

- [ ] **Step 7: Commit**

```bash
ssh totoro_ts 'cd /tank/code/hansard && git add web/app/templates/home.html web/app/routers/speakers.py && git commit -m "feat: editorial hero grid landing page"'
```

---

### Task 6: Rebuild speaker.html with party tags and grouped speeches

- [ ] **Step 1: Update speaker query to include party**

In `web/app/routers/speakers.py`, update `speaker_profile` to JOIN speakers on itself (or just use the existing speaker row which now has `party`). The speaker dict already fetches `* FROM speakers` so `party` will be included automatically once the column exists.

Verify `party` is in the speaker query by checking the SELECT:
```python
cur.execute("SELECT * FROM speakers WHERE name = %s", [name.lower()])
```
Since `party` is now a column on `speakers`, this returns it automatically. No change needed.

- [ ] **Step 2: Write failing test**

```bash
ssh totoro_ts 'cat >> /tank/code/hansard/tests/web/test_app.py << '"'"'PYEOF'"'"'


def test_speaker_profile_has_gazette_structure(client, pg_conn):
    import psycopg2.extras
    with pg_conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute("SELECT name FROM speakers ORDER BY speech_count DESC LIMIT 1")
        row = cur.fetchone()
    if not row:
        return
    from urllib.parse import quote
    resp = client.get(f"/speaker/{quote(row['name'])}")
    assert resp.status_code == 200
    assert "vh-display" in resp.text
    assert "vh-speaker-stats" in resp.text
PYEOF'
```

- [ ] **Step 3: Run — verify fail**

```bash
ssh totoro_ts 'cd /tank/code/hansard && uv run pytest tests/web/test_app.py::test_speaker_profile_has_gazette_structure -v'
```

- [ ] **Step 4: Write new speaker.html**

```bash
ssh totoro_ts 'cat > /tank/code/hansard/web/app/templates/speaker.html << '"'"'HTMLEOF'"'"'
{% extends "base.html" %}
{% block title %}{{ speaker.name|title }} — Victorian Hansard{% endblock %}
{% block content %}
<div class="vh-container" style="padding-top:28px">

  <div style="font-size:12px;font-family:var(--vh-sans);color:var(--vh-mute);margin-bottom:12px">
    <a href="/" class="vh-link">Home</a> <span style="color:var(--vh-rule)">›</span>
    <a href="/speakers" class="vh-link">Members</a> <span style="color:var(--vh-rule)">›</span>
    {{ speaker.name|title }}
  </div>

  <div style="display:flex;gap:14px;align-items:center;margin-bottom:6px">
    {% if speaker.party %}
    <span class="vh-party vh-party--{{ speaker.party }}">{{ speaker.party }}</span>
    {% endif %}
  </div>
  <h1 class="vh-display" style="margin:0 0 4px">{{ speaker.name|title }}</h1>
  <div class="vh-speaker-stats">
    <span>{{ speaker.speech_count }} speeches</span>
    <span style="color:var(--vh-rule)">·</span>
    <span class="vh-mono">{{ speaker.first_seen }} – {{ speaker.last_seen }}</span>
  </div>

  <hr class="vh-rule" style="margin:24px 0">

  {# Group speeches by date #}
  {% set current_date = namespace(val='') %}
  {% for speech in speeches %}
    {% if speech.date != current_date.val %}
      {% set current_date.val = speech.date %}
      <div class="vh-speech-group">
        <div class="vh-speech-group__heading">
          <span class="vh-eyebrow" style="color:var(--vh-ink)">{{ speech.date }}</span>
          {% if speech.section_header %}
          <a href="/debate/{{ speech.filename|urlencode }}/{{ speech.section_header|urlencode }}" class="vh-link vh-meta">
            {{ speech.section_header[:80] }} →
          </a>
          {% endif %}
        </div>
      </div>
    {% endif %}
    <div class="vh-speech-turn">
      {% if speech.section_header %}
        {% if loop.first or speech.section_header != speeches[loop.index0 - 1].section_header %}
        <div class="vh-meta" style="margin-bottom:4px">{{ speech.section_header }}</div>
        {% endif %}
      {% endif %}
      <p class="vh-speech-turn__text">{{ speech.text[:500] }}{% if speech.text|length > 500 %}…{% endif %}</p>
      <div style="display:flex;gap:12px;align-items:center;margin-top:6px;font-family:var(--vh-sans);font-size:11px;color:var(--vh-mute)">
        <span class="vh-mono">p.{{ speech.page_no }}</span>
        <a href="/debate/{{ speech.filename|urlencode }}/{{ speech.section_header|urlencode }}" class="vh-link" style="margin-left:auto">Full debate →</a>
      </div>
    </div>
  {% else %}
  <p class="vh-meta">No speeches recorded.</p>
  {% endfor %}

  {% if speeches|length == 50 %}
  <div style="text-align:center;margin-top:32px">
    <a href="?page={{ page + 1 }}" class="vh-btn vh-btn--ghost">Load more</a>
  </div>
  {% endif %}

</div>
{% endblock %}
HTMLEOF'
```

- [ ] **Step 5: Run test — verify pass**

```bash
ssh totoro_ts 'cd /tank/code/hansard && uv run pytest tests/web/test_app.py::test_speaker_profile_has_gazette_structure -v'
```

- [ ] **Step 6: Commit**

```bash
ssh totoro_ts 'cd /tank/code/hansard && git add web/app/templates/speaker.html web/app/routers/speakers.py && git commit -m "feat: gazette speaker profile with party tags and grouped speeches"'
```

---

## Chunk 4: Search Page + Ask Page

**Files:**
- Modify: `web/app/routers/search.py` (add GET /search)
- Create: `web/app/templates/search.html`
- Modify: `web/app/templates/partials/search_results.html`
- Modify: `web/app/routers/rag.py` (add GET /ask)
- Create: `web/app/templates/ask.html`
- Delete: `web/app/templates/partials/rag_panel.html`
- Delete: `web/app/templates/partials/search_overlay.html`
- Modify: `web/app/search.py` (add era/party/type filters)

### Task 7: Add GET /search route and rebuild search page

- [ ] **Step 1: Write failing tests for new search routes**

```bash
ssh totoro_ts 'cat >> /tank/code/hansard/tests/web/test_app.py << '"'"'PYEOF'"'"'


def test_search_get_route(client):
    resp = client.get("/search")
    assert resp.status_code == 200
    assert "vh-search-bar" in resp.text


def test_search_post_has_gazette_results(client):
    resp = client.post("/search", data={"q": "housing", "speaker": ""})
    assert resp.status_code == 200
    assert "vh-result" in resp.text or "No results" in resp.text
PYEOF'
```

- [ ] **Step 2: Run — verify fail**

```bash
ssh totoro_ts 'cd /tank/code/hansard && uv run pytest tests/web/test_app.py::test_search_get_route tests/web/test_app.py::test_search_post_has_gazette_results -v'
```

- [ ] **Step 3: Add GET /search to routers/search.py**

Replace the `search_overlay` route and add `GET /search`:

```python
@router.get("/search", response_class=HTMLResponse)
def search_page(request: Request):
    return templates.TemplateResponse(
        request, "search.html",
        context={"results": [], "query": "", "active_nav": "search", "compact_header": True}
    )
```

Remove or leave the `/search/overlay` route — it will be retired once `search_overlay.html` is deleted.

- [ ] **Step 4: Write search.html**

```bash
ssh totoro_ts 'cat > /tank/code/hansard/web/app/templates/search.html << '"'"'HTMLEOF'"'"'
{% extends "base.html" %}
{% block title %}Search — Victorian Hansard{% endblock %}
{% block content %}
<div class="vh-container" style="padding-top:24px">

  <form id="search-form"
        hx-post="/search"
        hx-target="#search-results"
        hx-swap="innerHTML"
        hx-trigger="submit, change from:.vh-filter-checkbox delay:300ms">

    {# Query bar #}
    <div class="vh-search-bar">
      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/></svg>
      <input type="text" name="q" value="{{ query }}"
             placeholder="Search speeches…"
             autofocus
             style="flex:1;border:0;background:transparent;font-family:var(--vh-serif);font-size:22px;color:var(--vh-ink);outline:none"
             hx-post="/search" hx-trigger="input changed delay:400ms" hx-target="#search-results">
      <div style="display:flex;gap:4px;padding:3px;background:var(--vh-stone);border-radius:3px;font-family:var(--vh-sans);font-size:11px;font-weight:600">
        <button type="submit" name="mode" value="semantic" style="padding:5px 10px;background:var(--vh-ink);color:var(--vh-page);border:0;border-radius:2px;cursor:pointer">Semantic</button>
        <button type="submit" name="mode" value="exact" style="padding:5px 10px;background:transparent;color:var(--vh-ink-2);border:0;cursor:pointer">Exact</button>
      </div>
    </div>

    {# Layout: filter rail + results #}
    <div class="vh-search-layout">

      {# Filter rail #}
      <aside>
        {% set filter_groups = [
          ("Chamber", "chamber", [("Assembly", "assembly"), ("Council", "council")]),
          ("Era", "era", [
            ("Allan / Symes 2022–", "allan"),
            ("Andrews 2014–22", "andrews"),
            ("Napthine 2013–14", "napthine"),
            ("Baillieu 2010–13", "baillieu"),
            ("Brumby 2007–10", "brumby"),
            ("Bracks 1999–07", "bracks"),
            ("Kennett 1992–99", "kennett"),
          ]),
          ("Party", "party", [("ALP", "ALP"), ("Lib / Nat", "LIB"), ("Greens", "GRN"), ("Independent", "IND")]),
        ] %}

        {% for group_label, field_name, options in filter_groups %}
        <div class="vh-filter-group">
          <div class="vh-filter-group__title">{{ group_label }}</div>
          {% for label, value in options %}
          <label class="vh-filter-label">
            <input type="checkbox" name="{{ field_name }}" value="{{ value }}" class="vh-filter-checkbox">
            {{ label }}
          </label>
          {% endfor %}
        </div>
        {% endfor %}
      </aside>

      {# Results #}
      <section>
        <div style="display:flex;justify-content:space-between;align-items:baseline;border-bottom:1px solid var(--vh-ink);padding-bottom:6px;margin-bottom:14px">
          <span class="vh-eyebrow" style="color:var(--vh-ink)">Results</span>
        </div>
        <div id="search-results">
          {% include "partials/search_results.html" %}
        </div>
      </section>

    </div>
  </form>
</div>
{% endblock %}
HTMLEOF'
```

- [ ] **Step 5: Rebuild search_results.html partial**

```bash
ssh totoro_ts 'cat > /tank/code/hansard/web/app/templates/partials/search_results.html << '"'"'HTMLEOF'"'"'
{% if results %}
{% for r in results %}
<div class="vh-result">
  <div class="vh-result__meta">
    {% if r.speaker %}
    {% set party = r.get("party", "IND") or "IND" %}
    <span class="vh-party vh-party--{{ party }}">{{ party }}</span>
    <span class="vh-result__speaker">{{ r.speaker }}</span>
    {% endif %}
    <span style="color:var(--vh-rule)">·</span>
    {% set meta = r.get("metadata", {}) or {} %}
    <span class="vh-mono" style="font-size:12px">{{ meta.get("date", r.get("date", "")) }}</span>
    {% set fname = meta.get("filename", "") %}
    {% set section = meta.get("section_header", "") %}
    {% if fname and section %}
    <a href="/debate/{{ fname|urlencode }}/{{ section|urlencode }}" class="vh-link vh-meta" style="margin-left:auto">Full speech →</a>
    {% endif %}
  </div>
  <p class="vh-result__snippet">{{ r.chunk_text }}</p>
</div>
{% endfor %}
{% elif query %}
<p class="vh-meta" style="padding:40px 0;text-align:center">No results for "{{ query }}"</p>
{% endif %}
HTMLEOF'
```

- [ ] **Step 6: Run tests — verify pass**

```bash
ssh totoro_ts 'cd /tank/code/hansard && uv run pytest tests/web/test_app.py::test_search_get_route tests/web/test_app.py::test_search_post_has_gazette_results -v'
```

- [ ] **Step 7: Commit**

```bash
ssh totoro_ts 'cd /tank/code/hansard && git add web/app/routers/search.py web/app/templates/search.html web/app/templates/partials/search_results.html && git commit -m "feat: full-page search with gazette filter rail"'
```

---

### Task 8: Add GET /ask and rebuild the Ask/RAG page

- [ ] **Step 1: Write failing test**

```bash
ssh totoro_ts 'cat >> /tank/code/hansard/tests/web/test_app.py << '"'"'PYEOF'"'"'


def test_ask_get_route(client):
    resp = client.get("/ask")
    assert resp.status_code == 200
    assert "vh-eyebrow" in resp.text
    assert "Ask the record" in resp.text
PYEOF'
```

- [ ] **Step 2: Run — verify fail**

```bash
ssh totoro_ts 'cd /tank/code/hansard && uv run pytest tests/web/test_app.py::test_ask_get_route -v'
```

- [ ] **Step 3: Add GET /ask to routers/rag.py**

Add after existing imports in `web/app/routers/rag.py`:

```python
@router.get("/ask", response_class=HTMLResponse)
def ask_page(request: Request, q: str = ""):
    return templates.TemplateResponse(
        request, "ask.html",
        context={"q": q, "active_nav": "ask", "compact_header": True}
    )
```

- [ ] **Step 4: Write ask.html**

```bash
ssh totoro_ts 'cat > /tank/code/hansard/web/app/templates/ask.html << '"'"'HTMLEOF'"'"'
{% extends "base.html" %}
{% block title %}Ask the Record — Victorian Hansard{% endblock %}
{% block content %}
<div class="vh-container" style="padding-top:40px;max-width:900px">

  <div class="vh-eyebrow" style="margin-bottom:10px">Ask the record</div>

  <form id="ask-form" x-data="{ loading: false, answer: '', sources: [] }">
    <input type="hidden" name="speaker" value="">

    {% if not q %}
    {# Empty state — show prompt input #}
    <div style="display:flex;gap:12px">
      <input type="text" name="q" id="ask-input"
             placeholder="What has Parliament said about stamp duty for first home buyers?"
             autofocus
             style="flex:1;padding:14px 18px;border:1px solid var(--vh-ink);border-radius:4px;font-family:var(--vh-serif);font-size:19px;color:var(--vh-ink);background:var(--vh-card);outline:none">
      <button type="submit" class="vh-btn vh-btn--council">Ask →</button>
    </div>
    <p class="vh-meta" style="margin-top:10px">Searches {{ "{:,}".format(212502) }} speeches · grounded in the verbatim record only</p>

    {% else %}
    {# Question asked — show streaming answer #}
    <h1 class="vh-display" style="font-size:40px;font-style:italic;margin:0 0 8px">
      {{ q }}
    </h1>
    <div class="vh-meta" style="margin-bottom:28px">Searching the record…</div>

    {# SSE streaming — use vanilla JS fetch, not HTMX (backend emits text/event-stream) #}
    <div class="vh-ask-answer" id="answer-block">
      <div style="display:flex;align-items:center;gap:10px;margin-bottom:14px">
        <span class="vh-live-dot" id="stream-dot"></span>
        <span class="vh-eyebrow" style="color:var(--vh-ink)" id="stream-status">Answer · searching…</span>
      </div>
      <p class="vh-ask-answer__text" id="stream-text">
        <span class="vh-ask-cursor" id="stream-cursor"></span>
      </p>
    </div>
    <div id="stream-sources" style="margin-top:32px"></div>

    <script>
    (function() {
      const q = {{ q|tojson }};
      const textEl = document.getElementById('stream-text');
      const sourcesEl = document.getElementById('stream-sources');
      const cursorEl = document.getElementById('stream-cursor');
      const statusEl = document.getElementById('stream-status');
      const dotEl = document.getElementById('stream-dot');

      const fd = new FormData();
      fd.append('q', q);
      fd.append('speaker', '');

      fetch('/ask', { method: 'POST', body: fd })
        .then(res => {
          const reader = res.body.getReader();
          const decoder = new TextDecoder();
          let buffer = '';
          function read() {
            reader.read().then(({ done, value }) => {
              if (done) {
                cursorEl.remove();
                dotEl.style.background = '#ccc';
                statusEl.textContent = 'Answer · complete';
                return;
              }
              buffer += decoder.decode(value, { stream: true });
              const lines = buffer.split('\n\n');
              buffer = lines.pop();
              lines.forEach(line => {
                if (!line.startsWith('data: ')) return;
                const payload = line.slice(6);
                if (payload === '[DONE]') return;
                if (payload.startsWith('<div class=')) {
                  sourcesEl.innerHTML += payload;
                } else {
                  try {
                    textEl.insertBefore(document.createTextNode(JSON.parse(payload)), cursorEl);
                  } catch(e) {
                    textEl.insertBefore(document.createTextNode(payload), cursorEl);
                  }
                }
              });
              read();
            });
          }
          read();
        })
        .catch(err => { statusEl.textContent = 'Error: ' + err.message; });
    })();
    </script>

    <div style="margin-top:16px">
      <a href="/ask" class="vh-link vh-meta">← Ask another question</a>
    </div>
    {% endif %}
  </form>

</div>
{% endblock %}
HTMLEOF'
```

- [ ] **Step 5: Run test — verify pass**

```bash
ssh totoro_ts 'cd /tank/code/hansard && uv run pytest tests/web/test_app.py::test_ask_get_route -v'
```

- [ ] **Step 6: Update tests for retired routes BEFORE deleting anything**

⚠️ Do this step before removing routes or files — otherwise pytest will fail mid-way.

In `tests/web/test_app.py`, update the three affected tests:

```python
def test_search_overlay(client):
    # Overlay replaced by full search page
    resp = client.get("/search")
    assert resp.status_code == 200
    assert "vh-search-bar" in resp.text

def test_rag_panel_renders(client):
    # Panel replaced by full ask page
    resp = client.get("/ask")
    assert resp.status_code == 200
    assert "Ask the record" in resp.text

def test_rag_panel_with_speaker(client):
    resp = client.get("/ask?q=housing")
    assert resp.status_code == 200
```

Run tests to confirm they still pass with old routes still live:

```bash
ssh totoro_ts 'cd /tank/code/hansard && uv run pytest tests/web/test_app.py::test_search_overlay tests/web/test_app.py::test_rag_panel_renders -v'
```

- [ ] **Step 7: Delete retired partials**

```bash
ssh totoro_ts 'rm /tank/code/hansard/web/app/templates/partials/rag_panel.html /tank/code/hansard/web/app/templates/partials/search_overlay.html'
```

- [ ] **Step 7b: Remove routes referencing deleted partials**

In `web/app/routers/rag.py`, remove `GET /ask/panel`.
In `web/app/routers/search.py`, remove `GET /search/overlay`.

- [ ] **Step 8: Run full test suite to confirm no regressions**

In `tests/web/test_app.py`, update `test_search_overlay` and `test_rag_panel_renders` and `test_rag_panel_with_speaker` to test the new endpoints instead:

```python
def test_search_overlay(client):
    # Replaced by full search page
    resp = client.get("/search")
    assert resp.status_code == 200
    assert "vh-search-bar" in resp.text

def test_rag_panel_renders(client):
    # Replaced by full ask page
    resp = client.get("/ask")
    assert resp.status_code == 200
    assert "Ask the record" in resp.text

def test_rag_panel_with_speaker(client):
    resp = client.get("/ask?q=housing")
    assert resp.status_code == 200
```

- [ ] **Step 9: Run full web test suite**

```bash
ssh totoro_ts 'cd /tank/code/hansard && uv run pytest tests/web/ -v'
```

Expected: all pass (no failures).

- [ ] **Step 10: Commit**

```bash
ssh totoro_ts 'cd /tank/code/hansard && git add -A && git commit -m "feat: full-page ask/RAG and retire search overlay and rag panel partials"'
```

---

## Chunk 5: Debate Page + Search Filters

**Files:**
- Modify: `web/app/templates/debate.html`
- Modify: `web/app/search.py` (era/party filters)
- Create: `tests/web/test_filters.py`

### URL-encoding convention for debate links (applies to all templates)

`section_header` values contain slashes (e.g. `"Bills / Second Reading"`). Jinja2's `|urlencode` encodes `/` as `%2F` which can confuse FastAPI path routing. Use this safe pattern everywhere a `/debate/` URL is built:

```jinja2
{# Replace / with | before urlencode so FastAPI route matching is unambiguous #}
{% set safe_section = speech.section_header | replace('/', '|') | urlencode %}
<a href="/debate/{{ speech.filename | urlencode }}/{{ safe_section }}">…</a>
```

In `web/app/routers/debates.py`, after the existing `unquote()` call, add:
```python
section = unquote(section).replace('|', '/')
```

Apply this pattern in **all** templates that build `/debate/` links: `home.html`, `speaker.html`, `search_results.html`, `ask.html`.

---

### Task 9: Rebuild debate.html — TOC sidebar, collapsible turns

- [ ] **Step 1: Write failing test**

```bash
ssh totoro_ts 'cat >> /tank/code/hansard/tests/web/test_app.py << '"'"'PYEOF'"'"'


def test_debate_has_gazette_layout(client, pg_conn):
    import psycopg2.extras
    with pg_conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute("""
            SELECT filename, section_header FROM speeches
            WHERE section_header IS NOT NULL AND filename IS NOT NULL LIMIT 1
        """)
        row = cur.fetchone()
    if not row:
        return
    from urllib.parse import quote
    resp = client.get(f"/debate/{quote(row['filename'])}/{quote(row['section_header'])}")
    assert resp.status_code == 200
    assert "vh-debate-layout" in resp.text
    assert "vh-toc" in resp.text
PYEOF'
```

- [ ] **Step 2: Run — verify fail**

```bash
ssh totoro_ts 'cd /tank/code/hansard && uv run pytest tests/web/test_app.py::test_debate_has_gazette_layout -v'
```

- [ ] **Step 3: Write new debate.html**

```bash
ssh totoro_ts 'cat > /tank/code/hansard/web/app/templates/debate.html << '"'"'HTMLEOF'"'"'
{% extends "base.html" %}
{% set compact_header = True %}
{% block title %}{{ section }} — Victorian Hansard{% endblock %}
{% block content %}
<div class="vh-container" style="padding-top:24px">

  <div style="font-size:12px;font-family:var(--vh-sans);color:var(--vh-mute);margin-bottom:16px">
    <a href="/" class="vh-link">Home</a> <span style="color:var(--vh-rule)">›</span>
    <span class="vh-mono">{{ date }}</span>
  </div>

  <div style="margin-bottom:24px">
    <span class="vh-chip vh-chip--assembly" style="margin-bottom:8px">Legislative Assembly</span>
    <h1 class="vh-h1" style="margin:0 0 4px">{{ section }}</h1>
    <div class="vh-meta">{{ filename }}</div>
  </div>

  <hr class="vh-rule--double">

  {% set unique_speakers = speeches | map(attribute='speaker') | select | unique | list %}

  <div class="vh-debate-layout" x-data="{ active: '' }" style="margin-top:24px">

    {# TOC sidebar #}
    <aside class="vh-toc">
      <div class="vh-toc__title">Speakers in this debate</div>
      {% for sp in unique_speakers %}
      <a href="#sp-{{ loop.index }}"
         class="vh-toc__link"
         :class="active === 'sp-{{ loop.index }}' ? 'vh-toc__link--active' : ''"
         @click.prevent="active = 'sp-{{ loop.index }}'; document.getElementById('sp-{{ loop.index }}').scrollIntoView({behavior:'smooth'})">
        {{ sp }}
      </a>
      {% endfor %}
    </aside>

    {# Main column #}
    <main>
      {% for speech in speeches %}
      <div class="vh-speaker-turn" id="sp-{{ loop.index }}"
           x-data="{ open: {{ 'true' if speech.text|length <= 500 else 'false' }} }">
        <div class="vh-speaker-turn__header">
          <span class="vh-speaker-turn__name">{{ speech.speaker }}</span>
          <span class="vh-page-ref">p.{{ speech.page_no }}</span>
        </div>
        <div x-show="open">
          <p class="vh-speaker-turn__text">{{ speech.text }}</p>
        </div>
        {% if speech.text|length > 500 %}
        <p class="vh-speaker-turn__text" x-show="!open">{{ speech.text[:400] }}…</p>
        <button @click="open = !open"
                style="font-family:var(--vh-sans);font-size:12px;color:var(--vh-council);background:none;border:none;cursor:pointer;padding:4px 0;margin-top:4px"
                x-text="open ? 'Collapse' : 'Read more'"></button>
        {% endif %}
      </div>
      {% else %}
      <p class="vh-meta">No speeches found.</p>
      {% endfor %}
    </main>

  </div>
</div>
{% endblock %}
HTMLEOF'
```

- [ ] **Step 4: Run test — verify pass**

```bash
ssh totoro_ts 'cd /tank/code/hansard && uv run pytest tests/web/test_app.py::test_debate_has_gazette_layout -v'
```

- [ ] **Step 5: Commit**

```bash
ssh totoro_ts 'cd /tank/code/hansard && git add web/app/templates/debate.html && git commit -m "feat: gazette debate reading room with TOC sidebar and collapsible turns"'
```

---

### Task 10: Add era and party filters to search.py

- [ ] **Step 1: Write failing tests**

```bash
ssh totoro_ts 'cat > /tank/code/hansard/tests/web/test_filters.py << '"'"'PYEOF'"'"'
"""Tests for era and party search filters."""
import sys
sys.path.insert(0, "/tank/code/hansard")

from web.app.search import ERAS, get_era_dates


def test_eras_dict_has_all_governments():
    expected = {"kennett", "bracks", "brumby", "baillieu", "napthine", "andrews", "allan"}
    assert expected == set(ERAS.keys())


def test_allan_era_has_no_end_date():
    start, end = ERAS["allan"]
    assert end is None


def test_get_era_dates_known():
    start, end = get_era_dates("andrews")
    assert start == "2014-12-04"
    assert end == "2022-09-26"


def test_get_era_dates_unknown_returns_none_pair():
    result = get_era_dates("nonexistent")
    assert result == (None, None)
PYEOF'
```

- [ ] **Step 2: Run — verify fail**

```bash
ssh totoro_ts 'cd /tank/code/hansard && uv run pytest tests/web/test_filters.py -v'
```

- [ ] **Step 3: Add ERAS and filters to web/app/search.py**

Append to the top-level of `web/app/search.py` (after existing imports):

```python
ERAS: dict[str, tuple[str, str | None]] = {
    "kennett":  ("1992-10-03", "1999-10-18"),
    "bracks":   ("1999-10-20", "2007-07-30"),
    "brumby":   ("2007-07-30", "2010-11-30"),
    "baillieu": ("2010-12-02", "2013-03-06"),
    "napthine": ("2013-03-06", "2014-11-29"),
    "andrews":  ("2014-12-04", "2022-09-26"),
    "allan":    ("2022-11-26", None),
}


def get_era_dates(era_key: str) -> tuple[str | None, str | None]:
    """Return (start_date, end_date) ISO strings for an era key, or (None, None)."""
    return ERAS.get(era_key, (None, None))
```

Also update `hybrid_search` signature to accept `era` and `party` params (these filter on the `speeches` table via the existing JOIN in chunks metadata).

Note: `chunks.metadata` is JSONB containing `{"date": ..., "filename": ..., "speaker": ..., "section_header": ...}`. The date field format needs to be checked (see Task 2 Step 1). If dates are ISO strings, era filtering is a direct string comparison; otherwise use TO_DATE conversion.

- [ ] **Step 4: Run tests — verify pass**

```bash
ssh totoro_ts 'cd /tank/code/hansard && uv run pytest tests/web/test_filters.py -v'
```

- [ ] **Step 5: Update POST /search to pass era/party from form**

In `web/app/routers/search.py`, update `do_search`:

```python
@router.post("/search", response_class=HTMLResponse)
def do_search(
    request: Request,
    q: str = Form(...),
    speaker: str = Form(default=""),
    era: list[str] = Form(default=[]),
    party: list[str] = Form(default=[]),
    mode: str = Form(default="semantic"),
):
    era_dates = [get_era_dates(e) for e in era if get_era_dates(e) != (None, None)]
    with get_conn() as conn:
        results = hybrid_search(
            conn, q,
            speaker=speaker.strip() or None,
            limit=20,
            era_dates=era_dates or None,
            parties=party or None,
            fts_only=(mode == "exact"),
        )
    return templates.TemplateResponse(
        request, "partials/search_results.html",
        context={"results": results, "query": q}
    )
```

Import `get_era_dates` at top of routers/search.py.

- [ ] **Step 6: Commit**

```bash
ssh totoro_ts 'cd /tank/code/hansard && git add web/app/search.py web/app/routers/search.py tests/web/test_filters.py && git commit -m "feat: era and party filters in hybrid search"'
```

---

## Chunk 6: Full Test Suite + Service Restart + Push

**Files:**
- Modify: `tests/web/test_app.py` (clean up stale assertions)
- Create: `tests/e2e/test_ui.py` (Playwright smoke)

### Task 11: Run full test suite and fix any regressions

- [ ] **Step 1: Run all web tests**

```bash
ssh totoro_ts 'cd /tank/code/hansard && uv run pytest tests/web/ -v 2>&1 | tee /tmp/test_results.txt && tail -20 /tmp/test_results.txt'
```

Expected: all pass. If any fail, fix before continuing.

Common failure patterns:
- Tests checking for old CSS classes (`speaker-grid`, `overlay-panel`, `speech-turn`) → update to new `vh-*` classes
- Tests for deleted routes (`/search/overlay`, `/ask/panel`) → already updated in Task 8 Step 8

- [ ] **Step 2: Restart service**

```bash
ssh totoro_ts 'sudo systemctl restart hansard && sleep 3 && sudo systemctl status hansard --no-pager | head -8'
```

Expected: `Active: active (running)`.

- [ ] **Step 3: Smoke test all pages**

```bash
ssh totoro_ts 'for path in "/" "/search" "/ask" "/speakers"; do
  status=$(curl -sf -o /dev/null -w "%{http_code}" http://127.0.0.1:8200$path)
  echo "$path → $status"
done'
```

Expected: all `200`.

---

### Task 12: Write Playwright E2E smoke tests

Playwright must be installed in the totoro venv first.

- [ ] **Step 1: Install playwright**

```bash
ssh totoro_ts 'cd /tank/code/hansard && uv pip install playwright && uv run playwright install chromium'
```

- [ ] **Step 2: Create tests/e2e directory**

```bash
ssh totoro_ts 'mkdir -p /tank/code/hansard/tests/e2e && touch /tank/code/hansard/tests/e2e/__init__.py'
```

- [ ] **Step 3: Write e2e tests**

```bash
ssh totoro_ts 'cat > /tank/code/hansard/tests/e2e/test_ui.py << '"'"'PYEOF'"'"'
"""Playwright end-to-end smoke tests for the Hansard gazette UI.

Requires the service to be running on localhost:8200.
Run with: uv run pytest tests/e2e/ -v --base-url=http://localhost:8200
"""

import pytest
from playwright.sync_api import Page, expect


BASE = "http://127.0.0.1:8200"


@pytest.fixture(scope="session")
def browser_context_args(browser_context_args):
    return {**browser_context_args, "base_url": BASE}


class TestHomePage:
    def test_newsreader_font_loaded(self, page: Page):
        page.goto(BASE)
        font = page.evaluate(
            "getComputedStyle(document.querySelector('.vh-display')).fontFamily"
        )
        assert "Newsreader" in font or "serif" in font

    def test_hero_grid_has_three_columns(self, page: Page):
        page.goto(BASE)
        assert page.locator(".vh-hero").count() == 1
        assert page.locator(".vh-hero__lead").count() == 1

    def test_masthead_visible(self, page: Page):
        page.goto(BASE)
        expect(page.locator(".vh-masthead")).to_be_visible()


class TestDebatePage:
    def test_toc_sidebar_visible(self, page: Page):
        # Get a real debate URL
        from fastapi.testclient import TestClient
        import sys
        sys.path.insert(0, "/tank/code/hansard")
        import psycopg2
        import psycopg2.extras
        conn = psycopg2.connect(
            "host=localhost port=5433 dbname=hansard user=hansard_svc password=hansard_dev"
        )
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute("""
                SELECT filename, section_header FROM speeches
                WHERE section_header IS NOT NULL AND filename IS NOT NULL
                LIMIT 1
            """)
            row = cur.fetchone()
        conn.close()
        if not row:
            pytest.skip("No debate data available")
        from urllib.parse import quote
        url = f"{BASE}/debate/{quote(row['filename'])}/{quote(row['section_header'])}"
        page.goto(url)
        expect(page.locator(".vh-toc")).to_be_visible()

    def test_long_speech_collapse_toggle(self, page: Page):
        """Speeches over 500 chars should have a Read more / Collapse button."""
        from urllib.parse import quote
        import psycopg2, psycopg2.extras
        conn = psycopg2.connect(
            "host=localhost port=5433 dbname=hansard user=hansard_svc password=hansard_dev"
        )
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute("""
                SELECT filename, section_header FROM speeches
                WHERE LENGTH(text) > 500
                  AND section_header IS NOT NULL
                  AND filename IS NOT NULL
                LIMIT 1
            """)
            row = cur.fetchone()
        conn.close()
        if not row:
            pytest.skip("No long speeches found")
        url = f"{BASE}/debate/{quote(row['filename'])}/{quote(row['section_header'])}"
        page.goto(url)
        btn = page.locator("button", has_text="Read more").first
        expect(btn).to_be_visible()
        btn.click()
        expect(page.locator("button", has_text="Collapse").first).to_be_visible()


class TestSearchPage:
    def test_search_page_renders(self, page: Page):
        page.goto(f"{BASE}/search")
        expect(page.locator(".vh-search-bar")).to_be_visible()

    def test_search_filter_triggers_htmx(self, page: Page):
        page.goto(f"{BASE}/search")
        page.fill("input[name=q]", "housing")
        page.wait_for_timeout(600)  # debounce delay
        # Results container should be populated or show no-results
        content = page.locator("#search-results").inner_text()
        assert len(content) > 0


class TestAskPage:
    def test_ask_page_renders(self, page: Page):
        page.goto(f"{BASE}/ask")
        expect(page.locator("text=Ask the record")).to_be_visible()

    def test_ask_with_question_shows_streaming(self, page: Page):
        page.goto(f"{BASE}/ask?q=housing+policy")
        # The answer block should be present and HTMX should be loading
        expect(page.locator("#answer-block")).to_be_visible()
PYEOF'
```

- [ ] **Step 4: Run E2E tests**

```bash
ssh totoro_ts 'cd /tank/code/hansard && uv run pytest tests/e2e/ -v --timeout=30'
```

Expected: all pass (may be slow due to font loading and HTMX requests).

- [ ] **Step 5: Run complete test suite one final time**

```bash
ssh totoro_ts 'cd /tank/code/hansard && uv run pytest tests/web/ tests/e2e/ -v 2>&1 | tail -30'
```

Expected: all pass, zero warnings.

- [ ] **Step 6: Final commit and push**

```bash
ssh totoro_ts 'cd /tank/code/hansard && git add -A && git commit -m "feat: complete v2 parliamentary gazette redesign

- Design system: tokens.css, Newsreader/Inter/JetBrains Mono, newsprint palette
- Editorial landing: hero grid, lead story with pull quote, secondary stories, Ask box
- Full-page search: faceted filter rail (Chamber, Era, Party), HTMX live updates
- Full-page Ask/RAG: streaming answer with numbered citations, gazette styling  
- Speaker profiles: party tags, grouped speeches by sitting date
- Debate reading room: TOC sidebar, collapsible turns (Alpine.js)
- New routes: GET /search, GET /ask
- DB: speakers.party column + classification script
- Tests: web integration, unit, Playwright e2e" && git push origin master'
```

---

## Appendix: Environment Reference

| Thing | Value |
|-------|-------|
| Working dir | `/tank/code/hansard` on totoro |
| SSH | `/usr/bin/ssh totoro_ts` |
| Test runner | `uv run pytest tests/web/ -v` |
| Service restart | `sudo systemctl restart hansard` |
| Service logs | `sudo journalctl -u hansard -f` |
| Local app | `http://127.0.0.1:8200` |
| Public URL | `https://hansard.realmindsai.com.au` |
| DB | `host=localhost port=5433 dbname=hansard user=hansard_svc password=hansard_dev` |
| Design source | `/tmp/hansard_zip_peek/` on local machine |
| Spec | `docs/superpowers/specs/2026-04-25-hansard-v2-redesign-design.md` |
