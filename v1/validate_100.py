"""
validate_100.py — parse 100 diverse real cards and report schema quality.

Picks a stratified sample: creatures, instants, sorceries, enchantments,
and artifacts. Checks structural validity of each parsed result.
Designed to be run before (or during) the full batch parse to catch
prompt/schema issues early.

Usage:
    python validate_100.py
    python validate_100.py --n 200 --model gemini-2.0-flash
    python validate_100.py --save            # append results to validation_log.json
"""

import argparse
import json
import random
import sys
import time
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from mtg_sim.card_loader import CardDatabase
from mtg_sim.enums import CardType
from llm_parser.parser import CardParser, ParseError
from llm_parser.batch import card_to_dict

SCRYFALL_PATH = Path("C:/Users/forke/Documents/MTG/all-cards-20260405092940.json")

KNOWN_ABILITY_TYPES = {
    "spell", "triggered", "activated", "mana", "static", "replacement",
    "alternate_cost", "keyword_parametric", "named_procedure",
}
KNOWN_EFFECT_TYPES = {
    "damage", "gain_life", "lose_life", "draw", "discard", "destroy", "exile",
    "return_to_hand", "tap", "untap", "pump", "grant_keyword", "add_mana",
    "create_token", "counter_spell", "copy_spell", "scry", "mill", "reveal",
    "reveal_top_of_library", "put_into_hand", "reveal_hand", "put_on_top_of_library",
    "search_library", "add_counter", "remove_counter", "named_procedure",
    "take_extra_turn", "skip_next_draw", "unknown",
    # Phase 2 additions
    "return_to_battlefield", "become_creature", "shuffle_library",
}


def stratified_sample(db: CardDatabase, n: int, seed: int = 42) -> list:
    rng = random.Random(seed)
    buckets: dict[str, list] = defaultdict(list)
    for card in db.all_cards():
        if not (card.oracle_text or "").strip():
            continue
        if CardType.CREATURE in card.card_types:
            buckets["creature"].append(card)
        elif CardType.INSTANT in card.card_types:
            buckets["instant"].append(card)
        elif CardType.SORCERY in card.card_types:
            buckets["sorcery"].append(card)
        elif CardType.ENCHANTMENT in card.card_types:
            buckets["enchantment"].append(card)
        else:
            buckets["other"].append(card)

    per_bucket = max(1, n // len(buckets))
    sample = []
    for bucket, cards in buckets.items():
        take = min(per_bucket, len(cards))
        sample.extend(rng.sample(cards, take))

    rng.shuffle(sample)
    return sample[:n]


def check_ability(ab: dict) -> list[str]:
    """Return list of issues with a single ability dict."""
    issues = []
    ab_type = ab.get("ability_type")
    if ab_type not in KNOWN_ABILITY_TYPES:
        issues.append(f"unknown ability_type: {ab_type!r}")
        return issues

    if ab_type == "spell":
        if "modal" not in ab and not ab.get("effects"):
            issues.append("spell with no effects and no modal")
        if "modal" in ab:
            modes = ab["modal"].get("modes", [])
            if not modes:
                issues.append("modal with no modes")
            for m in modes:
                for e in m.get("effects", []):
                    if e.get("type") not in KNOWN_EFFECT_TYPES:
                        issues.append(f"unknown effect type in modal: {e.get('type')!r}")

    if ab_type in ("spell", "triggered", "activated"):
        for e in ab.get("effects", []):
            if e.get("type") not in KNOWN_EFFECT_TYPES:
                issues.append(f"unknown effect type: {e.get('type')!r}")

    if ab_type == "triggered":
        trigger = ab.get("trigger", {})
        if not trigger.get("event"):
            issues.append("triggered ability missing trigger.event")

    if ab_type == "mana":
        if not ab.get("produces"):
            issues.append("mana ability missing produces")

    return issues


def check_result(parsed: dict) -> tuple[bool, list[str]]:
    """Returns (ok, issues). ok=True means structurally valid."""
    issues = []
    if "abilities" not in parsed:
        return False, ["missing 'abilities' key"]
    abilities = parsed["abilities"]
    if not isinstance(abilities, list):
        return False, ["'abilities' is not a list"]
    if len(abilities) == 0:
        issues.append("abilities array is empty")
    for ab in abilities:
        issues.extend(check_ability(ab))
    return len(issues) == 0, issues


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n",      type=int, default=100)
    ap.add_argument("--model",  default="gemini-2.0-flash")
    ap.add_argument("--seed",   type=int, default=42)
    ap.add_argument("--save",   action="store_true")
    ap.add_argument("--card-limit", type=int, default=0,
                    help="Limit cards loaded from Scryfall (0=all, use for quick tests)")
    args = ap.parse_args()

    print(f"Loading card database...")
    db = CardDatabase.from_scryfall_json(
        SCRYFALL_PATH, progress=False,
        limit=args.card_limit or None
    )
    print(f"Loaded {len(db):,} cards")

    sample = stratified_sample(db, args.n, seed=args.seed)
    print(f"Sampled {len(sample)} cards  |  model: {args.model}\n")

    try:
        parser = CardParser(model=args.model)
    except EnvironmentError as e:
        print(f"ERROR: {e}")
        sys.exit(1)

    results = []
    by_type: dict[str, dict] = defaultdict(lambda: {"ok": 0, "warn": 0, "fail": 0})
    total_ok = total_warn = total_fail = 0

    for i, card in enumerate(sample):
        ctype = _card_type_label(card)
        print(f"[{i+1:03d}/{len(sample)}] {card.name:<30} ({ctype})", end=" ", flush=True)

        parsed = None
        valid = False
        issues = []
        error = None

        try:
            parsed = parser.parse(card_to_dict(card))
            valid, issues = check_result(parsed)
            if valid:
                print("OK")
                total_ok += 1
                by_type[ctype]["ok"] += 1
            else:
                print(f"WARN ({len(issues)})")
                total_warn += 1
                by_type[ctype]["warn"] += 1
                for iss in issues[:2]:
                    print(f"       ! {iss}")
        except ParseError as e:
            error = str(e)
            print("FAIL")
            total_fail += 1
            by_type[ctype]["fail"] += 1
            print(f"       ! {error[:100]}")
        except Exception as e:
            error = str(e)
            print(f"ERROR: {e}")
            total_fail += 1
            by_type[ctype]["fail"] += 1

        results.append({
            "oracle_id": card.oracle_id,
            "name": card.name,
            "type": ctype,
            "oracle_text": card.oracle_text,
            "valid": valid,
            "issues": issues,
            "error": error,
            "parsed": parsed,
        })

    # Summary
    total = len(sample)
    print(f"\n{'='*60}")
    print(f"SUMMARY  ({total} cards)")
    print(f"  OK:   {total_ok:3d}  ({total_ok/total*100:.1f}%)")
    print(f"  WARN: {total_warn:3d}  ({total_warn/total*100:.1f}%)")
    print(f"  FAIL: {total_fail:3d}  ({total_fail/total*100:.1f}%)")
    print()
    print(f"{'Type':<14} {'OK':>5} {'WARN':>6} {'FAIL':>6}")
    print("-" * 35)
    for ctype, counts in sorted(by_type.items()):
        print(f"{ctype:<14} {counts['ok']:>5} {counts['warn']:>6} {counts['fail']:>6}")

    # Common issues
    all_issues = [iss for r in results for iss in r["issues"]]
    if all_issues:
        freq: dict[str, int] = defaultdict(int)
        for iss in all_issues:
            # Normalize: strip specific values to group similar issues
            key = iss.split(":")[0]
            freq[key] += 1
        print(f"\nTop issues:")
        for iss, count in sorted(freq.items(), key=lambda x: -x[1])[:8]:
            print(f"  {count:3d}x  {iss}")

    if args.save:
        out = Path(__file__).parent / "validation_log.json"
        existing = []
        if out.exists():
            existing = json.loads(out.read_text())
        existing.extend(results)
        out.write_text(json.dumps(existing, indent=2))
        print(f"\nResults saved to {out}")

    return total_fail == 0


def _card_type_label(card) -> str:
    if CardType.CREATURE in card.card_types:
        return "creature"
    if CardType.INSTANT in card.card_types:
        return "instant"
    if CardType.SORCERY in card.card_types:
        return "sorcery"
    if CardType.ENCHANTMENT in card.card_types:
        return "enchantment"
    return "other"


if __name__ == "__main__":
    ok = main()
    sys.exit(0 if ok else 1)
