"""
The Stack — LIFO ordering of spells and abilities waiting to resolve.
Priority passes between players; when both pass in succession, top item resolves.
"""
from __future__ import annotations
from dataclasses import dataclass, field
from typing import Optional, Callable, TYPE_CHECKING
from .card import CardDefinition, Effect
from .enums import EffectType, TargetType

if TYPE_CHECKING:
    from .player import Player
    from .permanent import Permanent


@dataclass
class StackItem:
    """Represents a spell or ability on the stack."""
    source_card: Optional[CardDefinition]   # None for activated/triggered abilities
    controller: "Player"
    effects: list[Effect]
    targets: list                            # Player | Permanent instances
    label: str = ""                          # human-readable description
    # Schema-based ability (new system). When set, effect_executor handles resolution.
    schema_ability: Optional[dict] = None
    # Context for triggered abilities (this perm, event subject, etc.)
    trigger_context: Optional[dict] = None

    def __repr__(self) -> str:
        name = self.source_card.name if self.source_card else "Ability"
        return f"[Stack: {name} by {self.controller.name}]"


class Stack:
    def __init__(self):
        self._items: list[StackItem] = []

    def push(self, item: StackItem) -> None:
        self._items.append(item)

    def pop(self) -> Optional[StackItem]:
        if self._items:
            return self._items.pop()
        return None

    @property
    def is_empty(self) -> bool:
        return len(self._items) == 0

    def top(self) -> Optional[StackItem]:
        return self._items[-1] if self._items else None

    def __len__(self) -> int:
        return len(self._items)

    def __repr__(self) -> str:
        return f"Stack({list(reversed(self._items))})"
