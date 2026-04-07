"""
Built-in agents for v1.

RandomAgent  — plays legally but randomly (good for testing/baseline)
GreedyAgent  — simple heuristic: play as many spells as possible, attack with everything

The Agent interface (Protocol) is defined in turn_engine.py.
"""
from __future__ import annotations
import random
from typing import Optional, TYPE_CHECKING
from .game_state import GameState
from .player import Player
from .permanent import Permanent
from .card import CardDefinition
from .enums import CardType, Keyword

if TYPE_CHECKING:
    pass


class RandomAgent:
    """Plays completely randomly within legal actions."""

    def choose_land_to_play(self, game: GameState, player: Player) -> Optional[CardDefinition]:
        lands = [c for c in player.hand if c.is_land]
        return random.choice(lands) if lands else None

    def choose_spells_to_cast(self, game: GameState, player: Player) -> list[tuple[CardDefinition, list]]:
        castable = [c for c in player.hand if not c.is_land and player.mana_pool.can_pay(c.mana_cost)]
        if not castable:
            return []
        card = random.choice(castable)
        targets = self._pick_targets(game, player, card)
        return [(card, targets)]

    def choose_attackers(self, game: GameState, player: Player) -> list[Permanent]:
        eligible = [p for p in player.battlefield if p.can_attack()]
        if not eligible:
            return []
        # Randomly decide to attack with some subset
        return [a for a in eligible if random.random() > 0.4]

    def choose_blockers(self, game: GameState, player: Player, attackers: list[Permanent]) -> dict[Permanent, Permanent]:
        my_creatures = [p for p in player.battlefield if p.can_block()]
        blockers = {}
        for attacker in attackers:
            eligible = [c for c in my_creatures if c not in blockers and c.can_block()]
            if eligible and random.random() > 0.4:
                blocker = random.choice(eligible)
                blockers[blocker] = attacker
        return blockers

    def choose_mana_to_tap(self, game: GameState, player: Player, cost: int) -> list[Permanent]:
        lands = [p for p in player.battlefield if p.definition.is_land and not p.tapped]
        return lands[:cost]

    def _pick_targets(self, game: GameState, player: Player, card: CardDefinition) -> list:
        from .enums import EffectType, TargetType
        opponent = game.players[1 - game.players.index(player)]
        targets = []
        for effect in card.effects:
            if effect.target_type == TargetType.PLAYER:
                targets.append(random.choice(game.players))
            elif effect.target_type == TargetType.CREATURE:
                all_creatures = [p for pl in game.players for p in pl.battlefield if p.definition.is_creature]
                if all_creatures:
                    targets.append(random.choice(all_creatures))
            elif effect.target_type == TargetType.ANY:
                options = list(game.players) + [p for pl in game.players for p in pl.battlefield if p.definition.is_creature]
                if options:
                    targets.append(random.choice(options))
            break  # one target set per spell for now
        return targets


class GreedyAgent:
    """
    Heuristic agent:
    - Always plays a land if possible
    - Casts highest-CMC castable spell
    - Attacks with everything that won't die in trades (unless it has trample/lifelink)
    - Blocks to prevent damage when favourable
    """

    def choose_land_to_play(self, game: GameState, player: Player) -> Optional[CardDefinition]:
        lands = [c for c in player.hand if c.is_land]
        if not lands:
            return None
        # Prefer lands that add colors we need
        return lands[0]

    def choose_spells_to_cast(self, game: GameState, player: Player) -> list[tuple[CardDefinition, list]]:
        actions = []
        # Re-tap lands for any remaining mana (already done in engine, but check)
        castable = sorted(
            [c for c in player.hand if not c.is_land and player.mana_pool.can_pay(c.mana_cost)],
            key=lambda c: -c.mana_cost.cmc
        )
        # Track remaining mana locally — don't touch the real pool
        remaining = dict(player.mana_pool.pool)
        for card in castable:
            # Check against remaining (not mutated pool)
            from .player import ManaPool
            temp_pool = ManaPool()
            temp_pool.pool = dict(remaining)
            if temp_pool.can_pay(card.mana_cost):
                targets = self._pick_best_targets(game, player, card)
                if self._spell_is_worth_casting(game, player, card, targets):
                    actions.append((card, targets))
                    temp_pool.pay(card.mana_cost)
                    remaining = dict(temp_pool.pool)
        return actions

    def choose_attackers(self, game: GameState, player: Player) -> list[Permanent]:
        opponent = game.defending_player
        opponent_blockers = [p for p in opponent.battlefield if p.definition.is_creature and not p.tapped]
        attackers = []

        for creature in player.battlefield:
            if not creature.can_attack():
                continue
            if not opponent_blockers:
                attackers.append(creature)
                continue
            # Check if any blocker can profitably trade
            worst_blocker = min(opponent_blockers, key=lambda b: b.power, default=None)
            if worst_blocker is None or creature.power > worst_blocker.toughness:
                attackers.append(creature)
            elif creature.has_keyword(Keyword.TRAMPLE) or creature.has_keyword(Keyword.LIFELINK):
                attackers.append(creature)
            elif creature.toughness > worst_blocker.power:
                attackers.append(creature)  # we survive

        return attackers

    def choose_blockers(self, game: GameState, player: Player, attackers: list[Permanent]) -> dict[Permanent, Permanent]:
        my_creatures = [p for p in player.battlefield if p.can_block()]
        blocks = {}

        # Sort attackers by power descending (block most dangerous first)
        for attacker in sorted(attackers, key=lambda a: -a.power):
            best_blocker = None
            best_score = -999
            for blocker in my_creatures:
                if blocker in blocks:
                    continue
                from .combat import declare_legal_blocks
                if not declare_legal_blocks(attacker, [blocker]):
                    continue
                # Score: prefer blockers that kill attacker and survive
                kills_attacker = blocker.power >= attacker.toughness
                survives = blocker.toughness > attacker.power
                score = (2 if kills_attacker else 0) + (1 if survives else -1)
                if score > best_score:
                    best_score = score
                    best_blocker = blocker

            # Only block if we gain something
            if best_blocker and best_score >= 0:
                blocks[best_blocker] = attacker

        return blocks

    def choose_mana_to_tap(self, game: GameState, player: Player, cost: int) -> list[Permanent]:
        lands = [p for p in player.battlefield if p.definition.is_land and not p.tapped]
        return lands[:cost]

    def _pick_best_targets(self, game: GameState, player: Player, card: CardDefinition) -> list:
        from .enums import EffectType, TargetType
        opponent = game.players[1 - game.players.index(player)]
        targets = []
        for effect in card.effects:
            if effect.target_type == TargetType.PLAYER:
                targets.append(opponent)
            elif effect.target_type == TargetType.CREATURE:
                # Target biggest threat on opponent's side
                opp_creatures = sorted(
                    [p for p in opponent.battlefield if p.definition.is_creature],
                    key=lambda c: -(c.power + c.toughness)
                )
                if opp_creatures:
                    targets.append(opp_creatures[0])
            elif effect.target_type == TargetType.ANY:
                targets.append(opponent)
            break
        return targets

    def _spell_is_worth_casting(self, game, player, card, targets) -> bool:
        # Always cast creatures and removal; skip spells with no valid targets
        from .enums import EffectType
        if card.is_creature:
            return True
        if not card.effects:
            return False
        for effect in card.effects:
            if not targets and effect.target_type.value != "player":
                return False
        return True
