# Decision Log

Tracks key technical and architectural decisions, why we made them, and alternatives considered.

---

## 2026-04-05 (Session 1)

### D-001: Python as primary language
**Decision:** Python for the simulation engine and AI training.
**Why:** Best ML/RL ecosystem (PyTorch, stable-baselines, etc.). Fast to iterate.
**Minecraft integration:** Fabric mod (Java) calls Python AI server over a TCP socket — clean separation.
**Alternatives considered:** Java (natural for Minecraft but poor ML), Rust (fast but no ML ecosystem), TypeScript (fast to prototype but useless for training).

---

### D-002: Flat discrete action space (71 actions)
**Decision:** 71 discrete actions (pass, play land ×7, cast spell ×7, attack ×7, block ×49).
**Why:** Simple to implement, works well with PPO + legal mask. Enough granularity for basic play.
**Limitations:** Can't express "cast spell AND choose a specific target" in one action — targets are auto-selected by a heuristic. Will need to revisit for Phase 3 (hierarchical actions or multi-head policy).
**Alternatives considered:** Continuous action space (too complex), full combinatorial action space (exponential, impractical).

---

### D-003: Legal action mask
**Decision:** Pass a boolean mask of legal actions to the policy network at every step.
**Why:** Prevents illegal actions without any reward engineering. Standard practice for board games.
**Implementation:** `get_legal_action_mask()` in `observation.py` returns a 71-bool array. Illegal logits set to -inf before softmax.

---

### D-004: Curriculum learning (Random → Greedy → self-play)
**Decision:** First 200 episodes vs RandomAgent only, then introduce GreedyAgent, then self-play.
**Why:** Discovered empirically — training against GreedyAgent from ep 1 produced 0% win rate (signal too sparse). Starting easy lets the agent learn basic game mechanics first.

---

### D-005: Regex oracle parser (temporary)
**Decision:** Used regex patterns as the first oracle text parser.
**Why:** Quick to implement, good enough to get training started. Covers ~41% of instants, 21% of sorceries, 17% of creatures.
**Replacement:** LLM batch parsing (Gemini API) + effect schema. See D-009. Regex kept as fallback for basic land tapping.

---

### D-006: Scryfall as card data source
**Decision:** Use Scryfall bulk "all cards" JSON as the card database.
**Why:** Most complete, well-structured, free, includes oracle text, keywords, legalities, P/T.
**oracle_id as dedup key:** ~526k entries in the file but only ~30k unique cards (rest are reprints).
**File size:** 2.5 GB. Solved with line-by-line streaming parser.

---

### D-007: Shaped rewards
**Decision:** Dense reward shaping in addition to terminal +1/-1.
**Rewards:** +0.02/damage to opponent, -0.01/damage taken, +0.05/opponent creature killed, life-differential signal each step.
**Why:** Terminal-only reward made learning too sparse.
**Risk:** Reward hacking. Mitigated by keeping terminal reward dominant (±1.0 vs shaped ~±0.1/step).

---

### D-008: PyTorch PPO over numpy PPO
**Decision:** Rewrote training from numpy to PyTorch after first attempt.
**Why:** The numpy backward pass was an approximation. Win rate was 0% for 2000 episodes. PyTorch hit 60%+ within 50 episodes.
**Lesson:** Don't hand-roll autograd.

---

## 2026-04-05 (Session 2)

### D-009: Gemini 2.0 Flash as oracle text parser
**Decision:** Use Gemini 2.0 Flash (via Google AI API) for batch-parsing all ~28k cards.
**Why:** Tested Anthropic API (no key available), Ollama/phi3.5 (too small — outputs JSON comments,
wrong ability types), Gemini 2.0 Flash (20/20 on curated test, 85.5% OK on 83 random cards).
**Cost:** Free tier = 1,500 RPD → ~20 days for full run. Paid tier = minutes.
**Key:** Parsing is one-time offline preprocessing. Never called at game runtime.

---

### D-010: Effect schema as offline preprocessing, SQLite at runtime
**Decision:** Oracle text is parsed once into `abilities.sqlite`. The game engine reads
structured JSON at load time and never touches free text.
**Why:** Deterministic execution, no API latency in games, one-time cost per card.
**Schema lives in:** `docs/EFFECT_SCHEMA.md` (v2)
**Parser prompt:** `v1/llm_parser/prompt.py`
**Batch runner:** `v1/parse_cards.py`

---

### D-011: Trigger bus pattern
**Decision:** A `TriggerBus` object owned by `GameState` manages all triggered ability registration and firing. Permanents register their triggers on ETB and unregister on death/exile.
**Why:** Clean separation of "what fires" (bus) from "what executes" (effect_executor).
Avoids scanning all permanents on every event.
**Events fired:** enters_battlefield, dies, beginning_of_upkeep, end_of_turn, beginning_of_combat, cast.
**Files:** `v1/mtg_sim/trigger_bus.py`

---

### D-012: Static effects refresh pattern
**Decision:** Static effects (anthems, keyword grants) are NOT applied once and forgotten.
`refresh_static_mods(game)` resets and reapplies all static contributions before combat,
before each main phase, and inside `game_to_obs()`.
**Why:** A continuous effect must always reflect the current board. Cards entering/leaving
mid-turn would leave stale bonuses if applied once.
**Static fields on Permanent:** `static_power_mod`, `static_toughness_mod`, `static_keywords`.
These don't clear on EOT — only `refresh_static_mods` touches them.
**Files:** `v1/mtg_sim/static_layer.py`

---

### D-013: Auto-target selection (deferred true targeting)
**Decision:** Triggered abilities and AI-cast spells use a heuristic auto-target (e.g. pick
strongest opponent creature for removal). Players never choose targets for triggered abilities.
**Why:** Adding target selection to the RL action space requires hierarchical actions —
a non-trivial architecture change. Phase 2 establishes correct execution first.
**Revisit:** Phase 3. Will likely use: cast action → then target action as a second decision step.

---

### D-014: Mana system boundary (deferred refactor)
**Decision:** Mana logic currently spans turn_engine (auto-tap loop), game_state
(tap_for_mana), agents (can_pay checks), and observation (mana encoding).
Before Phase 3 training: consolidate behind a `ManaSystem` class with three methods:
`available(player)`, `can_pay(card, player)`, `pay(card, player)`.
**Why deferred:** Works correctly now. Clean boundary matters when adding fetch lands,
Cabal Coffers, Mishra's Workshop, etc. — all in one place, not four.

---

### D-015: PPO for Phase 2, evaluate alternatives for Phase 3
**Decision:** Stick with PPO through the first real-card training run. Evaluate MCCFR
or AlphaZero-style MCTS before Phase 3.
**Why PPO now:** Well-understood, works with legal action masking, curriculum learning
is proven. The 82% win rate vs GreedyAgent validates the approach for basic play.
**Why PPO has a ceiling:** MTG is an imperfect information game (hidden hand, hidden
deck order). PPO plays as if it has certainty it doesn't have. Good players model
opponent's hand. PPO can't do this.
**Long-term candidates:**
- MCCFR — designed for 2-player imperfect info zero-sum games (poker-style). Correct
  in theory, harder to implement, needs tighter action space.
- AlphaZero + MCTS — strong value network + lookahead. Partially handles hidden info
  via learned opponent modeling. Middle ground in complexity.
**See also:** `docs/AI_STRATEGY.md`
