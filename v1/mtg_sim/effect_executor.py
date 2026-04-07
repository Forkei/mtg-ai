"""
effect_executor.py — translates schema effect dicts into game mutations.

Entry point:
    execute_effects(effects, game, controller, context)

context dict keys:
    "this"          : Permanent  — the permanent that owns the ability
    "event_subject" : Permanent  — the permanent that caused the trigger to fire
    "pre_targets"   : list       — targets already chosen (for spells on the stack)

Target selection for triggered abilities is auto-resolved (no player prompt)
since the RL agent doesn't yet handle trigger target selection.
"""
from __future__ import annotations
import random
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .game_state import GameState
    from .player import Player
    from .permanent import Permanent


# ─────────────────────────────────────────────────────────────────────────────
# Public entry point
# ─────────────────────────────────────────────────────────────────────────────

def execute_effects(effects: list[dict], game: "GameState",
                    controller: "Player", context: dict | None = None) -> None:
    """Execute a list of schema effect dicts in order."""
    ctx = context or {}
    for effect in effects:
        _execute_one(effect, game, controller, ctx)


# ─────────────────────────────────────────────────────────────────────────────
# Selector resolution
# ─────────────────────────────────────────────────────────────────────────────

def resolve_selector(sel: dict, game: "GameState",
                     controller: "Player", ctx: dict) -> list:
    """
    Turn a selector dict into a concrete list of [Player | Permanent].
    Auto-picks targets for triggered abilities.
    """
    opponent = _opponent(game, controller)
    sel_type = sel.get("type")
    filt = sel.get("filter", "any")
    ctrl_filter = sel.get("controller")  # "you" | "opponent" | "any" | None

    if sel_type == "self":
        perm = ctx.get("this")
        return [perm] if perm else []

    if sel_type == "controller":
        return [controller]

    if sel_type == "equipped_creature":
        perm = ctx.get("this")
        return [perm.equipped_to] if perm and hasattr(perm, "equipped_to") else []

    if sel_type == "enchanted_creature":
        perm = ctx.get("this")
        return [perm.enchanted] if perm and hasattr(perm, "enchanted") else []

    if sel_type == "attacking_creatures":
        return [p for p in game.all_permanents if p.attacking]

    if sel_type == "blocking_creatures":
        return [p for p in game.all_permanents if p.blocking]

    if sel_type in ("target", "all", "each", "random"):
        pool = _build_pool(filt, game, controller, opponent, ctrl_filter, ctx)

        if sel_type == "target":
            # Auto-select: pick best target for controller
            count = sel.get("count", 1)
            if count == "any_number":
                return pool  # hit everything
            if isinstance(count, int):
                return pool[:count]
            return pool[:1]

        if sel_type == "all":
            return pool

        if sel_type == "each":
            return pool

        if sel_type == "random":
            return [random.choice(pool)] if pool else []

    return []


def _build_pool(filt: str, game: "GameState", controller: "Player",
                opponent: "Player", ctrl_filter: str | None, ctx: dict) -> list:
    """Build the candidate pool for a selector based on filter."""
    from .permanent import Permanent
    from .enums import CardType, Keyword

    all_perms = game.all_permanents

    def matches_ctrl(perm: "Permanent") -> bool:
        if ctrl_filter == "you" or ctrl_filter == "controller":
            return perm.controller is controller
        if ctrl_filter == "opponent":
            return perm.controller is opponent
        return True  # "any" or None

    if filt == "any":
        return [p for p in all_perms if matches_ctrl(p)] + [controller, opponent]

    if filt == "creature" or filt == "creature_card":
        return [p for p in all_perms
                if p.definition.is_creature and matches_ctrl(p)]

    if filt == "nonblack_creature":
        from .enums import Color
        return [p for p in all_perms
                if p.definition.is_creature
                and Color.BLACK not in p.definition.colors
                and matches_ctrl(p)]

    if filt == "tapped_creature":
        return [p for p in all_perms
                if p.definition.is_creature and p.tapped and matches_ctrl(p)]

    if filt == "player":
        pool = []
        if ctrl_filter == "opponent":
            return [opponent]
        if ctrl_filter in ("you", "controller"):
            return [controller]
        return [controller, opponent]

    if filt == "opponent":
        return [opponent]

    if filt == "permanent":
        return [p for p in all_perms if matches_ctrl(p)]

    if filt == "artifact_or_enchantment":
        return [p for p in all_perms
                if (CardType.ARTIFACT in p.definition.card_types
                    or CardType.ENCHANTMENT in p.definition.card_types)
                and matches_ctrl(p)]

    if filt == "spell":
        return list(game.stack._items)  # stack items

    if filt == "nonland":
        # Used in discard effects — items from a player's hand
        return []  # handled specially in discard

    # fallback
    return []


def _opponent(game: "GameState", controller: "Player") -> "Player":
    return game.players[1 - game.players.index(controller)]


# ─────────────────────────────────────────────────────────────────────────────
# Individual effect handlers
# ─────────────────────────────────────────────────────────────────────────────

def _execute_one(effect: dict, game: "GameState",
                 controller: "Player", ctx: dict) -> None:
    etype = effect.get("type", "unknown")

    if etype == "damage":
        _do_damage(effect, game, controller, ctx)

    elif etype == "gain_life":
        amount = _resolve_amount(effect.get("amount", 0), ctx)
        player = _resolve_player(effect.get("player", "controller"), controller, game)
        player.life += amount
        game._log(f"  {player.name} gains {amount} life ({player.life})")

    elif etype == "lose_life":
        amount = _resolve_amount(effect.get("amount", 0), ctx)
        player = _resolve_player(effect.get("player", "controller"), controller, game)
        player.life -= amount
        game._log(f"  {player.name} loses {amount} life ({player.life})")

    elif etype == "draw":
        amount = _resolve_amount(effect.get("amount", 1), ctx)
        player = _resolve_player(effect.get("player", "controller"), controller, game)
        player.draw(amount)
        game._log(f"  {player.name} draws {amount}")

    elif etype == "discard":
        _do_discard(effect, game, controller, ctx)

    elif etype == "destroy":
        sel = effect.get("selector", {})
        targets = resolve_selector(sel, game, controller, ctx)
        from .enums import Keyword
        for t in targets:
            from .permanent import Permanent
            if isinstance(t, Permanent) and t.definition.is_creature or \
               isinstance(t, Permanent):
                if not t.has_keyword(Keyword.INDESTRUCTIBLE):
                    owner = t.controller
                    game._destroy_permanent(t, owner)
                    game._log(f"  Destroyed {t.name}")

    elif etype == "exile":
        sel = effect.get("selector", {})
        targets = resolve_selector(sel, game, controller, ctx)
        from .permanent import Permanent
        for t in targets:
            if isinstance(t, Permanent):
                game._exile_permanent(t, t.controller)
                game._log(f"  Exiled {t.name}")

    elif etype == "return_to_hand":
        sel = effect.get("selector", {})
        targets = resolve_selector(sel, game, controller, ctx)
        from .permanent import Permanent
        for t in targets:
            if isinstance(t, Permanent):
                if t in t.controller.battlefield:
                    t.controller.battlefield.remove(t)
                    t.controller.hand.append(t.definition)
                    game._log(f"  {t.name} returned to hand")

    elif etype == "tap":
        sel = effect.get("selector", {})
        targets = resolve_selector(sel, game, controller, ctx)
        from .permanent import Permanent
        for t in targets:
            if isinstance(t, Permanent):
                t.tap()
                game._log(f"  {t.name} tapped")

    elif etype == "untap":
        sel = effect.get("selector", {})
        targets = resolve_selector(sel, game, controller, ctx)
        from .permanent import Permanent
        for t in targets:
            if isinstance(t, Permanent):
                t.untap()
                game._log(f"  {t.name} untapped")

    elif etype == "pump":
        _do_pump(effect, game, controller, ctx)

    elif etype == "grant_keyword":
        _do_grant_keyword(effect, game, controller, ctx)

    elif etype == "add_mana":
        _do_add_mana(effect, controller, game)

    elif etype == "create_token":
        _do_create_token(effect, game, controller, ctx)

    elif etype == "counter_spell":
        sel = effect.get("selector", {})
        targets = resolve_selector(sel, game, controller, ctx)
        from .stack import StackItem
        for t in targets:
            if isinstance(t, StackItem) and t in game.stack._items:
                game.stack._items.remove(t)
                if t.source_card:
                    t.controller.graveyard.append(t.source_card)
                game._log(f"  Countered {t}")

    elif etype == "scry":
        amount = _resolve_amount(effect.get("amount", 1), ctx)
        game._log(f"  {controller.name} scrys {amount} (auto: keep all)")

    elif etype == "mill":
        amount = _resolve_amount(effect.get("amount", 1), ctx)
        player = _resolve_player(effect.get("player", "controller"), controller, game)
        milled = player.library[:amount]
        player.library = player.library[amount:]
        player.graveyard.extend(milled)
        game._log(f"  {player.name} milled {len(milled)}")

    elif etype == "reveal":
        game._log(f"  {controller.name} reveals (auto)")

    elif etype == "reveal_top_of_library":
        # Used by Dark Confidant — store revealed card in context
        if controller.library:
            revealed = controller.library[0]
            ctx["revealed_card"] = revealed
            ctx["revealed_card_cmc"] = revealed.mana_cost.cmc
            game._log(f"  {controller.name} reveals {revealed.name} (cmc={revealed.mana_cost.cmc:.0f})")

    elif etype == "put_into_hand":
        source = effect.get("source", "")
        if source == "revealed_card" and "revealed_card" in ctx:
            card = ctx["revealed_card"]
            if card in controller.library:
                controller.library.remove(card)
            controller.hand.append(card)
            game._log(f"  {controller.name} puts {card.name} into hand")

    elif etype == "reveal_hand":
        player = _resolve_player(effect.get("player", "controller"), controller, game)
        game._log(f"  {player.name} reveals hand ({len(player.hand)} cards)")

    elif etype == "put_on_top_of_library":
        amount = _resolve_amount(effect.get("amount", 1), ctx)
        order = effect.get("order", "any")
        # Auto: put the last N cards from hand back on top
        to_put = controller.hand[-amount:] if len(controller.hand) >= amount else controller.hand[:]
        for card in to_put:
            controller.hand.remove(card)
            controller.library.insert(0, card)
        game._log(f"  {controller.name} puts {len(to_put)} card(s) on top of library")

    elif etype == "search_library":
        _do_search_library(effect, game, controller, ctx)

    elif etype == "add_counter":
        _do_add_counter(effect, game, controller, ctx)

    elif etype == "named_procedure":
        name = effect.get("name", "")
        game._log(f"  Named procedure '{name}' (not yet implemented)")

    elif etype == "unknown":
        oracle = effect.get("oracle", "")
        game._log(f"  [unknown effect]{': ' + oracle[:60] if oracle else ''}")

    else:
        game._log(f"  [unhandled effect type: {etype}]")


# ─────────────────────────────────────────────────────────────────────────────
# Complex effect helpers
# ─────────────────────────────────────────────────────────────────────────────

def _do_damage(effect: dict, game: "GameState", controller: "Player", ctx: dict):
    amount = _resolve_amount(effect.get("amount", 0), ctx)
    sel = effect.get("selector", {})
    targets = resolve_selector(sel, game, controller, ctx)
    from .player import Player
    from .permanent import Permanent
    from .enums import Keyword
    for t in targets:
        if isinstance(t, Player):
            t.life -= amount
            game._log(f"  {amount} damage to {t.name} ({t.life} life)")
            if controller_has_keyword_on_source(ctx, Keyword.LIFELINK):
                controller.life += amount
        elif isinstance(t, Permanent):
            t.damage_marked += amount
            game._log(f"  {amount} damage to {t.name}")
            if controller_has_keyword_on_source(ctx, Keyword.LIFELINK):
                controller.life += amount


def _do_discard(effect: dict, game: "GameState", controller: "Player", ctx: dict):
    from .player import Player
    amount = _resolve_amount(effect.get("amount", 1), ctx)
    player = _resolve_player(effect.get("player", "controller"), controller, game)
    mode = effect.get("mode", "choice")
    filt = effect.get("filter", None)
    chooser_str = effect.get("chooser", None)

    # Filter the hand
    hand = player.hand[:]
    if filt == "nonland":
        hand = [c for c in hand if not c.is_land]

    if not hand:
        return

    # Who chooses?
    if chooser_str == "controller" or mode == "choice":
        # Controller auto-picks: discard least valuable (lowest CMC)
        hand_sorted = sorted(hand, key=lambda c: c.mana_cost.cmc)
        to_discard = hand_sorted[:amount]
    elif mode == "random":
        to_discard = random.sample(hand, min(amount, len(hand)))
    else:
        to_discard = hand[:amount]

    for card in to_discard:
        if card in player.hand:
            player.hand.remove(card)
            player.graveyard.append(card)
            game._log(f"  {player.name} discards {card.name}")


def _do_pump(effect: dict, game: "GameState", controller: "Player", ctx: dict):
    from .permanent import Permanent
    sel = effect.get("selector", {})
    targets = resolve_selector(sel, game, controller, ctx)
    power = effect.get("power", 0)
    toughness = effect.get("toughness", 0)
    duration = effect.get("duration", "end_of_turn")
    for t in targets:
        if isinstance(t, Permanent):
            if duration == "permanent":
                t.counters["+1/+1"] = t.counters.get("+1/+1", 0) + max(power, toughness)
            else:
                t.power_mod += power
                t.toughness_mod += toughness
            game._log(f"  {t.name} gets +{power}/+{toughness}")


def _do_grant_keyword(effect: dict, game: "GameState", controller: "Player", ctx: dict):
    from .permanent import Permanent
    from .enums import Keyword
    sel = effect.get("selector", {})
    targets = resolve_selector(sel, game, controller, ctx)
    kw_str = effect.get("keyword", "").upper().replace(" ", "_")
    try:
        kw = Keyword(kw_str.lower())
    except ValueError:
        game._log(f"  [unknown keyword: {kw_str}]")
        return
    for t in targets:
        if isinstance(t, Permanent):
            t.temp_keywords.add(kw)
            game._log(f"  {t.name} gains {kw_str}")


def _do_add_mana(effect: dict, controller: "Player", game: "GameState"):
    produces = effect.get("produces", [])
    for prod in produces:
        color = prod.get("color", "C")
        amount = prod.get("amount", 1)
        if not isinstance(amount, int):
            amount = 1  # ref-based amounts default to 1 for now
        if color == "any":
            color = "G"  # default to green for auto-pick
        for _ in range(amount):
            controller.mana_pool.add(color)
    game._log(f"  {controller.name} adds mana from spell effect")


def _do_create_token(effect: dict, game: "GameState", controller: "Player", ctx: dict):
    from .card import CardDefinition, ManaCost, Effect as OldEffect
    from .enums import CardType, Keyword
    count = effect.get("count", 1)
    token_def = effect.get("token", {})
    name = token_def.get("name", "Token")
    power = token_def.get("power", 1)
    toughness = token_def.get("toughness", 1)
    kw_strings = token_def.get("keywords", [])

    kw_set = set()
    for kw_str in kw_strings:
        try:
            kw_set.add(Keyword(kw_str.lower()))
        except ValueError:
            pass

    for _ in range(count):
        token_card = CardDefinition(
            oracle_id=f"token-{name.lower()}-{id(controller)}",
            name=name,
            mana_cost=ManaCost(),
            card_types=frozenset({CardType.CREATURE}),
            subtypes=frozenset(token_def.get("subtypes", [])),
            supertypes=frozenset({"Token"}),
            colors=frozenset(),
            keywords=frozenset(kw_set),
            effects=[],
            power=power,
            toughness=toughness,
        )
        game.put_permanent_on_battlefield(token_card, controller)
    game._log(f"  {controller.name} creates {count}x {name} token(s)")


def _do_search_library(effect: dict, game: "GameState", controller: "Player", ctx: dict):
    from .enums import CardType
    filt = effect.get("filter", "")
    put = effect.get("put", "hand")
    enters_tapped = effect.get("enters_tapped", False)
    shuffle = effect.get("shuffle", False) or effect.get("then_shuffle", False)

    # Find matching card in library
    target_card = None
    if "basic_land" in filt:
        for card in controller.library:
            if card.is_land and "Basic" in card.supertypes:
                target_card = card
                break
    elif filt:
        # Generic filter: find any card matching type
        for card in controller.library:
            if filt in card.name.lower():
                target_card = card
                break

    if target_card:
        controller.library.remove(target_card)
        if put == "hand":
            controller.hand.append(target_card)
            game._log(f"  {controller.name} searches library, puts {target_card.name} in hand")
        elif put == "battlefield":
            perm = game.put_permanent_on_battlefield(target_card, controller)
            if enters_tapped:
                perm.tap()
            game._log(f"  {controller.name} puts {target_card.name} onto battlefield{' tapped' if enters_tapped else ''}")

    if shuffle:
        import random
        random.shuffle(controller.library)
        game._log(f"  {controller.name} shuffles library")


def _do_add_counter(effect: dict, game: "GameState", controller: "Player", ctx: dict):
    from .permanent import Permanent
    sel = effect.get("selector", {})
    targets = resolve_selector(sel, game, controller, ctx)
    counter = effect.get("counter", "+1/+1")
    amount = _resolve_amount(effect.get("amount", 1), ctx)
    for t in targets:
        if isinstance(t, Permanent):
            t.counters[counter] = t.counters.get(counter, 0) + amount
            game._log(f"  Added {amount}x {counter} counter to {t.name}")


# ─────────────────────────────────────────────────────────────────────────────
# Utility helpers
# ─────────────────────────────────────────────────────────────────────────────

def _resolve_amount(amount, ctx: dict) -> int:
    """Resolve a schema amount: int or {"ref": "X"} or {"ref": "revealed_card_cmc"}."""
    if isinstance(amount, int):
        return amount
    if isinstance(amount, float):
        return int(amount)
    if isinstance(amount, dict):
        ref = amount.get("ref", "")
        if ref == "X":
            return ctx.get("X", 0)
        if ref == "revealed_card_cmc":
            return int(ctx.get("revealed_card_cmc", 0))
        if ref == "power":
            perm = ctx.get("this")
            return perm.power if perm else 0
        if ref == "greatest_power_you_control":
            game = ctx.get("game")
            controller = ctx.get("controller")
            if game and controller:
                perms = [p for p in controller.battlefield if p.definition.is_creature]
                return max((p.power for p in perms), default=0)
        return 0
    return 0


def _resolve_player(player_field, controller: "Player", game: "GameState") -> "Player":
    """Resolve a 'player' field in an effect to an actual Player."""
    from .player import Player
    if isinstance(player_field, Player):
        return player_field
    if player_field == "controller" or player_field is None:
        return controller
    if player_field == "opponent":
        return _opponent(game, controller)
    if isinstance(player_field, dict):
        filt = player_field.get("filter", "")
        if "opponent" in filt:
            return _opponent(game, controller)
        return controller
    return controller


def controller_has_keyword_on_source(ctx: dict, keyword) -> bool:
    """Check if the source permanent has a keyword (e.g. lifelink on attacking creature)."""
    perm = ctx.get("this")
    if perm:
        return perm.has_keyword(keyword)
    return False
