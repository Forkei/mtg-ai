"""
replay_game.py — Watch the AI play a full game with annotated decisions.

Shows at every AI decision point:
  - Current board state
  - Legal actions with probability scores
  - The chosen action

Usage:
    python replay_game.py
    python replay_game.py --checkpoint checkpoints/net_final
    python replay_game.py --checkpoint checkpoints_real/net_final
    python replay_game.py --opponent random
    python replay_game.py --seed 42
    python replay_game.py --top-k 5        # show top 5 actions instead of default 4
"""
import sys
import argparse
import numpy as np
import torch
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from mtg_sim.observation import (
    game_to_obs, get_legal_action_mask, decode_action,
    OBS_SIZE, N_ACTIONS,
    ACTION_PASS, ACTION_PLAY_LAND_BASE, ACTION_CAST_SPELL_BASE,
    ACTION_ATTACK_BASE, ACTION_BLOCK_BASE, MAX_ATTACKERS, MAX_BLOCKERS,
)
from mtg_sim.rl_env import MTGEnv
from mtg_sim.agents import GreedyAgent, RandomAgent
from mtg_sim.enums import Step
from train import ActorCritic, Config

# ── Colour output ──────────────────────────────────────────────────────────────
RESET  = "\033[0m"
BOLD   = "\033[1m"
GREEN  = "\033[32m"
YELLOW = "\033[33m"
CYAN   = "\033[36m"
RED    = "\033[31m"
DIM    = "\033[2m"

def bold(s):   return f"{BOLD}{s}{RESET}"
def green(s):  return f"{GREEN}{s}{RESET}"
def yellow(s): return f"{YELLOW}{s}{RESET}"
def cyan(s):   return f"{CYAN}{s}{RESET}"
def red(s):    return f"{RED}{s}{RESET}"
def dim(s):    return f"{DIM}{s}{RESET}"


# ── Action name helpers ────────────────────────────────────────────────────────

def action_label(action_idx: int, game, player) -> str:
    """Human-readable label for an action index."""
    if action_idx == ACTION_PASS:
        return "PASS"

    if ACTION_PLAY_LAND_BASE <= action_idx < ACTION_CAST_SPELL_BASE:
        i = action_idx - ACTION_PLAY_LAND_BASE
        if i < len(player.hand):
            return f"PLAY LAND: {player.hand[i].name}"
        return f"PLAY LAND #{i}"

    if ACTION_CAST_SPELL_BASE <= action_idx < ACTION_ATTACK_BASE:
        i = action_idx - ACTION_CAST_SPELL_BASE
        if i < len(player.hand):
            card = player.hand[i]
            cost = str(card.mana_cost) if str(card.mana_cost) else "0"
            return f"CAST: {card.name} [{cost}]"
        return f"CAST #{i}"

    if ACTION_ATTACK_BASE <= action_idx < ACTION_BLOCK_BASE:
        i = action_idx - ACTION_ATTACK_BASE
        creatures = [p for p in player.battlefield if p.definition.is_creature]
        if i < len(creatures):
            c = creatures[i]
            return f"ATTACK WITH: {c.definition.name} ({c.power}/{c.toughness})"
        return f"ATTACK #{i}"

    if action_idx >= ACTION_BLOCK_BASE:
        idx = action_idx - ACTION_BLOCK_BASE
        j = idx // MAX_BLOCKERS
        i = idx % MAX_BLOCKERS
        attackers = [p for p in game.active_player.battlefield if p.attacking]
        my_creatures = [p for p in player.battlefield if p.can_block()]
        blocker_name = my_creatures[i].definition.name if i < len(my_creatures) else f"#{i}"
        attacker_name = attackers[j].definition.name if j < len(attackers) else f"#{j}"
        return f"BLOCK: {attacker_name} with {blocker_name}"

    return f"ACTION {action_idx}"


def board_summary(player, label: str) -> str:
    creatures = [p for p in player.battlefield if p.definition.is_creature]
    lands = [p for p in player.battlefield if p.definition.is_land]
    creature_strs = []
    for c in creatures:
        flags = []
        if c.tapped: flags.append("T")
        if c.attacking: flags.append("ATK")
        if c.blocking: flags.append(f"BLK->{c.blocking.definition.name}")
        if c.has_summoning_sickness: flags.append("SS")
        flag_str = f" [{','.join(flags)}]" if flags else ""
        creature_strs.append(f"{c.definition.name} {c.power}/{c.toughness}{flag_str}")
    land_count = len(lands)
    tapped_lands = sum(1 for l in lands if l.tapped)
    return (
        f"  {bold(label):30s} {player.life:2d} life | "
        f"hand={len(player.hand)} | library={len(player.library)} | "
        f"lands={land_count}({tapped_lands}T)\n"
        f"    creatures: {', '.join(creature_strs) or dim('none')}"
    )


def hand_summary(player) -> str:
    parts = []
    for c in player.hand:
        cost = str(c.mana_cost) if str(c.mana_cost) else "0"
        if c.is_land:
            parts.append(dim(f"{c.name}"))
        else:
            parts.append(f"{c.name}[{cost}]")
    return "  Hand: " + (", ".join(parts) or dim("empty"))


def separator(char="-", width=62):
    return char * width


# ── Main replay loop ───────────────────────────────────────────────────────────

def replay(checkpoint: str, opponent_type: str, seed: int, top_k: int):
    # Load model
    cfg = Config()
    print(f"Loading model: {checkpoint}.pt")
    try:
        net = ActorCritic.load(checkpoint, cfg)
        net.eval()
    except FileNotFoundError:
        print(red(f"ERROR: {checkpoint}.pt not found."))
        print("Available checkpoints:")
        for p in sorted(Path("checkpoints").glob("*.pt")):
            print(f"  {p}")
        sys.exit(1)

    opponent = GreedyAgent() if opponent_type == "greedy" else RandomAgent()
    print(f"Opponent: {opponent_type}")
    print(f"Seed: {seed}\n")

    from test_game import build_red_aggro, build_green_white
    import random
    random.seed(seed)
    np.random.seed(seed)

    def deck_fn():
        return random.choice([build_red_aggro, build_green_white])()

    env = MTGEnv(deck_fn, opponent, max_turns=60)
    obs, info = env.reset(seed=seed)

    game  = env.game
    agent = env.agent_player
    opp   = env.opp_player

    print(bold(f"{'='*62}"))
    print(bold(f"  GAME START"))
    print(f"  AI    plays: {', '.join(c.name for c in set(agent.library[:8]))[:55]}...")
    print(f"  Opp   plays: {', '.join(c.name for c in set(opp.library[:8]))[:55]}...")
    print(bold(f"{'='*62}\n"))

    decision_count = 0
    prev_turn = 0

    while True:
        # New turn banner
        if game.turn_number != prev_turn:
            prev_turn = game.turn_number
            whose = "AI" if game.active_player == agent else "OPP"
            print(f"\n{bold(separator('='))}")
            print(bold(f"  TURN {game.turn_number}  |  Active: {whose}"))
            print(bold(separator('=')))

        decision_count += 1
        step_name = game.current_step.value if hasattr(game.current_step, 'value') else str(game.current_step)

        # Board state
        print(f"\n  {cyan(f'Decision #{decision_count}')}  |  Step: {step_name}")
        print(separator())
        print(board_summary(agent, "AI"))
        print(board_summary(opp, "OPP"))
        print(hand_summary(agent))

        # Mana
        pool = agent.mana_pool.pool
        untapped = sum(1 for p in agent.battlefield if p.definition.is_land and not p.tapped)
        mana_str = " ".join(f"{c}:{v}" for c, v in pool.items() if v > 0)
        print(f"  Mana pool: {mana_str or 'empty'}  |  untapped lands: {untapped}")

        # Get policy distribution
        mask = info["legal_mask"]
        obs_t  = torch.FloatTensor(obs).unsqueeze(0)
        mask_t = torch.BoolTensor(mask).unsqueeze(0)

        with torch.no_grad():
            logits, value_est = net(obs_t, mask_t)
            logits_np = logits[0].numpy()
            value_val = float(value_est[0].item())

        # Softmax over legal actions only
        legal_indices = np.where(mask)[0]
        legal_logits  = logits_np[legal_indices]
        legal_logits  = legal_logits - legal_logits.max()  # stability
        exp_logits    = np.exp(legal_logits)
        probs         = exp_logits / exp_logits.sum()

        # Sort by probability descending
        sorted_order = np.argsort(-probs)
        print(f"\n  {bold('Legal actions')} (value estimate: {value_val:+.3f}):")

        for rank, li in enumerate(sorted_order[:top_k]):
            act_idx  = legal_indices[li]
            act_prob = probs[li]
            label    = action_label(act_idx, game, agent)
            bar      = "#" * int(act_prob * 20)
            print(f"    {rank+1}. {label:<42s}  {act_prob*100:5.1f}%  {dim(bar)}")

        if len(legal_indices) > top_k:
            print(f"    {dim(f'... +{len(legal_indices) - top_k} more')}")

        # Sample action from policy
        dist   = torch.distributions.Categorical(logits=logits[0])
        action = int(dist.sample().item())
        chosen_label = action_label(action, game, agent)
        chosen_prob  = float(torch.softmax(logits[0], dim=-1)[action].item()) * 100

        print(f"\n  {green('>> AI chose:')} {bold(chosen_label)}  ({chosen_prob:.1f}%)\n")

        # Step
        next_obs, reward, terminated, truncated, info = env.step(action)

        if terminated or truncated:
            obs = next_obs
            break
        obs = next_obs

    # Final result
    print(f"\n{bold(separator('='))}")
    winner = game.winner
    if winner == agent:
        print(bold(green(f"  RESULT: AI WINS after {game.turn_number} turns!")))
    elif winner is not None:
        print(bold(red(f"  RESULT: OPP WINS after {game.turn_number} turns")))
    else:
        print(bold(yellow(f"  RESULT: DRAW / timeout at turn {game.turn_number}")))
    print(f"  AI:  {agent.life} life  |  OPP: {opp.life} life")
    print(f"  Total decisions made by AI: {decision_count}")
    print(bold(separator('=')))


# ── Entry point ────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--checkpoint", default="checkpoints/net_final",
                    help="Path to checkpoint (without .pt)")
    ap.add_argument("--opponent",   default="greedy", choices=["greedy", "random"])
    ap.add_argument("--seed",       type=int, default=7)
    ap.add_argument("--top-k",      type=int, default=4,
                    help="How many top actions to show per decision")
    args = ap.parse_args()

    replay(
        checkpoint=args.checkpoint,
        opponent_type=args.opponent,
        seed=args.seed,
        top_k=args.top_k,
    )
