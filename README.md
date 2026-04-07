# MTG AI Engine

A from-scratch Magic: The Gathering AI that learns to play through self-play reinforcement learning — with the goal of playing *any* card at near-human level.

The core idea: instead of hand-coding card rules, an LLM (Gemini 2.0 Flash) parses every card's oracle text into a structured JSON effect schema once, stores it in SQLite, and the game engine executes that schema at runtime. New cards require no code changes.

---

## What's in here

```
v1/
├── mtg_sim/          — game engine (rules, stack, combat, triggers, effects)
├── llm_parser/       — Gemini-powered oracle text → effect schema pipeline
├── train.py          — PPO self-play training (PyTorch)
├── train_real.py     — training entry point with real Scryfall cards
├── replay_game.py    — watch the AI play a game with annotated decisions
├── parse_cards.py    — batch-parse a Scryfall card database
├── validate_100.py   — sample 100 cards and check schema quality
└── checkpoints/
    └── net_final.pt  — pretrained model (3000 episodes, hardcoded decks)

docs/
├── ROADMAP.md        — phased plan and current status
├── ARCHITECTURE.md   — system design and component map
├── DECISIONS.md      — key technical decisions and why
├── EFFECT_SCHEMA.md  — the card effect data model (v3)
├── AI_STRATEGY.md    — PPO vs MCCFR vs AlphaZero analysis
└── logs/             — session logs
```

---

## How it works

### 1. Game Engine (`v1/mtg_sim/`)

A full MTG rules engine in Python:

- 12-step turn structure (untap → upkeep → draw → main → combat → main → end)
- LIFO stack with priority passing
- State-based actions (SBAs): lethal damage, 0-toughness, legend rule, etc.
- Event-driven **trigger bus**: ETB, dies, upkeep, end-of-turn, cast triggers all fire automatically
- **Effect executor**: ~25 effect types handled (damage, destroy, exile, draw, create token, pump, counter, search library, reanimate, etc.)
- **Static effects layer**: continuous anthems and keyword grants refreshed before combat
- Mana system, legal-block checking, trample overflow

### 2. LLM Parsing Pipeline (`v1/llm_parser/`)

Parses any card's oracle text into the effect schema using Gemini 2.0 Flash:

```
Oracle text: "When Ravenous Chupacabra enters, destroy target creature an opponent controls."

→

{
  "ability_type": "triggered",
  "trigger": { "event": "enters_battlefield", "subject": "this" },
  "effects": [
    { "type": "destroy", "selector": { "type": "target", "filter": "creature", "controller": "opponent" } }
  ]
}
```

Validated at 85% OK / 15% warning on a stratified 83-card sample. Run `parse_cards.py` to batch-parse a full Scryfall database (~28k eligible cards).

### 3. RL Training (`v1/train.py`)

**Algorithm:** PPO with legal action masking  
**Observation:** 335-float vector (life totals, creatures, hand, mana, game context)  
**Actions:** 71 discrete (pass, play land ×7, cast spell ×7, attack ×7, block 7×7)  
**Self-play curriculum:** starts vs RandomAgent → GreedyAgent → past versions of itself

The AI learns combat trades, when to develop mana vs cast spells, and basic blocking decisions entirely from reward signals — no hard-coded heuristics.

---

## Quick start

```bash
# Install dependencies
pip install -r requirements.txt

# Run a test game between two GreedyAgents (no data needed)
cd v1
python test_game.py

# Watch the pretrained AI play with annotated decisions
cd v1
python replay_game.py
python replay_game.py --opponent random --seed 42

# Train from scratch
cd v1
python train.py 5000               # 5000 episodes on hardcoded decks

# Train on real Scryfall cards (requires all-cards JSON + abilities.sqlite)
cd v1
python train_real.py --limit 20000 --episodes 10000
```

---

## Using real cards (Scryfall data)

1. Download the [Scryfall bulk data](https://scryfall.com/docs/api/bulk-data) — "All Cards" JSON (~2.5 GB)
2. Place it in the project root
3. Set up a `.env` file with your Gemini API key:
   ```
   GEMINI_API_KEY=your_key_here
   ```
4. Parse cards into the schema database:
   ```bash
   cd v1
   python parse_cards.py --limit 100   # test with 100 cards first
   python parse_cards.py               # full batch (~28k cards, free tier ~20 days)
   ```
5. Train with real cards:
   ```bash
   python train_real.py --episodes 10000
   ```

---

## Replay output (example)

```
==============================================================
  TURN 3  |  Active: AI
==============================================================

  Decision #5  |  Step: precombat_main
--------------------------------------------------------------
  AI          18 life | hand=6 | library=32 | lands=2(2T)
    creatures: none
  OPP         20 life | hand=6 | library=32 | lands=1(1T)
    creatures: none
  Hand: Llanowar Elves[{G}], Llanowar Elves[{G}], Forest, Plains, Plains, Plains
  Mana pool: W:1 G:1  |  untapped lands: 0

  Legal actions (value estimate: +0.372):
    1. CAST: Llanowar Elves [{G}]           88.4%  #################
    2. PASS                                  5.9%  #
    3. CAST: Llanowar Elves [{G}]            5.6%  #

  >> AI chose: CAST: Llanowar Elves [{G}]  (88.4%)
```

---

## Current status

| Component | Status |
|---|---|
| Turn structure + stack + SBAs | Working |
| Trigger bus (ETB, dies, upkeep, combat) | Working |
| Effect executor (~25 types) | Working |
| Static effects layer | Working |
| LLM card parser (Gemini 2.0 Flash) | Working — 85% OK, 15% warning |
| PPO training + self-play | Working |
| Pretrained model (3000 ep) | Included in `checkpoints/` |
| Target selection (AI chooses targets) | Planned — Phase 3 |
| Instant-speed play | Planned — Phase 3 |
| Minecraft integration | Separate repo |

---

## Roadmap

See [`docs/ROADMAP.md`](docs/ROADMAP.md) for the full plan.

The short version:
- **Phase 3:** full batch parse of ~28k cards, expand action space, add target selection as hierarchical actions, train on diverse real card pools
- **Phase 4:** MCCFR or AlphaZero-style MCTS replacing PPO for the endgame
- **Phase 5:** wire into the Minecraft mod for human vs AI play

---

## Architecture

See [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) for the full system diagram.

```
Scryfall JSON ──► CardLoader ──► CardDatabase
                                      │
                    Gemini API ──► LLM Parser ──► abilities.sqlite
                                      │
                              CardDefinition.schema_abilities
                                      │
                    ┌─────────────────┴──────────────────┐
                    │          Game Engine                │
                    │  TriggerBus ──► EffectExecutor      │
                    │  StaticLayer   Stack   GameState    │
                    └─────────────────┬──────────────────┘
                                      │
                               RL Environment (335-obs, 71-act)
                                      │
                              PPO Actor-Critic (PyTorch)
```

---

## Docs

- [`docs/EFFECT_SCHEMA.md`](docs/EFFECT_SCHEMA.md) — the JSON schema for any MTG card ability
- [`docs/DECISIONS.md`](docs/DECISIONS.md) — why Gemini over local LLMs, why PPO now, why offline parsing
- [`docs/AI_STRATEGY.md`](docs/AI_STRATEGY.md) — long-term AI approach: PPO ceiling, MCCFR vs AlphaZero, hard problems
