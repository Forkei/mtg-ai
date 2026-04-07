"""
Card loader — streams the massive Scryfall JSON and builds a card database.
Deduplicates by oracle_id. Only loads cards relevant to the simulation
(skips tokens, art cards, non-English, etc.).

Usage:
    db = CardDatabase.from_scryfall_json("path/to/all-cards.json")
    lightning_bolt = db.get_by_name("Lightning Bolt")
"""
from __future__ import annotations
import json
import re
from pathlib import Path
from typing import Optional, Iterator
from .card import CardDefinition, ManaCost
from .enums import CardType, Color, Keyword
from .oracle_parser import parse_keywords, parse_effects, parse_mana_cost


# Card types we support in v1
SUPPORTED_TYPES = {CardType.LAND, CardType.CREATURE, CardType.INSTANT, CardType.SORCERY}

# Layouts we skip
SKIP_LAYOUTS = {"art_series", "double_faced_token", "emblem", "planar", "scheme", "vanguard"}


def _parse_card_types(type_line: str) -> tuple[frozenset[CardType], frozenset[str], frozenset[str]]:
    """Parse 'Legendary Creature — Elf Warrior' into (types, subtypes, supertypes)."""
    supertypes = frozenset()
    card_types = set()
    subtypes = set()

    supertype_words = {"Basic", "Legendary", "Snow", "World", "Token"}
    type_words = {
        "Land": CardType.LAND,
        "Creature": CardType.CREATURE,
        "Instant": CardType.INSTANT,
        "Sorcery": CardType.SORCERY,
        "Artifact": CardType.ARTIFACT,
        "Enchantment": CardType.ENCHANTMENT,
    }

    parts = type_line.split("—") if "—" in type_line else [type_line, ""]
    main_part = parts[0].strip()
    sub_part = parts[1].strip() if len(parts) > 1 else ""

    supertypes = frozenset(w for w in main_part.split() if w in supertype_words)

    for word in main_part.split():
        if word in type_words:
            card_types.add(type_words[word])

    if sub_part:
        subtypes = frozenset(sub_part.split())

    return frozenset(card_types), subtypes, supertypes


def _parse_colors(color_list: list) -> frozenset[Color]:
    color_map = {"W": Color.WHITE, "U": Color.BLUE, "B": Color.BLACK, "R": Color.RED, "G": Color.GREEN}
    return frozenset(color_map[c] for c in color_list if c in color_map)


def _scryfall_entry_to_definition(entry: dict) -> Optional[CardDefinition]:
    """Convert a raw Scryfall JSON object to a CardDefinition. Returns None to skip."""
    # Only English, non-digital, non-art cards
    if entry.get("lang") != "en":
        return None
    if entry.get("digital", False):
        return None
    if entry.get("layout") in SKIP_LAYOUTS:
        return None
    if entry.get("object") != "card":
        return None

    # Skip tokens and emblems by type line
    type_line = entry.get("type_line", "")
    if "Token" in type_line or "Emblem" in type_line:
        return None

    # Parse card types
    card_types, subtypes, supertypes = _parse_card_types(type_line)

    # Skip if no supported types
    if not card_types.intersection(SUPPORTED_TYPES):
        return None

    # Mana cost
    mana_cost_str = entry.get("mana_cost", "") or ""
    generic, pips, cmc = parse_mana_cost(mana_cost_str)
    mana_cost = ManaCost(generic=generic, pips=pips, cmc=entry.get("cmc", cmc))

    oracle_text = entry.get("oracle_text", "") or ""
    keywords_from_scryfall = frozenset(
        kw.lower().replace(" ", "_") for kw in entry.get("keywords", [])
    )

    # Parse keywords from oracle text + Scryfall keyword list
    parsed_keywords = parse_keywords(oracle_text)
    # Also parse Scryfall-provided keywords
    from .enums import Keyword as KW
    kw_name_map = {k.value: k for k in KW}
    extra_kws = set()
    for kw_str in entry.get("keywords", []):
        kw_lower = kw_str.lower()
        for kw_enum in KW:
            if kw_enum.value == kw_lower:
                extra_kws.add(kw_enum)
    all_keywords = parsed_keywords | extra_kws

    effects = parse_effects(oracle_text)

    # Power/toughness
    def parse_pt(val: Optional[str]) -> Optional[int]:
        if val is None:
            return None
        val = val.strip()
        if val == "*":
            return -1
        try:
            return int(val)
        except ValueError:
            return None

    power = parse_pt(entry.get("power"))
    toughness = parse_pt(entry.get("toughness"))

    colors = _parse_colors(entry.get("colors", []))

    return CardDefinition(
        oracle_id=entry.get("oracle_id", entry.get("id", "")),
        name=entry.get("name", "Unknown"),
        mana_cost=mana_cost,
        card_types=card_types,
        subtypes=subtypes,
        supertypes=supertypes,
        colors=colors,
        keywords=all_keywords,
        effects=effects,
        oracle_text=oracle_text,
        power=power,
        toughness=toughness,
    )


class CardDatabase:
    """
    Deduplicated card database keyed by oracle_id.
    Built by streaming the Scryfall JSON to avoid loading 2.5 GB into memory.
    """

    def __init__(self):
        self._by_oracle_id: dict[str, CardDefinition] = {}
        self._by_name: dict[str, CardDefinition] = {}

    def add(self, card: CardDefinition) -> None:
        if card.oracle_id not in self._by_oracle_id:
            self._by_oracle_id[card.oracle_id] = card
            self._by_name[card.name.lower()] = card

    def get_by_name(self, name: str) -> Optional[CardDefinition]:
        return self._by_name.get(name.lower())

    def get_by_oracle_id(self, oracle_id: str) -> Optional[CardDefinition]:
        return self._by_oracle_id.get(oracle_id)

    def __len__(self) -> int:
        return len(self._by_oracle_id)

    def all_cards(self) -> list[CardDefinition]:
        return list(self._by_oracle_id.values())

    def attach_schema_abilities(self, db_path: str | Path) -> int:
        """
        Load parsed schema abilities from abilities.sqlite and attach them to
        matching CardDefinitions in this database.

        Returns the number of cards updated.

        Safe to call even if db_path doesn't exist yet (no-op).
        """
        import sqlite3
        db_path = Path(db_path)
        if not db_path.exists():
            return 0

        conn = sqlite3.connect(db_path)
        rows = conn.execute(
            "SELECT oracle_id, abilities_json FROM parsed_cards WHERE status='ok'"
        ).fetchall()
        conn.close()

        updated = 0
        for oracle_id, abilities_json in rows:
            card = self._by_oracle_id.get(oracle_id)
            if card and abilities_json:
                try:
                    parsed = json.loads(abilities_json)
                    abilities = parsed.get("abilities", [])
                    if abilities:
                        card.schema_abilities = abilities
                        updated += 1
                except (json.JSONDecodeError, AttributeError):
                    pass

        return updated

    @classmethod
    def from_scryfall_json(
        cls,
        path: str | Path,
        progress: bool = True,
        limit: Optional[int] = None,
        abilities_db: Optional[str | Path] = None,
    ) -> "CardDatabase":
        """
        Stream-parse the Scryfall bulk JSON.
        The file is a JSON array; we parse incrementally to avoid OOM.
        """
        db = cls()
        path = Path(path)
        seen_oracle_ids: set[str] = set()
        count = 0
        skipped = 0

        print(f"Loading card database from {path.name} ...")

        with open(path, "r", encoding="utf-8") as f:
            # Scryfall bulk JSON: one card object per line (after the opening "[")
            # Each line is either "[", "]", or a JSON object optionally prefixed with ","
            for line in f:
                line = line.strip().rstrip(',')
                if not line or line in ('[', ']'):
                    continue
                if not line.startswith('{'):
                    continue
                try:
                    entry = json.loads(line)
                    card = _scryfall_entry_to_definition(entry)
                    if card and card.oracle_id not in seen_oracle_ids:
                        seen_oracle_ids.add(card.oracle_id)
                        db.add(card)
                        count += 1
                        if progress and count % 10000 == 0:
                            print(f"  Loaded {count:,} unique cards...", flush=True)
                    else:
                        skipped += 1
                except json.JSONDecodeError:
                    skipped += 1

                if limit and count >= limit:
                    print(f"  Stopped at limit={limit:,}")
                    return db

        print(f"Done. {count:,} unique cards loaded ({skipped:,} skipped/duplicates).")

        # Auto-attach schema abilities if a DB path was given or auto-detected
        if abilities_db is None:
            # Look for abilities.sqlite next to the caller (v1/ directory)
            candidate = Path(__file__).parent.parent / "abilities.sqlite"
            if candidate.exists():
                abilities_db = candidate

        if abilities_db:
            n = db.attach_schema_abilities(abilities_db)
            if n > 0:
                print(f"Attached schema abilities to {n:,} cards from {Path(abilities_db).name}")

        return db


def _read_chunks(f, chunk_size: int = 256 * 1024) -> Iterator[str]:
    while True:
        chunk = f.read(chunk_size)
        if not chunk:
            break
        yield chunk
