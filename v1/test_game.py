"""
Quick smoke test — builds two simple decks from hardcoded card definitions
and runs a game without needing the 2.5 GB JSON file.
"""
from mtg_sim.card import CardDefinition, ManaCost
from mtg_sim.enums import CardType, Color, Keyword, EffectType, TargetType
from mtg_sim.card import Effect
from mtg_sim.player import Player
from mtg_sim.game_state import GameState
from mtg_sim.turn_engine import TurnEngine
from mtg_sim.agents import GreedyAgent, RandomAgent


# ── Hardcoded card definitions ─────────────────────────────────────────────────

def make_basic_land(name: str, color: str) -> CardDefinition:
    return CardDefinition(
        oracle_id=f"basic-{name.lower()}",
        name=name,
        mana_cost=ManaCost(),
        card_types=frozenset([CardType.LAND]),
        subtypes=frozenset([name]),
        supertypes=frozenset(["Basic"]),
        colors=frozenset(),
        keywords=frozenset(),
        effects=[],
        oracle_text=f"({{T}}: Add {{{color}}}.)",
    )


def make_creature(name: str, cost_str: str, power: int, toughness: int,
                  keywords: list[Keyword] = None, oracle_id: str = None) -> CardDefinition:
    from mtg_sim.oracle_parser import parse_mana_cost
    generic, pips, cmc = parse_mana_cost(cost_str)
    return CardDefinition(
        oracle_id=oracle_id or name.lower().replace(" ", "-"),
        name=name,
        mana_cost=ManaCost(generic=generic, pips=pips, cmc=cmc),
        card_types=frozenset([CardType.CREATURE]),
        subtypes=frozenset(),
        supertypes=frozenset(),
        colors=frozenset(),
        keywords=frozenset(keywords or []),
        effects=[],
        power=power,
        toughness=toughness,
    )


def make_spell(name: str, cost_str: str, effects: list[Effect],
               is_instant: bool = True, oracle_id: str = None) -> CardDefinition:
    from mtg_sim.oracle_parser import parse_mana_cost
    generic, pips, cmc = parse_mana_cost(cost_str)
    ctype = CardType.INSTANT if is_instant else CardType.SORCERY
    return CardDefinition(
        oracle_id=oracle_id or name.lower().replace(" ", "-"),
        name=name,
        mana_cost=ManaCost(generic=generic, pips=pips, cmc=cmc),
        card_types=frozenset([ctype]),
        subtypes=frozenset(),
        supertypes=frozenset(),
        colors=frozenset(),
        keywords=frozenset(),
        effects=effects,
    )


# ── Card pool ──────────────────────────────────────────────────────────────────

MOUNTAIN = make_basic_land("Mountain", "R")
FOREST = make_basic_land("Forest", "G")
PLAINS = make_basic_land("Plains", "W")

GOBLIN_GUIDE = make_creature("Goblin Guide", "{R}", 2, 2, [Keyword.HASTE])
MONASTERY_SWIFTSPEAR = make_creature("Monastery Swiftspear", "{R}", 1, 2, [Keyword.HASTE])
TARMOGOYF = make_creature("Tarmogoyf", "{1}{G}", 2, 3)
BANESLAYER_ANGEL = make_creature("Baneslayer Angel", "{3}{W}{W}", 5, 5,
                                  [Keyword.FLYING, Keyword.FIRST_STRIKE, Keyword.LIFELINK])
LLANOWAR_ELVES = make_creature("Llanowar Elves", "{G}", 1, 1)
BIRDS_OF_PARADISE = make_creature("Birds of Paradise", "{G}", 0, 1, [Keyword.FLYING])

LIGHTNING_BOLT = make_spell(
    "Lightning Bolt", "{R}",
    [Effect(EffectType.DEAL_DAMAGE, value=3, target_type=TargetType.ANY)]
)
GIANT_GROWTH = make_spell(
    "Giant Growth", "{G}",
    [Effect(EffectType.PUMP, value=3, value2=3, target_type=TargetType.CREATURE)]
)
SHOCK = make_spell(
    "Shock", "{R}",
    [Effect(EffectType.DEAL_DAMAGE, value=2, target_type=TargetType.ANY)]
)
ANCESTRAL_VISION = make_spell(
    "Divination", "{2}{U}",
    [Effect(EffectType.DRAW_CARDS, value=2)],
    is_instant=False
)


def build_red_aggro() -> list[CardDefinition]:
    return (
        [MOUNTAIN] * 20 +
        [GOBLIN_GUIDE] * 4 +
        [MONASTERY_SWIFTSPEAR] * 4 +
        [LIGHTNING_BOLT] * 4 +
        [SHOCK] * 4 +
        [TARMOGOYF] * 4  # splash for spice
    )


def build_green_white() -> list[CardDefinition]:
    return (
        [FOREST] * 10 +
        [PLAINS] * 10 +
        [LLANOWAR_ELVES] * 4 +
        [TARMOGOYF] * 4 +
        [BANESLAYER_ANGEL] * 4 +
        [GIANT_GROWTH] * 4 +
        [BIRDS_OF_PARADISE] * 4
    )


# ── Run a game ─────────────────────────────────────────────────────────────────

def run_game(verbose: bool = True) -> str:
    p1 = Player("Red Aggro", build_red_aggro())
    p2 = Player("GW Midrange", build_green_white())

    game = GameState(p1, p2)
    agents = {
        p1: GreedyAgent(),
        p2: GreedyAgent(),
    }
    engine = TurnEngine(game, agents)
    winner = engine.run_game(max_turns=100)

    if verbose:
        print("\n=== GAME LOG ===")
        for line in game.log:
            print(line)
        print(f"\n=== RESULT: {winner.name if winner else 'Draw'} wins after {game.turn_number} turns ===")
        print(f"  {p1.name}: {p1.life} life")
        print(f"  {p2.name}: {p2.life} life")

    return winner.name if winner else "Draw"


def run_n_games(n: int = 100) -> None:
    """Run N games and report win rates."""
    results = {"Red Aggro": 0, "GW Midrange": 0, "Draw": 0}
    for i in range(n):
        p1 = Player("Red Aggro", build_red_aggro())
        p2 = Player("GW Midrange", build_green_white())
        game = GameState(p1, p2)
        agents = {p1: GreedyAgent(), p2: RandomAgent()}
        engine = TurnEngine(game, agents)
        winner = engine.run_game(max_turns=100)
        key = winner.name if winner else "Draw"
        results[key] = results.get(key, 0) + 1

    print(f"\n=== {n} GAME RESULTS ===")
    for k, v in results.items():
        print(f"  {k}: {v} wins ({v/n*100:.1f}%)")


if __name__ == "__main__":
    print("--- Single game (verbose) ---")
    run_game(verbose=True)
    print("\n--- 100 game simulation ---")
    run_n_games(100)
