"""
MTG RL Environment — Gymnasium-compatible interface.

Follows the gymnasium.Env API so it works with standard RL libraries
(stable-baselines3, RLlib, CleanRL, etc.).

Self-play: both players are the same agent type; the "opponent" is a frozen
copy of the agent from a previous checkpoint (will be implemented in trainer.py).

Observation: flat numpy vector from observation.py
Action:      discrete integer from observation.py action space
Reward:      shaped to encourage winning efficiently
"""
from __future__ import annotations
import numpy as np
from typing import Optional, Any
from .game_state import GameState
from .player import Player
from .permanent import Permanent
from .observation import (
    game_to_obs, get_legal_action_mask, decode_action,
    OBS_SIZE, N_ACTIONS,
    ACTION_PASS, ACTION_PLAY_LAND_BASE, ACTION_CAST_SPELL_BASE,
    ACTION_ATTACK_BASE, ACTION_BLOCK_BASE, MAX_ATTACKERS, MAX_BLOCKERS,
)
from .enums import Step


class MTGEnv:
    """
    Single-agent view of a 2-player MTG game.
    The learning agent always plays as player 0.
    The opponent agent is injected and can be swapped for self-play.
    """

    metadata = {"render_modes": ["ansi"]}

    def __init__(self, deck_fn, opponent_agent, max_turns: int = 200):
        """
        deck_fn:        callable() → list[CardDefinition]  (new deck each game)
        opponent_agent: Agent instance (RandomAgent / GreedyAgent / policy)
        """
        self.deck_fn = deck_fn
        self.opponent_agent = opponent_agent
        self.max_turns = max_turns

        # Gymnasium spaces (duck-typed, no gym dependency required)
        self.observation_space_shape = (OBS_SIZE,)
        self.action_space_n = N_ACTIONS

        self.game: Optional[GameState] = None
        self.agent_player: Optional[Player] = None
        self.opp_player: Optional[Player] = None
        self._pending_attackers: list[Permanent] = []
        self._episode_reward: float = 0.0
        self._prev_opp_life: int = 20
        self._prev_agent_life: int = 20
        self._prev_opp_creatures: int = 0

    # ── Gymnasium API ─────────────────────────────────────────────────────────

    def reset(self, seed: Optional[int] = None) -> tuple[np.ndarray, dict]:
        if seed is not None:
            import random; random.seed(seed)
            np.random.seed(seed)

        self.agent_player = Player("Agent", self.deck_fn())
        self.opp_player   = Player("Opponent", self.deck_fn())
        self.game         = GameState(self.agent_player, self.opp_player)
        self._pending_attackers = []
        self._episode_reward = 0.0

        self.agent_player.shuffle_library()
        self.opp_player.shuffle_library()
        self.agent_player.draw(7)
        self.opp_player.draw(7)
        self._prev_opp_life = self.opp_player.life
        self._prev_agent_life = self.agent_player.life
        self._prev_opp_creatures = 0

        self._advance_to_agent_decision()
        return self._obs(), {"legal_mask": self._mask()}

    def step(self, action: int) -> tuple[np.ndarray, float, bool, bool, dict]:
        """
        Apply action, advance game until agent has another decision or game ends.
        Returns (obs, reward, terminated, truncated, info).
        """
        assert self.game and not self.game.game_over

        reward = self._apply_action(action)
        reward += self._shaped_reward()
        self._episode_reward += reward

        # Advance until agent needs to act again (or game ends)
        self._advance_to_agent_decision()

        terminated = self.game.game_over
        truncated  = self.game.turn_number > self.max_turns

        if terminated:
            reward += self._terminal_reward()
            self._episode_reward += self._terminal_reward()

        info = {
            "legal_mask": self._mask(),
            "turn": self.game.turn_number,
            "agent_life": self.agent_player.life,
            "opp_life": self.opp_player.life,
            "winner": self.game.winner.name if self.game.winner else None,
        }
        return self._obs(), reward, terminated, truncated, info

    def render(self) -> str:
        if not self.game:
            return "No game in progress"
        g = self.game
        ap = self.agent_player
        op = self.opp_player
        lines = [
            f"Turn {g.turn_number} | Step: {g.current_step.value}",
            f"  Agent   [{ap.name}]: {ap.life} life | hand={len(ap.hand)} | bf={len(ap.battlefield)}",
            f"  Opponent[{op.name}]: {op.life} life | hand={len(op.hand)} | bf={len(op.battlefield)}",
            f"  Agent creatures:   {[str(p) for p in ap.battlefield if p.definition.is_creature]}",
            f"  Opponent creatures:{[str(p) for p in op.battlefield if p.definition.is_creature]}",
            f"  Agent hand:        {[c.name for c in ap.hand]}",
        ]
        return "\n".join(lines)

    # ── Internal helpers ──────────────────────────────────────────────────────

    def _obs(self) -> np.ndarray:
        return game_to_obs(self.game, self.agent_player)

    def _mask(self) -> np.ndarray:
        return get_legal_action_mask(self.game, self.agent_player)

    def _apply_action(self, action: int) -> float:
        """Apply agent's chosen action. Returns immediate reward."""
        g = self.game
        ap = self.agent_player
        reward = 0.0

        action_type, payload = decode_action(action, g, ap)

        if action_type == "pass":
            self._do_pass()

        elif action_type == "play_land":
            card = payload
            if card and card in ap.hand:
                ap.hand.remove(card)
                g.put_permanent_on_battlefield(card, ap)
                ap.lands_played_this_turn += 1
                reward += 0.01  # small reward for developing mana

        elif action_type == "cast":
            card, targets = payload
            if card in ap.hand and ap.mana_pool.can_pay(card.mana_cost):
                from .stack import StackItem
                if ap.cast_card(card):
                    item = StackItem(source_card=card, controller=ap, effects=card.effects, targets=targets, label=card.name)
                    g.stack.push(item)
                    while not g.stack.is_empty:
                        g.resolve_stack()
                    reward += 0.02

        elif action_type == "attack":
            attackers = payload
            for a in attackers:
                if a.can_attack():
                    a.attacking = True
                    from .enums import Keyword
                    if not a.has_keyword(Keyword.VIGILANCE):
                        a.tap()
            self._pending_attackers = [a for a in ap.battlefield if a.attacking]

        elif action_type == "block":
            block_map = payload  # {blocker: attacker}
            for blocker, attacker in block_map.items():
                blocker.blocking = attacker
                attacker.blocked_by.append(blocker)

        g.check_state_based_actions()
        return reward

    def _do_pass(self) -> None:
        """Advance the step when agent passes."""
        g = self.game
        step_order = [
            Step.UNTAP, Step.UPKEEP, Step.DRAW,
            Step.PRECOMBAT_MAIN,
            Step.BEGIN_COMBAT, Step.DECLARE_ATTACKERS, Step.DECLARE_BLOCKERS,
            Step.COMBAT_DAMAGE, Step.END_COMBAT,
            Step.POSTCOMBAT_MAIN,
            Step.END, Step.CLEANUP,
        ]
        idx = step_order.index(g.current_step) if g.current_step in step_order else 0
        next_step = step_order[min(idx + 1, len(step_order) - 1)]
        g.current_step = next_step

        # Auto-handle non-decision steps
        self._run_automatic_steps()

    def _run_automatic_steps(self) -> None:
        """Run steps that don't require agent input."""
        g = self.game
        ap = g.active_player

        if g.current_step == Step.UNTAP:
            ap.untap_all()
            ap.clear_summoning_sickness()
            ap.reset_turn_tracking()

        elif g.current_step == Step.DRAW:
            if g.turn_number > 1 or g.active_player_idx != 0:
                ap.draw(1)

        elif g.current_step == Step.COMBAT_DAMAGE:
            from .combat import resolve_combat_damage
            resolve_combat_damage(g)
            # Trample overflow
            for a in [p for p in g.active_player.battlefield if p.attacking]:
                overflow = getattr(a, '_trample_overflow', 0)
                if overflow > 0:
                    g.defending_player.life -= overflow
                    a._trample_overflow = 0
            for p in g.all_permanents:
                p.clear_combat()
            g.check_state_based_actions()

        elif g.current_step == Step.CLEANUP:
            g.end_of_turn_cleanup()
            g.advance_turn()

    def _advance_to_agent_decision(self) -> None:
        """
        Run the game forward (handling opponent turns and automatic steps)
        until the agent player needs to make a decision, or the game ends.
        """
        while not self.game.game_over and self.game.turn_number <= self.max_turns:
            if self._agent_has_decision():
                return
            self._run_next_step()

    def _agent_has_decision(self) -> bool:
        """True if the agent currently needs to make a non-trivial choice."""
        g = self.game
        ap = self.agent_player
        step = g.current_step

        if g.active_player == ap:
            if step in (Step.PRECOMBAT_MAIN, Step.POSTCOMBAT_MAIN):
                # Auto-tap all untapped lands before giving agent a decision
                for perm in ap.battlefield:
                    if perm.definition.is_land and not perm.tapped:
                        g.tap_land_for_mana(perm, ap)
                return True  # can play land or cast spells
            if step == Step.DECLARE_ATTACKERS:
                return any(p.can_attack() for p in ap.battlefield if p.definition.is_creature)
        else:
            if step == Step.DECLARE_BLOCKERS:
                attackers = [p for p in g.active_player.battlefield if p.attacking]
                return bool(attackers) and any(p.can_block() for p in ap.battlefield if p.definition.is_creature)

        return False

    def _run_next_step(self) -> None:
        """Advance one step, handling opponent actions automatically."""
        g = self.game
        step_order = [
            Step.UNTAP, Step.UPKEEP, Step.DRAW,
            Step.PRECOMBAT_MAIN,
            Step.BEGIN_COMBAT, Step.DECLARE_ATTACKERS, Step.DECLARE_BLOCKERS,
            Step.COMBAT_DAMAGE, Step.END_COMBAT,
            Step.POSTCOMBAT_MAIN,
            Step.END, Step.CLEANUP,
        ]

        current = g.current_step
        ap = g.active_player
        opp = g.defending_player

        if current == Step.UNTAP:
            ap.untap_all()
            ap.clear_summoning_sickness()
            ap.reset_turn_tracking()

        elif current == Step.DRAW:
            if g.turn_number > 1 or g.active_player_idx != 0:
                ap.draw(1)

        elif current in (Step.PRECOMBAT_MAIN, Step.POSTCOMBAT_MAIN):
            if ap != self.agent_player:
                # Opponent's main phase — run opponent agent
                self._run_opponent_main(ap)

        elif current == Step.DECLARE_ATTACKERS:
            if ap != self.agent_player:
                attackers = self.opponent_agent.choose_attackers(g, ap)
                from .enums import Keyword
                for a in attackers:
                    if a.can_attack():
                        a.attacking = True
                        if not a.has_keyword(Keyword.VIGILANCE):
                            a.tap()

        elif current == Step.DECLARE_BLOCKERS:
            if ap == self.agent_player:
                # Opponent is blocking — handle automatically
                attackers = [p for p in ap.battlefield if p.attacking]
                block_map = self.opponent_agent.choose_blockers(g, opp, attackers)
                from .combat import declare_legal_blocks
                for blocker, attacker in block_map.items():
                    if declare_legal_blocks(attacker, [blocker]):
                        blocker.blocking = attacker
                        attacker.blocked_by.append(blocker)

        elif current == Step.COMBAT_DAMAGE:
            from .combat import resolve_combat_damage
            resolve_combat_damage(g)
            for a in g.all_permanents:
                overflow = getattr(a, '_trample_overflow', 0)
                if overflow > 0:
                    g.defending_player.life -= overflow
                    a._trample_overflow = 0
            for p in g.all_permanents:
                p.clear_combat()
            g.check_state_based_actions()

        elif current == Step.CLEANUP:
            g.end_of_turn_cleanup()
            g.advance_turn()
            g.current_step = Step.UNTAP
            return  # don't advance step further

        # Advance to next step
        idx = step_order.index(current) if current in step_order else 0
        g.current_step = step_order[min(idx + 1, len(step_order) - 1)]
        g.check_state_based_actions()

    def _run_opponent_main(self, ap: Player) -> None:
        """Run opponent's main phase using their agent."""
        g = self.game
        # Tap lands
        for perm in ap.battlefield:
            if perm.definition.is_land and not perm.tapped:
                g.tap_land_for_mana(perm, ap)

        # Play land
        if ap.lands_played_this_turn == 0:
            land = self.opponent_agent.choose_land_to_play(g, ap)
            if land and land in ap.hand:
                ap.hand.remove(land)
                g.put_permanent_on_battlefield(land, ap)
                ap.lands_played_this_turn += 1
                # Tap it too
                from .game_state import _land_color
                perm = ap.battlefield[-1]
                g.tap_land_for_mana(perm, ap)

        # Cast spells
        actions = self.opponent_agent.choose_spells_to_cast(g, ap)
        for card, targets in actions:
            if card in ap.hand and ap.mana_pool.can_pay(card.mana_cost):
                from .stack import StackItem
                if ap.cast_card(card):
                    item = StackItem(source_card=card, controller=ap, effects=card.effects, targets=targets, label=card.name)
                    g.stack.push(item)
        while not g.stack.is_empty:
            g.resolve_stack()
            if g.game_over:
                return

    def _shaped_reward(self) -> float:
        """
        Dense reward signal to guide learning before wins are common.
        Tracks changes in opponent life, creature counts, and life differential.
        """
        r = 0.0
        opp = self.opp_player
        ap  = self.agent_player

        # Damage dealt to opponent
        dmg_to_opp = self._prev_opp_life - opp.life
        if dmg_to_opp > 0:
            r += dmg_to_opp * 0.02

        # Damage taken (penalty)
        dmg_to_self = self._prev_agent_life - ap.life
        if dmg_to_self > 0:
            r -= dmg_to_self * 0.01

        # Opponent creatures killed
        opp_creatures_now = sum(1 for p in opp.battlefield if p.definition.is_creature)
        creatures_killed = max(0, self._prev_opp_creatures - opp_creatures_now)
        r += creatures_killed * 0.05

        # Update trackers
        self._prev_opp_life = opp.life
        self._prev_agent_life = ap.life
        self._prev_opp_creatures = opp_creatures_now

        # Life advantage signal (small, per step)
        life_adv = (ap.life - opp.life) / 40.0
        r += life_adv * 0.005

        return r

    def _terminal_reward(self) -> float:
        """Big reward for winning, penalty for losing."""
        if self.game.winner == self.agent_player:
            return 1.0
        elif self.game.winner is not None:
            return -1.0
        else:
            return 0.0  # draw / timeout
