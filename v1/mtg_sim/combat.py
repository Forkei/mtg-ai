"""
Combat resolution engine.
Handles declare attackers, declare blockers, damage assignment, and trample.
"""
from __future__ import annotations
from typing import TYPE_CHECKING
from .enums import Keyword

if TYPE_CHECKING:
    from .permanent import Permanent
    from .player import Player
    from .game_state import GameState


def resolve_combat_damage(game: "GameState") -> list[str]:
    """
    Assign and deal combat damage. Returns log of events.
    First strike / double strike handled here.
    """
    log = []
    attackers = [p for p in game.active_player.battlefield if p.attacking]
    if not attackers:
        return log

    first_strikers = [a for a in attackers if a.has_keyword(Keyword.FIRST_STRIKE) or a.has_keyword(Keyword.DOUBLE_STRIKE)]
    normal = [a for a in attackers if not a.has_keyword(Keyword.FIRST_STRIKE) or a.has_keyword(Keyword.DOUBLE_STRIKE)]

    if first_strikers:
        log += _deal_damage_wave(game, first_strikers)
        game.check_state_based_actions()

    # Normal damage (includes double strikers again)
    second_wave = [a for a in attackers if not a.has_keyword(Keyword.FIRST_STRIKE) or a.has_keyword(Keyword.DOUBLE_STRIKE)]
    log += _deal_damage_wave(game, second_wave)

    return log


def _deal_damage_wave(game: "GameState", attackers: list["Permanent"]) -> list[str]:
    log = []
    defending_player = game.defending_player

    for attacker in attackers:
        if not attacker.blocked_by:
            # Unblocked — deal damage to defending player
            dmg = attacker.power
            defending_player.life -= dmg
            log.append(f"{attacker.name} deals {dmg} to {defending_player.name}")
            if attacker.has_keyword(Keyword.LIFELINK):
                attacker.controller.life += dmg
                log.append(f"  (lifelink: {attacker.controller.name} gains {dmg})")
        else:
            # Blocked — deal damage among blockers (simple: hit first blocker)
            log += _attacker_vs_blockers(attacker)

    # Blockers deal damage back to attackers
    for attacker in attackers:
        total_blocker_power = sum(b.power for b in attacker.blocked_by)
        if total_blocker_power > 0:
            attacker.damage_marked += total_blocker_power
            log.append(f"{attacker.name} takes {total_blocker_power} from blockers")

    return log


def _attacker_vs_blockers(attacker: "Permanent") -> list[str]:
    """Assign attacker's damage to blockers. Trample spills to player."""
    log = []
    blockers = list(attacker.blocked_by)
    power_left = attacker.power
    has_trample = attacker.has_keyword(Keyword.TRAMPLE)

    for blocker in blockers:
        if power_left <= 0:
            break
        # Minimum to kill blocker (or all power if not trample)
        lethal = max(0, blocker.toughness - blocker.damage_marked)
        if has_trample:
            assigned = lethal  # assign just enough to kill, rest tramples
        else:
            assigned = power_left  # dump all into first blocker

        actual = min(assigned, power_left)
        blocker.damage_marked += actual
        power_left -= actual

        if attacker.has_keyword(Keyword.LIFELINK) and actual > 0:
            attacker.controller.life += actual

        log.append(f"{attacker.name} deals {actual} to {blocker.name}")

    # Trample overflow to player
    if has_trample and power_left > 0:
        target = attacker.controller  # defending is opponent
        # find defending player
        from .game_state import GameState  # avoid circular at module level
        # power_left goes to defending player — caller passes game ref if needed
        # For now mark the overflow on the attacker for the game loop to pick up
        attacker._trample_overflow = power_left
        log.append(f"{attacker.name} tramples {power_left} to defending player")

    return log


def declare_legal_blocks(attacker: "Permanent", potential_blockers: list["Permanent"]) -> list["Permanent"]:
    """Filter which creatures can legally block this attacker."""
    legal = []
    for blocker in potential_blockers:
        if not blocker.can_block():
            continue
        # Flying restriction
        if attacker.has_keyword(Keyword.FLYING):
            if not (blocker.has_keyword(Keyword.FLYING) or blocker.has_keyword(Keyword.REACH)):
                continue
        legal.append(blocker)
    return legal
