# Effect Schema Design

**Status:** DRAFT v3 — updated after 83-card validation (added return_to_battlefield, become_creature, shuffle_library; tightened naming rules)  
**Goal:** A data model expressive enough to represent every MTG card's mechanics,
produced by an LLM parser and executed by the game engine.

---

## Design Principles

1. **Offline parsing, deterministic execution.** The schema is produced once per card by an
   LLM (or grammar parser). The game engine never touches oracle text at runtime — it only
   executes structured data.

2. **Composable, not monolithic.** Every card is a list of `Ability` objects. Each ability has
   a trigger/cost, an optional condition, and a list of `Effect` objects. Simple cards have
   one ability. Complex cards have several.

3. **Explicit over implicit.** Prefer verbose but unambiguous representations over clever
   shorthand. The engine should never have to infer intent.

4. **Cover 95%+ of cards.** The schema must handle creatures, instants, sorceries, enchantments,
   artifacts, planeswalkers, sagas, adventures, and MDFCs. A few exotic mechanics (Dungeons,
   Attractions) can be deferred.

---

## Top-Level Card Structure

```json
{
  "oracle_id": "e3285e6b-3e79-4d7c-bf96-d920f973b122",
  "name": "Dark Confidant",
  "abilities": [
    {
      "id": "dark-confidant-upkeep",
      "ability_type": "triggered",
      "trigger": { "event": "beginning_of_upkeep", "controller": "self" },
      "condition": null,
      "effects": [
        {
          "type": "reveal_top_of_library",
          "actor": "controller"
        },
        {
          "type": "lose_life",
          "amount": { "ref": "revealed_card_cmc" },
          "target": "controller"
        },
        {
          "type": "put_into_hand",
          "source": "revealed_card"
        }
      ]
    }
  ]
}
```

---

## Ability Types

### 1. Spell Ability (`spell`)
The effect when a sorcery or instant resolves. Always present on instants/sorceries.

```json
{
  "ability_type": "spell",
  "effects": [...]
}
```

### 2. Triggered Ability (`triggered`)
Fires automatically when a game event occurs.

```json
{
  "ability_type": "triggered",
  "trigger": { ... },
  "optional": false,
  "effects": [...]
}
```

### 3. Activated Ability (`activated`)
A player pays a cost to produce an effect.

```json
{
  "ability_type": "activated",
  "cost": { ... },
  "speed": "instant",
  "effects": [...]
}
```

### 4. Static Ability (`static`)
A continuous effect that modifies the game state as long as the permanent is on the battlefield.

```json
{
  "ability_type": "static",
  "effect": { ... }
}
```

### 5. Mana Ability (`mana`)
A special case of activated ability that produces mana (doesn't use the stack).

```json
{ "ability_type": "mana", "cost": { "tap": true }, "produces": [{ "color": "G", "amount": 1 }] }
{ "ability_type": "mana", "cost": { "tap": true }, "produces": [{ "color": "any", "amount": 1 }] }
{ "ability_type": "mana", "cost": { "mana": "{G}", "tap": true }, "produces": [{ "color": "any", "amount": { "ref": "greatest_power_you_control" } }] }
```

### 6. Alternate Cost Ability (`alternate_cost`)
Grants an alternative way to cast the card (Flashback, Foretell, Madness, Overload, Escape, Cycling, etc.).

```json
{
  "ability_type": "alternate_cost",
  "keyword": "flashback",
  "cost": { "mana": "{1}{B}" },
  "from_zone": "graveyard",
  "after_resolution": "exile_self"
}
```

### 7. Keyword Ability with Parameter (`keyword_parametric`)
Keywords that carry a qualifying value: Protection, Ward, Landwalk, Hexproof from X.

```json
{ "ability_type": "keyword_parametric", "keyword": "protection", "from": { "color": "B" } }
{ "ability_type": "keyword_parametric", "keyword": "protection", "from": { "color": ["R","G"] } }
{ "ability_type": "keyword_parametric", "keyword": "protection", "from": { "type": "artifact" } }
{ "ability_type": "keyword_parametric", "keyword": "ward",       "cost": { "mana": "{2}" } }
{ "ability_type": "keyword_parametric", "keyword": "cycling",    "cost": { "mana": "{2}" } }
```

### 8. Named Procedure (`named_procedure`)
Complex keyword mechanics whose procedure is well-defined and implemented as engine logic
(Cascade, Storm, Dredge, Rebound, etc.). The engine knows the procedure by name.

```json
{
  "ability_type": "triggered",
  "keyword_source": "cascade",
  "trigger": { "event": "cast", "subject": "self" },
  "effects": [{ "type": "named_procedure", "name": "cascade" }]
}
{
  "ability_type": "triggered",
  "keyword_source": "storm",
  "trigger": { "event": "cast", "subject": "self" },
  "effects": [{ "type": "named_procedure", "name": "storm" }]
}
```

---

## Triggers

```json
// Combat triggers
{ "event": "attacks",         "subject": "this" }
{ "event": "blocks",          "subject": "this" }
{ "event": "becomes_blocked", "subject": "this" }
{ "event": "deals_combat_damage", "subject": "this", "to": "player" }

// Zone change triggers
{ "event": "enters_battlefield", "subject": "this" }
{ "event": "enters_battlefield", "subject": "creature", "controller": "you" }
{ "event": "dies",            "subject": "this" }
{ "event": "dies",            "subject": "creature", "controller": "any" }
{ "event": "cast",            "subject": "spell", "type": "instant_or_sorcery" }

// Phase/step triggers
{ "event": "beginning_of_upkeep", "controller": "self" }
{ "event": "beginning_of_combat", "controller": "self" }
{ "event": "end_of_turn",         "controller": "any" }

// Other
{ "event": "draw",            "controller": "you" }
{ "event": "gains_life",      "controller": "you" }
{ "event": "life_loss",       "controller": "opponent" }
```

---

## Costs

```json
{ "mana": "{2}{R}" }
{ "tap": true }
{ "sacrifice": { "selector": "this" } }
{ "sacrifice": { "selector": "creature" } }
{ "discard": { "selector": "card", "count": 1 } }
{ "pay_life": 2 }
{ "exile": { "selector": "from_hand" } }
{ "tap": true, "mana": "{G}" }         // combined cost
```

---

## Selectors

Selectors describe which objects an effect targets or applies to.

```json
// Targeting (player chooses)
{ "type": "target", "filter": "creature" }
{ "type": "target", "filter": "nonblack_creature" }
{ "type": "target", "filter": "creature_or_player" }
{ "type": "target", "filter": "player" }
{ "type": "target", "filter": "opponent" }
{ "type": "target", "filter": "spell" }
{ "type": "target", "filter": "permanent" }
{ "type": "target", "filter": "artifact_or_enchantment" }
{ "type": "target", "filter": "land", "controller": "opponent" }

// Non-targeted selectors
{ "type": "all",    "filter": "creature" }
{ "type": "all",    "filter": "creature", "controller": "opponent" }
{ "type": "each",   "filter": "player" }
{ "type": "each",   "filter": "opponent" }
{ "type": "self" }                          // the card itself
{ "type": "controller" }                    // the card's controller
{ "type": "equipped_creature" }
{ "type": "enchanted_creature" }
{ "type": "attacking_creatures" }
{ "type": "blocking_creatures" }
{ "type": "random", "filter": "card_in_hand", "controller": "opponent" }
```

---

## Effects

### Damage
```json
{ "type": "damage", "amount": 3, "selector": { "type": "target", "filter": "any" } }
{ "type": "damage", "amount": { "ref": "power" }, "selector": { "type": "each", "filter": "creature" } }
{ "type": "damage", "amount": { "ref": "X" }, "divide": "evenly", "selector": { "type": "target", "filter": "any", "count": "any_number" } }
```

### Life
```json
{ "type": "gain_life", "amount": 3, "player": "controller" }
{ "type": "lose_life", "amount": 2, "player": { "type": "target", "filter": "player" } }
{ "type": "set_life",  "amount": 1, "player": { "type": "target", "filter": "player" } }
```

### Mana Production (spell effect — e.g. Dark Ritual)
```json
{ "type": "add_mana", "produces": [{ "color": "B", "amount": 3 }] }
{ "type": "add_mana", "produces": [{ "color": "any", "amount": 1 }] }
{ "type": "add_mana", "produces": [{ "color": "any", "amount": { "ref": "greatest_power" } }] }
```

### Draw / Cards
```json
{ "type": "draw",    "amount": 2, "player": "controller" }
{ "type": "draw",    "amount": 3, "player": { "type": "target", "filter": "player" } }
{ "type": "discard", "amount": 1, "player": "controller", "mode": "choice" }
{ "type": "discard", "amount": 1, "player": { "type": "target", "filter": "player" }, "mode": "random" }
{ "type": "discard", "amount": 1, "player": { "type": "target", "filter": "player" }, "mode": "choice", "chooser": "controller", "filter": "nonland" }
{ "type": "reveal_hand", "player": { "type": "target", "filter": "player" } }
{ "type": "reveal",  "selector": { "type": "top_of_library", "count": 1 } }
{ "type": "put_on_top_of_library", "source": "hand", "amount": 2, "order": "any" }
{ "type": "search_library", "filter": "basic_land", "put": "hand", "shuffle": true }
{ "type": "search_library", "filter": "basic_land", "put": "battlefield", "enters_tapped": true, "then_shuffle": true }
{ "type": "scry",    "amount": 2 }
{ "type": "mill",    "amount": 3, "player": { "type": "target", "filter": "player" } }
```

### Permanent Modification
```json
{ "type": "destroy",    "selector": { "type": "target", "filter": "creature" } }
{ "type": "destroy",    "selector": { "type": "all", "filter": "creature" }, "flags": ["no_regeneration"] }
{ "type": "exile",      "selector": { "type": "target", "filter": "permanent" } }
{ "type": "tap",        "selector": { "type": "target", "filter": "creature" } }
{ "type": "untap",      "selector": { "type": "target", "filter": "permanent" } }
{ "type": "return_to_hand", "selector": { "type": "target", "filter": "permanent" } }
{ "type": "return_to_hand", "selector": { "type": "all", "filter": "creature", "controller": "opponent" } }
{ "type": "bounce",     "selector": { "type": "target", "filter": "creature" } }
{ "type": "return_to_battlefield", "selector": { "type": "target", "filter": "creature_card", "zone": "graveyard" } }
{ "type": "return_to_battlefield", "selector": { "type": "target", "filter": "permanent_card", "zone": "graveyard" }, "enters_tapped": true }
```

### Animate / Become Creature
```json
{ "type": "become_creature", "power": 3, "toughness": 3, "subtypes": ["Elemental"], "keywords": ["haste"], "duration": "end_of_turn", "selector": { "type": "target", "filter": "land" } }
```

### Standalone Shuffle
```json
{ "type": "shuffle_library", "player": "controller" }
```

### Stat Modification (temporary)
```json
{
  "type": "pump",
  "power": 3, "toughness": 3,
  "duration": "end_of_turn",
  "selector": { "type": "target", "filter": "creature" }
}
{
  "type": "pump",
  "power": 1, "toughness": 1,
  "duration": "permanent",
  "selector": { "type": "all", "filter": "creature", "controller": "you" }
}
```

### Keyword Grant
```json
{
  "type": "grant_keyword",
  "keyword": "flying",
  "duration": "end_of_turn",
  "selector": { "type": "target", "filter": "creature" }
}
{
  "type": "grant_keyword",
  "keyword": "haste",
  "duration": "permanent",
  "selector": { "type": "self" }
}
```

### Counters
```json
{ "type": "add_counter",    "counter": "+1/+1", "amount": 1, "selector": { "type": "self" } }
{ "type": "add_counter",    "counter": "+1/+1", "amount": 2, "selector": { "type": "target", "filter": "creature" } }
{ "type": "remove_counter", "counter": "loyalty", "amount": 3, "selector": { "type": "self" } }
{ "type": "add_counter",    "counter": "loyalty", "amount": 1, "selector": { "type": "self" } }
```

### Token Creation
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

### Stack Interaction
```json
{ "type": "counter_spell", "selector": { "type": "target", "filter": "spell" } }
{ "type": "copy_spell",    "selector": { "type": "target", "filter": "instant_or_sorcery" } }
```

### Player Actions
```json
{ "type": "take_extra_turn" }
{ "type": "skip_next_draw", "player": { "type": "target", "filter": "player" } }
```

---

## Conditions

Conditions gate an entire ability or a specific effect.

```json
// On an ability
{ "condition": { "type": "if_you_control", "filter": "creature", "count": 3 } }
{ "condition": { "type": "if_card_type", "filter": "target_is_tapped" } }
{ "condition": { "type": "threshold", "graveyard_count": 7 } }
{ "condition": { "type": "morbid" } }     // creature died this turn
{ "condition": { "type": "revolt" } }     // permanent left battlefield

// "Unless" (negated condition)
{ "condition": { "type": "unless", "inner": { "type": "target_opponent_sacrifices", "filter": "permanent" } } }
```

---

## Replacement Effects

```json
{
  "ability_type": "replacement",
  "replaces": { "event": "dies", "subject": "this" },
  "instead": [
    { "type": "exile", "selector": { "type": "self" } }
  ]
}
{
  "ability_type": "replacement",
  "replaces": { "event": "damage", "subject": "this", "amount": "any" },
  "instead": [],
  "modifier": { "reduce_by": "all" }   // prevent all damage (indestructible-like)
}
```

---

## Static Effects

```json
// Anthem: "Creatures you control get +1/+1"
{
  "ability_type": "static",
  "effect": {
    "type": "continuous_pump",
    "power": 1, "toughness": 1,
    "selector": { "type": "all", "filter": "creature", "controller": "you" }
  }
}

// Restriction: "Creatures can't attack you unless..."
{
  "ability_type": "static",
  "effect": {
    "type": "attack_restriction",
    "selector": { "type": "all", "filter": "creature" },
    "restriction": "cannot_attack_you_unless_controller_controls_3_or_more_creatures"
  }
}

// Cost reduction: "Creature spells you cast cost {1} less"
{
  "ability_type": "static",
  "effect": {
    "type": "cost_reduction",
    "filter": "creature_spell",
    "amount": { "generic": 1 }
  }
}
```

---

## Modal Effects (Choose One / Choose Two)

```json
{
  "ability_type": "spell",
  "modal": {
    "choose": 1,
    "modes": [
      { "label": "A", "effects": [{ "type": "damage", "amount": 3, "selector": { "type": "target", "filter": "creature" } }] },
      { "label": "B", "effects": [{ "type": "gain_life", "amount": 5, "player": "controller" }] }
    ]
  }
}
```

---

## Variable (X) Effects

```json
{
  "ability_type": "spell",
  "effects": [
    {
      "type": "damage",
      "amount": { "ref": "X" },
      "selector": { "type": "target", "filter": "creature_or_player" }
    }
  ],
  "x_cost": true
}
```

---

## Full Card Examples

### Lightning Bolt
```json
{
  "oracle_id": "e3285e6b-...",
  "name": "Lightning Bolt",
  "abilities": [{
    "ability_type": "spell",
    "effects": [{ "type": "damage", "amount": 3, "selector": { "type": "target", "filter": "any" } }]
  }]
}
```

### Llanowar Elves
```json
{
  "oracle_id": "...",
  "name": "Llanowar Elves",
  "abilities": [{
    "ability_type": "mana",
    "cost": { "tap": true },
    "produces": [{ "color": "G", "amount": 1 }]
  }]
}
```

### Doom Blade
```json
{
  "oracle_id": "...",
  "name": "Doom Blade",
  "abilities": [{
    "ability_type": "spell",
    "effects": [{ "type": "destroy", "selector": { "type": "target", "filter": "nonblack_creature" } }]
  }]
}
```

### Dark Confidant
```json
{
  "oracle_id": "...",
  "name": "Dark Confidant",
  "abilities": [{
    "ability_type": "triggered",
    "trigger": { "event": "beginning_of_upkeep", "controller": "self" },
    "effects": [
      { "type": "reveal", "selector": { "type": "top_of_library", "count": 1 } },
      { "type": "lose_life", "amount": { "ref": "revealed_card_cmc" }, "player": "controller" },
      { "type": "put_into_hand", "source": "revealed_card" }
    ]
  }]
}
```

### Wrath of God
```json
{
  "oracle_id": "...",
  "name": "Wrath of God",
  "abilities": [{
    "ability_type": "spell",
    "effects": [{ "type": "destroy", "selector": { "type": "all", "filter": "creature" } }]
  }]
}
```

### Gideon Jura (Planeswalker)
```json
{
  "oracle_id": "...",
  "name": "Gideon Jura",
  "abilities": [
    {
      "ability_type": "activated",
      "loyalty_cost": 2,
      "effects": [{ "type": "attack_restriction", "selector": { "type": "all", "filter": "creature", "controller": "opponent" }, "restriction": "must_attack_this_if_able" }]
    },
    {
      "ability_type": "activated",
      "loyalty_cost": -2,
      "effects": [{ "type": "destroy", "selector": { "type": "target", "filter": "tapped_creature" } }]
    },
    {
      "ability_type": "activated",
      "loyalty_cost": 0,
      "effects": [{ "type": "become_creature", "power": 6, "toughness": 6, "keywords": ["indestructible"], "duration": "end_of_turn" }]
    }
  ]
}
```

---

### Fireball (X spell, divided damage, extra cost per target)
```json
{
  "oracle_id": "...", "name": "Fireball",
  "abilities": [{
    "ability_type": "spell",
    "x_cost": true,
    "additional_cost": { "per_target_beyond_first": { "mana": "{1}" } },
    "effects": [{
      "type": "damage",
      "amount": { "ref": "X" },
      "divide": "evenly",
      "selector": { "type": "target", "filter": "any", "count": "any_number" }
    }]
  }]
}
```

### Thoughtseize (reveal, caster chooses, targeted discard)
```json
{
  "oracle_id": "...", "name": "Thoughtseize",
  "abilities": [{
    "ability_type": "spell",
    "effects": [
      { "type": "reveal_hand",  "player": { "type": "target", "filter": "player" } },
      { "type": "discard", "player": { "type": "target", "filter": "player" }, "chooser": "controller", "filter": "nonland", "amount": 1 },
      { "type": "lose_life", "amount": 2, "player": "controller" }
    ]
  }]
}
```

### White Knight (parametric keyword)
```json
{
  "oracle_id": "...", "name": "White Knight",
  "abilities": [
    { "ability_type": "keyword_parametric", "keyword": "first_strike" },
    { "ability_type": "keyword_parametric", "keyword": "protection", "from": { "color": "B" } }
  ]
}
```

### Lingering Souls (spell + flashback)
```json
{
  "oracle_id": "...", "name": "Lingering Souls",
  "abilities": [
    {
      "ability_type": "spell",
      "effects": [{ "type": "create_token", "count": 2, "token": { "name": "Spirit", "type": "Creature", "subtypes": ["Spirit"], "colors": ["W"], "power": 1, "toughness": 1, "keywords": ["flying"] } }]
    },
    {
      "ability_type": "alternate_cost",
      "keyword": "flashback",
      "cost": { "mana": "{1}{B}" },
      "from_zone": "graveyard",
      "after_resolution": "exile_self"
    }
  ]
}
```

### Bloodbraid Elf (cascade)
```json
{
  "oracle_id": "...", "name": "Bloodbraid Elf",
  "abilities": [
    { "ability_type": "keyword_parametric", "keyword": "haste" },
    {
      "ability_type": "triggered",
      "keyword_source": "cascade",
      "trigger": { "event": "cast", "subject": "self" },
      "effects": [{ "type": "named_procedure", "name": "cascade" }]
    }
  ]
}
```

---

## Open Questions

- [ ] **Fact or Fiction / pile effects** — "separate into two piles, opponent chooses" needs a dedicated effect type with a `pile_choice` interaction model.
- [ ] **Split cards** (Fire // Ice, Appeal // Authority) — two independent spell abilities on one card; the card has two oracle_ids worth of data.
- [ ] **Adventure cards** (Brazen Borrower // Petty Theft) — one permanent half, one spell half; need to represent as two ability blocks with a zone flag.
- [ ] **MDFCs** (Pathway lands, Valki // Tibalt) — two completely independent faces; treated as two cards that share a physical card.
- [ ] **Saga chapters** — triggered abilities that fire on "lore counter added" with a chapter index; need `chapter` field on triggers.
- [ ] **"Copy this spell"** — how does the effect schema reference the spell being copied? Needs a `copy_spell` effect with `inherit_targets: true/false`.
- [ ] **Monarch / Initiative / The Ring / Day-Night** — special game objects/states that aren't permanents; need a global state system.
- [ ] **"As an additional cost" vs normal cost** — additional costs (sacrifice, discard) are part of casting, not effects. Need `additional_cast_cost` field on spell abilities.
- [ ] **Phasing** — permanents that phase in/out; rare but used in competitive play.
- [ ] **Suspend** — exile with time counters, cast when last removed; needs zone + counter tracking.

---

## Next Steps

1. Review this schema against 20-30 diverse real cards — does it cover them?
2. Write the LLM prompt that takes oracle text and produces this JSON
3. Batch-parse the full card pool
4. Build the game engine trigger bus to execute triggered abilities
5. Build the activated ability resolver
6. Build the static effect layer
