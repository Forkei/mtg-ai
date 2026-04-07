"""
Deck builder — constructs random legal decks from the real Scryfall card database.

Strategies:
  MonoColorBeatdown  — 20 basic lands + cheap creatures + burn, one color
  TwoColorMidrange   — 12+12 dual lands + creatures across curve, two colors
  RandomLegal        — completely random 60-card legal deck (good for diversity training)

Used during RL training to expose the agent to a wide variety of cards.
"""
from __future__ import annotations
import random
from typing import Optional
from .card import CardDefinition
from .enums import CardType, Color

# Color → basic land name
BASIC_LAND = {
    Color.WHITE: "Plains",
    Color.BLUE:  "Island",
    Color.BLACK: "Swamp",
    Color.RED:   "Mountain",
    Color.GREEN: "Forest",
}

COLOR_SYMBOL = {
    Color.WHITE: "W",
    Color.BLUE:  "U",
    Color.BLACK: "B",
    Color.RED:   "R",
    Color.GREEN: "G",
}


class DeckBuilder:
    def __init__(self, db):
        """db: CardDatabase instance."""
        self.db = db
        self._cards_by_color: dict[Color, list[CardDefinition]] = {}
        self._lands: dict[str, CardDefinition] = {}
        self._built_cache: dict[str, list[CardDefinition]] = {}
        self._index()

    def _index(self) -> None:
        """Pre-index cards by color for fast deck building."""
        all_cards = self.db.all_cards()

        # Basic lands by name
        for name in BASIC_LAND.values():
            card = self.db.get_by_name(name)
            if card:
                self._lands[name] = card

        # Index non-land cards by their primary color
        for card in all_cards:
            if card.is_land:
                continue
            if not card.colors:
                continue  # skip colorless for now
            # Only use Modern-legal cards to keep card pool sane
            # (skip this filter if legalities aren't populated)
            for color in card.colors:
                self._cards_by_color.setdefault(color, []).append(card)

    def mono_color_beatdown(self, color: Color, size: int = 60) -> list[CardDefinition]:
        """
        Build a mono-color aggro deck: 20 lands + cheap spells.
        At most 4 copies of any non-basic card.
        """
        land_name = BASIC_LAND.get(color)
        land_card  = self._lands.get(land_name) if land_name else None
        if not land_card:
            return self.random_legal(color)

        pool = self._cards_by_color.get(color, [])
        if len(pool) < 10:
            return self.random_legal(color)

        # Sort by CMC ascending — prefer cheap cards for aggro
        pool_sorted = sorted(pool, key=lambda c: c.mana_cost.cmc)

        deck: list[CardDefinition] = []
        counts: dict[str, int] = {}
        n_lands = size // 3  # ~20 for 60-card deck

        # Fill with lands
        deck.extend([land_card] * n_lands)

        # Fill spells — max 4 copies, prefer low CMC
        target_spells = size - n_lands
        for card in pool_sorted:
            if len(deck) >= size:
                break
            if card.mana_cost.cmc > 5:
                continue  # skip expensive cards in aggro
            copies = min(4, target_spells - (len(deck) - n_lands))
            if copies <= 0:
                break
            key = card.oracle_id
            if counts.get(key, 0) < 4:
                add = min(4 - counts.get(key, 0), copies, 4)
                deck.extend([card] * add)
                counts[key] = counts.get(key, 0) + add

        # Pad with lands if short
        while len(deck) < size:
            deck.append(land_card)

        return deck[:size]

    def two_color_midrange(self, color1: Color, color2: Color, size: int = 60) -> list[CardDefinition]:
        """Two-color midrange: split lands + creatures across curve."""
        land1 = self._lands.get(BASIC_LAND.get(color1, ""))
        land2 = self._lands.get(BASIC_LAND.get(color2, ""))
        if not land1 or not land2:
            return self.mono_color_beatdown(color1)

        pool1 = self._cards_by_color.get(color1, [])
        pool2 = self._cards_by_color.get(color2, [])
        combined = list({c.oracle_id: c for c in pool1 + pool2}.values())
        combined_sorted = sorted(combined, key=lambda c: c.mana_cost.cmc)

        n_lands = size // 3
        deck: list[CardDefinition] = (
            [land1] * (n_lands // 2) + [land2] * (n_lands - n_lands // 2)
        )

        counts: dict[str, int] = {}
        for card in combined_sorted:
            if len(deck) >= size:
                break
            if card.mana_cost.cmc > 6:
                continue
            key = card.oracle_id
            if counts.get(key, 0) < 4:
                deck.append(card)
                counts[key] = counts.get(key, 0) + 1

        while len(deck) < size:
            deck.append(land1)

        return deck[:size]

    def random_legal(self, color: Optional[Color] = None, size: int = 60) -> list[CardDefinition]:
        """Random 60-card deck with basic lands. Good for training diversity."""
        if color is None:
            color = random.choice(list(Color)[:-1])  # skip COLORLESS

        land_name = BASIC_LAND.get(color, "Forest")
        land_card  = self._lands.get(land_name)
        if not land_card:
            # Fallback: use whatever lands we have
            land_card = next(iter(self._lands.values()), None)
        if not land_card:
            return []

        pool = self._cards_by_color.get(color, [])
        n_lands = 20
        deck: list[CardDefinition] = [land_card] * n_lands

        if pool:
            # Sample random spells, max 4 copies each
            spell_slots = size - n_lands
            sampled = random.sample(pool, min(len(pool), spell_slots))
            counts: dict[str, int] = {}
            for card in sampled:
                if len(deck) >= size:
                    break
                key = card.oracle_id
                if counts.get(key, 0) < 4:
                    deck.append(card)
                    counts[key] = counts.get(key, 0) + 1

        while len(deck) < size:
            deck.append(land_card)

        return random.sample(deck, len(deck))  # shuffle

    def random_deck(self) -> list[CardDefinition]:
        """
        The main deck-fn for RL training.
        Picks a random strategy and random color(s) each call.
        """
        strategy = random.random()
        colors = [c for c in Color if c != Color.COLORLESS]
        c1 = random.choice(colors)

        if strategy < 0.5:
            return self.mono_color_beatdown(c1)
        elif strategy < 0.8:
            c2 = random.choice([c for c in colors if c != c1])
            return self.two_color_midrange(c1, c2)
        else:
            return self.random_legal(c1)

    def print_deck(self, deck: list[CardDefinition]) -> None:
        """Pretty-print a deck list."""
        from collections import Counter
        counts = Counter(c.name for c in deck)
        lands = [(n, v) for n, v in counts.items() if self.db.get_by_name(n) and self.db.get_by_name(n).is_land]
        spells = [(n, v) for n, v in counts.items() if not (self.db.get_by_name(n) and self.db.get_by_name(n).is_land)]
        print(f"Deck ({len(deck)} cards):")
        print("  Lands:")
        for name, count in sorted(lands):
            print(f"    {count}x {name}")
        print("  Spells:")
        for name, count in sorted(spells, key=lambda x: -(self.db.get_by_name(x[0]).mana_cost.cmc if self.db.get_by_name(x[0]) else 0)):
            card = self.db.get_by_name(name)
            cost = str(card.mana_cost) if card else "?"
            print(f"    {count}x {name} {cost}")
