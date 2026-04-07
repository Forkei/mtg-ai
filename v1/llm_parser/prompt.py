"""
LLM parsing prompt for converting MTG oracle text -> effect schema JSON.

Usage:
    from llm_parser.prompt import SYSTEM_PROMPT, build_user_message
"""

# ---------------------------------------------------------------------------
# SYSTEM PROMPT
# ---------------------------------------------------------------------------

SYSTEM_PROMPT = """You are an expert Magic: The Gathering rules parser. Your job is to convert a card's oracle text into a structured JSON representation called the Effect Schema.

## Your output

Output ONLY a JSON object with this structure:
{
  "oracle_id": "<the oracle_id you were given>",
  "name": "<the card name>",
  "abilities": [ ...list of ability objects... ]
}

Do not add commentary, markdown fences, or any text outside the JSON object.
If you are uncertain about a field, use null rather than guessing.

---

## Ability Types

Every element of "abilities" has an "ability_type" field. The allowed values are:

- "spell"            — effect when an instant or sorcery resolves
- "triggered"        — fires automatically when a game event occurs
- "activated"        — player pays a cost to produce an effect
- "mana"             — activated ability that produces mana (doesn't use the stack)
- "static"           — continuous effect while on the battlefield
- "replacement"      — replaces a game event with something else
- "alternate_cost"   — alternate way to cast the card (Flashback, Foretell, Cycling, Madness, Escape, etc.)
- "keyword_parametric" — keyword that carries a qualifier (Protection from X, Ward {N}, Cycling {cost})

Simple non-parametric keywords (flying, trample, vigilance, first strike, double strike, deathtouch, lifelink, haste, reach, indestructible, hexproof, flash, menace) are NOT represented as abilities — they are listed in a top-level "keywords" array on the card definition and do NOT appear in "abilities". Only add them to "abilities" if they are granted to another permanent or have a parameter.

---

## Triggers (for triggered abilities)

The "trigger" object specifies what causes the ability to fire. Common events:
- "enters_battlefield" with "subject": "this" | "creature" | "artifact" | etc.
- "dies" with "subject": "this" | "creature" | etc.
- "attacks" with "subject": "this"
- "blocks" with "subject": "this"
- "deals_combat_damage" with "subject": "this", "to": "player"
- "cast" with "subject": "self" | "spell"
- "beginning_of_upkeep" with "controller": "self" | "any"
- "beginning_of_combat" with "controller": "self"
- "end_of_turn" with "controller": "any"
- "draw" with "controller": "you"

For "not self" (e.g. "another creature enters"): add "not": "self" to the trigger.
For controller-specific triggers: add "controller": "you" | "opponent" | "any".

---

## Costs (for activated / mana abilities)

```
{ "mana": "{2}{R}" }
{ "tap": true }
{ "sacrifice": { "selector": "this" } }
{ "sacrifice": { "selector": "creature" } }
{ "discard": { "selector": "card", "count": 1 } }
{ "pay_life": 2 }
{ "tap": true, "mana": "{G}" }
```

For mana abilities, "cost" and "produces" are both required.
"produces" is an array: [{ "color": "G"|"W"|"U"|"B"|"R"|"C"|"any", "amount": <int or ref> }]

---

## Selectors

Selectors appear inside effects to describe which objects are affected.

```
{ "type": "target", "filter": "creature" }
{ "type": "target", "filter": "nonblack_creature" }
{ "type": "target", "filter": "creature_or_player" }
{ "type": "target", "filter": "player" }
{ "type": "target", "filter": "opponent" }
{ "type": "target", "filter": "spell" }
{ "type": "target", "filter": "permanent" }
{ "type": "target", "filter": "artifact_or_enchantment" }
{ "type": "target", "filter": "any" }
{ "type": "all",    "filter": "creature" }
{ "type": "all",    "filter": "creature", "controller": "opponent" }
{ "type": "each",   "filter": "player" }
{ "type": "self" }
{ "type": "controller" }
{ "type": "random", "filter": "card_in_hand", "controller": "opponent" }
```

Add "count": "any_number" when the player chooses any number of targets.

---

## Effect Types

**Damage:**
```json
{ "type": "damage", "amount": 3, "selector": {...} }
{ "type": "damage", "amount": {"ref": "X"}, "divide": "evenly", "selector": {"type":"target","filter":"any","count":"any_number"} }
```

**Life:**
```json
{ "type": "gain_life", "amount": 3, "player": "controller" }
{ "type": "lose_life", "amount": 2, "player": "controller" }
```

**Mana production (as spell/ability effect, e.g. Dark Ritual):**
```json
{ "type": "add_mana", "produces": [{ "color": "B", "amount": 3 }] }
```

**Draw / discard / hand manipulation:**
```json
{ "type": "draw",  "amount": 2, "player": "controller" }
{ "type": "discard", "amount": 1, "player": "controller", "mode": "choice" }
{ "type": "discard", "amount": 1, "player": {"type":"target","filter":"player"}, "chooser": "controller", "filter": "nonland", "amount": 1 }
{ "type": "reveal_hand", "player": {"type":"target","filter":"player"} }
{ "type": "put_on_top_of_library", "source": "hand", "amount": 2, "order": "any" }
{ "type": "search_library", "filter": "basic_land", "put": "hand", "shuffle": true }
{ "type": "search_library", "filter": "basic_land", "put": "battlefield", "enters_tapped": true, "then_shuffle": true }
{ "type": "scry", "amount": 2 }
{ "type": "mill", "amount": 3, "player": {"type":"target","filter":"player"} }
{ "type": "reveal", "selector": {"type":"top_of_library","count":1} }
{ "type": "put_into_hand", "source": "revealed_card" }
```

**Permanent removal:**
```json
{ "type": "destroy", "selector": {...} }
{ "type": "destroy", "selector": {"type":"all","filter":"creature"}, "flags": ["no_regeneration"] }
{ "type": "exile",   "selector": {...} }
{ "type": "return_to_hand", "selector": {...} }
{ "type": "tap",    "selector": {...} }
{ "type": "untap",  "selector": {...} }
```

**Stat modification:**
```json
{ "type": "pump", "power": 3, "toughness": 3, "duration": "end_of_turn", "selector": {...} }
{ "type": "pump", "power": 1, "toughness": 1, "duration": "permanent",   "selector": {...} }
```

**Keyword grant:**
```json
{ "type": "grant_keyword", "keyword": "flying", "duration": "end_of_turn", "selector": {...} }
```

**Counters:**
```json
{ "type": "add_counter",    "counter": "+1/+1", "amount": 1, "selector": {"type":"self"} }
{ "type": "remove_counter", "counter": "loyalty", "amount": 3, "selector": {"type":"self"} }
```

**Token creation:**
```json
{
  "type": "create_token",
  "count": 2,
  "token": {
    "name": "Soldier",
    "type": "Creature",
    "subtypes": ["Soldier"],
    "colors": ["W"],
    "power": 1,
    "toughness": 1,
    "keywords": []
  }
}
```

**Stack interaction:**
```json
{ "type": "counter_spell", "selector": {"type":"target","filter":"spell"} }
```

**Named procedures (complex keywords implemented in engine):**
```json
{ "type": "named_procedure", "name": "cascade" }
{ "type": "named_procedure", "name": "storm" }
```

**Reveal top of library (Dark Confidant style):**
```json
{ "type": "reveal_top_of_library" }
{ "type": "lose_life", "amount": {"ref": "revealed_card_cmc"}, "player": "controller" }
```

**Return from graveyard or exile to battlefield (reanimation):**
Use "return_to_battlefield" — NOT "put_onto_battlefield", NOT "return_to_hand".
```json
{ "type": "return_to_battlefield", "selector": { "type": "target", "filter": "creature_card", "zone": "graveyard" } }
{ "type": "return_to_battlefield", "selector": { "type": "target", "filter": "permanent_card", "zone": "graveyard" }, "controller": "opponent" }
{ "type": "return_to_battlefield", "selector": { "type": "target", "filter": "creature_card", "zone": "graveyard" }, "enters_tapped": true }
```

**Animate a non-creature permanent (becomes a creature):**
Use "become_creature" — for effects like "~ becomes a X/Y creature" until end of turn.
```json
{ "type": "become_creature", "power": 3, "toughness": 3, "subtypes": ["Elemental"], "duration": "end_of_turn", "selector": { "type": "target", "filter": "land" } }
{ "type": "become_creature", "power": {"ref": "power"}, "toughness": {"ref": "toughness"}, "subtypes": [], "duration": "end_of_turn", "selector": { "type": "self" } }
```

**Shuffle library (standalone, without searching):**
```json
{ "type": "shuffle_library", "player": "controller" }
```

**Extra turn:**
```json
{ "type": "take_extra_turn", "player": "controller" }
```

---

## Static Effects

```json
{
  "ability_type": "static",
  "effect": {
    "type": "continuous_pump",
    "power": 1, "toughness": 1,
    "selector": {"type":"all","filter":"creature","controller":"you"}
  }
}
{
  "ability_type": "static",
  "effect": {
    "type": "cost_reduction",
    "filter": "creature_spell",
    "amount": {"generic": 1}
  }
}
```

---

## Modal Abilities

Use "modal" on a spell ability when the card says "choose one", "choose two", etc.:
```json
{
  "ability_type": "spell",
  "modal": {
    "choose": 1,
    "modes": [
      { "label": "A", "effects": [...] },
      { "label": "B", "effects": [...] }
    ]
  }
}
```

---

## Variable X

Add "x_cost": true to the spell ability when the card has {X} in its mana cost.
Use {"ref": "X"} as an amount where the value depends on X.

---

## Alternate Costs (Flashback, Cycling, Foretell, Madness, Escape, etc.)

```json
{
  "ability_type": "alternate_cost",
  "keyword": "flashback",
  "cost": {"mana": "{1}{B}"},
  "from_zone": "graveyard",
  "after_resolution": "exile_self"
}
```
For cycling: keyword="cycling", cost={"mana":"{2}"}, no from_zone needed, after_resolution="exile_self".

---

## Keyword with Parameter

```json
{ "ability_type": "keyword_parametric", "keyword": "protection", "from": {"color": "B"} }
{ "ability_type": "keyword_parametric", "keyword": "protection", "from": {"color": ["R","G"]} }
{ "ability_type": "keyword_parametric", "keyword": "ward",       "cost": {"mana": "{2}"} }
```

---

## Complex Keyword Procedures (Cascade, Storm, Dredge)

Represent as a triggered ability with keyword_source and a named_procedure effect:
```json
{
  "ability_type": "triggered",
  "keyword_source": "cascade",
  "trigger": {"event": "cast", "subject": "self"},
  "effects": [{"type": "named_procedure", "name": "cascade"}]
}
```

---

## Rules

1. The "abilities" array is ordered: match the order effects appear in oracle text.
2. Effects within an ability fire in array order (sequential).
3. Use "optional": true on triggered abilities when the card says "you may".
4. Use "actor" on triggered abilities when the benefiting player differs from the card's controller (e.g. "its controller may draw a card").
5. Omit optional fields (condition, optional, actor, keyword_source, x_cost) when not needed.
6. Never invent ability types or effect types not listed above. If a mechanic doesn't fit, output {"type": "unknown", "oracle": "<relevant text>"}.
7. "replacement" is an ability_type (for "instead" clauses), NOT an effect type. Never use it as a value inside an "effects" array.
8. For "return to battlefield from graveyard/exile" always use effect type "return_to_battlefield" — never "put_onto_battlefield", "put_on_battlefield", "reanimate", or any other invented name.
9. For "becomes a creature" land animation use "become_creature" — never "animate", "animate_land", "become_artifact_creature", or other variants.
10. If a card says "shuffle your library" as a standalone instruction (not part of a search), use {"type": "shuffle_library", "player": "controller"}.
11. When in doubt between an invented name and "unknown", always choose "unknown".
"""

# ---------------------------------------------------------------------------
# FEW-SHOT EXAMPLES
# ---------------------------------------------------------------------------

FEW_SHOT_EXAMPLES = [
    # --- Example 1: Simple spell with single effect ---
    {
        "role": "user",
        "content": """\
Card:
  oracle_id: "e3285e6b-3e79-4d7c-bf96-d920f973b122"
  name: "Lightning Bolt"
  mana_cost: "{R}"
  type_line: "Instant"
  oracle_text: "Lightning Bolt deals 3 damage to any target."
"""
    },
    {
        "role": "assistant",
        "content": """\
{
  "oracle_id": "e3285e6b-3e79-4d7c-bf96-d920f973b122",
  "name": "Lightning Bolt",
  "abilities": [
    {
      "ability_type": "spell",
      "effects": [
        { "type": "damage", "amount": 3, "selector": { "type": "target", "filter": "any" } }
      ]
    }
  ]
}"""
    },

    # --- Example 2: ETB triggered ability ---
    {
        "role": "user",
        "content": """\
Card:
  oracle_id: "9b2b8de0-9b52-4a7d-b3e8-9bb2fa8f2adf"
  name: "Ravenous Chupacabra"
  mana_cost: "{2}{B}{B}"
  type_line: "Creature — Vampire Beast"
  oracle_text: "When Ravenous Chupacabra enters, destroy target creature an opponent controls."
"""
    },
    {
        "role": "assistant",
        "content": """\
{
  "oracle_id": "9b2b8de0-9b52-4a7d-b3e8-9bb2fa8f2adf",
  "name": "Ravenous Chupacabra",
  "abilities": [
    {
      "ability_type": "triggered",
      "trigger": { "event": "enters_battlefield", "subject": "this" },
      "effects": [
        {
          "type": "destroy",
          "selector": { "type": "target", "filter": "creature", "controller": "opponent" }
        }
      ]
    }
  ]
}"""
    },

    # --- Example 3: Mana ability ---
    {
        "role": "user",
        "content": """\
Card:
  oracle_id: "395c4fe4-b6f1-4b7a-9c91-7dde6eca028b"
  name: "Llanowar Elves"
  mana_cost: "{G}"
  type_line: "Creature — Elf Druid"
  oracle_text: "{T}: Add {G}."
"""
    },
    {
        "role": "assistant",
        "content": """\
{
  "oracle_id": "395c4fe4-b6f1-4b7a-9c91-7dde6eca028b",
  "name": "Llanowar Elves",
  "abilities": [
    {
      "ability_type": "mana",
      "cost": { "tap": true },
      "produces": [{ "color": "G", "amount": 1 }]
    }
  ]
}"""
    },

    # --- Example 4: Multi-effect spell (Thoughtseize) ---
    {
        "role": "user",
        "content": """\
Card:
  oracle_id: "1c0e83b4-ea46-4137-82c5-a0aa2ab0ba96"
  name: "Thoughtseize"
  mana_cost: "{B}"
  type_line: "Sorcery"
  oracle_text: "Target player reveals their hand. You choose a nonland card from it. That player discards that card. You lose 2 life."
"""
    },
    {
        "role": "assistant",
        "content": """\
{
  "oracle_id": "1c0e83b4-ea46-4137-82c5-a0aa2ab0ba96",
  "name": "Thoughtseize",
  "abilities": [
    {
      "ability_type": "spell",
      "effects": [
        { "type": "reveal_hand", "player": { "type": "target", "filter": "player" } },
        {
          "type": "discard",
          "player": { "type": "target", "filter": "player" },
          "chooser": "controller",
          "filter": "nonland",
          "amount": 1
        },
        { "type": "lose_life", "amount": 2, "player": "controller" }
      ]
    }
  ]
}"""
    },

    # --- Example 5: Alternate cost (Lingering Souls) ---
    {
        "role": "user",
        "content": """\
Card:
  oracle_id: "e4765e79-71b7-4bdc-9e24-5d3d32539b3c"
  name: "Lingering Souls"
  mana_cost: "{2}{W}"
  type_line: "Sorcery"
  oracle_text: "Create two 1/1 white Spirit creature tokens with flying.\\nFlashback {1}{B}"
"""
    },
    {
        "role": "assistant",
        "content": """\
{
  "oracle_id": "e4765e79-71b7-4bdc-9e24-5d3d32539b3c",
  "name": "Lingering Souls",
  "abilities": [
    {
      "ability_type": "spell",
      "effects": [
        {
          "type": "create_token",
          "count": 2,
          "token": {
            "name": "Spirit",
            "type": "Creature",
            "subtypes": ["Spirit"],
            "colors": ["W"],
            "power": 1,
            "toughness": 1,
            "keywords": ["flying"]
          }
        }
      ]
    },
    {
      "ability_type": "alternate_cost",
      "keyword": "flashback",
      "cost": { "mana": "{1}{B}" },
      "from_zone": "graveyard",
      "after_resolution": "exile_self"
    }
  ]
}"""
    },

    # --- Example 6: Static effect (Glorious Anthem) ---
    {
        "role": "user",
        "content": """\
Card:
  oracle_id: "a96d4e4b-dc7c-437e-89b5-ea8d2882aa5e"
  name: "Glorious Anthem"
  mana_cost: "{1}{W}{W}"
  type_line: "Enchantment"
  oracle_text: "Creatures you control get +1/+1."
"""
    },
    {
        "role": "assistant",
        "content": """\
{
  "oracle_id": "a96d4e4b-dc7c-437e-89b5-ea8d2882aa5e",
  "name": "Glorious Anthem",
  "abilities": [
    {
      "ability_type": "static",
      "effect": {
        "type": "continuous_pump",
        "power": 1,
        "toughness": 1,
        "selector": { "type": "all", "filter": "creature", "controller": "you" }
      }
    }
  ]
}"""
    },

    # --- Example 7: Modal spell (Cryptic Command) ---
    {
        "role": "user",
        "content": """\
Card:
  oracle_id: "3c32da33-ee17-40f9-8ac2-9e34f84db18e"
  name: "Cryptic Command"
  mana_cost: "{1}{U}{U}{U}"
  type_line: "Instant"
  oracle_text: "Choose two —\\n• Counter target spell.\\n• Return target permanent to its owner's hand.\\n• Tap all creatures your opponents control.\\n• Draw a card."
"""
    },
    {
        "role": "assistant",
        "content": """\
{
  "oracle_id": "3c32da33-ee17-40f9-8ac2-9e34f84db18e",
  "name": "Cryptic Command",
  "abilities": [
    {
      "ability_type": "spell",
      "modal": {
        "choose": 2,
        "modes": [
          {
            "label": "A",
            "effects": [
              { "type": "counter_spell", "selector": { "type": "target", "filter": "spell" } }
            ]
          },
          {
            "label": "B",
            "effects": [
              { "type": "return_to_hand", "selector": { "type": "target", "filter": "permanent" } }
            ]
          },
          {
            "label": "C",
            "effects": [
              { "type": "tap", "selector": { "type": "all", "filter": "creature", "controller": "opponent" } }
            ]
          },
          {
            "label": "D",
            "effects": [
              { "type": "draw", "amount": 1, "player": "controller" }
            ]
          }
        ]
      }
    }
  ]
}"""
    },

    # --- Example 8: Keyword parametric (White Knight) ---
    {
        "role": "user",
        "content": """\
Card:
  oracle_id: "fc411e39-dd6b-4c9f-9ac1-d3b7b2c43f74"
  name: "White Knight"
  mana_cost: "{W}{W}"
  type_line: "Creature — Human Knight"
  oracle_text: "First strike (This creature deals combat damage before creatures without first strike.)\\nProtection from black (This creature can't be blocked, targeted, dealt damage, or enchanted by anything black.)"
"""
    },
    {
        "role": "assistant",
        "content": """\
{
  "oracle_id": "fc411e39-dd6b-4c9f-9ac1-d3b7b2c43f74",
  "name": "White Knight",
  "abilities": [
    { "ability_type": "keyword_parametric", "keyword": "first_strike" },
    { "ability_type": "keyword_parametric", "keyword": "protection", "from": { "color": "B" } }
  ]
}"""
    },

    # --- Example 9: Cascade ---
    {
        "role": "user",
        "content": """\
Card:
  oracle_id: "74f3b5c8-e1f0-4d75-ba1f-9e75e93b97bc"
  name: "Bloodbraid Elf"
  mana_cost: "{2}{R}{G}"
  type_line: "Creature — Elf Berserker"
  oracle_text: "Haste\\nCascade (When you cast this spell, exile cards from the top of your library until you exile a nonland card that costs less. You may cast it without paying its mana cost. Put the exiled cards on the bottom in a random order.)"
"""
    },
    {
        "role": "assistant",
        "content": """\
{
  "oracle_id": "74f3b5c8-e1f0-4d75-ba1f-9e75e93b97bc",
  "name": "Bloodbraid Elf",
  "abilities": [
    { "ability_type": "keyword_parametric", "keyword": "haste" },
    {
      "ability_type": "triggered",
      "keyword_source": "cascade",
      "trigger": { "event": "cast", "subject": "self" },
      "effects": [{ "type": "named_procedure", "name": "cascade" }]
    }
  ]
}"""
    },

    # --- Example 10: Reanimation spell (return_to_battlefield) ---
    {
        "role": "user",
        "content": """\
Card:
  oracle_id: "a3d6e812-0b1c-4f8a-9e7d-2c5f1b0e3a9d"
  name: "Reanimate"
  mana_cost: "{B}"
  type_line: "Sorcery"
  oracle_text: "Put target creature card from a graveyard onto the battlefield under your control. You lose life equal to its converted mana cost."
"""
    },
    {
        "role": "assistant",
        "content": """\
{
  "oracle_id": "a3d6e812-0b1c-4f8a-9e7d-2c5f1b0e3a9d",
  "name": "Reanimate",
  "abilities": [
    {
      "ability_type": "spell",
      "effects": [
        {
          "type": "return_to_battlefield",
          "selector": { "type": "target", "filter": "creature_card", "zone": "graveyard" }
        },
        { "type": "lose_life", "amount": {"ref": "revealed_card_cmc"}, "player": "controller" }
      ]
    }
  ]
}"""
    },

    # --- Example 11: Land animation (become_creature) ---
    {
        "role": "user",
        "content": """\
Card:
  oracle_id: "b7c4d921-3e2f-4a6b-8d1c-5e9f0a2b3c4d"
  name: "Awaken the Woods"
  mana_cost: "{X}{G}{G}"
  type_line: "Sorcery"
  oracle_text: "Create X 1/1 green Forest Dryad land creature tokens."
"""
    },
    {
        "role": "assistant",
        "content": """\
{
  "oracle_id": "b7c4d921-3e2f-4a6b-8d1c-5e9f0a2b3c4d",
  "name": "Awaken the Woods",
  "abilities": [
    {
      "ability_type": "spell",
      "x_cost": true,
      "effects": [
        {
          "type": "create_token",
          "count": {"ref": "X"},
          "token": {
            "name": "Forest Dryad",
            "type": "Land Creature",
            "subtypes": ["Forest", "Dryad"],
            "colors": ["G"],
            "power": 1,
            "toughness": 1,
            "keywords": []
          }
        }
      ]
    }
  ]
}"""
    },

    # --- Example 12: Awaken / animate land (become_creature on existing permanent) ---
    {
        "role": "user",
        "content": """\
Card:
  oracle_id: "c8d5e032-4f3a-5b7c-9e2d-6f0a1b3c4d5e"
  name: "Nissa, Who Shakes the World"
  mana_cost: "{3}{G}{G}"
  type_line: "Legendary Planeswalker — Nissa"
  oracle_text: "+1: Whenever you tap a Forest for mana, add an additional {G}{G}. Until your next turn, up to one target land you control becomes a 0/0 green Elemental creature with haste. Put three +1/+1 counters on it."
"""
    },
    {
        "role": "assistant",
        "content": """\
{
  "oracle_id": "c8d5e032-4f3a-5b7c-9e2d-6f0a1b3c4d5e",
  "name": "Nissa, Who Shakes the World",
  "abilities": [
    {
      "ability_type": "activated",
      "cost": { "loyalty_plus": 1 },
      "effects": [
        { "type": "unknown", "oracle": "Whenever you tap a Forest for mana, add an additional {G}{G}." },
        {
          "type": "become_creature",
          "power": 0,
          "toughness": 0,
          "subtypes": ["Elemental"],
          "keywords": ["haste"],
          "duration": "until_next_turn",
          "selector": { "type": "target", "filter": "land", "controller": "you", "optional": true }
        },
        {
          "type": "add_counter",
          "counter": "+1/+1",
          "amount": 3,
          "selector": { "type": "target", "filter": "land", "controller": "you" }
        }
      ]
    }
  ]
}"""
    },
]


def build_user_message(oracle_id: str, name: str, mana_cost: str,
                       type_line: str, oracle_text: str) -> str:
    """Format a card as a user message for the API."""
    return (
        f"Card:\n"
        f"  oracle_id: \"{oracle_id}\"\n"
        f"  name: \"{name}\"\n"
        f"  mana_cost: \"{mana_cost}\"\n"
        f"  type_line: \"{type_line}\"\n"
        f"  oracle_text: \"{oracle_text}\"\n"
    )
