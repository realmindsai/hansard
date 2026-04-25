"""Classify Victorian Hansard speakers into party codes by surname fragment matching."""
import os
import psycopg2

# Surname fragment -> party code mapping (lowercase fragments)
PARTY_LOOKUP: dict[str, str] = {
    # ALP
    "allan": "ALP",
    "andrews": "ALP",
    "symes": "ALP",
    "pallas": "ALP",
    "kilkenny": "ALP",
    "shing": "ALP",
    "hamer": "ALP",
    "pulford": "ALP",
    "tierney": "ALP",
    "merlino": "ALP",
    "foley": "ALP",
    "brumby": "ALP",
    "bracks": "ALP",
    "hulls": "ALP",
    # LIB
    "guy": "LIB",
    "o'brien": "LIB",
    "wells": "LIB",
    "clark": "LIB",
    "baillieu": "LIB",
    "napthine": "LIB",
    "mulder": "LIB",
    "davis": "LIB",
    "pesutto": "LIB",
    "kennett": "LIB",
    "stockdale": "LIB",
    "wade": "LIB",
    "ryan": "LIB",
    # NAT
    "walsh": "NAT",
    "northe": "NAT",
    # GRN
    "ratnam": "GRN",
    "sandell": "GRN",
    "pennicuik": "GRN",
    "patten": "GRN",
}


def classify_party(name: str) -> str:
    """Return the party code for a speaker name, or IND if no match found."""
    name_lower = name.lower()
    for fragment, party in PARTY_LOOKUP.items():
        if fragment in name_lower:
            return party
    return "IND"


def run(dsn: str) -> None:
    """Connect to DB, classify all speakers by name, bulk-update speakers.party."""
    conn = psycopg2.connect(dsn)
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT id, name FROM speakers;")
            rows = cur.fetchall()
            updates = [(classify_party(name), speaker_id) for speaker_id, name in rows]
            cur.executemany("UPDATE speakers SET party = %s WHERE id = %s;", updates)
        conn.commit()
        print(f"Updated {len(updates)} speakers.")
    finally:
        conn.close()


if __name__ == "__main__":
    dsn = os.environ.get(
        "HANSARD_PG_DSN",
        "host=localhost port=5433 dbname=hansard user=hansard_svc password=hansard_dev",
    )
    run(dsn)
