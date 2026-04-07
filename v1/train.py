"""
RL Training — PPO with self-play using PyTorch.

Architecture: shared MLP torso, separate policy + value heads.
Self-play: opponent pool of past checkpoints, sampled with recency bias.
"""
from __future__ import annotations
import os
import sys
import time
import random
import numpy as np
from pathlib import Path
from typing import Optional

import torch
import torch.nn as nn
import torch.optim as optim
import torch.nn.functional as F
from torch.distributions import Categorical

from mtg_sim.observation import OBS_SIZE, N_ACTIONS
from mtg_sim.rl_env import MTGEnv
from mtg_sim.agents import GreedyAgent, RandomAgent


# ── Config ─────────────────────────────────────────────────────────────────────

class Config:
    lr            = 3e-4
    gamma         = 0.99
    gae_lambda    = 0.95
    clip_eps      = 0.2
    value_coef    = 0.5
    entropy_coef  = 0.02
    n_steps       = 1024       # rollout steps per update
    n_epochs      = 6
    batch_size    = 256
    hidden_size   = 256
    max_grad_norm = 0.5
    checkpoint_dir = Path("checkpoints")
    save_every    = 100        # episodes
    pool_size     = 8
    log_every     = 50
    device        = "cuda" if torch.cuda.is_available() else "cpu"


# ── Network ────────────────────────────────────────────────────────────────────

class ActorCritic(nn.Module):
    def __init__(self, cfg: Config):
        super().__init__()
        H = cfg.hidden_size
        self.torso = nn.Sequential(
            nn.Linear(OBS_SIZE, H),
            nn.LayerNorm(H),
            nn.ReLU(),
            nn.Linear(H, H),
            nn.LayerNorm(H),
            nn.ReLU(),
        )
        self.policy_head = nn.Linear(H, N_ACTIONS)
        self.value_head  = nn.Linear(H, 1)

        # Orthogonal init (PPO best practice)
        for m in self.modules():
            if isinstance(m, nn.Linear):
                nn.init.orthogonal_(m.weight, gain=np.sqrt(2))
                nn.init.zeros_(m.bias)
        nn.init.orthogonal_(self.policy_head.weight, gain=0.01)
        nn.init.orthogonal_(self.value_head.weight, gain=1.0)

    def forward(self, obs: torch.Tensor, mask: torch.Tensor = None):
        h = self.torso(obs)
        logits = self.policy_head(h)
        if mask is not None:
            logits = logits.masked_fill(~mask, float("-inf"))
        value = self.value_head(h).squeeze(-1)
        return logits, value

    @torch.no_grad()
    def get_action(self, obs: np.ndarray, mask: np.ndarray, device: str) -> tuple[int, float, float]:
        obs_t  = torch.FloatTensor(obs).unsqueeze(0).to(device)
        mask_t = torch.BoolTensor(mask).unsqueeze(0).to(device)
        logits, value = self(obs_t, mask_t)
        dist   = Categorical(logits=logits[0])
        action = dist.sample()
        log_prob = dist.log_prob(action)
        return int(action.item()), float(log_prob.item()), float(value[0].item())

    def save(self, path: str):
        torch.save(self.state_dict(), path + ".pt")

    @classmethod
    def load(cls, path: str, cfg: Config) -> "ActorCritic":
        net = cls(cfg)
        net.load_state_dict(torch.load(path + ".pt", map_location="cpu"))
        return net


# ── Rollout buffer ─────────────────────────────────────────────────────────────

class RolloutBuffer:
    def __init__(self, n_steps: int, device: str):
        self.n = n_steps
        self.device = device
        self.obs       = np.zeros((n_steps, OBS_SIZE), dtype=np.float32)
        self.actions   = np.zeros(n_steps, dtype=np.int64)
        self.log_probs = np.zeros(n_steps, dtype=np.float32)
        self.rewards   = np.zeros(n_steps, dtype=np.float32)
        self.values    = np.zeros(n_steps, dtype=np.float32)
        self.dones     = np.zeros(n_steps, dtype=np.float32)
        self.masks     = np.zeros((n_steps, N_ACTIONS), dtype=bool)
        self.ptr = 0

    def add(self, obs, action, log_prob, reward, value, done, mask):
        i = self.ptr % self.n
        self.obs[i]       = obs
        self.actions[i]   = action
        self.log_probs[i] = log_prob
        self.rewards[i]   = reward
        self.values[i]    = value
        self.dones[i]     = float(done)
        self.masks[i]     = mask
        self.ptr += 1

    def full(self) -> bool:
        return self.ptr >= self.n

    def compute_gae(self, last_value: float) -> tuple[np.ndarray, np.ndarray]:
        advantages = np.zeros(self.n, dtype=np.float32)
        gae = 0.0
        cfg = Config()
        for t in reversed(range(self.n)):
            nv = last_value if t == self.n - 1 else self.values[t + 1]
            delta = self.rewards[t] + cfg.gamma * nv * (1 - self.dones[t]) - self.values[t]
            advantages[t] = gae = delta + cfg.gamma * cfg.gae_lambda * (1 - self.dones[t]) * gae
        returns = advantages + self.values
        return advantages, returns

    def get_tensors(self, device):
        return (
            torch.FloatTensor(self.obs).to(device),
            torch.LongTensor(self.actions).to(device),
            torch.FloatTensor(self.log_probs).to(device),
            torch.BoolTensor(self.masks).to(device),
        )


# ── PPO update ─────────────────────────────────────────────────────────────────

def ppo_update(net: ActorCritic, optimizer, buffer: RolloutBuffer,
               advantages: np.ndarray, returns: np.ndarray, cfg: Config) -> dict:
    adv = torch.FloatTensor(advantages).to(cfg.device)
    ret = torch.FloatTensor(returns).to(cfg.device)
    adv = (adv - adv.mean()) / (adv.std() + 1e-8)

    obs_t, act_t, old_lp_t, mask_t = buffer.get_tensors(cfg.device)

    metrics = {"policy_loss": 0.0, "value_loss": 0.0, "entropy": 0.0, "updates": 0}

    for _ in range(cfg.n_epochs):
        indices = torch.randperm(buffer.n, device=cfg.device)
        for start in range(0, buffer.n, cfg.batch_size):
            idx = indices[start:start + cfg.batch_size]

            logits, values = net(obs_t[idx], mask_t[idx])
            dist    = Categorical(logits=logits)
            log_probs = dist.log_prob(act_t[idx])
            entropy   = dist.entropy().mean()

            ratio  = (log_probs - old_lp_t[idx]).exp()
            adv_b  = adv[idx]
            surr1  = ratio * adv_b
            surr2  = torch.clamp(ratio, 1 - cfg.clip_eps, 1 + cfg.clip_eps) * adv_b
            p_loss = -torch.min(surr1, surr2).mean()
            v_loss = F.mse_loss(values, ret[idx])
            loss   = p_loss + cfg.value_coef * v_loss - cfg.entropy_coef * entropy

            optimizer.zero_grad()
            loss.backward()
            nn.utils.clip_grad_norm_(net.parameters(), cfg.max_grad_norm)
            optimizer.step()

            metrics["policy_loss"] += p_loss.item()
            metrics["value_loss"]  += v_loss.item()
            metrics["entropy"]     += entropy.item()
            metrics["updates"]     += 1

    n = max(metrics.pop("updates"), 1)
    return {k: v / n for k, v in metrics.items()}


# ── Policy-based opponent agent ────────────────────────────────────────────────

class PolicyAgent:
    """Wraps a trained network as a drop-in Agent for the environment."""
    def __init__(self, net: ActorCritic, device: str):
        self.net = net.to(device)
        self.net.eval()
        self.device = device

    def _act(self, game, player):
        from mtg_sim.observation import game_to_obs, get_legal_action_mask, decode_action
        obs  = game_to_obs(game, player)
        mask = get_legal_action_mask(game, player)
        action, _, _ = self.net.get_action(obs, mask, self.device)
        return decode_action(action, game, player)

    def choose_land_to_play(self, game, player):
        atype, payload = self._act(game, player)
        return payload if atype == "play_land" else None

    def choose_spells_to_cast(self, game, player):
        atype, payload = self._act(game, player)
        return [payload] if atype == "cast" else []

    def choose_attackers(self, game, player):
        atype, payload = self._act(game, player)
        return payload if atype == "attack" else []

    def choose_blockers(self, game, player, attackers):
        atype, payload = self._act(game, player)
        return payload if atype == "block" else {}


# ── Training loop ──────────────────────────────────────────────────────────────

def train(deck_fn, cfg: Config = None, n_episodes: int = 5000):
    cfg = cfg or Config()
    cfg.checkpoint_dir.mkdir(exist_ok=True)

    print(f"Device: {cfg.device}")
    net = ActorCritic(cfg).to(cfg.device)
    optimizer = optim.Adam(net.parameters(), lr=cfg.lr, eps=1e-5)
    buffer = RolloutBuffer(cfg.n_steps, cfg.device)

    opponent_pool: list = [GreedyAgent(), RandomAgent()]
    t0 = time.time()
    wins_window = 0
    ep_rewards = []
    all_win_rates = []

    print(f"Training {n_episodes} episodes | obs={OBS_SIZE} actions={N_ACTIONS}")
    print(f"Network: {OBS_SIZE} -> {cfg.hidden_size} -> {cfg.hidden_size} -> {N_ACTIONS}")

    for episode in range(1, n_episodes + 1):
        # Curriculum: start vs Random only, introduce Greedy at ep 200, self-play at ep 400
        if episode < 200:
            opp = opponent_pool[1]  # RandomAgent
        elif episode < 400:
            opp = random.choice(opponent_pool[:2])  # Random or Greedy
        elif random.random() < 0.7 and len(opponent_pool) > 2:
            # Recency-biased self-play
            opp = opponent_pool[-(random.randint(1, min(3, len(opponent_pool) - 2)))]
        else:
            opp = random.choice(opponent_pool[:2])

        env = MTGEnv(deck_fn, opp, max_turns=100)
        obs, info = env.reset()
        done = False
        ep_reward = 0.0

        while not done:
            mask = info["legal_mask"]
            action, log_prob, value = net.get_action(obs, mask, cfg.device)
            next_obs, reward, terminated, truncated, info = env.step(action)
            done = terminated or truncated

            buffer.add(obs, action, log_prob, reward, value, done, mask)
            ep_reward += reward
            obs = next_obs

            if buffer.full():
                with torch.no_grad():
                    obs_t = torch.FloatTensor(obs).unsqueeze(0).to(cfg.device)
                    mask_t = torch.BoolTensor(info["legal_mask"]).unsqueeze(0).to(cfg.device)
                    _, last_val = net(obs_t, mask_t)
                advantages, returns = buffer.compute_gae(float(last_val[0].item()))
                ppo_update(net, optimizer, buffer, advantages, returns, cfg)
                buffer.ptr = 0

        ep_rewards.append(ep_reward)
        if info.get("winner") == "Agent":
            wins_window += 1

        # Checkpoint + add to pool
        if episode % cfg.save_every == 0:
            ckpt = cfg.checkpoint_dir / f"net_ep{episode}"
            net.save(str(ckpt))
            pool_net = ActorCritic.load(str(ckpt), cfg)
            opponent_pool.append(PolicyAgent(pool_net, cfg.device))
            if len(opponent_pool) > cfg.pool_size + 2:
                opponent_pool.pop(2)

        if episode % cfg.log_every == 0:
            wr = wins_window / cfg.log_every
            wins_window = 0
            all_win_rates.append(wr)
            avg_r = np.mean(ep_rewards[-cfg.log_every:])
            elapsed = time.time() - t0
            eps_per_sec = episode / elapsed
            print(f"  Ep {episode:5d} | win_rate={wr:.2f} | "
                  f"avg_reward={avg_r:.3f} | "
                  f"{eps_per_sec:.0f} ep/s | {elapsed:.0f}s")

    print(f"\nDone. Final 10-window win rate: {np.mean(all_win_rates[-10:]):.2f}")
    net.save(str(cfg.checkpoint_dir / "net_final"))
    return net


# ── Entry point ────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).parent))
    from test_game import build_red_aggro, build_green_white

    def random_deck():
        return random.choice([build_red_aggro, build_green_white])()

    n_ep = int(sys.argv[1]) if len(sys.argv) > 1 else 2000
    train(random_deck, n_episodes=n_ep)
