"""
Player state — hand, library, graveyard, life total, mana pool.
"""
from __future__ import annotations
import random
from dataclasses import dataclass, field
from typing import Optional, TYPE_CHECKING
from .card import CardDefinition, ManaCost
from .enums import Color

if TYPE_CHECKING:
    from .permanent import Permanent


@dataclass
class ManaPool:
    """Tracks available mana. Empties at end of each step."""
    pool: dict[str, int] = field(default_factory=lambda: {
        "W": 0, "U": 0, "B": 0, "R": 0, "G": 0, "C": 0
    })

    def add(self, color: str, amount: int = 1) -> None:
        self.pool[color] = self.pool.get(color, 0) + amount

    def total(self) -> int:
        return sum(self.pool.values())

    def can_pay(self, cost: ManaCost) -> bool:
        temp = dict(self.pool)
        # Pay colored pips first
        for color, needed in cost.pips.items():
            if temp.get(color, 0) < needed:
                return False
            temp[color] -= needed
        # Pay generic with any remaining
        remaining = sum(temp.values())
        return remaining >= cost.generic

    def pay(self, cost: ManaCost) -> bool:
        """Deduct mana. Returns False if insufficient."""
        if not self.can_pay(cost):
            return False
        # Pay colored pips
        for color, needed in cost.pips.items():
            self.pool[color] -= needed
        # Pay generic greedily (colorless first, then off-color)
        generic_left = cost.generic
        for color in ["C", "W", "U", "B", "R", "G"]:
            if generic_left <= 0:
                break
            available = self.pool.get(color, 0)
            used = min(available, generic_left)
            self.pool[color] -= used
            generic_left -= used
        return True

    def empty(self) -> None:
        for k in self.pool:
            self.pool[k] = 0

    def __repr__(self) -> str:
        parts = [f"{c}:{v}" for c, v in self.pool.items() if v > 0]
        return "{" + ", ".join(parts) + "}" if parts else "{empty}"


class Player:
    def __init__(self, name: str, deck: list[CardDefinition], starting_life: int = 20):
        self.name = name
        self.life: int = starting_life
        self.library: list[CardDefinition] = list(deck)
        self.hand: list[CardDefinition] = []
        self.graveyard: list[CardDefinition] = []
        self.exile: list[CardDefinition] = []
        self.battlefield: list["Permanent"] = []  # managed by GameState
        self.mana_pool: ManaPool = ManaPool()

        # Turn tracking
        self.lands_played_this_turn: int = 0
        self.has_drawn_this_turn: bool = False

        # Loss conditions
        self.lost: bool = False
        self.loss_reason: Optional[str] = None

    def shuffle_library(self) -> None:
        random.shuffle(self.library)

    def draw(self, count: int = 1) -> list[CardDefinition]:
        """Draw cards. Returns drawn cards (may be fewer if library runs low)."""
        drawn = []
        for _ in range(count):
            if not self.library:
                self.lost = True
                self.loss_reason = "drew from empty library"
                break
            card = self.library.pop(0)
            self.hand.append(card)
            drawn.append(card)
        return drawn

    def discard(self, card: CardDefinition) -> None:
        if card in self.hand:
            self.hand.remove(card)
            self.graveyard.append(card)

    def discard_random(self) -> Optional[CardDefinition]:
        if not self.hand:
            return None
        card = random.choice(self.hand)
        self.discard(card)
        return card

    def can_cast(self, card: CardDefinition) -> bool:
        return self.mana_pool.can_pay(card.mana_cost)

    def cast_card(self, card: CardDefinition) -> bool:
        """Remove from hand, pay cost. Returns success."""
        if card not in self.hand:
            return False
        if not self.mana_pool.pay(card.mana_cost):
            return False
        self.hand.remove(card)
        return True

    def creatures(self) -> list["Permanent"]:
        return [p for p in self.battlefield if p.definition.is_creature]

    def lands(self) -> list["Permanent"]:
        return [p for p in self.battlefield if p.definition.is_land]

    def untap_all(self) -> None:
        for p in self.battlefield:
            p.untap()

    def clear_summoning_sickness(self) -> None:
        """Called at beginning of player's turn — clears SS from their permanents."""
        for p in self.battlefield:
            if p.controller == self:
                p.has_summoning_sickness = False

    def reset_turn_tracking(self) -> None:
        self.lands_played_this_turn = 0
        self.has_drawn_this_turn = False
        self.mana_pool.empty()

    def __repr__(self) -> str:
        return (
            f"{self.name}[life={self.life} hand={len(self.hand)} "
            f"library={len(self.library)} bf={len(self.battlefield)}]"
        )
