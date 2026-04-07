"""
Oracle text parser — converts free-text card oracle_text into structured Effects.

This is the core of the 'plays any card' system. v1 handles common patterns;
more patterns can be added incrementally without touching the game engine.

Design: regex-based pattern matching, most specific patterns first.
Each pattern returns a list of Effect objects.
"""
from __future__ import annotations
import re
from .enums import EffectType, TargetType, Keyword
from .card import Effect

# Map text keywords to Keyword enum
KEYWORD_TEXT_MAP = {
    "flying": Keyword.FLYING,
    "trample": Keyword.TRAMPLE,
    "first strike": Keyword.FIRST_STRIKE,
    "double strike": Keyword.DOUBLE_STRIKE,
    "vigilance": Keyword.VIGILANCE,
    "lifelink": Keyword.LIFELINK,
    "deathtouch": Keyword.DEATHTOUCH,
    "haste": Keyword.HASTE,
    "reach": Keyword.REACH,
    "indestructible": Keyword.INDESTRUCTIBLE,
    "hexproof": Keyword.HEXPROOF,
    "flash": Keyword.FLASH,
}

# Patterns: (compiled regex, handler fn) — checked in order
_PATTERNS: list[tuple[re.Pattern, callable]] = []


def _pattern(regex: str):
    def decorator(fn):
        _PATTERNS.append((re.compile(regex, re.IGNORECASE), fn))
        return fn
    return decorator


# ── Damage ────────────────────────────────────────────────────────────────────

@_pattern(r"deals? (\d+) damage to (?:any target|target player or planeswalker|target opponent)")
def _damage_any_target(m):
    return [Effect(EffectType.DEAL_DAMAGE, value=int(m.group(1)), target_type=TargetType.ANY)]

@_pattern(r"deals? (\d+) damage to target creature")
def _damage_creature(m):
    return [Effect(EffectType.DEAL_DAMAGE, value=int(m.group(1)), target_type=TargetType.CREATURE)]

@_pattern(r"deals? (\d+) damage to target player")
def _damage_player(m):
    return [Effect(EffectType.DEAL_DAMAGE, value=int(m.group(1)), target_type=TargetType.PLAYER)]

@_pattern(r"deals? (\d+) damage to each (?:opponent|player)")
def _damage_each_player(m):
    return [Effect(EffectType.DEAL_DAMAGE, value=int(m.group(1)), target_type=TargetType.PLAYER)]

@_pattern(r"deals? (\d+) damage to target creature or player")
def _damage_creature_or_player(m):
    return [Effect(EffectType.DEAL_DAMAGE, value=int(m.group(1)), target_type=TargetType.ANY)]


# ── Life ──────────────────────────────────────────────────────────────────────

@_pattern(r"you gain (\d+) life")
def _gain_life(m):
    return [Effect(EffectType.GAIN_LIFE, value=int(m.group(1)))]

@_pattern(r"target player (?:gains|loses) (\d+) life")
def _target_life(m):
    kw = m.group(0)
    etype = EffectType.GAIN_LIFE if "gains" in kw else EffectType.LOSE_LIFE
    return [Effect(etype, value=int(m.group(1)), target_type=TargetType.PLAYER)]

@_pattern(r"each opponent loses (\d+) life")
def _each_opponent_loses(m):
    return [Effect(EffectType.LOSE_LIFE, value=int(m.group(1)), target_type=TargetType.PLAYER)]


# ── Draw ──────────────────────────────────────────────────────────────────────

@_pattern(r"draw (?:a|(\d+)) card")
def _draw(m):
    n = int(m.group(1)) if m.group(1) else 1
    return [Effect(EffectType.DRAW_CARDS, value=n)]

@_pattern(r"each player draws (\d+) card")
def _each_draws(m):
    return [Effect(EffectType.DRAW_CARDS, value=int(m.group(1)))]


# ── Destroy / Exile ───────────────────────────────────────────────────────────

@_pattern(r"destroy target creature")
def _destroy_creature(m):
    return [Effect(EffectType.DESTROY_PERMANENT, target_type=TargetType.CREATURE)]

@_pattern(r"destroy target (?:artifact|enchantment|permanent|nonland permanent)")
def _destroy_permanent(m):
    return [Effect(EffectType.DESTROY_PERMANENT, target_type=TargetType.PERMANENT)]

@_pattern(r"exile target creature")
def _exile_creature(m):
    return [Effect(EffectType.EXILE_PERMANENT, target_type=TargetType.CREATURE)]

@_pattern(r"exile target permanent")
def _exile_permanent(m):
    return [Effect(EffectType.EXILE_PERMANENT, target_type=TargetType.PERMANENT)]


# ── Counter ───────────────────────────────────────────────────────────────────

@_pattern(r"counter target spell")
def _counter_spell(m):
    return [Effect(EffectType.COUNTER_SPELL, target_type=TargetType.SPELL)]


# ── Pump ──────────────────────────────────────────────────────────────────────

@_pattern(r"target creature gets \+(\d+)/\+(\d+) until end of turn")
def _pump_target(m):
    return [Effect(EffectType.PUMP, value=int(m.group(1)), value2=int(m.group(2)), target_type=TargetType.CREATURE)]

@_pattern(r"creatures? you control get \+(\d+)/\+(\d+) until end of turn")
def _pump_all(m):
    return [Effect(EffectType.PUMP, value=int(m.group(1)), value2=int(m.group(2)), target_type=TargetType.CREATURE)]


# ── Public API ────────────────────────────────────────────────────────────────

def parse_keywords(oracle_text: str, mana_cost_str: str = "") -> frozenset[Keyword]:
    """Extract keyword abilities from oracle text."""
    found = set()
    text_lower = oracle_text.lower()
    for kw_text, kw_enum in KEYWORD_TEXT_MAP.items():
        # Match as a standalone word/phrase (at line start or after newline)
        if re.search(r'(^|\n)' + re.escape(kw_text), text_lower):
            found.add(kw_enum)
    # Flash from mana cost doesn't apply; flash in oracle text does
    return frozenset(found)


def parse_effects(oracle_text: str) -> list[Effect]:
    """
    Parse oracle text into a list of Effects.
    Unrecognized text is silently ignored (graceful degradation).
    """
    effects = []
    for pattern, handler in _PATTERNS:
        for match in pattern.finditer(oracle_text):
            try:
                effects.extend(handler(match))
            except Exception:
                pass
    return effects


def parse_mana_cost(cost_str: str) -> tuple[int, dict[str, int], float]:
    """
    Parse '{2}{R}{R}' → (generic=2, pips={R:2}, cmc=4.0)
    Returns (generic, pips, cmc).
    """
    if not cost_str:
        return 0, {}, 0.0

    generic = 0
    pips: dict[str, int] = {}
    cmc = 0.0

    for token in re.findall(r'\{([^}]+)\}', cost_str):
        if token.isdigit():
            n = int(token)
            generic += n
            cmc += n
        elif token == "X":
            pass  # X costs handled separately
        elif "/" in token:
            # Hybrid mana e.g. {R/G} — treat as 1 of either color, cmc=1
            colors = token.split("/")
            c = colors[0]
            pips[c] = pips.get(c, 0) + 1
            cmc += 1
        else:
            pips[token] = pips.get(token, 0) + 1
            cmc += 1

    return generic, pips, cmc
