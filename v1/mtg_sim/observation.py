"""
Game state → observation vector for RL training.

Design goals:
- Fixed-size vector (no variable-length sequences yet)
- Normalized values (all in roughly [0, 1])
- Informative enough for an agent to make good decisions
- No hand information for opponent (hidden information respected)

Vector layout (total ~200 floats):
  [0:4]     Player features (self): life/20, hand_count/7, library_count/60, lands_in_play/10
  [4:8]     Player features (opponent): life/20, hand_count/7, library_count/60, lands_in_play/10
  [8:58]    Battlefield (self): up to 10 creatures, each 5 floats
  [58:108]  Battlefield (opponent): up to 10 creatures, each 5 floats
  [108:143] Hand cards: up to 7 cards, each 5 floats
  [143:153] Mana pool: 5 colors + colorless + generic available + lands untapped
  [153:163] Game context: turn number, phase, active player, stack size, etc.
  [163:200] Padding/future use
"""
from __future__ import annotations
import numpy as np
from typing import TYPE_CHECKING
from .enums import Keyword, Step, CardType

if TYPE_CHECKING:
    from .game_state import GameState
    from .player import Player
    from .permanent import Permanent
    from .card import CardDefinition

OBS_SIZE = 335

# Keyword order for one-hot encoding (subset of keywords we track)
KEYWORD_ORDER = [
    Keyword.FLYING, Keyword.TRAMPLE, Keyword.FIRST_STRIKE,
    Keyword.DOUBLE_STRIKE, Keyword.VIGILANCE, Keyword.LIFELINK,
    Keyword.DEATHTOUCH, Keyword.HASTE, Keyword.REACH, Keyword.INDESTRUCTIBLE,
]
N_KEYWORDS = len(KEYWORD_ORDER)  # 10

# Creature encoding: [power/10, toughness/10, damage/10, tapped, has_ss, *keywords(10)]
# = 5 + 10 = 15 floats per creature
CREATURE_FLOATS = 5 + N_KEYWORDS  # 15
MAX_CREATURES = 7   # per player
MAX_HAND = 7        # cards in hand

# Card encoding: [cmc/10, is_creature, is_instant, is_sorcery, is_land, *keywords(10)]
# = 5 + 10 = 15 floats per card
CARD_FLOATS = 5 + N_KEYWORDS  # 15

STEP_ORDER = [
    Step.UNTAP, Step.UPKEEP, Step.DRAW, Step.PRECOMBAT_MAIN,
    Step.BEGIN_COMBAT, Step.DECLARE_ATTACKERS, Step.DECLARE_BLOCKERS,
    Step.COMBAT_DAMAGE, Step.END_COMBAT, Step.POSTCOMBAT_MAIN,
    Step.END, Step.CLEANUP,
]


def encode_creature(perm: "Permanent") -> np.ndarray:
    vec = np.zeros(CREATURE_FLOATS, dtype=np.float32)
    vec[0] = min(perm.power, 20) / 20.0
    vec[1] = min(perm.toughness, 20) / 20.0
    vec[2] = min(perm.damage_marked, 20) / 20.0
    vec[3] = float(perm.tapped)
    vec[4] = float(perm.has_summoning_sickness)
    for i, kw in enumerate(KEYWORD_ORDER):
        vec[5 + i] = float(perm.has_keyword(kw))
    return vec


def encode_card(card: "CardDefinition") -> np.ndarray:
    vec = np.zeros(CARD_FLOATS, dtype=np.float32)
    vec[0] = min(card.mana_cost.cmc, 10) / 10.0
    vec[1] = float(CardType.CREATURE in card.card_types)
    vec[2] = float(CardType.INSTANT in card.card_types)
    vec[3] = float(CardType.SORCERY in card.card_types)
    vec[4] = float(CardType.LAND in card.card_types)
    for i, kw in enumerate(KEYWORD_ORDER):
        vec[5 + i] = float(kw in card.keywords)
    return vec


def encode_player(player: "Player", is_active: bool) -> np.ndarray:
    """4-float player summary."""
    return np.array([
        max(player.life, 0) / 40.0,          # normalized to starting life
        len(player.hand) / 7.0,
        len(player.library) / 60.0,
        len(player.lands()) / 10.0,
    ], dtype=np.float32)


def game_to_obs(game: "GameState", perspective: "Player") -> np.ndarray:
    """
    Build observation vector from perspective of `perspective` player.
    This is what the RL agent sees as input.
    """
    from .static_layer import refresh_static_mods
    refresh_static_mods(game)
    obs = np.zeros(OBS_SIZE, dtype=np.float32)
    opponent = game.players[1 - game.players.index(perspective)]
    idx = 0

    # ── Player summaries ──────────────────────────────────────────────────────
    obs[idx:idx+4] = encode_player(perspective, True); idx += 4
    obs[idx:idx+4] = encode_player(opponent, False);   idx += 4

    # ── Own battlefield creatures ─────────────────────────────────────────────
    own_creatures = [p for p in perspective.battlefield if p.definition.is_creature]
    for i in range(MAX_CREATURES):
        if i < len(own_creatures):
            obs[idx:idx+CREATURE_FLOATS] = encode_creature(own_creatures[i])
        idx += CREATURE_FLOATS

    # ── Opponent battlefield creatures ────────────────────────────────────────
    opp_creatures = [p for p in opponent.battlefield if p.definition.is_creature]
    for i in range(MAX_CREATURES):
        if i < len(opp_creatures):
            obs[idx:idx+CREATURE_FLOATS] = encode_creature(opp_creatures[i])
        idx += CREATURE_FLOATS

    # ── Own hand ──────────────────────────────────────────────────────────────
    for i in range(MAX_HAND):
        if i < len(perspective.hand):
            obs[idx:idx+CARD_FLOATS] = encode_card(perspective.hand[i])
        idx += CARD_FLOATS

    # ── Mana pool ─────────────────────────────────────────────────────────────
    pool = perspective.mana_pool.pool
    for color in ["W", "U", "B", "R", "G"]:
        obs[idx] = min(pool.get(color, 0), 10) / 10.0; idx += 1
    obs[idx] = min(pool.get("C", 0), 10) / 10.0;      idx += 1
    # Untapped lands available
    untapped_lands = sum(1 for p in perspective.battlefield if p.definition.is_land and not p.tapped)
    obs[idx] = untapped_lands / 10.0; idx += 1
    # Total mana available (untapped lands + pool)
    obs[idx] = min(perspective.mana_pool.total() + untapped_lands, 15) / 15.0; idx += 1

    # ── Game context ──────────────────────────────────────────────────────────
    obs[idx] = min(game.turn_number, 20) / 20.0;           idx += 1
    is_ap = float(game.active_player == perspective)
    obs[idx] = is_ap;                                       idx += 1
    # Current step one-hot (compressed to single float for now)
    step_idx = STEP_ORDER.index(game.current_step) if game.current_step in STEP_ORDER else 0
    obs[idx] = step_idx / len(STEP_ORDER);                  idx += 1
    obs[idx] = len(game.stack) / 5.0;                      idx += 1

    return obs


# ── Action space ──────────────────────────────────────────────────────────────
"""
Actions are discrete. We use a flat action index.

Action categories:
  PASS          (1 action)   — pass priority / end phase
  PLAY_LAND_i   (7 actions)  — play land at hand index i
  CAST_SPELL_i  (7 actions)  — cast spell at hand index i (engine picks targets)
  ATTACK_MASK   (7 actions)  — toggle creature i as attacker (multi-select via bitmask)
  BLOCK_j_WITH_i (7x7=49)   — assign blocker i to block attacker j

Total: 1 + 7 + 7 + 7 + 49 = 71 discrete actions

In practice we'll mask illegal actions before sampling.
"""

ACTION_PASS = 0
ACTION_PLAY_LAND_BASE = 1          # 1..7
ACTION_CAST_SPELL_BASE = 8         # 8..14
ACTION_ATTACK_BASE = 15            # 15..21  (toggle attacker slot i)
ACTION_BLOCK_BASE = 22             # 22..70  (block[j*7 + i]: blocker i blocks attacker j)

N_ACTIONS = 71
MAX_ATTACKERS = 7
MAX_BLOCKERS = 7


def get_legal_action_mask(game: "GameState", player: "Player") -> np.ndarray:
    """
    Returns boolean mask of shape (N_ACTIONS,).
    True = action is legal right now.
    """
    mask = np.zeros(N_ACTIONS, dtype=bool)
    mask[ACTION_PASS] = True  # always legal

    step = game.current_step

    if step in (Step.PRECOMBAT_MAIN, Step.POSTCOMBAT_MAIN) and game.active_player == player:
        # Land play
        if player.lands_played_this_turn == 0:
            for i, card in enumerate(player.hand[:MAX_HAND]):
                if card.is_land:
                    mask[ACTION_PLAY_LAND_BASE + i] = True

        # Spell casting
        for i, card in enumerate(player.hand[:MAX_HAND]):
            if not card.is_land and player.mana_pool.can_pay(card.mana_cost):
                mask[ACTION_CAST_SPELL_BASE + i] = True

    elif step == Step.DECLARE_ATTACKERS and game.active_player == player:
        creatures = [p for p in player.battlefield if p.definition.is_creature]
        for i, c in enumerate(creatures[:MAX_ATTACKERS]):
            if c.can_attack():
                mask[ACTION_ATTACK_BASE + i] = True

    elif step == Step.DECLARE_BLOCKERS and game.active_player != player:
        attackers = [p for p in game.active_player.battlefield if p.attacking]
        my_creatures = [p for p in player.battlefield if p.can_block()]
        for j, attacker in enumerate(attackers[:MAX_ATTACKERS]):
            from .combat import declare_legal_blocks
            for i, blocker in enumerate(my_creatures[:MAX_BLOCKERS]):
                if declare_legal_blocks(attacker, [blocker]):
                    mask[ACTION_BLOCK_BASE + j * MAX_BLOCKERS + i] = True

    return mask


def decode_action(action: int, game: "GameState", player: "Player"):
    """
    Convert action index → (action_type, payload) tuple.
    payload depends on type:
      PASS      → None
      PLAY_LAND → CardDefinition
      CAST      → (CardDefinition, targets)
      ATTACK    → list[Permanent]
      BLOCK     → dict[Permanent, Permanent]
    """
    if action == ACTION_PASS:
        return ("pass", None)

    if ACTION_PLAY_LAND_BASE <= action < ACTION_CAST_SPELL_BASE:
        i = action - ACTION_PLAY_LAND_BASE
        if i < len(player.hand):
            return ("play_land", player.hand[i])

    if ACTION_CAST_SPELL_BASE <= action < ACTION_ATTACK_BASE:
        i = action - ACTION_CAST_SPELL_BASE
        if i < len(player.hand):
            card = player.hand[i]
            # Auto-target: pick best opponent target (greedy heuristic)
            from .agents import GreedyAgent
            targets = GreedyAgent()._pick_best_targets(game, player, card)
            return ("cast", (card, targets))

    if ACTION_ATTACK_BASE <= action < ACTION_BLOCK_BASE:
        i = action - ACTION_ATTACK_BASE
        creatures = [p for p in player.battlefield if p.definition.is_creature]
        if i < len(creatures):
            return ("attack", [creatures[i]])

    if action >= ACTION_BLOCK_BASE:
        idx = action - ACTION_BLOCK_BASE
        j = idx // MAX_BLOCKERS
        i = idx % MAX_BLOCKERS
        attackers = [p for p in game.active_player.battlefield if p.attacking]
        my_creatures = [p for p in player.battlefield if p.can_block()]
        if j < len(attackers) and i < len(my_creatures):
            return ("block", {my_creatures[i]: attackers[j]})

    return ("pass", None)
