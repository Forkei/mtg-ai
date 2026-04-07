"""
Load and query the Scryfall card database.
Run this to verify the card loader works against the real JSON.

Usage:
    python load_cards.py                    # loads all cards
    python load_cards.py --limit 50000      # load first 50k unique cards only
    python load_cards.py --find "Lightning Bolt"
"""
import sys
import argparse
from pathlib import Path
from mtg_sim.card_loader import CardDatabase

SCRYFALL_PATH = Path(__file__).parent.parent / "all-cards-20260405092940.json"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=None, help="Max unique cards to load")
    parser.add_argument("--find", type=str, default=None, help="Look up a card by name")
    parser.add_argument("--stats", action="store_true", help="Print database stats")
    args = parser.parse_args()

    db = CardDatabase.from_scryfall_json(SCRYFALL_PATH, progress=True, limit=args.limit)

    if args.find:
        card = db.get_by_name(args.find)
        if card:
            print(f"\nFound: {card.name}")
            print(f"  Types:    {card.card_types}")
            print(f"  Cost:     {card.mana_cost} (CMC {card.mana_cost.cmc})")
            print(f"  Keywords: {card.keywords}")
            print(f"  Effects:  {card.effects}")
            print(f"  Text:     {card.oracle_text[:200]}")
            if card.power is not None:
                print(f"  P/T:      {card.power}/{card.toughness}")
        else:
            print(f"Card not found: {args.find}")

    if args.stats:
        all_cards = db.all_cards()
        from mtg_sim.enums import CardType
        creatures = sum(1 for c in all_cards if CardType.CREATURE in c.card_types)
        instants = sum(1 for c in all_cards if CardType.INSTANT in c.card_types)
        sorceries = sum(1 for c in all_cards if CardType.SORCERY in c.card_types)
        lands = sum(1 for c in all_cards if CardType.LAND in c.card_types)
        with_effects = sum(1 for c in all_cards if c.effects)
        print(f"\n=== Database Stats ===")
        print(f"  Total unique cards: {len(db):,}")
        print(f"  Creatures:   {creatures:,}")
        print(f"  Instants:    {instants:,}")
        print(f"  Sorceries:   {sorceries:,}")
        print(f"  Lands:       {lands:,}")
        print(f"  Cards with parsed effects: {with_effects:,} ({with_effects/len(db)*100:.1f}%)")


if __name__ == "__main__":
    main()
