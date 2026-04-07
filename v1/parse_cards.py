"""
parse_cards.py — batch-parse the full Scryfall card pool into abilities.sqlite.

Usage:
    python parse_cards.py                        # all cards, resume automatically
    python parse_cards.py --limit 200            # first 200 unparsed cards only
    python parse_cards.py --model gemini-2.0-flash
    python parse_cards.py --delay 0.1            # paid-tier speed (~600 RPM)
    python parse_cards.py --stats               # show DB stats and exit
    python parse_cards.py --retry-errors         # re-attempt previously failed cards

Outputs:
    abilities.sqlite  — one row per card with abilities JSON
"""

import argparse
import sqlite3
import sys
from pathlib import Path

# Locate the Scryfall JSON
SCRYFALL_CANDIDATES = [
    Path("C:/Users/forke/Documents/MTG") / p
    for p in [
        "all-cards-20260405092940.json",
        "all-cards.json",
    ]
]

DB_PATH = Path(__file__).parent / "abilities.sqlite"


def find_scryfall_json() -> Path:
    for p in SCRYFALL_CANDIDATES:
        if p.exists():
            return p
    # Fall back: search parent directory
    for p in Path(__file__).parent.parent.glob("all-cards*.json"):
        return p
    print("ERROR: Scryfall JSON not found. Checked:")
    for p in SCRYFALL_CANDIDATES:
        print(f"  {p}")
    sys.exit(1)


def show_stats(db_path: Path):
    if not db_path.exists():
        print(f"DB does not exist yet: {db_path}")
        return
    conn = sqlite3.connect(db_path)
    rows = conn.execute(
        "SELECT status, COUNT(*) FROM parsed_cards GROUP BY status"
    ).fetchall()
    total = conn.execute("SELECT COUNT(*) FROM parsed_cards").fetchone()[0]
    print(f"\nDB: {db_path}")
    print(f"{'Status':<12} {'Count':>8}")
    print("-" * 22)
    for status, count in sorted(rows):
        pct = count / total * 100 if total else 0
        print(f"{status:<12} {count:>8,}  ({pct:.1f}%)")
    print(f"{'TOTAL':<12} {total:>8,}")

    # Show a few recent errors
    errors = conn.execute("""
        SELECT name, error_msg FROM parsed_cards
        WHERE status='error' LIMIT 5
    """).fetchall()
    if errors:
        print("\nRecent errors:")
        for name, msg in errors:
            short = (msg or "")[:100]
            print(f"  {name}: {short}")
    conn.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model",  default="gemini-2.0-flash")
    ap.add_argument("--limit",  type=int, default=0,
                    help="Max API calls this run (0 = unlimited)")
    ap.add_argument("--delay",  type=float, default=4.1,
                    help="Seconds between API calls (default 4.1 = free tier safe)")
    ap.add_argument("--card-limit", type=int, default=0,
                    help="Only load first N cards from Scryfall (0 = all, for testing)")
    ap.add_argument("--stats",  action="store_true",
                    help="Print DB stats and exit")
    ap.add_argument("--retry-errors", action="store_true",
                    help="Re-attempt cards that previously failed")
    args = ap.parse_args()

    if args.stats:
        show_stats(DB_PATH)
        return

    # Imports here so --stats works without heavy deps
    from mtg_sim.card_loader import CardDatabase
    from llm_parser.parser  import CardParser
    from llm_parser.batch   import BatchParser

    # -- Load cards --
    scryfall = find_scryfall_json()
    card_limit = args.card_limit or None
    db = CardDatabase.from_scryfall_json(scryfall, limit=card_limit)
    cards = db.all_cards()
    print(f"Cards loaded: {len(cards):,}")

    # -- Handle --retry-errors --
    if args.retry_errors and DB_PATH.exists():
        conn = sqlite3.connect(DB_PATH)
        error_ids = {
            row[0] for row in conn.execute(
                "SELECT oracle_id FROM parsed_cards WHERE status='error'"
            ).fetchall()
        }
        conn.close()
        if error_ids:
            # Delete error rows so BatchParser will re-process them
            conn = sqlite3.connect(DB_PATH)
            conn.execute("DELETE FROM parsed_cards WHERE status='error'")
            conn.commit()
            conn.close()
            print(f"Cleared {len(error_ids):,} error rows for retry.")

    # -- Parse --
    parser  = CardParser(model=args.model)
    batcher = BatchParser(db_path=DB_PATH, card_parser=parser, delay=args.delay)

    # Show current progress before starting
    if DB_PATH.exists():
        done = batcher.count_done()
        print(f"Already parsed: {done:,} / {len(cards):,}")

    batcher.run(cards, limit=args.limit or None)

    print()
    show_stats(DB_PATH)


if __name__ == "__main__":
    main()
