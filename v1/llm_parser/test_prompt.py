"""
Schema validation test: run key cards through the LLM parser and evaluate
whether the output is structurally correct AND executable by the game engine.

Usage:
    cd v1
    python -m llm_parser.test_prompt [--model gemini-2.0-flash] [--all]

--all  runs all 20 cards instead of just the 5 core validation cards
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from llm_parser.parser import CardParser, ParseError

# ---------------------------------------------------------------------------
# TEST CARDS
# ---------------------------------------------------------------------------

# The 5 cards that validate the schema's structural decisions.
# Each one exercises something different and critical.
VALIDATION_CARDS = [
    {
        "oracle_id": "e3285e6b-3e79-4d7c-bf96-d920f973b122",
        "name": "Lightning Bolt",
        "mana_cost": "{R}",
        "type_line": "Instant",
        "oracle_text": "Lightning Bolt deals 3 damage to any target.",
        "note": "Baseline: simple spell with selector"
    },
    {
        "oracle_id": "395c4fe4-b6f1-4b7a-9c91-7dde6eca028b",
        "name": "Llanowar Elves",
        "mana_cost": "{G}",
        "type_line": "Creature — Elf Druid",
        "oracle_text": "{T}: Add {G}.",
        "note": "Mana ability — does it use ability_type:mana?"
    },
    {
        "oracle_id": "75bc7b30-e1ee-4c10-94b7-9ee70a8d6e2f",
        "name": "Dark Confidant",
        "mana_cost": "{1}{B}",
        "type_line": "Creature — Human Wizard",
        "oracle_text": "At the beginning of your upkeep, reveal the top card of your library and put that card into your hand. You lose life equal to its mana value.",
        "note": "Triggered with ref(revealed_card_cmc) — the gnarliest structural test"
    },
    {
        "oracle_id": "3c32da33-ee17-40f9-8ac2-9e34f84db18e",
        "name": "Cryptic Command",
        "mana_cost": "{1}{U}{U}{U}",
        "type_line": "Instant",
        "oracle_text": "Choose two —\n• Counter target spell.\n• Return target permanent to its owner's hand.\n• Tap all creatures your opponents control.\n• Draw a card.",
        "note": "Modal — does it use modal.choose:2 with 4 modes?"
    },
    {
        "oracle_id": "1c0e83b4-ea46-4137-82c5-a0aa2ab0ba96",
        "name": "Thoughtseize",
        "mana_cost": "{B}",
        "type_line": "Sorcery",
        "oracle_text": "Target player reveals their hand. You choose a nonland card from it. That player discards that card. You lose 2 life.",
        "note": "chooser field on discard — caster picks, not target"
    },
]

# Extended set for --all
EXTRA_CARDS = [
    {
        "oracle_id": "9b2b8de0-9b52-4a7d-b3e8-9bb2fa8f2adf",
        "name": "Ravenous Chupacabra",
        "mana_cost": "{2}{B}{B}",
        "type_line": "Creature — Vampire Beast",
        "oracle_text": "When Ravenous Chupacabra enters, destroy target creature an opponent controls.",
        "note": "ETB trigger"
    },
    {
        "oracle_id": "8f5b3b6c-0000-0001-0000-000000000008",
        "name": "Doomed Traveler",
        "mana_cost": "{W}",
        "type_line": "Creature — Human Soldier",
        "oracle_text": "When Doomed Traveler dies, create a 1/1 white Spirit creature token with flying.",
        "note": "Dies trigger + token"
    },
    {
        "oracle_id": "8f5b3b6c-0000-0001-0000-000000000003",
        "name": "Dark Ritual",
        "mana_cost": "{B}",
        "type_line": "Instant",
        "oracle_text": "Add {B}{B}{B}.",
        "note": "GAP-1: add_mana as spell effect"
    },
    {
        "oracle_id": "8f5b3b6c-0000-0001-0000-000000000004",
        "name": "Brainstorm",
        "mana_cost": "{U}",
        "type_line": "Instant",
        "oracle_text": "Draw three cards, then put two cards from your hand on top of your library in any order.",
        "note": "GAP-2: put_on_top_of_library"
    },
    {
        "oracle_id": "8f5b3b6c-0000-0001-0000-000000000005",
        "name": "Rampant Growth",
        "mana_cost": "{1}{G}",
        "type_line": "Sorcery",
        "oracle_text": "Search your library for a basic land card, put it onto the battlefield tapped, then shuffle.",
        "note": "GAP-4: enters_tapped"
    },
    {
        "oracle_id": "8f5b3b6c-0000-0001-0000-000000000006",
        "name": "Birds of Paradise",
        "mana_cost": "{G}",
        "type_line": "Creature — Bird",
        "oracle_text": "Flying\n{T}: Add one mana of any color.",
        "note": "GAP-5: color:any mana (flying is a keyword, not in abilities)"
    },
    {
        "oracle_id": "e4765e79-71b7-4bdc-9e24-5d3d32539b3c",
        "name": "Lingering Souls",
        "mana_cost": "{2}{W}",
        "type_line": "Sorcery",
        "oracle_text": "Create two 1/1 white Spirit creature tokens with flying.\nFlashback {1}{B}",
        "note": "GAP-8: alternate_cost flashback"
    },
    {
        "oracle_id": "fc411e39-dd6b-4c9f-9ac1-d3b7b2c43f74",
        "name": "White Knight",
        "mana_cost": "{W}{W}",
        "type_line": "Creature — Human Knight",
        "oracle_text": "First strike (This creature deals combat damage before creatures without first strike.)\nProtection from black (This creature can't be blocked, targeted, dealt damage, or enchanted by anything black.)",
        "note": "GAP-10: keyword_parametric protection"
    },
    {
        "oracle_id": "74f3b5c8-e1f0-4d75-ba1f-9e75e93b97bc",
        "name": "Bloodbraid Elf",
        "mana_cost": "{2}{R}{G}",
        "type_line": "Creature — Elf Berserker",
        "oracle_text": "Haste\nCascade (When you cast this spell, exile cards from the top of your library until you exile a nonland card that costs less. You may cast it without paying its mana cost. Put the exiled cards on the bottom in a random order.)",
        "note": "GAP-11: named_procedure cascade"
    },
    {
        "oracle_id": "8f5b3b6c-0000-0001-0000-000000000009",
        "name": "Wrath of God",
        "mana_cost": "{2}{W}{W}",
        "type_line": "Sorcery",
        "oracle_text": "Destroy all creatures. They can't be regenerated.",
        "note": "GAP-3: flags[no_regeneration]"
    },
    {
        "oracle_id": "8f5b3b6c-0000-0001-0000-000000000010",
        "name": "Fireball",
        "mana_cost": "{X}{R}",
        "type_line": "Sorcery",
        "oracle_text": "This spell costs {1} more to cast for each target beyond the first.\nFireball deals X damage divided evenly, rounded down, among any number of targets.",
        "note": "GAP-7: divide + variable targets + x_cost"
    },
    {
        "oracle_id": "a96d4e4b-dc7c-437e-89b5-ea8d2882aa5e",
        "name": "Glorious Anthem",
        "mana_cost": "{1}{W}{W}",
        "type_line": "Enchantment",
        "oracle_text": "Creatures you control get +1/+1.",
        "note": "Static continuous_pump"
    },
    {
        "oracle_id": "8f5b3b6c-0000-0001-0000-000000000002",
        "name": "Divination",
        "mana_cost": "{2}{U}",
        "type_line": "Sorcery",
        "oracle_text": "Draw two cards.",
        "note": "Simple draw"
    },
    {
        "oracle_id": "9b3e8b6c-f174-42c0-ae43-52a862cd7dbe",
        "name": "Counterspell",
        "mana_cost": "{U}{U}",
        "type_line": "Instant",
        "oracle_text": "Counter target spell.",
        "note": "Counter_spell effect"
    },
    {
        "oracle_id": "8f5b3b6c-0000-0001-0000-000000000007",
        "name": "Elvish Visionary",
        "mana_cost": "{1}{G}",
        "type_line": "Creature — Elf Shaman",
        "oracle_text": "When Elvish Visionary enters, draw a card.",
        "note": "ETB trigger draw"
    },
]

# ---------------------------------------------------------------------------
# Evaluation
# ---------------------------------------------------------------------------

def evaluate(result: dict, card: dict) -> list[str]:
    """
    Return a list of issues found in the parsed result.
    Empty list = looks good.
    """
    issues = []
    parsed = result.get("parsed")
    if not parsed:
        return ["no parsed output"]

    abilities = parsed.get("abilities", [])
    if not abilities:
        issues.append("abilities array is empty")
        return issues

    name = card["name"]

    # Card-specific checks
    if name == "Lightning Bolt":
        ab = abilities[0]
        if ab.get("ability_type") != "spell":
            issues.append(f"ability_type should be 'spell', got '{ab.get('ability_type')}'")
        effects = ab.get("effects", [])
        if not effects or effects[0].get("type") != "damage":
            issues.append("first effect should be type:damage")
        else:
            if effects[0].get("amount") != 3:
                issues.append(f"damage amount should be 3, got {effects[0].get('amount')}")
            sel = effects[0].get("selector", {})
            if sel.get("type") != "target":
                issues.append(f"selector type should be 'target', got '{sel.get('type')}'")

    elif name == "Llanowar Elves":
        ab = abilities[0]
        if ab.get("ability_type") != "mana":
            issues.append(f"ability_type should be 'mana', got '{ab.get('ability_type')}'")
        produces = ab.get("produces", [])
        if not produces:
            issues.append("missing 'produces' array")
        elif produces[0].get("color") != "G":
            issues.append(f"produces color should be 'G', got '{produces[0].get('color')}'")

    elif name == "Dark Confidant":
        ab = abilities[0]
        if ab.get("ability_type") != "triggered":
            issues.append(f"ability_type should be 'triggered', got '{ab.get('ability_type')}'")
        trigger = ab.get("trigger", {})
        if trigger.get("event") != "beginning_of_upkeep":
            issues.append(f"trigger event should be 'beginning_of_upkeep', got '{trigger.get('event')}'")
        effects = ab.get("effects", [])
        # Should have: reveal, lose_life (with ref), put_into_hand
        etypes = [e.get("type") for e in effects]
        if "lose_life" not in etypes:
            issues.append("missing lose_life effect")
        else:
            ll = next(e for e in effects if e.get("type") == "lose_life")
            amount = ll.get("amount")
            if not isinstance(amount, dict) or "ref" not in amount:
                issues.append(f"lose_life amount should be a ref dict, got: {amount}")

    elif name == "Cryptic Command":
        ab = abilities[0]
        if ab.get("ability_type") != "spell":
            issues.append(f"ability_type should be 'spell', got '{ab.get('ability_type')}'")
        modal = ab.get("modal")
        if not modal:
            issues.append("missing 'modal' object")
        else:
            if modal.get("choose") != 2:
                issues.append(f"modal.choose should be 2, got {modal.get('choose')}")
            modes = modal.get("modes", [])
            if len(modes) != 4:
                issues.append(f"should have 4 modes, got {len(modes)}")

    elif name == "Thoughtseize":
        ab = abilities[0]
        if ab.get("ability_type") != "spell":
            issues.append(f"ability_type should be 'spell', got '{ab.get('ability_type')}'")
        effects = ab.get("effects", [])
        etypes = [e.get("type") for e in effects]
        if "discard" not in etypes:
            issues.append("missing discard effect")
        else:
            discard = next(e for e in effects if e.get("type") == "discard")
            if discard.get("chooser") != "controller":
                issues.append(f"discard.chooser should be 'controller', got '{discard.get('chooser')}'")
        if "lose_life" not in etypes:
            issues.append("missing lose_life effect")

    return issues


def print_result(card: dict, result: dict, idx: int, total: int):
    name = card["name"]
    note = card.get("note", "")
    valid = result["valid_json"]

    if valid:
        issues = evaluate(result, card)
        status = "PASS" if not issues else f"WARN ({len(issues)} issue{'s' if len(issues)>1 else ''})"
    else:
        issues = [result["error"]]
        status = "FAIL"

    bar = "=" * 60
    print(f"\n{bar}")
    print(f"[{idx+1:02d}/{total}] {name}  [{status}]")
    print(f"     {note}")

    if not valid:
        print(f"     JSON ERROR: {result['error']}")
        print(f"     Raw (first 400 chars):\n{result['raw'][:400]}")
        return

    parsed = result["parsed"]
    abilities = parsed.get("abilities", [])
    print(f"     Abilities ({len(abilities)}):")
    for ab in abilities:
        _print_ability(ab)

    if issues:
        print(f"     ISSUES:")
        for iss in issues:
            print(f"       - {iss}")


def _print_ability(ab: dict):
    ab_type = ab.get("ability_type", "?")
    prefix = "       -"
    if ab_type == "spell":
        if "modal" in ab:
            m = ab["modal"]
            n = len(m.get("modes", []))
            print(f"{prefix} spell (modal choose:{m.get('choose')}, {n} modes)")
        else:
            etypes = [e.get("type", "?") for e in ab.get("effects", [])]
            print(f"{prefix} spell: {etypes}")
    elif ab_type == "triggered":
        ev = ab.get("trigger", {}).get("event", "?")
        kw = ab.get("keyword_source", "")
        etypes = [e.get("type", "?") for e in ab.get("effects", [])]
        tag = f" [{kw}]" if kw else ""
        print(f"{prefix} triggered({ev}){tag} -> {etypes}")
    elif ab_type == "mana":
        cost = ab.get("cost", {})
        produces = ab.get("produces", [])
        print(f"{prefix} mana cost={cost} produces={produces}")
    elif ab_type == "static":
        eff = ab.get("effect", {})
        print(f"{prefix} static({eff.get('type','?')})")
    elif ab_type == "alternate_cost":
        print(f"{prefix} alternate_cost({ab.get('keyword','?')}, {ab.get('cost',{})})")
    elif ab_type == "keyword_parametric":
        frm = ab.get("from", ab.get("cost", ""))
        print(f"{prefix} keyword_parametric({ab.get('keyword','?')}{', from='+str(frm) if frm else ''})")
    elif ab_type == "replacement":
        replaces = ab.get("replaces", {})
        print(f"{prefix} replacement(replaces {replaces.get('event','?')})")
    else:
        print(f"{prefix} {ab_type}: {ab}")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="gemini-2.0-flash")
    ap.add_argument("--all", action="store_true", help="Run all 20 cards, not just the 5 core ones")
    args = ap.parse_args()

    cards = VALIDATION_CARDS + EXTRA_CARDS if args.all else VALIDATION_CARDS

    print(f"Validating {len(cards)} cards  |  model: {args.model}")
    print("Focus: structural correctness for engine execution\n")

    try:
        parser = CardParser(model=args.model)
    except EnvironmentError as e:
        print(f"ERROR: {e}")
        sys.exit(1)

    results = []
    passes = 0
    warns = 0
    fails = 0

    for i, card in enumerate(cards):
        print(f"[{i+1:02d}/{len(cards)}] {card['name']}...", end=" ", flush=True)
        raw = ""
        parsed = None
        valid = False
        err = None
        issues = []

        try:
            parsed = parser.parse(card)
            raw = json.dumps(parsed)
            valid = True
            issues = evaluate({"valid_json": True, "parsed": parsed, "raw": raw, "error": None}, card)
            if issues:
                print(f"WARN ({len(issues)} issue{'s' if len(issues)>1 else ''})")
                warns += 1
            else:
                print("PASS")
                passes += 1
        except ParseError as e:
            err = str(e)
            valid = False
            print("FAIL")
            fails += 1
        except Exception as e:
            err = str(e)
            valid = False
            print(f"ERROR: {e}")
            fails += 1

        result = {
            "name": card["name"],
            "note": card.get("note", ""),
            "raw": raw,
            "parsed": parsed,
            "valid_json": valid,
            "error": err,
            "issues": issues,
        }
        results.append(result)
        print_result(card, result, i, len(cards))

    print(f"\n{'='*60}")
    print(f"SUMMARY: {passes} PASS  |  {warns} WARN  |  {fails} FAIL  out of {len(cards)}")

    out = Path(__file__).parent / "test_results.json"
    with open(out, "w") as f:
        json.dump(results, f, indent=2)
    print(f"Full output: {out}")


if __name__ == "__main__":
    main()
