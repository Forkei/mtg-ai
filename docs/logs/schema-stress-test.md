# Effect Schema Stress Test
**Date:** 2026-04-05  
**Cards tested:** 26  
**Result:** 11 gaps found, schema needs updates before LLM parsing

---

## Card-by-Card Results

### PASS — schema handles these correctly

| Card | Why it works |
|------|-------------|
| Lightning Bolt | `spell → damage(3, target:any)` ✓ |
| Counterspell | `spell → counter_spell(target:spell)` ✓ |
| Doom Blade | `spell → destroy(target:nonblack_creature)` ✓ (filter covers it) |
| Divination | `spell → draw(2, controller)` ✓ |
| Ancestral Recall | `spell → draw(3, target:player)` ✓ |
| Elvish Visionary | `triggered(etb) → draw(1)` ✓ |
| Ravenous Chupacabra | `triggered(etb) → destroy(target:creature, controller:opponent)` ✓ |
| Doomed Traveler | `triggered(dies) → create_token(1/1 Spirit, flying)` ✓ |
| Llanowar Elves | `mana(tap) → add(G)` ✓ |
| Raise the Alarm | `spell → create_token(count:2, 1/1 Soldier)` ✓ |
| Hymn to Tourach | `spell → discard(2, mode:random, target:player)` ✓ |
| Sphinx's Revelation | `spell(X) → gain_life(X) + draw(X)` ✓ |
| Kolaghan's Command | `spell, modal(choose:2) → [4 modes]` — all modes representable ✓ |
| Gravedigger | `triggered(etb, optional) → return_to_hand(target:creature_card, from:graveyard)` ✓ |

---

## GAPS — schema can't represent these

---

### GAP-1: Instant-speed mana production (Dark Ritual)
**Oracle:** `Add {B}{B}{B}.`  
**Problem:** Schema has `mana` ability type only for *permanents* (tap abilities). Dark Ritual
is an *instant* that produces mana as a spell effect. Need an `add_mana` effect type usable
inside `spell` abilities.

**Fix needed:** Add `add_mana` to the effects list:
```json
{ "type": "add_mana", "produces": [{ "color": "B", "amount": 3 }] }
```

---

### GAP-2: "Put cards on top of library" (Brainstorm)
**Oracle:** `Draw three cards, then put two cards from your hand on top of your library in any order.`  
**Problem:** No effect type for "put cards from hand on top of library." Schema has
`search_library` and `mill` but nothing for this direction.

**Fix needed:** Add `put_on_top_of_library` effect:
```json
{ "type": "put_on_top_of_library", "source": "hand", "amount": 2, "order": "any" }
```
Also: the "then" ordering between effects within one ability must be sequential (already
implied by array order, just needs to be documented as guaranteed).

---

### GAP-3: "Can't be regenerated" modifier (Wrath of God)
**Oracle:** `Destroy all creatures. They can't be regenerated.`  
**Problem:** No way to attach modifiers to a destroy effect. Schema treats destroy as atomic.
Regeneration is an old mechanic but the general pattern ("this effect can't be responded to
in X way") needs representation.

**Fix needed:** Add optional `flags` array on effects:
```json
{ "type": "destroy", "selector": { "type": "all", "filter": "creature" }, "flags": ["no_regeneration"] }
```

---

### GAP-4: "Put onto battlefield tapped" (Solemn Simulacrum)
**Oracle:** `...put that card onto the battlefield tapped, then shuffle.`  
**Problem:** `search_library` effect puts a card into play but has no `enters_tapped` flag.
Also the `then shuffle` is a chained sub-effect of the search.

**Fix needed:**
```json
{
  "type": "search_library",
  "filter": "basic_land",
  "put": "battlefield",
  "enters_tapped": true,
  "then_shuffle": true
}
```
Also need `triggered(dies, optional) → draw(1)` — the optional flag on death triggers
needs to be on the ability, not just ETB. Already in schema as `"optional": true`. ✓

---

### GAP-5: "Any color" mana (Birds of Paradise)
**Oracle:** `{T}: Add one mana of any color.`  
**Problem:** Mana ability schema has `"color": "G"` etc. No representation for "any color."

**Fix needed:** Allow `"color": "any"` in mana production:
```json
{ "ability_type": "mana", "cost": { "tap": true }, "produces": [{ "color": "any", "amount": 1 }] }
```

---

### GAP-6: Conditional triggers with power comparisons + "may" + mana from power (Selvala)
**Oracle:**  
`Whenever another creature enters, its controller may draw a card if its power is greater than each other creature's power.`  
`{G}, {T}: Add X mana in any combination of colors, where X is the greatest power among creatures you control.`

**Problems (3 sub-gaps):**
- a) Trigger condition references a dynamic value (`power > each other creature's power`)
- b) "its controller" — the triggered ability's controller is NOT always the card's controller
- c) Mana ability where X is a board-state reference (`greatest power among creatures`)

**Fix needed:** Add `condition` with `compare` type, `context_player` field on triggers,
and `ref` in mana `amount`:
```json
{
  "ability_type": "triggered",
  "trigger": { "event": "enters_battlefield", "subject": "creature", "controller": "any", "not": "self" },
  "condition": { "type": "compare", "left": { "ref": "entering_creature_power" }, "op": ">", "right": { "ref": "max_power_on_battlefield" } },
  "actor": "entering_creature_controller",
  "optional": true,
  "effects": [{ "type": "draw", "amount": 1, "player": "actor" }]
}
```
This is the most complex card tested. Highlights that `actor` (who benefits) can differ from `controller`.

---

### GAP-7: Multi-target divided damage + extra cost per target (Fireball)
**Oracle:** `This spell costs {1} more to cast for each target beyond the first. Fireball deals X damage divided evenly, rounded down, among any number of targets.`

**Problems:**
- a) Variable number of targets ("any number")
- b) Damage divided evenly among targets (not full damage to each)
- c) Additional cost per extra target — cost is not fixed

**Fix needed:** Add `divide` mode and `variable_target_count` and `additional_cost_per_target`:
```json
{
  "ability_type": "spell",
  "x_cost": true,
  "additional_cost": { "per_target_beyond_first": { "mana": "{1}" } },
  "effects": [{
    "type": "damage",
    "amount": { "ref": "X" },
    "divide": "evenly",
    "selector": { "type": "target", "filter": "any", "count": "any_number" }
  }]
}
```

---

### GAP-8: Alternate casting costs — Flashback, Foretell, Madness, etc. (Lingering Souls)
**Oracle:** `Flashback {1}{B}`  
**Problem:** Schema has no representation for alternate casting methods. These are keyword
abilities that grant a second way to cast the card.

**Fix needed:** Add `alternate_cost` ability type:
```json
{
  "ability_type": "alternate_cost",
  "keyword": "flashback",
  "cost": { "mana": "{1}{B}", "exile_self": true },
  "from_zone": "graveyard"
}
```
Same pattern covers: Foretell, Madness, Overload, Escape, Disturb, Cipher.

---

### GAP-9: "Look at hand, you choose what they discard" (Thoughtseize)
**Oracle:** `Target player reveals their hand. You choose a nonland card from it. That player discards that card. You lose 2 life.`

**Problem:** This is a 3-step interaction: reveal → chooser (caster, not target) picks a card
→ that specific card is discarded. The `discard` effect has `mode: choice` but "whose choice"
isn't specified. Thoughtseize is CASTER's choice, not target's.

**Fix needed:** Add `chooser` field to discard effects:
```json
{ "type": "reveal_hand", "player": { "type": "target", "filter": "player" } },
{ "type": "discard", "player": { "type": "target", "filter": "player" }, "chooser": "controller", "filter": "nonland" },
{ "type": "lose_life", "amount": 2, "player": "controller" }
```

---

### GAP-10: Protection (White Knight)
**Oracle:** `Protection from black`  
**Problem:** In open questions list. Needs explicit representation. Protection is a compound
keyword: can't be blocked by, targeted by, dealt damage by, or enchanted by anything matching
the quality.

**Fix needed:** Add `protection` as a keyword with a `from` qualifier:
```json
{ "ability_type": "static", "effect": { "type": "keyword", "keyword": "protection", "from": { "color": "B" } } }
```
Or more cleanly, represent as a keyword on the creature definition with a parameter:
```json
"keywords": [{ "name": "protection", "from": { "color": "B" } }]
```
Note: the `from` qualifier can also be `{ "type": "artifact" }`, `{ "subtype": "Dragon" }`,
`{ "color": ["R", "G"] }` (protection from red and green), or `{ "quality": "monocolored" }`.

---

### GAP-11: Complex keyword abilities — Cascade, Cycling, Evoke, Convoke (Bloodbraid Elf)
**Oracle:** `Cascade — When you cast this spell, exile cards from top of library until you exile a nonland card that costs less. You may cast it without paying its mana cost. Put the exiled cards on the bottom in a random order.`

**Problem:** Cascade is a "when cast" triggered ability with a specific complex procedure.
It's a keyword — but one that can't be expressed as simple effects. Same applies to Cycling
(`{cost}: Discard this, draw a card`), Evoke, Convoke, etc.

**Fix needed:** Two-track approach:
- **Simple keyword abilities** (Cycling, Evoke, Convoke, Replicate): represent as
  `alternate_cost` or `activated` abilities with a standard template
- **Complex keyword abilities** (Cascade, Storm, Dredge): represent as triggered abilities
  with a `keyword_source` tag so the engine knows they come from a named mechanic

```json
{
  "ability_type": "triggered",
  "keyword_source": "cascade",
  "trigger": { "event": "cast", "subject": "self" },
  "effects": [{ "type": "cascade_procedure" }]
}
```
The engine implements `cascade_procedure` as a known named procedure, not decomposed further.
Same for `storm_procedure`, `dredge_procedure`, etc.

---

## Summary of Required Schema Changes

| # | Change | Priority | Affects |
|---|--------|----------|---------|
| GAP-1 | `add_mana` as spell effect type | High | Dark Ritual, any instant that adds mana |
| GAP-2 | `put_on_top_of_library` effect | High | Brainstorm, Ponder, Sensei's Divining Top |
| GAP-3 | `flags` array on effects | Low | Wrath of God (regeneration is obsolete) |
| GAP-4 | `enters_tapped` flag on search/put | High | Rampant Growth, Cultivate, many green spells |
| GAP-5 | `color: "any"` in mana production | High | Birds of Paradise, Mana Confluence, etc. |
| GAP-6 | `actor`, `condition.compare`, power refs | Medium | Selvala, Lord of Extinction type cards |
| GAP-7 | Divided damage, variable target count | Medium | Fireball, Debt to the Deathless |
| GAP-8 | `alternate_cost` ability type | High | Lingering Souls, all Flashback/Foretell/etc. cards |
| GAP-9 | `chooser` field on discard | High | Thoughtseize, Duress, Mind Rot variants |
| GAP-10 | `protection` keyword with qualifier | High | White Knight, Paladin en-Vec, many others |
| GAP-11 | `keyword_source` + named procedures | Medium | Cascade, Storm, Dredge, Cycling |

**High priority gaps affect hundreds of cards. Apply these before LLM batch parsing.**
