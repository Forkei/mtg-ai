"""
GameState — the central object representing a single MTG game in progress.
Holds both players, the stack, turn/phase tracking, and all game-wide state.
"""
from __future__ import annotations
import random
from typing import Optional, TYPE_CHECKING
from .player import Player
from .stack import Stack, StackItem
from .permanent import Permanent
from .card import CardDefinition
from .enums import Step, Phase, Keyword, EffectType, TargetType, CardType
from .trigger_bus import TriggerBus

if TYPE_CHECKING:
    pass


class GameState:
    def __init__(self, player1: Player, player2: Player):
        self.players: list[Player] = [player1, player2]
        self.stack: Stack = Stack()
        self.turn_number: int = 1
        self.active_player_idx: int = 0
        self.current_step: Step = Step.UNTAP
        self.game_over: bool = False
        self.winner: Optional[Player] = None
        self.log: list[str] = []

        # Shared battlefield reference (each player also tracks their own slice)
        # We store all permanents in player.battlefield for easy access

        # End-of-turn triggers (instants/abilities that need cleanup)
        self._eot_effects: list = []

        # Trigger bus: handles ETB, dies, upkeep, etc.
        self.trigger_bus: TriggerBus = TriggerBus(self)

    @property
    def active_player(self) -> Player:
        return self.players[self.active_player_idx]

    @property
    def defending_player(self) -> Player:
        return self.players[1 - self.active_player_idx]

    @property
    def all_permanents(self) -> list[Permanent]:
        return self.active_player.battlefield + self.defending_player.battlefield

    def _log(self, msg: str) -> None:
        entry = f"T{self.turn_number} [{self.active_player.name}] {msg}"
        self.log.append(entry)

    # ── State-Based Actions (SBAs) ────────────────────────────────────────────

    def check_state_based_actions(self) -> bool:
        """
        Run all SBAs. Returns True if any action was taken (loop until False).
        Rule 704: checked constantly whenever a player would get priority.
        """
        changed = False

        # 704.5a: Player at 0 or less life loses
        for p in self.players:
            if p.life <= 0 and not p.lost:
                p.lost = True
                p.loss_reason = "life total reached 0"
                changed = True

        # 704.5b: Player with empty library who needs to draw loses
        for p in self.players:
            if p.lost and not self.game_over:
                self.game_over = True
                self.winner = self.players[1 - self.players.index(p)]
                self._log(f"GAME OVER: {p.name} lost ({p.loss_reason}). {self.winner.name} wins!")
                return True

        # 704.5f/g: Creature with toughness <= 0 or lethal damage dies
        for player in self.players:
            dead = [p for p in player.battlefield if p.definition.is_creature and p.is_dead()]
            for perm in dead:
                self._destroy_permanent(perm, player)
                self._log(f"{perm.name} died (toughness {perm.toughness}, damage {perm.damage_marked})")
                changed = True

        # 704.5j: -1/-1 and +1/+1 counters cancel
        for perm in self.all_permanents:
            plus = perm.counters.get("+1/+1", 0)
            minus = perm.counters.get("-1/-1", 0)
            if plus > 0 and minus > 0:
                cancel = min(plus, minus)
                perm.counters["+1/+1"] -= cancel
                perm.counters["-1/-1"] -= cancel
                changed = True

        return changed

    def _destroy_permanent(self, perm: Permanent, owner: Player) -> None:
        if perm in owner.battlefield:
            owner.battlefield.remove(perm)
            owner.graveyard.append(perm.definition)
            # Fire dies trigger before unregistering
            self.trigger_bus.fire("dies", subject=perm)
            self.trigger_bus.unregister(perm)

    def _exile_permanent(self, perm: Permanent, owner: Player) -> None:
        if perm in owner.battlefield:
            owner.battlefield.remove(perm)
            owner.exile.append(perm.definition)
            self.trigger_bus.unregister(perm)

    # ── Spell Resolution ──────────────────────────────────────────────────────

    def resolve_stack(self) -> None:
        """Resolve top item on stack. SBAs checked after each resolution."""
        if self.stack.is_empty:
            return
        item = self.stack.pop()
        self._log(f"Resolving: {item}")

        # Schema-based ability (triggered or activated) — use effect_executor
        if item.schema_ability is not None:
            self._resolve_schema_ability(item)
        # Permanent spells (creatures, artifacts, enchantments) enter the battlefield
        elif item.source_card and item.source_card.card_types & {CardType.CREATURE}:
            self.put_permanent_on_battlefield(item.source_card, item.controller)
        else:
            self._apply_effects(item)
            # Sorceries/instants go to graveyard after resolving
            if item.source_card:
                item.controller.graveyard.append(item.source_card)

        while self.check_state_based_actions():
            if self.game_over:
                return

    def _resolve_schema_ability(self, item: StackItem) -> None:
        """Resolve a schema-based ability (triggered or activated)."""
        from .effect_executor import execute_effects
        ability = item.schema_ability
        ctx = dict(item.trigger_context or {})
        ctx["game"] = self
        ctx["controller"] = item.controller

        # Dispatch by ability_type
        ab_type = ability.get("ability_type")

        if ab_type == "spell":
            if "modal" in ability:
                # Auto: pick first mode
                modes = ability["modal"].get("modes", [])
                if modes:
                    execute_effects(modes[0].get("effects", []), self, item.controller, ctx)
            else:
                execute_effects(ability.get("effects", []), self, item.controller, ctx)
            if item.source_card:
                item.controller.graveyard.append(item.source_card)

        elif ab_type == "triggered":
            execute_effects(ability.get("effects", []), self, item.controller, ctx)

        elif ab_type == "mana":
            from .effect_executor import _do_add_mana
            produces = ability.get("produces", [])
            _do_add_mana({"type": "add_mana", "produces": produces},
                         item.controller, self)

        else:
            execute_effects(ability.get("effects", []), self, item.controller, ctx)

    def _apply_effects(self, item: StackItem) -> None:
        for effect in item.effects:
            self._apply_single_effect(effect, item.controller, item.targets)

    def _apply_single_effect(self, effect, controller: Player, targets: list) -> None:
        opponent = self.players[1 - self.players.index(controller)]

        if effect.effect_type == EffectType.DEAL_DAMAGE:
            for target in targets:
                if isinstance(target, Player):
                    target.life -= effect.value
                    self._log(f"  {effect.value} damage to {target.name} (life: {target.life})")
                    if effect.keyword == Keyword.LIFELINK:
                        controller.life += effect.value
                elif isinstance(target, Permanent):
                    target.damage_marked += effect.value
                    self._log(f"  {effect.value} damage to {target.name}")

        elif effect.effect_type == EffectType.GAIN_LIFE:
            controller.life += effect.value
            self._log(f"  {controller.name} gains {effect.value} life (life: {controller.life})")

        elif effect.effect_type == EffectType.LOSE_LIFE:
            for target in targets if targets else [opponent]:
                if isinstance(target, Player):
                    target.life -= effect.value
                    self._log(f"  {target.name} loses {effect.value} life (life: {target.life})")

        elif effect.effect_type == EffectType.DRAW_CARDS:
            controller.draw(effect.value)
            self._log(f"  {controller.name} draws {effect.value}")

        elif effect.effect_type == EffectType.DESTROY_PERMANENT:
            for target in targets:
                if isinstance(target, Permanent):
                    if not target.has_keyword(Keyword.INDESTRUCTIBLE):
                        owner = target.controller
                        self._destroy_permanent(target, owner)
                        self._log(f"  Destroyed {target.name}")

        elif effect.effect_type == EffectType.EXILE_PERMANENT:
            for target in targets:
                if isinstance(target, Permanent):
                    owner = target.controller
                    self._exile_permanent(target, owner)
                    self._log(f"  Exiled {target.name}")

        elif effect.effect_type == EffectType.COUNTER_SPELL:
            # Countering: target spell removed from stack and goes to graveyard
            for target in targets:
                if isinstance(target, StackItem):
                    # Already popped by resolver — in practice we'd handle differently
                    pass

        elif effect.effect_type == EffectType.PUMP:
            for target in targets:
                if isinstance(target, Permanent):
                    target.power_mod += effect.value
                    target.toughness_mod += effect.value2
                    self._log(f"  {target.name} gets +{effect.value}/+{effect.value2} until EOT")

    # ── Permanent Entry ───────────────────────────────────────────────────────

    def put_permanent_on_battlefield(self, card: CardDefinition, controller: Player) -> Permanent:
        perm = Permanent(definition=card, controller=controller, owner=controller)
        if card.is_creature:
            perm.has_summoning_sickness = True
        controller.battlefield.append(perm)
        self._log(f"  {card.name} enters battlefield under {controller.name}'s control")
        # Register triggers and fire ETB
        self.trigger_bus.register(perm)
        self.trigger_bus.fire("enters_battlefield", subject=perm)
        return perm

    # ── Mana ──────────────────────────────────────────────────────────────────

    def tap_for_mana(self, perm: Permanent, controller: Player) -> bool:
        """
        Tap any permanent with a mana ability.
        Handles: basic lands (by name), non-basic lands, mana creatures (Llanowar Elves, etc.)
        Uses schema_abilities when available; falls back to name-based lookup for basics.
        """
        if perm.tapped or perm not in controller.battlefield:
            return False

        # 1. Schema mana ability (preferred — covers non-basics, duals, mana creatures)
        for ab in perm.definition.schema_abilities:
            if ab.get("ability_type") != "mana":
                continue
            cost = ab.get("cost", {})
            # Skip if it requires extra mana to activate (not a free tap ability)
            if cost.get("mana"):
                continue
            perm.tap()
            for prod in ab.get("produces", []):
                color = prod.get("color", "C")
                amount = prod.get("amount", 1)
                if not isinstance(amount, int):
                    amount = 1
                if color == "any":
                    color = _pick_any_color(controller)
                for _ in range(amount):
                    controller.mana_pool.add(color)
            self._log(f"  {perm.name} taps for mana")
            return True

        # 2. Basic land fallback (works even before batch parsing is complete)
        if perm.definition.is_land:
            color = _land_color(perm.definition)
            if color:
                perm.tap()
                controller.mana_pool.add(color)
                self._log(f"  {perm.name} taps for {{{color}}}")
                return True

        return False

    def tap_land_for_mana(self, land: Permanent, controller: Player) -> bool:
        """Backward-compatible alias."""
        return self.tap_for_mana(land, controller)

    # ── Activated Abilities ───────────────────────────────────────────────────

    def get_activated_abilities(self, player: Player) -> list[tuple[Permanent, dict]]:
        """
        Return all non-mana activated abilities the player can currently pay for.
        Returns list of (permanent, ability_dict) pairs.
        """
        result = []
        for perm in player.battlefield:
            for ab in perm.definition.schema_abilities:
                if ab.get("ability_type") != "activated":
                    continue
                cost = ab.get("cost", {})
                if self._can_pay_activated_cost(cost, perm, player):
                    result.append((perm, ab))
        return result

    def activate_ability(self, perm: Permanent, ability: dict,
                         controller: Player) -> bool:
        """
        Pay the cost and push an activated ability onto the stack.
        Returns False if cost can't be paid.
        """
        cost = ability.get("cost", {})
        if not self._can_pay_activated_cost(cost, perm, controller):
            return False
        self._pay_activated_cost(cost, perm, controller)
        from .stack import StackItem
        item = StackItem(
            source_card=perm.definition,
            controller=controller,
            effects=[],
            targets=[],
            label=f"{perm.name} ability",
            schema_ability=ability,
            trigger_context={"this": perm},
        )
        self.stack.push(item)
        self._log(f"  {controller.name} activates {perm.name}")
        return True

    def _can_pay_activated_cost(self, cost: dict, perm: Permanent,
                                 player: Player) -> bool:
        if cost.get("tap") and perm.tapped:
            return False
        if cost.get("tap") and perm.has_summoning_sickness and perm.definition.is_creature:
            return False
        if cost.get("mana"):
            from .oracle_parser import parse_mana_cost
            generic, pips, _ = parse_mana_cost(cost["mana"])
            from .card import ManaCost
            mc = ManaCost(generic=generic, pips=pips)
            if not player.mana_pool.can_pay(mc):
                return False
        if cost.get("pay_life"):
            if player.life <= cost["pay_life"]:
                return False
        return True

    def _pay_activated_cost(self, cost: dict, perm: Permanent,
                             player: Player) -> None:
        if cost.get("tap"):
            perm.tap()
        if cost.get("mana"):
            from .oracle_parser import parse_mana_cost
            from .card import ManaCost
            generic, pips, _ = parse_mana_cost(cost["mana"])
            player.mana_pool.pay(ManaCost(generic=generic, pips=pips))
        if cost.get("pay_life"):
            player.life -= cost["pay_life"]
        if cost.get("sacrifice") and cost["sacrifice"].get("selector") == "this":
            self._destroy_permanent(perm, player)

    # ── End of Turn ───────────────────────────────────────────────────────────

    def end_of_turn_cleanup(self) -> None:
        """Clean up temporary effects, clear damage, discard to hand size."""
        ap = self.active_player
        # Clear temporary effects on all permanents
        for perm in self.all_permanents:
            perm.clear_eot()
        # Discard to hand size (7)
        while len(ap.hand) > 7:
            discarded = ap.discard_random()
            if discarded:
                self._log(f"  {ap.name} discards {discarded.name} (hand size)")
        # Empty mana pools
        for p in self.players:
            p.mana_pool.empty()

    def advance_turn(self) -> None:
        """Move to next player's turn."""
        self.active_player_idx = 1 - self.active_player_idx
        self.turn_number += 1
        self.active_player.reset_turn_tracking()


# ── Helpers ───────────────────────────────────────────────────────────────────

_BASIC_LAND_COLORS = {
    "Plains": "W",
    "Island": "U",
    "Swamp": "B",
    "Mountain": "R",
    "Forest": "G",
}

def _land_color(card: CardDefinition) -> Optional[str]:
    if card.name in _BASIC_LAND_COLORS:
        return _BASIC_LAND_COLORS[card.name]
    return None


def _pick_any_color(controller: "Player") -> str:
    """
    When a permanent produces mana of any color, pick the most useful color
    for the controller based on what spells they have in hand.
    Defaults to 'G' if hand is empty.
    """
    if not controller.hand:
        return "G"
    # Count color requirements across hand
    color_counts: dict[str, int] = {}
    for card in controller.hand:
        for color, count in card.mana_cost.pips.items():
            color_counts[color] = color_counts.get(color, 0) + count
    if color_counts:
        return max(color_counts, key=color_counts.__getitem__)
    return "G"
