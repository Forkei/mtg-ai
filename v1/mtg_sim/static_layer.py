"""
static_layer.py — applies continuous static effects from permanents.

Call refresh_static_mods(game) at the start of combat and before encoding
observations so that anthem effects, keyword grants, and cost reductions
are reflected correctly everywhere.

Static mods live on Permanent in separate fields (static_power_mod,
static_toughness_mod, static_keywords) so they don't interfere with
temporary pump spells cleared at end-of-turn.
"""
from __future__ import annotations
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .game_state import GameState
    from .permanent import Permanent
    from .player import Player


def refresh_static_mods(game: "GameState") -> None:
    """
    Recompute all static-effect contributions.
    Resets and reapplies every call — O(permanents²) but board is small.
    """
    # Reset static fields on every permanent
    for perm in game.all_permanents:
        perm.static_power_mod = 0
        perm.static_toughness_mod = 0
        perm.static_keywords.clear()

    # Apply each source's static abilities
    for source in game.all_permanents:
        for ab in source.definition.schema_abilities:
            if ab.get("ability_type") != "static":
                continue
            _apply_static(ab.get("effect", {}), source, game)


def _apply_static(effect: dict, source: "Permanent", game: "GameState") -> None:
    etype = effect.get("type")

    if etype == "continuous_pump":
        _do_pump(effect, source, game)

    elif etype == "grant_keyword_continuously":
        _do_grant_kw(effect, source, game)

    elif etype == "cost_reduction":
        # Tracked on the game object; cost-checking reads it at cast time
        _do_cost_reduction(effect, source, game)

    # Other static types (attack_restriction, etc.) noted but not yet
    # implemented — they're rare in the training card pool.


def _do_pump(effect: dict, source: "Permanent", game: "GameState") -> None:
    from .effect_executor import resolve_selector
    sel = effect.get("selector", {})
    power = effect.get("power", 0)
    toughness = effect.get("toughness", 0)
    ctx = {"this": source}
    targets = resolve_selector(sel, game, source.controller, ctx)
    for t in targets:
        from .permanent import Permanent
        if isinstance(t, Permanent):
            t.static_power_mod += power
            t.static_toughness_mod += toughness


def _do_grant_kw(effect: dict, source: "Permanent", game: "GameState") -> None:
    from .effect_executor import resolve_selector
    from .enums import Keyword
    sel = effect.get("selector", {})
    kw_str = effect.get("keyword", "").lower()
    try:
        kw = Keyword(kw_str)
    except ValueError:
        return
    ctx = {"this": source}
    targets = resolve_selector(sel, game, source.controller, ctx)
    for t in targets:
        from .permanent import Permanent
        if isinstance(t, Permanent):
            t.static_keywords.add(kw)


def _do_cost_reduction(effect: dict, source: "Permanent", game: "GameState") -> None:
    # Store reductions on the game object so can_pay() can read them
    reduction = effect.get("amount", {})
    generic = reduction.get("generic", 0) if isinstance(reduction, dict) else 0
    filt = effect.get("filter", "all")
    if not hasattr(game, "_cost_reductions"):
        game._cost_reductions = []
    game._cost_reductions.append({
        "source_uid": source.uid,
        "filter": filt,
        "generic": generic,
        "controller": source.controller,
    })
