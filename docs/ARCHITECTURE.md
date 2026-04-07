# Architecture

## System Overview

```
┌─────────────────────────────────────────────────────────┐
│                    Minecraft Client                      │
│  (Fabric mod — Java 25, MC 26.1)                        │
│  Renders cards, zones, game table UI                     │
└───────────────────┬─────────────────────────────────────┘
                    │ TCP socket (JSON messages)
                    │ game_state → action
┌───────────────────▼─────────────────────────────────────┐
│                    AI Server (Python)                    │
│  ┌──────────────────────────────────────────────────┐   │
│  │  Game Engine (v1/mtg_sim/)                       │   │
│  │  ├── game_state.py     central game object       │   │
│  │  ├── turn_engine.py    drives turn structure     │   │
│  │  ├── combat.py         combat resolution         │   │
│  │  ├── permanent.py      battlefield permanents    │   │
│  │  ├── player.py         player state + mana pool  │   │
│  │  ├── stack.py          the stack (LIFO)          │   │
│  │  ├── trigger_bus.py    ETB/dies/upkeep/eot/cast  │   │
│  │  ├── effect_executor.py  schema effects → game   │   │
│  │  └── static_layer.py  continuous effect refresh  │   │
│  ├─────────────────────────────────────────────────┤   │
│  │  Card Data Layer                                 │   │
│  │  ├── card_loader.py    Scryfall JSON → CardDB    │   │
│  │  │                     auto-attaches abilities.sqlite│
│  │  ├── abilities.sqlite  parsed schema abilities   │   │
│  │  ├── oracle_parser.py  regex (fallback/legacy)   │   │
│  │  └── llm_parser/       Gemini-based batch parser │   │
│  │       ├── prompt.py    system prompt + few-shot  │   │
│  │       ├── parser.py    CardParser class          │   │
│  │       └── batch.py     BatchParser + SQLite      │   │
│  ├─────────────────────────────────────────────────┤   │
│  │  RL Training                                     │   │
│  │  ├── observation.py    game state → float vector │   │
│  │  ├── rl_env.py         Gymnasium environment     │   │
│  │  └── train.py          PPO + self-play           │   │
│  └─────────────────────────────────────────────────┤   │
│     Trained Model: checkpoints/net_final.pt          │   │
└─────────────────────────────────────────────────────────┘
                    │
┌───────────────────▼─────────────────────────────────────┐
│              Card Data Sources                           │
│  all-cards-20260405092940.json  (Scryfall, 2.5 GB)      │
│  MagicCompRules 20260227.txt    (official rules)         │
└─────────────────────────────────────────────────────────┘
```

---

## Data Flow: Card → Playable

```
Scryfall JSON entry
    │
    ▼ card_loader.py
CardDefinition (name, mana_cost, type_line, oracle_text, p/t, keywords,
                schema_abilities=[])
    │
    ├── (legacy) oracle_parser.py → List[Effect]  (regex, ~20-41% coverage)
    │
    └── (Phase 2) llm_parser/
            │  parse_cards.py → Gemini API
            ▼
        abilities.sqlite  ←── one row per oracle_id, status ok/error/skipped
            │
            ▼ card_loader.attach_schema_abilities()
        CardDefinition.schema_abilities = [ability_dict, ...]
            │
            ▼ game_state / trigger_bus / effect_executor / static_layer
        Abilities execute against GameState at the right moment
```

---

## Data Flow: Card Ability Execution

```
CardDefinition.schema_abilities
    │
    ├── ability_type: "triggered"
    │       └── trigger_bus.register(perm) on ETB
    │           trigger_bus.fire("dies" | "entering_battlefield" | ...) → StackItem
    │               └── game_state.resolve_stack() → _resolve_schema_ability()
    │                       └── effect_executor.execute_effects(effects, game, controller, ctx)
    │
    ├── ability_type: "mana"
    │       └── game_state.tap_for_mana(perm, controller) → add to mana pool
    │           (no stack — mana abilities are immediate)
    │
    ├── ability_type: "spell"
    │       └── push StackItem when cast → resolve_stack() → execute_effects()
    │
    ├── ability_type: "static"
    │       └── static_layer.refresh_static_mods(game)
    │           called: before combat, before main phase, inside game_to_obs()
    │
    └── ability_type: "activated"
            └── game_state.activate_ability(perm, ability, controller)
                → StackItem pushed (or mana ability: immediate)
```

---

## Data Flow: Training

```
deck_builder.py → random 60-card deck (from CardDatabase)
    │
    ▼
rl_env.py (MTGEnv)
    ├── reset() → obs (335 floats), info
    ├── step(action) → obs, reward, done, info
    │     ├── decode_action() → (type, payload)
    │     ├── game_state applies action
    │     ├── trigger_bus fires events, drains stack
    │     ├── static_layer refreshed before observation
    │     ├── opponent agent runs
    │     └── shaped_reward()
    └── legal_mask (71 bools) — prevents illegal actions
    │
    ▼
train.py (PPO)
    ├── ActorCritic network (335 → 256 → 256 → 71)
    ├── RolloutBuffer (n_steps=2048)
    ├── GAE advantage estimation
    └── Self-play opponent pool (past checkpoints)
```

---

## Component Dependencies

```
card.py              ← no dependencies (pure data)
enums.py             ← no dependencies
oracle_parser.py     ← enums, card
card_loader.py       ← card, enums, oracle_parser  (+sqlite3 for schema abilities)
permanent.py         ← card, enums
player.py            ← card, enums, permanent
stack.py             ← card, enums, player, permanent
effect_executor.py   ← permanent, player, enums, stack, card
trigger_bus.py       ← permanent, player, stack  (→ game_state via TYPE_CHECKING)
static_layer.py      ← permanent, player, effect_executor
combat.py            ← permanent, enums, game_state
game_state.py        ← player, permanent, stack, enums, card,
                       trigger_bus, effect_executor, static_layer
turn_engine.py       ← game_state, player, permanent, combat, enums, static_layer
observation.py       ← game_state, player, permanent, enums, card, static_layer
rl_env.py            ← game_state, player, permanent, observation, enums, agents
agents.py            ← game_state, player, permanent, enums, card
deck_builder.py      ← card_loader, card, enums
train.py             ← observation, rl_env, agents

llm_parser/prompt.py  ← (no engine deps)
llm_parser/parser.py  ← prompt, google-genai, dotenv
llm_parser/batch.py   ← parser, card (via card_to_dict), sqlite3
parse_cards.py        ← card_loader, llm_parser/parser, llm_parser/batch
validate_100.py       ← card_loader, llm_parser/parser, llm_parser/batch
```

---

## Key Design Decisions

See `docs/DECISIONS.md` for full rationale. Summary:

- **Python** — best ML ecosystem; Minecraft layer calls it over socket
- **Flat action space (71 discrete)** — simple for PPO; target selection deferred
- **Legal action mask** — prevents illegal moves without complex reward shaping
- **Self-play with opponent pool** — avoids overfitting to fixed opponent
- **Curriculum** — Random → Greedy → self-play prevents early collapse
- **Oracle text parsed offline** — game engine never touches free text at runtime
- **Scryfall oracle_id as dedup key** — one entry per unique card regardless of printing
- **Trigger bus** — event-driven; permanents register on ETB, unregister on death
- **Static layer refresh** — reset + reapply before combat and observation encoding
- **Gemini 2.0 Flash** — 85.5% correct on random 83-card validation (0 failures)
