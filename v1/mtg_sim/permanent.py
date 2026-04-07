"""
Permanent — a card on the battlefield with mutable game state.
Each instance is unique even if two copies of the same card are in play.
"""
from __future__ import annotations
import uuid
from dataclasses import dataclass, field
from typing import Optional, TYPE_CHECKING
from .card import CardDefinition
from .enums import Keyword

if TYPE_CHECKING:
    from .player import Player


@dataclass
class Permanent:
    definition: CardDefinition
    controller: "Player"
    owner: "Player"

    # Identity
    uid: str = field(default_factory=lambda: str(uuid.uuid4())[:8])

    # Tapping
    tapped: bool = False

    # Summoning sickness (creatures can't attack/tap until controller's next turn)
    has_summoning_sickness: bool = True

    # Combat tracking (reset each combat)
    attacking: bool = False
    blocking: Optional["Permanent"] = None  # creature this is blocking
    blocked_by: list["Permanent"] = field(default_factory=list)

    # Damage marked (cleared at end of turn cleanup)
    damage_marked: int = 0

    # Temporary stat modifiers (cleared end of turn)
    power_mod: int = 0
    toughness_mod: int = 0

    # Temporary keyword grants (cleared end of turn)
    temp_keywords: set[Keyword] = field(default_factory=set)

    # Static effect contributions (reset + reapplied by static_layer each refresh)
    static_power_mod: int = 0
    static_toughness_mod: int = 0
    static_keywords: set[Keyword] = field(default_factory=set)

    # Counters
    counters: dict[str, int] = field(default_factory=dict)

    @property
    def name(self) -> str:
        return self.definition.name

    @property
    def power(self) -> int:
        base = self.definition.power or 0
        bonus = self.counters.get("+1/+1", 0) - self.counters.get("-1/-1", 0)
        return base + self.power_mod + self.static_power_mod + bonus

    @property
    def toughness(self) -> int:
        base = self.definition.toughness or 0
        bonus = self.counters.get("+1/+1", 0) - self.counters.get("-1/-1", 0)
        return base + self.toughness_mod + self.static_toughness_mod + bonus

    @property
    def effective_toughness(self) -> int:
        """Remaining toughness after damage."""
        return self.toughness - self.damage_marked

    def has_keyword(self, kw: Keyword) -> bool:
        return (kw in self.definition.keywords
                or kw in self.temp_keywords
                or kw in self.static_keywords)

    @property
    def is_tapped(self) -> bool:
        return self.tapped

    def tap(self) -> None:
        self.tapped = True

    def untap(self) -> None:
        self.tapped = False

    def can_attack(self) -> bool:
        return (
            not self.tapped
            and not self.has_summoning_sickness
            and self.definition.is_creature
        )

    def can_block(self) -> bool:
        return not self.tapped and self.definition.is_creature

    def can_fly_over(self, blocker: "Permanent") -> bool:
        """True if this attacker can't be blocked by the blocker."""
        if self.has_keyword(Keyword.FLYING):
            return not (
                blocker.has_keyword(Keyword.FLYING)
                or blocker.has_keyword(Keyword.REACH)
            )
        return False

    def is_dead(self) -> bool:
        """State-based check: dies if toughness <= 0 or lethal damage."""
        if self.has_keyword(Keyword.INDESTRUCTIBLE):
            return self.toughness <= 0  # indestructible still dies to -toughness
        return self.effective_toughness <= 0

    def clear_eot(self) -> None:
        """Clear end-of-turn temporary effects."""
        self.power_mod = 0
        self.toughness_mod = 0
        self.temp_keywords.clear()
        self.damage_marked = 0

    def clear_combat(self) -> None:
        """Clear per-combat state."""
        self.attacking = False
        self.blocking = None
        self.blocked_by.clear()

    def __repr__(self) -> str:
        tap = "T" if self.tapped else "U"
        if self.definition.is_creature:
            return f"{self.name}[{self.power}/{self.toughness} dmg={self.damage_marked} {tap}]"
        return f"{self.name}[{tap}]"

    def __hash__(self):
        return hash(self.uid)

    def __eq__(self, other):
        return isinstance(other, Permanent) and self.uid == other.uid
