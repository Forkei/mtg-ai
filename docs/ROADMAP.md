# Roadmap

## Goal

First-of-its-kind general MTG AI that can play any card at near-human or better level,
integrated into Minecraft for human-vs-human and human-vs-AI play.

---

## Phases

### Phase 1 — Simulation Foundation (COMPLETE)
**Goal:** A working 2-player game engine that can run full games.

- [x] Full turn structure (untap → upkeep → draw → main → combat → end)
- [x] Mana system (5 colors, generic cost, tapping lands)
- [x] The stack (spell resolution, LIFO)
- [x] Combat (attackers, blockers, damage, first strike, trample, flying, lifelink, deathtouch)
- [x] State-based actions (0 life, lethal damage, counter cancellation)
- [x] Basic keyword abilities (Flying, Trample, First Strike, Double Strike, Vigilance, Lifelink, Deathtouch, Haste, Reach, Indestructible)
- [x] Scryfall JSON card loader (2.5 GB → 26k unique cards in ~30s)
- [x] Regex oracle text parser (~20–41% coverage by card type, kept as fallback)
- [x] Two heuristic agents (RandomAgent, GreedyAgent)
- [x] Random legal deck construction
- [x] PPO training with self-play opponent pool (82% win rate vs GreedyAgent)

---

### Phase 2 — Full Card Understanding (CURRENT)
**Goal:** Parse and execute any MTG card's effects correctly.

#### 2a — Effect Schema Design
- [x] Define effect schema v1 (spell, triggered, activated, mana, static)
- [x] Stress-test against 26 diverse real cards — 11 gaps found and fixed
- [x] Schema v2: alternate_cost, keyword_parametric, named_procedure, add_mana,
      put_on_top_of_library, chooser on discard, enters_tapped, flags on effects,
      divide on damage, color:"any" in mana, protection

#### 2b — LLM-Assisted Card Parsing
- [x] Parsing prompt written (system prompt + 9 few-shot examples)
- [x] Tested with Gemini 2.0 Flash: 20/20 on hand-curated test suite (0 failures)
- [x] Batch parser infrastructure: CardParser, BatchParser, abilities.sqlite
      Resume support, rate limiting, retry on API errors, --stats CLI
- [x] 83-card random validation run: 85.5% OK, 14.5% WARN, 0 FAIL
- [ ] Fix prompt for ~15% warning cases (naming variants + 6 missing effect types)
- [ ] Full batch parse of ~28k eligible cards
- [ ] Reach 95%+ OK rate on 100-card validation

#### 2c — Grammar Parser (validation + new cards)
- [ ] pyparsing/recursive-descent grammar for 20 most common oracle patterns
- [ ] Used to validate LLM output and parse new cards automatically

#### 2d — Game Engine Expansion
- [x] **Trigger bus** — ETB, dies, upkeep, end-of-turn, beginning-of-combat
- [x] **Mana abilities** — schema-driven (Llanowar Elves, Birds of Paradise,
      non-basic lands); color "any" picks best color from hand
- [x] **Static effects** — continuous pump (anthems), keyword grants; refreshed
      before combat and every observation encoding
- [x] **Activated abilities** — infrastructure: get_activated_abilities(),
      activate_ability(), cost payment (tap, mana, life, sacrifice)
- [x] **Effect executor** — 25+ effect types: damage, draw, destroy, exile,
      create token, pump, grant keyword, add mana, discard, search library,
      bounce, scry, mill, reveal, put_into_hand, counters, and more
- [x] **Token creation** — full token CardDefinitions created at runtime
- [x] **Graveyard / library interaction** — search_library, put_into_hand,
      put_on_top_of_library, mill, reveal_top_of_library
- [x] **Discard effects** — targeted, random, controller-chooses (Thoughtseize)
- [x] **Mass effects** — destroy/exile all with selector
- [ ] **Replacement effects** — "instead" and damage prevention
- [ ] **Equipment & Auras** — attach/enchant permanents
- [ ] **Mana system refactor** — clean ManaSystem interface boundary;
      currently split across turn_engine, game_state, agents
- [ ] **Activated abilities in RL action space** — expand N_ACTIONS from 71

---

### Phase 3 — AI Training at Scale
**Goal:** An AI that plays competitively with any deck.

- [ ] Retrain on full 30k card pool with Phase 2 engine
      (current model trained on skeleton — no triggers, no real effects)
- [ ] Observation encoding v2: encode card abilities, not just stats + keyword flags
- [ ] Hierarchical action space: spell selection → target selection as two steps
- [ ] Instant-speed decisions: agent acts on opponent's turn (hold up interaction)
- [ ] Scale to 100k+ episodes overnight
- [ ] Add planeswalkers, sagas, MDFCs to card pool
- [ ] London mulligan
- [ ] Benchmark vs human-caliber heuristics
- [ ] Evaluate MCCFR or AlphaZero-style MCTS as PPO replacement (see AI_STRATEGY.md)

---

### Phase 4 — Minecraft Integration
**Goal:** Playable MTG in Minecraft, human vs human or vs AI.

- [ ] Design card representation as Minecraft items/blocks
- [ ] Build game table UI (hand/battlefield zones)
- [ ] Python AI server — accepts game state over socket, returns action
- [ ] Java bridge — Fabric mod calls Python AI server
- [ ] Multiplayer sync — two human players on same server
- [ ] Deck builder UI in-game
- [ ] Card art rendering (Scryfall image URLs → texture loading)

---

## What's NOT in scope (for now)
- Draft/sealed
- Commander/EDH
- Competitive tournament rules edge cases
- Un-set / acorn cards
- Physical card recognition
