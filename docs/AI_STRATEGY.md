# AI Strategy

Long-term thinking on the AI architecture. Written after Phase 2 engine work,
before the first real-card training run.

---

## Current Approach (Phase 2)

**Algorithm:** PPO (Proximal Policy Optimization) with self-play opponent pool.
**Network:** 335 → 256 → 256 → 71 (ActorCritic, MLP with LayerNorm)
**Action space:** 71 discrete actions, illegal ones masked to -∞
**Training:** Curriculum (Random → Greedy → self-play), shaped rewards

**Phase 1 results:**
- 82% win rate vs GreedyAgent at episode 500 (hardcoded test cards)
- 56–68% win rate with real Scryfall cards (20k) after 500 episodes

---

## Why PPO Is Right For Now

- Well-understood, stable, works out of the box with legal action masking
- Curriculum learning is proven for bootstrapping game agents from zero
- The engine changes (triggers, effects, static layer) are more important
  than algorithm changes right now
- Once the engine is solid and parsing is complete, PPO gives us a baseline
  to measure everything else against

---

## PPO's Hard Ceiling

MTG is a **two-player imperfect information zero-sum game**. This is the core issue.

PPO treats the observation as if it contains everything needed to make a decision.
But the opponent's hand is hidden. Their deck order is hidden. Their sideboard plan
is hidden. PPO has no framework for this — it just learns a policy that works *on
average* against the training distribution, without explicitly modeling uncertainty
about hidden information.

In practice this means:
- The agent can't learn "they left up two mana, that means counterspell, don't tap out"
- It can't track "they've cast three spells, their hand is probably empty"
- It will tend to play around nothing or play into everything, rather than updating
  on observed information

A human player is constantly doing Bayesian inference about the game state. PPO isn't.

---

## Long-Term Algorithm Candidates

### Option A: MCCFR (Monte Carlo Counterfactual Regret Minimization)
**What it is:** The algorithm class that solved poker (DeepStack, Libratus, Pluribus).
Designed specifically for two-player imperfect information zero-sum games.

**Why it's correct:** CFR converges to a Nash equilibrium — a strategy that cannot
be exploited by any opponent. In poker terms: unbluffable. In MTG terms: plays correctly
around hidden information by definition.

**Why it's hard:**
- Requires abstracting the action space significantly (MTG has far more branching than poker)
- Needs a good information abstraction (what does "having 3 unknown cards in hand" mean
  as a compressed state?)
- Implementation complexity is much higher than PPO
- Training time is much longer

**Verdict:** Theoretically the right answer for 1v1 MTG. Practically, probably Phase 4+ work.

---

### Option B: AlphaZero-style MCTS + Learned Value Network
**What it is:** The algorithm that beat human world champions at Chess and Go.
Learn a value function V(state) and policy P(state, action), use MCTS for lookahead.

**Why it works for MTG even with hidden info:**
- The value network implicitly learns opponent tendencies from self-play
- MCTS explores "what happens if I do X" before committing
- In practice, strong value estimation compensates for not knowing the opponent's hand

**Why it's better than PPO:**
- The lookahead means it can reason about multi-turn plans
- The value network generalizes better across card combinations
- Self-play naturally handles opponent diversity

**Why it's feasible:**
- Less conceptually complex than MCCFR
- Proven to work at superhuman level on deterministic perfect-information games
- The imperfect information compromise is pragmatic rather than theoretically pure

**The catch:** MCTS requires the game tree to be searchable — which means fast game
simulation. Python may need to be partially replaced or JIT-compiled for the inner loop.

**Verdict:** Likely the right Phase 3 algorithm. High quality ceiling, tractable to implement.

---

### Option C: Stay with PPO, Fix the Observation
**What it is:** Keep PPO but dramatically improve what the agent sees.

The current 335-float observation doesn't include:
- What effects each card on the board has (abilities aren't encoded)
- What spells have been cast this game (opponent hand modeling)
- What's in the graveyard beyond raw count

If the observation included rich card ability encodings, PPO might punch higher than expected.
This is the "make the input smarter" approach rather than "make the algorithm smarter."

**Architecture upgrade to pair with this:** Replace the flat MLP with a **Transformer**
that attends over the board (sequence of permanents) and hand (sequence of cards).
This would generalize much better across card combinations.

**Verdict:** Lower investment than switching algorithms. Probably worth doing *before*
committing to MCCFR. The observation encoding is weak regardless of what algorithm is used.

---

## The Problems That Are Actually Hard

### 1. Target Selection
The agent currently can't choose which creature to kill or which player to bolt.
Targets are auto-selected by a heuristic. This means the agent never learns
"kill the 2/2 deathtouch, not the 5/5 vanilla" — it just learns "cast removal."

**Fix:** Hierarchical actions. Step 1: choose spell. Step 2: choose target from
battlefield. This is two separate policy decisions. Requires architecture changes.

**When to tackle:** Before Phase 3 training. It's a fundamental limitation.

### 2. Instant-Speed Play
The agent currently only acts on its own turn. A huge part of MTG skill is:
- Holding up a counterspell and passing
- Flashing in a blocker at end of opponent's turn
- Killing an attacker in response to its trigger

The current loop gives no decision points on the opponent's turn.

**Fix:** Add "priority during opponent's turn" decision points. The agent gets
a chance to act at the end of each phase. Most turns it will pass — but it needs
the option.

**When to tackle:** Phase 3. Requires rl_env.py changes.

### 3. Card Diversity / Generalization
With 28k cards, most will appear in training games only a handful of times.
The agent needs to generalize: "this effect I've seen on 3 cards applies the same
way on this 4th card I've never seen."

The current encoding doesn't make this easy — two cards with identical effects but
different names look completely different to the network unless their schema abilities
are encoded in the observation.

**Fix:** Encode schema abilities in the observation. Each card's effect type,
targeting, and value should be part of what the agent sees — not just its stats
and keyword flags.

**When to tackle:** Phase 3, alongside observation encoding v2.

### 4. Reward Shaping at Scale
The current reward shaping (+damage, +kills) is tuned for aggro. A control deck that
does nothing for 10 turns and then wins gets almost no reward signal along the way.
The agent will never learn "Counterspell their win condition on turn 6" because the
reward for that is ≈ 0 until the game ends.

**Fix:** Better reward decomposition. Possible signals: cards-in-hand advantage,
tempo (mana efficiency), permanents-controlled. Or: use sparse terminal reward
only and rely on MCTS/deeper search to handle long horizons.

**When to tackle:** Ongoing. No perfect solution.

---

## Summary Recommendation

| Phase | Algorithm | Priority fix |
|-------|-----------|-------------|
| 2 (now) | PPO | Get engine right, do first real-card training run |
| 3 | PPO + Transformer obs | Hierarchical target selection, instant-speed play |
| 3+ | AlphaZero MCTS | Replace PPO once engine is fast enough for tree search |
| 4 | MCCFR (maybe) | If we want theoretical Nash equilibrium guarantees |
