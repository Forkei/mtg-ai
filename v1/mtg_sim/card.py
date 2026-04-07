"""
Card data structures — immutable definitions parsed from Scryfall oracle data.
"""
from __future__ import annotations
from dataclasses import dataclass, field
from typing import Optional
from .enums import CardType, Color, Keyword, EffectType, TargetType


@dataclass(frozen=True)
class ManaCost:
    """Parsed mana cost. e.g. '{2}{R}{R}' -> generic=2, pips={R:2}"""
    generic: int = 0
    pips: dict[str, int] = field(default_factory=dict)
    cmc: float = 0.0

    def __str__(self) -> str:
        parts = []
        if self.generic:
            parts.append(f"{{{self.generic}}}")
        for color, count in self.pips.items():
            parts.extend([f"{{{color}}}"] * count)
        return "".join(parts) or "{0}"


@dataclass(frozen=True)
class Effect:
    """A single discrete effect a spell or ability can produce."""
    effect_type: EffectType
    value: int = 0           # damage amount, life amount, card count, etc.
    value2: int = 0          # for PUMP: toughness bonus
    target_type: TargetType = TargetType.ANY
    keyword: Optional[Keyword] = None  # for GIVE_KEYWORD


@dataclass
class CardDefinition:
    """
    Immutable card definition. One per unique oracle_id.
    Parsed from Scryfall JSON + oracle text parser.
    """
    oracle_id: str
    name: str
    mana_cost: ManaCost
    card_types: frozenset[CardType]
    subtypes: frozenset[str]
    supertypes: frozenset[str]
    colors: frozenset[Color]
    keywords: frozenset[Keyword]
    effects: list[Effect]          # resolved effects (parsed from oracle_text)
    oracle_text: str = ""
    power: Optional[int] = None    # None for non-creatures; -1 = * (variable)
    toughness: Optional[int] = None
    # Parsed abilities from the effect schema (populated by llm_parser or manually)
    schema_abilities: list = field(default_factory=list)

    @property
    def is_land(self) -> bool:
        return CardType.LAND in self.card_types

    @property
    def is_creature(self) -> bool:
        return CardType.CREATURE in self.card_types

    @property
    def is_spell(self) -> bool:
        return bool(self.card_types & {CardType.INSTANT, CardType.SORCERY})

    @property
    def is_instant(self) -> bool:
        return CardType.INSTANT in self.card_types

    def __hash__(self):
        return hash(self.oracle_id)

    def __eq__(self, other):
        return isinstance(other, CardDefinition) and self.oracle_id == other.oracle_id
