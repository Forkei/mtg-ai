"""
train_real.py — Load real Scryfall cards and train the AI on them.

Usage:
    python train_real.py                    # full load, 10k episodes
    python train_real.py --limit 20000      # cap card pool at 20k unique cards
    python train_real.py --episodes 5000    # custom episode count
"""
import sys
import random
import argparse
from pathlib import Path

# ── Args ───────────────────────────────────────────────────────────────────────
parser = argparse.ArgumentParser()
parser.add_argument("--limit",    type=int, default=50000, help="Max unique cards to load")
parser.add_argument("--episodes", type=int, default=10000, help="Training episodes")
parser.add_argument("--resume",   type=str, default=None,  help="Resume from checkpoint path (no .pt)")
args = parser.parse_args()

# ── Load card database ─────────────────────────────────────────────────────────
from mtg_sim.card_loader import CardDatabase
from mtg_sim.deck_builder import DeckBuilder

SCRYFALL_PATH = Path(__file__).parent.parent / "all-cards-20260405092940.json"

print(f"Loading up to {args.limit:,} cards from Scryfall JSON...")
db = CardDatabase.from_scryfall_json(SCRYFALL_PATH, progress=True, limit=args.limit)

builder = DeckBuilder(db)

# Quick sanity check
test_deck = builder.random_deck()
print(f"Test deck: {len(test_deck)} cards | "
      f"lands: {sum(1 for c in test_deck if c.is_land)} | "
      f"spells: {sum(1 for c in test_deck if not c.is_land)}")

sample_names = list({c.name for c in test_deck if not c.is_land})[:8]
print(f"Sample spells: {sample_names}")

# ── Train ──────────────────────────────────────────────────────────────────────
import torch
from train import Config, ActorCritic, train

cfg = Config()
cfg.checkpoint_dir = Path("checkpoints_real")
cfg.checkpoint_dir.mkdir(exist_ok=True)
cfg.save_every  = 200
cfg.log_every   = 50
cfg.n_steps     = 2048   # larger rollouts for more diverse cards
cfg.n_epochs    = 8

print(f"\nStarting training: {args.episodes} episodes on real cards")
print(f"Card pool: {len(db):,} unique cards | Device: {cfg.device}")

if args.resume:
    print(f"Resuming from {args.resume}")
    net = ActorCritic.load(args.resume, cfg)
else:
    net = None  # train() creates a new one if None

def deck_fn():
    return builder.random_deck()

trained_net = train(deck_fn, cfg=cfg, n_episodes=args.episodes)
print("\nDone. Model saved to checkpoints_real/net_final.pt")
