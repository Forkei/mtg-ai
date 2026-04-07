"""
Turn engine — drives the full turn structure (untap → cleanup).
Calls into an Agent interface for player decisions.
This keeps game logic separate from AI/player logic.
"""
from __future__ import annotations
from typing import Protocol, Optional
from .game_state import GameState
from .player import Player
from .permanent import Permanent
from .card import CardDefinition
from .enums import Step, Keyword
from .combat import resolve_combat_damage, declare_legal_blocks
from .static_layer import refresh_static_mods


class Agent(Protocol):
    """
    Interface every player controller must implement.
    All decision methods return None to pass/do nothing.
    """

    def choose_attackers(self, game: GameState, player: Player) -> list[Permanent]:
        """Return list of creatures to attack with."""
        ...

    def choose_blockers(self, game: GameState, player: Player, attackers: list[Permanent]) -> dict[Permanent, Permanent]:
        """Return mapping of {blocker: attacker}."""
        ...

    def choose_land_to_play(self, game: GameState, player: Player) -> Optional[CardDefinition]:
        """Return a land card from hand to play, or None."""
        ...

    def choose_spells_to_cast(self, game: GameState, player: Player) -> list[tuple[CardDefinition, list]]:
        """Return list of (card, targets) to cast this main phase. Empty = pass."""
        ...

    def choose_mana_to_tap(self, game: GameState, player: Player, cost: int) -> list[Permanent]:
        """Return lands to tap to generate mana for a spell."""
        ...


class TurnEngine:
    def __init__(self, game: GameState, agents: dict[Player, Agent]):
        self.game = game
        self.agents = agents

    def run_game(self, max_turns: int = 200) -> Optional[Player]:
        """Run until game over or max_turns. Returns winner or None (draw)."""
        g = self.game
        for p in g.players:
            p.shuffle_library()
            p.draw(7)  # opening hand (no mulligans in v1)

        while not g.game_over and g.turn_number <= max_turns:
            self._run_turn()

        return g.winner

    def _run_turn(self) -> None:
        g = self.game
        ap = g.active_player
        agent = self.agents[ap]

        # ── Untap ─────────────────────────────────────────────────────────────
        g.current_step = Step.UNTAP
        ap.untap_all()
        ap.clear_summoning_sickness()
        ap.reset_turn_tracking()
        g._log("--- Untap ---")

        # ── Upkeep ────────────────────────────────────────────────────────────
        g.current_step = Step.UPKEEP
        g._log("--- Upkeep ---")
        g.trigger_bus.fire("beginning_of_upkeep", controller=ap)
        self._drain_triggers()

        # ── Draw ──────────────────────────────────────────────────────────────
        g.current_step = Step.DRAW
        if g.turn_number > 1 or g.active_player_idx != 0:
            # First player skips draw on turn 1
            ap.draw(1)
            g._log(f"--- Draw: {ap.name} draws (hand={len(ap.hand)}) ---")

        g.check_state_based_actions()
        if g.game_over:
            return

        # ── Precombat Main ────────────────────────────────────────────────────
        g.current_step = Step.PRECOMBAT_MAIN
        g._log("--- Main Phase 1 ---")
        self._run_main_phase(ap, agent)
        if g.game_over:
            return

        # ── Combat ────────────────────────────────────────────────────────────
        self._run_combat(ap, agent)
        if g.game_over:
            return

        # ── Postcombat Main ───────────────────────────────────────────────────
        g.current_step = Step.POSTCOMBAT_MAIN
        g._log("--- Main Phase 2 ---")
        self._run_main_phase(ap, agent)
        if g.game_over:
            return

        # ── End / Cleanup ─────────────────────────────────────────────────────
        g.current_step = Step.END
        g._log("--- End Step ---")
        g.trigger_bus.fire("end_of_turn", controller=ap)
        self._drain_triggers()

        g.current_step = Step.CLEANUP
        g.end_of_turn_cleanup()
        g._log("--- Cleanup ---")

        g.advance_turn()

    def _run_main_phase(self, ap: Player, agent: Agent) -> None:
        g = self.game
        refresh_static_mods(g)

        # Play a land (once per turn)
        if ap.lands_played_this_turn == 0:
            land = agent.choose_land_to_play(g, ap)
            if land:
                ap.hand.remove(land)
                g.put_permanent_on_battlefield(land, ap)
                ap.lands_played_this_turn += 1
                g._log(f"  {ap.name} plays {land.name}")

        # Tap lands for mana then cast spells, repeat until agent passes
        self._tap_and_cast_loop(ap, agent)

    def _tap_and_cast_loop(self, ap: Player, agent: Agent) -> None:
        g = self.game
        # Auto-tap all untapped mana sources: lands and mana-ability creatures
        for perm in ap.battlefield:
            if perm.tapped:
                continue
            has_mana_ability = any(
                ab.get("ability_type") == "mana"
                for ab in perm.definition.schema_abilities
            )
            if perm.definition.is_land or has_mana_ability:
                g.tap_for_mana(perm, ap)

        # Ask agent for spells to cast
        actions = agent.choose_spells_to_cast(g, ap)
        for card, targets in actions:
            if card in ap.hand and ap.mana_pool.can_pay(card.mana_cost):
                if ap.cast_card(card):
                    item = __import__('mtg_sim.stack', fromlist=['StackItem']).StackItem(
                        source_card=card,
                        controller=ap,
                        effects=card.effects,
                        targets=targets,
                        label=card.name,
                    )
                    g.stack.push(item)
                    g._log(f"  {ap.name} casts {card.name}")

        # Resolve stack + any triggered abilities that fire during resolution
        while not g.stack.is_empty:
            g.resolve_stack()
            if g.game_over:
                return

    def _drain_triggers(self) -> None:
        """Resolve any triggered abilities that were just pushed onto the stack."""
        g = self.game
        while not g.stack.is_empty:
            g.resolve_stack()
            if g.game_over:
                return

    def _run_combat(self, ap: Player, agent: Agent) -> None:
        g = self.game
        dp = g.defending_player
        dp_agent = self.agents[dp]

        g.current_step = Step.DECLARE_ATTACKERS
        g._log("--- Declare Attackers ---")
        refresh_static_mods(g)
        g.trigger_bus.fire("beginning_of_combat", controller=ap)
        self._drain_triggers()

        # Attackers
        possible_attackers = [p for p in ap.battlefield if p.can_attack()]
        attackers = agent.choose_attackers(g, ap)
        attackers = [a for a in attackers if a in possible_attackers]

        if not attackers:
            g._log("  No attackers declared")
            return

        for a in attackers:
            a.attacking = True
            if not a.has_keyword(Keyword.VIGILANCE):
                a.tap()
            g._log(f"  {a.name} attacks")

        # Blockers
        g.current_step = Step.DECLARE_BLOCKERS
        g._log("--- Declare Blockers ---")
        block_map = dp_agent.choose_blockers(g, dp, attackers)

        for blocker, attacker in block_map.items():
            legal = declare_legal_blocks(attacker, [blocker])
            if legal:
                blocker.blocking = attacker
                attacker.blocked_by.append(blocker)
                g._log(f"  {blocker.name} blocks {attacker.name}")

        # Combat damage
        g.current_step = Step.COMBAT_DAMAGE
        g._log("--- Combat Damage ---")
        events = resolve_combat_damage(g)
        for e in events:
            g._log(f"  {e}")

        # Handle trample overflow
        for a in attackers:
            overflow = getattr(a, '_trample_overflow', 0)
            if overflow > 0:
                dp.life -= overflow
                g._log(f"  {overflow} trample damage to {dp.name} (life: {dp.life})")
                a._trample_overflow = 0
                if a.has_keyword(Keyword.LIFELINK):
                    ap.life += overflow

        # SBAs after damage
        g.check_state_based_actions()

        # Clear combat state
        for perm in g.all_permanents:
            perm.clear_combat()

        g.current_step = Step.END_COMBAT
        g._log("--- End of Combat ---")
