import base64
import hashlib
import io
import json
import os
import random
import threading
import time
import urllib.request

from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from PIL import Image
from playwright.sync_api import sync_playwright
from pydantic import BaseModel
import torch
import torch.nn as nn
import torch.nn.functional as F
from torchvision import transforms
import uvicorn

from tools.freqtrade_controller import FreqtradeTool
from tools.market_observation import (
    MARKET_FEATURES, BOT_FEATURES, bot_features, choose_pair, closed_trade_net_profit, closed_trade_reward,
    consecutive, parse_candles, trade_open_timestamp,
)

# ==============================================================================
# 1. CONFIGURATION
# ==============================================================================

DEVICE = torch.device("cuda" if torch.cuda.is_available() else "cpu")
IMG_SIZE = 128
LATENT_DIM = 192
TEXT_DIM = 128
MARKOV_STATES = 32
MAX_CANDIDATES = 24
NOVELTY_THRESHOLD = 0.08
REPLAY_BUFFER_SIZE = 256
RECENT_KEYS_SIZE = 24
BATCH_SIZE = 16
OLLAMA_TRUST_THRESHOLD = 55.0

LEGACY_WEIGHTS_PATH = "weights/weyland_crypto_jepa.pt"
WEIGHTS_PATH = "weights/weyland_crypto_market_v2.pt"
DISCOVERIES_DIR = "discoveries"
ACTION_LOG_PATH = "logs/freqtrade_actions.jsonl"

OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://localhost:11434/api/generate")
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "llama3.2")
HOST = "127.0.0.1"
PORT = 8080

DEFAULT_START_URLS = [
    "https://www.coingecko.com/fr",
    "https://fr.tradingview.com/markets/cryptocurrencies/prices-all/",
    "https://fr.wikipedia.org/wiki/Bitcoin",
    "https://fr.wikipedia.org/wiki/Finance_décentralisée",
]

DEFAULT_PAIRS = ["BTC/USDT", "ETH/USDT", "SOL/USDT"]
ROLE_MAP = {"A": 0.2, "BUTTON": 0.4, "INPUT": 0.6, "SELECT": 0.8, "SCROLL": 1.0}

CRYPTO_SEEDS = [
    "Bitcoin liquidité volume marché",
    "Ethereum Layer 2 frais réseau",
    "Solana activité on-chain",
    "analyse technique cassure support résistance",
    "taux financement open interest dérivés",
]

BULLISH_WORDS = {
    "hausse", "rebond", "adoption", "afflux", "accumulation", "support",
    "cassure", "record", "croissance", "bull", "bullish", "surge", "rally", "inflow",
}
BEARISH_WORDS = {
    "baisse", "chute", "krach", "liquidation", "résistance", "repli",
    "piratage", "faillite", "bear", "bearish", "drop", "crash", "outflow", "hack",
}

CANDIDATE_DOM_JS = """
() => {
    const selector = 'a[href], button, input[type="text"], input[type="search"], input:not([type]), select, [role="button"]';
    const results = [];
    for (const el of document.querySelectorAll(selector)) {
        const rect = el.getBoundingClientRect();
        if (rect.width < 8 || rect.height < 8) continue;
        if (rect.top < 0 || rect.left < 0 || rect.bottom > window.innerHeight || rect.right > window.innerWidth) continue;
        const style = window.getComputedStyle(el);
        if (style.visibility === 'hidden' || style.display === 'none') continue;
        const label = (
            el.innerText ||
            el.getAttribute('aria-label') ||
            el.getAttribute('placeholder') ||
            el.getAttribute('name') ||
            ''
        ).trim().slice(0, 60);
        results.push({
            tag: el.tagName,
            x1: rect.left / window.innerWidth,
            y1: rect.top / window.innerHeight,
            x2: rect.right / window.innerWidth,
            y2: rect.bottom / window.innerHeight,
            cx: rect.left + rect.width / 2,
            cy: rect.top + rect.height / 2,
            href: el.getAttribute('href') || '',
            text: label,
        });
    }
    return results;
}
"""


# ==============================================================================
# 2. MODÈLE LATENT JEPA + POLITIQUES D'ACTION MARCHÉ (ACHAT / VENTE / ATTENTE)
# ==============================================================================

class RepReLU(nn.Module):
    def __init__(self, latent_dim=LATENT_DIM, init_threshold=0.15):
        super().__init__()
        self.threshold = nn.Parameter(torch.full((1, latent_dim), init_threshold))

    def forward(self, x):
        return F.relu(x - F.softplus(self.threshold))


class SubJEPALoss(nn.Module):
    def __init__(self, latent_dim=LATENT_DIM, num_subspaces=6, sub_dim=32, num_knots=17, t_max=3.0):
        super().__init__()
        self.num_subspaces = num_subspaces
        self.sub_dim = sub_dim
        q_mat, _ = torch.linalg.qr(torch.randn(latent_dim, latent_dim))
        self.register_buffer("ortho_basis", q_mat)
        t = torch.linspace(0, t_max, num_knots)
        self.register_buffer("t", t)
        self.register_buffer("target_cf", torch.exp(-0.5 * (t ** 2)))

    def forward(self, z):
        batch_size, dim = z.shape
        if batch_size < 4:
            return torch.tensor(0.0, device=z.device)
        z_ortho = z @ self.ortho_basis
        total = torch.tensor(0.0, device=z.device)
        for k in range(self.num_subspaces):
            start = k * self.sub_dim
            end = min(start + self.sub_dim, dim)
            sub_z = z_ortho[:, start:end]
            sub_z = (sub_z - sub_z.mean(dim=0, keepdim=True)) / (sub_z.std(dim=0, keepdim=True) + 1e-5)
            angles = sub_z.unsqueeze(-1) * self.t.view(1, 1, -1)
            cf_mag = torch.sqrt(torch.cos(angles).mean(dim=0) ** 2 + torch.sin(angles).mean(dim=0) ** 2 + 1e-8)
            total = total + F.mse_loss(cf_mag, self.target_cf.unsqueeze(0).expand_as(cf_mag))
        return total / self.num_subspaces


def compute_sparsity_and_jaccard(z_t, z_t1):
    sparsity_loss = 0.5 * (z_t.abs().mean() + z_t1.abs().mean())
    a_t = torch.tanh(5.0 * z_t)
    a_t1 = torch.tanh(5.0 * z_t1)
    intersection = torch.sum(torch.min(a_t, a_t1), dim=-1)
    union = torch.sum(torch.max(a_t, a_t1), dim=-1) + 1e-6
    jaccard_dist = torch.mean(1.0 - (intersection / union))
    return sparsity_loss, jaccard_dist


class FastTextEncoder(nn.Module):
    def __init__(self, out_dim=TEXT_DIM, buckets=4096):
        super().__init__()
        self.buckets = buckets
        self.register_buffer("_device_anchor", torch.empty(0))
        self.proj = nn.Sequential(
            nn.Linear(buckets, 256),
            nn.GELU(),
            nn.Linear(256, out_dim),
            nn.LayerNorm(out_dim),
        )

    def _hash_batch(self, text_list):
        mat = torch.zeros((len(text_list), self.buckets), dtype=torch.float32)
        for i, txt in enumerate(text_list):
            clean = "".join(c.lower() if c.isalnum() else " " for c in (txt or ""))
            tokens = [t for t in clean.split() if len(t) > 1]
            ngrams = tokens + [f"{tokens[j]}_{tokens[j+1]}" for j in range(len(tokens) - 1)]
            if not ngrams:
                continue
            for tok in ngrams:
                bucket = int(hashlib.md5(tok.encode("utf-8")).hexdigest(), 16) % self.buckets
                mat[i, bucket] += 1.0
            mat[i] = F.normalize(mat[i], p=2, dim=0)
        return mat

    def forward(self, text_list):
        bow = self._hash_batch(text_list).to(self._device_anchor.device)
        return F.normalize(self.proj(bow), p=2, dim=-1)


class AdaLNZeroBlock(nn.Module):
    def __init__(self, hidden_dim, cond_dim):
        super().__init__()
        self.norm = nn.LayerNorm(hidden_dim, elementwise_affine=False)
        self.mlp = nn.Sequential(
            nn.Linear(hidden_dim, hidden_dim * 2),
            nn.GELU(),
            nn.Linear(hidden_dim * 2, hidden_dim),
        )
        self.ada_modulation = nn.Sequential(
            nn.SiLU(),
            nn.Linear(cond_dim, hidden_dim * 3),
        )
        nn.init.zeros_(self.ada_modulation[-1].weight)
        nn.init.zeros_(self.ada_modulation[-1].bias)

    def forward(self, x, cond):
        shift, scale, gate = self.ada_modulation(cond).chunk(3, dim=-1)
        h = self.norm(x) * (1.0 + scale) + shift
        return x + gate * self.mlp(h)


class SparseVisualEncoder(nn.Module):
    def __init__(self, latent_dim=LATENT_DIM):
        super().__init__()
        self.conv = nn.Sequential(
            nn.Conv2d(3, 32, 4, stride=2, padding=1),
            nn.GroupNorm(8, 32),
            nn.GELU(),
            nn.Conv2d(32, 64, 4, stride=2, padding=1),
            nn.GroupNorm(8, 64),
            nn.GELU(),
            nn.Conv2d(64, 128, 4, stride=2, padding=1),
            nn.GroupNorm(16, 128),
            nn.GELU(),
            nn.Conv2d(128, 256, 4, stride=2, padding=1),
            nn.GroupNorm(16, 256),
            nn.GELU(),
            nn.AdaptiveAvgPool2d((2, 2)),
            nn.Flatten(),
            nn.Linear(256 * 4, latent_dim),
            nn.LayerNorm(latent_dim),
            RepReLU(latent_dim),
        )

    def forward(self, img):
        return self.conv(img)


class CandidateActionPredictor(nn.Module):
    def __init__(self, latent_dim=LATENT_DIM, action_dim=9):
        super().__init__()
        self.action_proj = nn.Sequential(
            nn.Linear(action_dim, latent_dim),
            nn.GELU(),
            nn.Linear(latent_dim, latent_dim),
        )
        self.block1 = AdaLNZeroBlock(latent_dim, latent_dim)
        self.block2 = AdaLNZeroBlock(latent_dim, latent_dim)
        self.out_proj = nn.Linear(latent_dim, latent_dim)

    def forward(self, z_t, action_vec):
        cond = self.action_proj(action_vec)
        h = self.block1(z_t, cond)
        h = self.block2(h, cond)
        return F.relu(z_t + self.out_proj(h))


class DecisionAlignedHead(nn.Module):
    def __init__(self, latent_dim=LATENT_DIM):
        super().__init__()
        self.net = nn.Sequential(
            nn.Linear(latent_dim * 3, 256),
            nn.LayerNorm(256),
            nn.GELU(),
            nn.Linear(256, 1),
        )

    def forward(self, z_t, z_t1_pred, goal_latent):
        delta = z_t1_pred - z_t
        feat = torch.cat([delta, z_t1_pred * goal_latent, goal_latent], dim=-1)
        return self.net(feat).squeeze(-1)


class MarkovLatentChain(nn.Module):
    def __init__(self, latent_dim=LATENT_DIM, num_states=MARKOV_STATES):
        super().__init__()
        self.num_states = num_states
        self.prototypes = nn.Parameter(F.normalize(torch.randn(num_states, latent_dim), dim=-1))
        self.register_buffer("trans_counts", torch.ones(num_states, num_states) * 0.1)

    def state_distribution(self, z):
        z_norm = F.normalize(z + 1e-6, dim=-1)
        p_norm = F.normalize(self.prototypes, dim=-1)
        return F.softmax(10.0 * (z_norm @ p_norm.T), dim=-1)

    def prototype_loss(self, z):
        z_norm = F.normalize(z.detach() + 1e-6, dim=-1)
        p_norm = F.normalize(self.prototypes, dim=-1)
        sim = z_norm @ p_norm.T
        probs = F.softmax(10.0 * sim, dim=-1)
        align = -(probs * sim).sum(dim=-1).mean()
        avg_probs = probs.mean(dim=0)
        balance = (avg_probs * torch.log(avg_probs + 1e-8)).sum()
        return align + 0.1 * balance

    @torch.no_grad()
    def update_transitions(self, z_t, z_t1):
        q_t = self.state_distribution(z_t)
        q_t1 = self.state_distribution(z_t1)
        self.trans_counts.mul_(0.98).add_(torch.einsum("bi,bj->ij", q_t, q_t1))

    def transition_matrix(self):
        return self.trans_counts / (self.trans_counts.sum(dim=-1, keepdim=True) + 1e-6)

    @torch.no_grad()
    def multi_step_reachability(self, z_t1_preds, goal_latent, horizon=3):
        q_next = self.state_distribution(z_t1_preds)
        q_goal = self.state_distribution(goal_latent)
        a_mat = torch.matrix_power(self.transition_matrix(), max(1, horizon - 1))
        return ((q_next @ a_mat) * q_goal).sum(dim=-1)


class TradingPolicyHead(nn.Module):
    """Politique expérimentale : contexte Web, bot, marché et prévision."""
    def __init__(self, latent_dim=LATENT_DIM, text_dim=TEXT_DIM):
        super().__init__()
        self.net = nn.Sequential(
            nn.Linear(latent_dim + text_dim + BOT_FEATURES + 2 * MARKET_FEATURES, 192),
            nn.LayerNorm(192), nn.GELU(), nn.Linear(192, 3),
        )

    def forward(self, features):
        return self.net(features)


class WeylandCryptoBrain(nn.Module):
    def __init__(self):
        super().__init__()
        self.encoder = SparseVisualEncoder()
        self.predictor = CandidateActionPredictor()
        self.text_encoder = FastTextEncoder()
        self.text_to_latent = nn.Linear(TEXT_DIM, LATENT_DIM)
        self.decision_head = DecisionAlignedHead(LATENT_DIM)
        self.markov_chain = MarkovLatentChain(LATENT_DIM, MARKOV_STATES)
        self.market_predictor = nn.Sequential(
            nn.Linear(LATENT_DIM + TEXT_DIM + BOT_FEATURES + MARKET_FEATURES, 128),
            nn.GELU(), nn.Linear(128, MARKET_FEATURES), nn.Tanh(),
        )
        self.trading_head = TradingPolicyHead(LATENT_DIM, TEXT_DIM)
        self.sub_jepa = SubJEPALoss(latent_dim=LATENT_DIM, num_subspaces=6, sub_dim=32)
        self.logit_scale = nn.Parameter(torch.tensor(2.6592))

    @torch.no_grad()
    def get_latent_profile(self, obs):
        self.eval()
        z = self.encoder(obs).squeeze(0)
        sparsity_pct = round((1.0 - (z > 1e-4).float().mean().item()) * 100.0, 1)
        max_val = z.max().item() + 1e-6
        neurons_64 = [round(min(1.0, val / max_val), 2) for val in z[:64].tolist()]
        return z, sparsity_pct, neurons_64

    @torch.no_grad()
    def predict_and_measure_delta(self, obs_t, action_vec, obs_t1):
        self.eval()
        z_t = self.encoder(obs_t)
        z_t1 = self.encoder(obs_t1)
        z_t1_pred = self.predictor(z_t, action_vec)

        real_delta = torch.norm(z_t1 - z_t, dim=-1).item()
        pred_delta = torch.norm(z_t1_pred - z_t, dim=-1).item()
        pred_err_single = F.mse_loss(z_t1_pred, z_t1).item()

        ratio_err = abs(pred_delta - real_delta) / (max(pred_delta, real_delta) + 0.15)
        trust = max(0.0, min(100.0, (1.0 - 0.5 * ratio_err - 0.25 * min(1.0, pred_err_single)) * 100.0))
        return real_delta, round(trust, 1)

    @torch.no_grad()
    def market_context(self, obs, page_text, snapshot, market, trust):
        """Fige la perception exacte avant la décision ou prochaine bougie."""
        self.eval()
        z_vis = self.encoder(obs)
        z_txt = self.text_encoder([page_text])
        numeric = torch.tensor(
            [bot_features(snapshot, market.pair, trust) + market.features],
            dtype=torch.float32, device=DEVICE,
        )
        return torch.cat([z_vis, z_txt, numeric], dim=-1).detach().cpu()

    def learn_market_transition(self, previous_context, next_market):
        """Prédiction des caractéristiques de la prochaine bougie clôturée."""
        predicted = self.market_predictor(previous_context.to(DEVICE))
        target = torch.tensor([next_market.features], dtype=torch.float32, device=DEVICE)
        return F.smooth_l1_loss(predicted, target)

    @torch.no_grad()
    def decide_trading_action(self, market_context, page_text, can_buy, can_sell):
        self.eval()
        current = market_context.to(DEVICE)
        forecast = self.market_predictor(current)
        features = torch.cat([current, forecast], dim=-1)
        words = set("".join(c.lower() if c.isalnum() else " " for c in (page_text or "")).split())
        bias = (0.0, len(words & BULLISH_WORDS) * 0.25, len(words & BEARISH_WORDS) * 0.25)
        allowed = (True, bool(can_buy), bool(can_sell))
        probs = self._policy_log_probs(features, bias, allowed).exp()
        choice = torch.multinomial(probs.squeeze(0), 1).item()
        return ("HOLD", "BUY", "SELL")[choice], round(probs[0, choice].item() * 100, 1), (
            features.detach().cpu(), bias, allowed, choice
        )

    def _policy_log_probs(self, features, bias, allowed):
        logits = self.trading_head(features.to(DEVICE))
        logits = logits + torch.tensor([bias], dtype=logits.dtype, device=logits.device)
        mask = torch.tensor([allowed], dtype=torch.bool, device=logits.device)
        return F.log_softmax((logits / 0.7).masked_fill(~mask, float("-inf")), dim=-1)

    def train_trading_policy(self, decision_context, reward_signal):
        """Rejeu pondéré par résultat net d'une position clôturée et identifiée."""
        features, bias, allowed, choice = decision_context
        log_probs = self._policy_log_probs(features, bias, allowed)
        return -log_probs[0, choice] * max(-2.0, min(2.0, float(reward_signal)))


    def compute_loss(self, obs_t, action_vec, obs_t1, page_texts):
        z_t = self.encoder(obs_t)
        z_t1_target = self.encoder(obs_t1)
        z_t1_pred = self.predictor(z_t, action_vec)

        pred_loss = F.mse_loss(z_t1_pred, z_t1_target.detach())

        z_vis_norm = F.normalize(z_t1_target.detach() + 1e-6, p=2, dim=-1)
        z_txt_norm = F.normalize(self.text_to_latent(self.text_encoder(page_texts)), p=2, dim=-1)
        scale = self.logit_scale.exp().clamp(max=50.0)
        logits = scale * (z_vis_norm @ z_txt_norm.T)
        labels = torch.arange(logits.shape[0], device=logits.device)
        align_loss = 0.5 * (F.cross_entropy(logits, labels) + F.cross_entropy(logits.T, labels))

        pos_scores = self.decision_head(z_t.detach(), z_t1_pred, z_txt_norm.detach())
        neg_scores = self.decision_head(z_t.detach(), z_t1_pred, torch.roll(z_txt_norm.detach(), shifts=1, dims=0))
        decision_loss = F.softplus(-pos_scores).mean() + F.softplus(neg_scores).mean()

        reg_loss = 0.5 * (self.sub_jepa(z_t) + self.sub_jepa(z_t1_target))
        lp_loss, jaccard_loss = compute_sparsity_and_jaccard(z_t, z_t1_target)
        proto_loss = 0.5 * (self.markov_chain.prototype_loss(z_t) + self.markov_chain.prototype_loss(z_t1_target))
        self.markov_chain.update_transitions(z_t.detach(), z_t1_target.detach())

        total_loss = (
            pred_loss
            + 0.20 * align_loss
            + 0.15 * decision_loss
            + 0.10 * reg_loss
            + 0.05 * lp_loss
            + 0.08 * jaccard_loss
            + 0.05 * proto_loss
        )
        return total_loss, pred_loss.item(), align_loss.item(), reg_loss.item(), jaccard_loss.item()

    @torch.no_grad()
    def plan_next_action(self, obs_t, candidate_actions, candidate_texts, candidate_keys, recent_keys, goal_text="", epsilon=0.15):
        self.eval()
        n = candidate_actions.shape[0]
        if n == 0:
            return 0, 0.0, 0.0

        z_t = self.encoder(obs_t)
        z_t_exp = z_t.expand(n, -1)
        z_t1_preds = self.predictor(z_t_exp, candidate_actions)
        curiosity_scores = torch.norm(z_t1_preds - z_t_exp, dim=-1)

        repeat_penalty = torch.tensor(
            [1.6 if key in recent_keys else 0.0 for key in candidate_keys],
            dtype=torch.float32,
            device=z_t.device,
        )

        if goal_text and goal_text.strip():
            goal_vec = self.text_encoder([goal_text])
            goal_latent = F.normalize(self.text_to_latent(goal_vec), p=2, dim=-1)
            goal_latent_exp = goal_latent.expand(n, -1)
            preds_norm = F.normalize(z_t1_preds + 1e-6, p=2, dim=-1)

            cand_txt_vecs = self.text_encoder(candidate_texts)
            direct_txt_sim = F.cosine_similarity(cand_txt_vecs, goal_vec.expand(n, -1), dim=-1)
            decision_utility = torch.sigmoid(self.decision_head(z_t_exp, z_t1_preds, goal_latent_exp))
            markov_reach = self.markov_chain.multi_step_reachability(z_t1_preds, goal_latent, horizon=3)
            latent_goal_sim = F.cosine_similarity(preds_norm, goal_latent_exp, dim=-1)
            input_bonus = candidate_actions[:, 8] * 0.45

            total_scores = (
                1.5 * direct_txt_sim
                + 0.9 * decision_utility
                + 0.7 * latent_goal_sim
                + 0.6 * markov_reach
                + 0.15 * curiosity_scores
                + input_bonus
                - repeat_penalty
            )
            probs = F.softmax(total_scores / 0.25, dim=0)
            idx = torch.multinomial(probs, 1).item()
            return idx, curiosity_scores[idx].item(), max(0.0, direct_txt_sim[idx].item())

        if random.random() < epsilon:
            idx = random.randrange(n)
            return idx, curiosity_scores[idx].item(), 0.0

        probs = F.softmax((curiosity_scores - repeat_penalty) / 0.5, dim=0)
        idx = torch.multinomial(probs, 1).item()
        return idx, curiosity_scores[idx].item(), 0.0


# ==============================================================================
# 3. OUTILS D'EXPLORATION WEB & JOURNALISATION
# ==============================================================================

def log_ft_action(entry):
    os.makedirs(os.path.dirname(ACTION_LOG_PATH), exist_ok=True)
    record = {"ts": time.strftime("%Y-%m-%d %H:%M:%S"), **entry}
    with open(ACTION_LOG_PATH, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


def ask_ollama_mentor(goal_text, page_title, candidate_labels):
    if not candidate_labels:
        return None
    limit = min(12, len(candidate_labels))
    menu = "\n".join(f"{i}: {lbl}" for i, lbl in enumerate(candidate_labels[:limit]))
    prompt = (
        f"Objectif: {goal_text or 'explorer le marché crypto'}\n"
        f"Page: {page_title}\n"
        f"Actions:\n{menu}\n"
        f"Réponds uniquement par le numéro (0 à {limit - 1})."
    )
    payload = json.dumps({
        "model": OLLAMA_MODEL,
        "prompt": prompt,
        "stream": False,
        "options": {"temperature": 0.1, "num_predict": 8},
    }).encode("utf-8")
    req = urllib.request.Request(OLLAMA_URL, data=payload, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=2.5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            raw = data.get("response", "").strip()
            for tok in raw.replace(":", " ").replace(".", " ").replace(",", " ").split():
                if tok.isdigit():
                    idx = int(tok)
                    if 0 <= idx < limit:
                        return idx
    except Exception:
        return None
    return None


def save_discovery_note(goal, url, title, excerpt, match_pct):
    os.makedirs(DISCOVERIES_DIR, exist_ok=True)
    slug = "".join(c if c.isalnum() else "_" for c in (title or "page")[:35]).strip("_") or "page"
    fname = f"{time.strftime('%Y%m%d_%H%M%S')}_{slug}.md"
    fpath = os.path.join(DISCOVERIES_DIR, fname)
    content = (
        f"---\n"
        f"source: MU-TH-UR-6000\n"
        f"date: {json.dumps(time.strftime('%Y-%m-%d %H:%M:%S'))}\n"
        f"objectif: {json.dumps(goal, ensure_ascii=False)}\n"
        f"score_heuristique: {match_pct:.1f}\n"
        f"url: {json.dumps(url, ensure_ascii=False)}\n"
        f"---\n\n"
        f"# {title or 'Page observée'}\n\n"
        f"> **URL :** {url}  \n"
        f"> **Objectif :** {goal} (score heuristique : {match_pct:.1f} %)\n\n"
        f"## Extrait capturé\n\n"
        f"{excerpt}\n"
    )
    with open(fpath, "w", encoding="utf-8") as f:
        f.write(content)
    return fname


# ==============================================================================
# 4. ENVIRONNEMENT NAVIGATEUR PLAYWRIGHT
# ==============================================================================

class CockpitWebEnv:
    def __init__(self, playwright, start_urls=None):
        self.seed_urls = list(start_urls or DEFAULT_START_URLS)
        self.start_url = self.seed_urls[0]
        self.browser = playwright.chromium.launch(headless=True)
        self.context = self.browser.new_context(viewport={"width": 1024, "height": 768})
        self.page = self.context.new_page()
        self._pending_new_page = None
        self.context.on("page", self._on_new_page)
        self.transform = transforms.Compose([
            transforms.Resize((IMG_SIZE, IMG_SIZE)),
            transforms.ToTensor(),
            transforms.Normalize(mean=[0.485, 0.456, 0.406], std=[0.229, 0.224, 0.225]),
        ])
        self.page.goto(self.start_url, wait_until="domcontentloaded", timeout=15000)

    def _on_new_page(self, new_page):
        self._pending_new_page = new_page

    def _sync_active_page(self):
        new_page = self._pending_new_page
        if new_page is None:
            return
        self._pending_new_page = None
        try:
            new_page.wait_for_load_state("domcontentloaded", timeout=8000)
            old_page = self.page
            self.page = new_page
            if old_page and old_page != new_page and not old_page.is_closed():
                old_page.close()
        except Exception:
            pass

    def observe(self):
        self._sync_active_page()
        screenshot_bytes = self.page.screenshot(type="jpeg", quality=65)
        b64 = base64.b64encode(screenshot_bytes).decode("ascii")
        image = Image.open(io.BytesIO(screenshot_bytes)).convert("RGB")
        tensor = self.transform(image).unsqueeze(0).to(DEVICE)
        try:
            title = self.page.title()
        except Exception:
            title = ""
        return tensor, b64, self.page.url, title

    def extract_text_excerpt(self):
        try:
            txt = self.page.evaluate(
                "() => Array.from(document.querySelectorAll('p, h1, h2')).map(e => e.innerText.trim()).filter(t => t.length > 40).slice(0, 6).join('\\n\\n')"
            )
            return (txt or "")[:1500]
        except Exception:
            return ""

    def extract_candidates(self, goal_text="", page_title=""):
        try:
            raw_items = self.page.evaluate(CANDIDATE_DOM_JS)
        except Exception:
            raw_items = []

        if len(raw_items) > MAX_CANDIDATES - 2:
            raw_items = random.sample(raw_items, MAX_CANDIDATES - 2)

        meta, vectors, texts, keys = [], [], [], []
        for item in raw_items:
            tag = item["tag"]
            role_val = ROLE_MAP.get(tag, 0.3)
            has_text = 1.0 if len(item["text"]) > 0 else 0.0
            is_input = 1.0 if tag == "INPUT" else 0.0
            vectors.append([role_val, item["x1"], item["y1"], item["x2"], item["y2"], has_text, 0.0, 0.0, is_input])

            if tag == "INPUT":
                if goal_text.strip():
                    query_str = goal_text.strip()
                else:
                    title_words = [w for w in (page_title or "").split() if len(w) > 4]
                    query_str = random.choice(title_words) if title_words and random.random() < 0.5 else random.choice(CRYPTO_SEEDS)
                meta.append({
                    "type": "type",
                    "cx": item["cx"],
                    "cy": item["cy"],
                    "query": query_str,
                    "label": f"INPUT: saisir « {query_str[:22]} »",
                })
                texts.append(f"rechercher {item['text']} {query_str}")
                keys.append(f"INPUT:{round(item['x1'], 2)}:{round(item['y1'], 2)}:{query_str}")
            else:
                label = f"{tag}: {item['text'][:32]}" if item["text"] else f"{tag} (icône)"
                meta.append({"type": "click", "cx": item["cx"], "cy": item["cy"], "label": label})
                texts.append(item["text"])
                keys.append(f"{tag}:{item['href'][:40]}:{item['text'][:20]}")

        vectors.append([ROLE_MAP["SCROLL"], 0.0, 0.0, 1.0, 1.0, 0.0, 1.0, 1.0, 0.0])
        meta.append({"type": "scroll", "delta": 450, "label": "Défilement bas"})
        texts.append("descendre défiler lire la suite")
        keys.append(f"SCROLL_DOWN:{self.page.url[:35]}")

        vectors.append([ROLE_MAP["SCROLL"], 0.0, 0.0, 1.0, 1.0, 0.0, 1.0, -1.0, 0.0])
        meta.append({"type": "scroll", "delta": -450, "label": "Défilement haut"})
        texts.append("remonter haut de page menu")
        keys.append(f"SCROLL_UP:{self.page.url[:35]}")

        return torch.tensor(vectors, dtype=torch.float32, device=DEVICE), meta, texts, keys

    def execute(self, action_meta):
        try:
            atype = action_meta["type"]
            if atype == "click":
                self.page.mouse.click(int(action_meta["cx"]), int(action_meta["cy"]))
                self.page.wait_for_timeout(750)
            elif atype == "type":
                self.page.mouse.click(int(action_meta["cx"]), int(action_meta["cy"]))
                self.page.wait_for_timeout(200)
                self.page.keyboard.press("Control+A")
                self.page.keyboard.type(action_meta["query"], delay=35)
                self.page.keyboard.press("Enter")
                self.page.wait_for_timeout(900)
            else:
                self.page.mouse.wheel(0, action_meta["delta"])
                self.page.wait_for_timeout(450)

            if not self.page.url.startswith("http"):
                self.page.goto(random.choice(self.seed_urls), wait_until="domcontentloaded", timeout=10000)
        except Exception:
            try:
                self.page.goto(random.choice(self.seed_urls), wait_until="domcontentloaded", timeout=10000)
            except Exception:
                pass

    def close(self):
        self.browser.close()


# ==============================================================================
# 5. ÉTAT PARTAGÉ & BOUCLE D'AGENT AUTONOME
# ==============================================================================

STATE = {
    "running": True,
    "paused": True,
    "ollama_assist": False,
    "ft_reachable": False,
    "ft_dry_run": False,
    "ft_balance": 0.0,
    "ft_profit_pct": 0.0,
    "ft_open_trades": 0,
    "market_pair": "",
    "market_timeframe": "",
    "market_candle_ts": None,
    "market_close": None,
    "market_loss": None,
    "market_updates": 0,
    "trade_learning_updates": 0,
    "last_trade_reward": None,
    "last_trade_net": None,
    "stake_currency": "",
    "last_ft_decision": "HOLD",
    "step": 0,
    "skipped_updates": 0,
    "discoveries_count": 0,
    "pred_err": 0.0,
    "align_err": 0.0,
    "wm_trust": 100.0,
    "sparsity_pct": 0.0,
    "neurons_64": [0.0] * 64,
    "goal": "apprendre le marché crypto",
    "seed_urls": list(DEFAULT_START_URLS),
    "pending_url": None,
    "current_url": "Initialisation...",
    "page_title": "",
    "last_action": "En pause",
    "goal_match": 0.0,
    "screenshot_b64": "",
    "history": [],
    "discoveries": [],
    "logs": [],
}
STATE_LOCK = threading.Lock()


def add_log(sender, message):
    with STATE_LOCK:
        STATE["logs"].append({"time": time.strftime("%H:%M:%S"), "sender": sender, "msg": message})
        if len(STATE["logs"]) > 60:
            STATE["logs"].pop(0)


def _publish_observation(b64, url, title, sparsity_pct, neurons_64):
    with STATE_LOCK:
        STATE["screenshot_b64"] = b64
        STATE["current_url"] = url
        STATE["page_title"] = title
        STATE["sparsity_pct"] = sparsity_pct
        STATE["neurons_64"] = neurons_64


def write_checkpoint(data):
    """Publication atomique du checkpoint local : jamais de fichier partiel."""
    temp_path = WEIGHTS_PATH + ".tmp"
    torch.save(data, temp_path)
    os.replace(temp_path, WEIGHTS_PATH)


def agent_worker():
    os.makedirs(os.path.dirname(WEIGHTS_PATH), exist_ok=True)
    os.makedirs(DISCOVERIES_DIR, exist_ok=True)

    model = WeylandCryptoBrain().to(DEVICE)
    ft_tool = FreqtradeTool()

    restored = {}
    if os.path.exists(WEIGHTS_PATH):
        data = torch.load(WEIGHTS_PATH, map_location="cpu", weights_only=True)
        if data.get("format_version") == 2:
            restored = data
            model.load_state_dict(restored["model"])
        else:
            model.load_state_dict(data)
        add_log("SYSTÈME", f"Poids chargés depuis {WEIGHTS_PATH} ({DEVICE}).")
    elif os.path.exists(LEGACY_WEIGHTS_PATH):
        old = torch.load(LEGACY_WEIGHTS_PATH, map_location=DEVICE, weights_only=True)
        current = model.state_dict()
        compatible = {k: v for k, v in old.items() if k in current
                      and not k.startswith("trading_head.") and v.shape == current[k].shape}
        model.load_state_dict(compatible, strict=False)
        add_log("SYSTÈME", "Mémoire Web v8 reprise ; nouvelles têtes marché et décision initialisées.")
    else:
        add_log("SYSTÈME", f"Cerveau initialisé sur {DEVICE}. Prêt à explorer le web et piloter Freqtrade (dry-run).")

    optimizer = torch.optim.AdamW(model.parameters(), lr=3e-4, weight_decay=1e-4)
    if restored.get("optimizer"):
        optimizer.load_state_dict(restored["optimizer"])
    replay_buffer = []
    recent_keys = []
    saved_urls = set()
    last_trust = 100.0
    last_market = {}
    market_cache = {}
    market_poll_at = {}
    whitelist = []
    whitelist_poll_at = 0.0
    same_bot = restored.get("api_url") == ft_tool.api_url
    last_decision = dict(restored.get("last_decision", {})) if same_bot else {}
    pending_trades = dict(restored.get("pending_trades", {})) if same_bot else {}
    trade_poll_at = 0.0
    market_updates = int(restored.get("market_updates", 0))
    trade_learning_updates = int(restored.get("trade_learning_updates", 0))
    market_loss_value = restored.get("market_loss")
    last_trade_reward = restored.get("last_trade_reward")
    last_trade_net = restored.get("last_trade_net")

    def save_checkpoint():
        write_checkpoint({
            "format_version": 2, "model": model.state_dict(), "optimizer": optimizer.state_dict(),
            "api_url": ft_tool.api_url, "last_decision": last_decision,
            "pending_trades": pending_trades, "market_updates": market_updates,
            "trade_learning_updates": trade_learning_updates, "market_loss": market_loss_value,
            "last_trade_reward": last_trade_reward, "last_trade_net": last_trade_net,
        })

    with sync_playwright() as p:
        env = CockpitWebEnv(p, start_urls=STATE["seed_urls"])
        obs_t, b64, url, title = env.observe()
        _, sparsity_pct, neurons_64 = model.get_latent_profile(obs_t)
        _publish_observation(b64, url, title, sparsity_pct, neurons_64)

        while True:
            with STATE_LOCK:
                if not STATE["running"]:
                    break
                paused = STATE["paused"]
                goal = STATE["goal"]
                ollama_assist = STATE["ollama_assist"]
                pending_url = STATE["pending_url"]
                seed_urls = list(STATE["seed_urls"])
                step = STATE["step"]
                if pending_url:
                    STATE["pending_url"] = None

            env.seed_urls = seed_urls
            if pending_url:
                try:
                    add_log("AGENT", f"Ouverture de {pending_url}")
                    env.page.goto(pending_url, wait_until="domcontentloaded", timeout=15000)
                    obs_t, b64, url, title = env.observe()
                    _, sparsity_pct, neurons_64 = model.get_latent_profile(obs_t)
                    recent_keys.clear()
                    _publish_observation(b64, url, title, sparsity_pct, neurons_64)
                except Exception as exc:
                    add_log("ERREUR", f"Échec d'ouverture de l'URL : {exc}")

            if paused:
                time.sleep(0.25)
                continue

            # 1. Exploration web : choix et exécution d'une action sur la page
            cand_tensor, cand_meta, cand_texts, cand_keys = env.extract_candidates(goal_text=goal, page_title=title)
            idx, _, match_score = model.plan_next_action(
                obs_t, cand_tensor, cand_texts, cand_keys, recent_keys, goal_text=goal
            )

            if ollama_assist and last_trust < OLLAMA_TRUST_THRESHOLD:
                mentor_idx = ask_ollama_mentor(goal, title, [m["label"] for m in cand_meta])
                if mentor_idx is not None:
                    idx = mentor_idx
                    add_log("MENTOR", f"Action #{idx} suggérée par Ollama ({cand_meta[idx]['label']})")

            chosen_vec = cand_tensor[idx:idx + 1]
            chosen_info = cand_meta[idx]
            recent_keys.append(cand_keys[idx])
            if len(recent_keys) > RECENT_KEYS_SIZE:
                recent_keys.pop(0)

            env.execute(chosen_info)
            obs_t1, b64, url, title = env.observe()

            real_change, wm_trust = model.predict_and_measure_delta(obs_t, chosen_vec, obs_t1)
            last_trust = wm_trust
            _, sparsity_pct, neurons_64 = model.get_latent_profile(obs_t1)
            excerpt = env.extract_text_excerpt()
            context_txt = f"{title} {excerpt[:400]} {goal}"

            # 2. Observation du bot et du marché, prévision, retour de résultat.
            snap = ft_tool.get_snapshot()
            open_trades = snap.get("open_trades", [])
            open_count = len(open_trades)
            cur_profit = float(snap.get("profit_pct", 0.0))
            cur_bal = float(snap.get("balance", 0.0))
            is_dry = snap.get("dry_run") is True
            is_reach = snap.get("reachable") is True
            market = None
            ft_summary = "HOLD (attente de données du bot)"
            conf_pct = 0.0
            now = time.monotonic()

            if is_reach and is_dry:
                if now >= whitelist_poll_at:
                    whitelist = ft_tool.get_whitelist()
                    whitelist_poll_at = now + 30.0
                pair = choose_pair(whitelist, goal, title, step)
                timeframe = snap.get("timeframe", "")
                if pair and timeframe:
                    key = (pair, timeframe)
                    if now >= market_poll_at.get(key, 0.0):
                        ok, data = ft_tool.get_pair_candles(pair, timeframe, limit=60)
                        market_cache[key] = data if ok else None
                        market_poll_at[key] = now + 15.0
                    market = parse_candles(market_cache.get(key), pair, timeframe)

                # Apprendre seulement à partir de positions réellement clôturées et
                # identifiées comme issues de décisions acceptées par l'API.
                if pending_trades and now >= trade_poll_at:
                    trade_poll_at = now + 10.0
                    trade_id = next(iter(pending_trades))
                    trade_pair, opened_at, contexts = pending_trades.pop(trade_id)
                    ok, result = ft_tool.get_trade(trade_id)
                    reward = closed_trade_reward(result, trade_id, trade_pair, opened_at) if ok else None
                    if ok and isinstance(result, dict) and trade_open_timestamp(result) not in (None, opened_at):
                        add_log("FREQTRADE", f"Identité de position #{trade_id} changée ; retour ignoré.")
                        save_checkpoint()
                    elif reward is None:
                        pending_trades[trade_id] = (trade_pair, opened_at, contexts)
                    else:
                        for decision_context in contexts if reward != 0.0 else []:
                            optimizer.zero_grad()
                            model.train()
                            pol_loss = model.train_trading_policy(decision_context, reward)
                            pol_loss.backward()
                            optimizer.step()
                            trade_learning_updates += 1
                        last_trade_reward = reward
                        last_trade_net = closed_trade_net_profit(result, trade_id, trade_pair, opened_at)
                        save_checkpoint()
                        log_ft_action({"action": "TRADE_RESULT", "trade_id": trade_id, "pair": trade_pair,
                                       "net_profit": last_trade_net, "currency": snap.get("stake_currency", ""), "reward": reward})
                        add_log("FREQTRADE", f"Position #{trade_id} clôturée : résultat net {last_trade_net:+.4f}, récompense {reward:+.3f}")

                if market is not None:
                    key = (market.pair, market.timeframe)
                    context = model.market_context(obs_t1, context_txt, snap, market, wm_trust)
                    previous = last_market.get(key)
                    if previous is None or market.candle_ts > previous[0].candle_ts:
                        if previous and consecutive(previous[0], market):
                            optimizer.zero_grad()
                            model.train()
                            market_loss = model.learn_market_transition(previous[1], market)
                            market_loss.backward()
                            optimizer.step()
                            market_loss_value = round(market_loss.item(), 6)
                            market_updates += 1
                        last_market[key] = (market, context)
                        log_ft_action({"action": "MARKET_OBSERVATION", "pair": market.pair,
                                       "timeframe": market.timeframe, "candle_ts": market.candle_ts,
                                       "close": market.close, "features": list(market.features),
                                       "balance": cur_bal, "profit_pct": cur_profit,
                                       "open_trades": open_count, "url": url, "title": title,
                                       "market_prediction_loss": market_loss_value if previous and consecutive(previous[0], market) else None})

                    if market.candle_ts > last_decision.get(key, 0):
                        pair_trades = [t for t in open_trades if t.get("pair") == market.pair
                                       and str(t.get("trade_id", "")).isdigit()]
                        decision_label, conf_pct, decision_context = model.decide_trading_action(
                            context, context_txt, open_count < 3 and not pair_trades, bool(pair_trades)
                        )
                        with STATE_LOCK:
                            may_act = STATE["running"] and not STATE["paused"]
                        if may_act:
                            last_decision[key] = market.candle_ts
                            ft_summary = f"{decision_label} {market.pair}"
                            if not ft_tool.allow_simulated_orders:
                                ft_summary = f"HOLD (observation : proposition {decision_label} {market.pair})"
                            elif decision_label in ("BUY", "SELL"):
                                target_id = None
                                opened_at = None
                                if decision_label == "BUY":
                                    ok_order, response = ft_tool.force_buy(market.pair)
                                    if ok_order and isinstance(response, dict):
                                        target_id = response.get("trade_id")
                                        opened_at = trade_open_timestamp(response)
                                else:
                                    target_id = pair_trades[0]["trade_id"]
                                    opened_at = trade_open_timestamp(pair_trades[0])
                                    ok_order, response = ft_tool.force_sell(target_id)
                                ft_summary += " (demande acceptée)" if ok_order else " (refus/erreur API)"
                                log_ft_action({"action": decision_label, "pair": market.pair, "ok": ok_order,
                                               "trade_id": target_id, "candle_ts": market.candle_ts,
                                               "timeframe": market.timeframe, "url": url, "trust": wm_trust})
                                if ok_order and str(target_id).isdigit() and int(target_id) > 0:
                                    trade_id = int(target_id)
                                    if opened_at is None:
                                        found, trade_data = ft_tool.get_trade(trade_id)
                                        if found and isinstance(trade_data, dict) and trade_data.get("pair") == market.pair:
                                            opened_at = trade_open_timestamp(trade_data)
                                    entry = pending_trades.get(trade_id)
                                    if opened_at is None:
                                        add_log("FREQTRADE", "Horodatage de position manquant ; aucun apprentissage attribué.")
                                    elif entry is not None:
                                        if entry[:2] == (market.pair, opened_at) and not any(c[3] == decision_context[3] for c in entry[2]):
                                            entry[2].append(decision_context)
                                    elif len(pending_trades) < 128:
                                        pending_trades[trade_id] = (market.pair, opened_at, [decision_context])
                                    else:
                                        add_log("FREQTRADE", "Suivi des résultats saturé ; nouvelle décision non attribuée.")
                                elif ok_order:
                                    add_log("FREQTRADE", "Demande acceptée sans identifiant ; aucun apprentissage attribué.")
                                if ok_order:
                                    save_checkpoint()
                                add_log("FREQTRADE", ft_summary)
                        else:
                            ft_summary = "HOLD (agent en pause)"
                    else:
                        ft_summary = f"HOLD (bougie déjà observée : {market.pair})"
                else:
                    ft_summary = "HOLD (bougies clôturées indisponibles)"
            elif is_reach:
                ft_summary = "HOLD (bloqué : dry_run non confirmé)"
            else:
                whitelist = []
                whitelist_poll_at = 0.0
                market_cache.clear()
                market_poll_at.clear()
                last_market.clear()

            # 3. Apprentissage auto-supervisé du World Model sur les transitions web
            pred_err = align_err = 0.0
            skipped = real_change < NOVELTY_THRESHOLD

            if not skipped:
                replay_buffer.append((obs_t.cpu(), chosen_vec.cpu(), obs_t1.cpu(), title))
                if len(replay_buffer) > REPLAY_BUFFER_SIZE:
                    replay_buffer.pop(0)

                if len(replay_buffer) >= BATCH_SIZE:
                    model.train()
                    batch = random.sample(replay_buffer, BATCH_SIZE)
                    b_obs_t = torch.cat([x[0] for x in batch]).to(DEVICE)
                    b_act = torch.cat([x[1] for x in batch]).to(DEVICE)
                    b_obs_t1 = torch.cat([x[2] for x in batch]).to(DEVICE)
                    b_txt = [x[3] for x in batch]

                    optimizer.zero_grad()
                    loss, pred_err, align_err, _, _ = model.compute_loss(b_obs_t, b_act, b_obs_t1, b_txt)
                    loss.backward()
                    optimizer.step()

            if goal and url not in saved_urls and len(excerpt) > 80:
                goal_tokens = [w.lower() for w in goal.split() if len(w) > 2]
                title_low = (title or "").lower()
                if goal_tokens and any(tok in title_low for tok in goal_tokens):
                    saved_urls.add(url)
                    fname = save_discovery_note(goal, url, title, excerpt, match_score * 100.0)
                    with STATE_LOCK:
                        STATE["discoveries_count"] += 1
                        STATE["discoveries"].insert(0, {"file": fname, "title": title[:45], "url": url})
                        STATE["discoveries"] = STATE["discoveries"][:10]
                    add_log("ARCHIVE", f"Note enregistrée : {fname}")

            obs_t = obs_t1

            with STATE_LOCK:
                STATE["step"] += 1
                step_num = STATE["step"]
                if skipped:
                    STATE["skipped_updates"] += 1
                else:
                    STATE["pred_err"] = round(pred_err, 4)
                    STATE["align_err"] = round(align_err, 4)
                STATE["ft_reachable"] = is_reach
                STATE["ft_dry_run"] = is_dry
                STATE["ft_balance"] = cur_bal
                STATE["ft_profit_pct"] = cur_profit
                STATE["ft_open_trades"] = open_count
                STATE["last_ft_decision"] = ft_summary
                STATE["market_pair"] = market.pair if market else ""
                STATE["market_timeframe"] = market.timeframe if market else ""
                STATE["market_candle_ts"] = market.candle_ts if market else None
                STATE["market_close"] = market.close if market else None
                STATE["market_loss"] = market_loss_value
                STATE["market_updates"] = market_updates
                STATE["trade_learning_updates"] = trade_learning_updates
                STATE["last_trade_reward"] = last_trade_reward
                STATE["last_trade_net"] = last_trade_net
                STATE["stake_currency"] = snap.get("stake_currency", "")
                STATE["wm_trust"] = wm_trust
                STATE["sparsity_pct"] = sparsity_pct
                STATE["neurons_64"] = neurons_64
                STATE["current_url"] = url
                STATE["page_title"] = title
                STATE["last_action"] = chosen_info["label"]
                STATE["goal_match"] = round(match_score * 100.0, 1)
                STATE["screenshot_b64"] = b64

                if pred_err > 0:
                    STATE["history"].append({"step": step_num, "err": round(pred_err, 4)})
                    if len(STATE["history"]) > 80:
                        STATE["history"].pop(0)

            if step_num % 5 == 0:
                add_log("AGENT", f"[{step_num}] {chosen_info['label']} -> Outil FT: {ft_summary} ({conf_pct:.0f}%)")

            if step_num % 100 == 0:
                save_checkpoint()
                add_log("SYSTÈME", f"Checkpoint sauvegardé à l'étape {step_num}.")

        save_checkpoint()
        env.close()


# ==============================================================================
# 6. COCKPIT WEB LOCAL (FASTAPI)
# ==============================================================================

app = FastAPI()


class CommandInput(BaseModel):
    text: str


HTML_DASHBOARD = """<!DOCTYPE html>
<html lang="fr">
<head>
<meta charset="UTF-8">
<title>MU-TH-UR 6000 // Crypto Lab</title>
<style>
  :root {
    --bg: #080c0b;
    --panel: #0e1513;
    --border: #1e332c;
    --accent: #42e3a8;
    --amber: #f2b459;
    --text: #dcebe5;
    --muted: #6c877d;
  }
  * { box-sizing: border-box; margin: 0; padding: 0; }
  body {
    background: var(--bg);
    color: var(--text);
    font-family: 'JetBrains Mono', 'Fira Code', monospace;
    height: 100vh;
    display: grid;
    grid-template-rows: 52px 1fr;
    overflow: hidden;
  }
  header {
    border-bottom: 1px solid var(--border);
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 0 20px;
    background: #0b100e;
  }
  .brand { color: var(--accent); font-weight: bold; letter-spacing: 1.5px; }
  .status-pill { display: flex; gap: 14px; font-size: 12px; color: var(--muted); }
  .status-pill span b { color: var(--text); }
  main {
    display: grid;
    grid-template-columns: 1.35fr 1fr;
    gap: 12px;
    padding: 12px;
    height: calc(100vh - 52px);
  }
  .col { display: flex; flex-direction: column; gap: 12px; min-height: 0; }
  .card {
    background: var(--panel);
    border: 1px solid var(--border);
    border-radius: 6px;
    display: flex;
    flex-direction: column;
    overflow: hidden;
  }
  .card-header {
    padding: 8px 12px;
    border-bottom: 1px solid var(--border);
    font-size: 11px;
    text-transform: uppercase;
    letter-spacing: 1px;
    color: var(--accent);
    display: flex;
    justify-content: space-between;
    align-items: center;
  }
  .viewport-box {
    flex: 1;
    display: flex;
    align-items: center;
    justify-content: center;
    background: #050807;
    overflow: hidden;
  }
  .viewport-box img { max-width: 100%; max-height: 100%; object-fit: contain; }
  .url-bar {
    padding: 6px 12px;
    font-size: 11px;
    color: var(--amber);
    background: #090e0c;
    border-top: 1px solid var(--border);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .metrics-grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px; padding: 10px 12px; }
  .metric { background: #080c0b; border: 1px solid #172822; padding: 8px; border-radius: 4px; }
  .metric .label { font-size: 10px; color: var(--muted); }
  .metric .val { font-size: 15px; font-weight: bold; color: var(--accent); margin-top: 4px; }
  .neuron-strip {
    display: grid;
    grid-template-columns: repeat(64, 1fr);
    gap: 2px;
    padding: 6px 12px 10px 12px;
    background: #080c0b;
    border-top: 1px solid #13241e;
  }
  .neuron-cell { height: 14px; border-radius: 2px; background: #101c18; transition: background 0.2s; }
  canvas { width: 100%; height: 80px; display: block; background: #070b0a; }
  .chat-log {
    flex: 1;
    padding: 10px 12px;
    overflow-y: auto;
    font-size: 12px;
    line-height: 1.5;
    display: flex;
    flex-direction: column;
    gap: 6px;
  }
  .log-line .ts { color: var(--muted); font-size: 10px; }
  .log-line .sender-TOI { color: var(--amber); font-weight: bold; }
  .log-line .sender-AGENT { color: var(--accent); font-weight: bold; }
  .log-line .sender-SYSTÈME { color: #7aa2f7; font-weight: bold; }
  .log-line .sender-ARCHIVE { color: #c0caf5; font-weight: bold; }
  .log-line .sender-FREQTRADE { color: #9ece6a; font-weight: bold; }
  .log-line .sender-MENTOR { color: #f7768e; font-weight: bold; }
  .disc-box {
    max-height: 100px;
    overflow-y: auto;
    padding: 8px 12px;
    font-size: 11px;
    background: #080c0b;
    border-top: 1px solid var(--border);
  }
  .disc-item { color: var(--accent); margin-bottom: 4px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .controls { padding: 10px; border-top: 1px solid var(--border); display: flex; gap: 8px; background: #090e0c; }
  input[type="text"] {
    flex: 1;
    background: #050807;
    border: 1px solid var(--border);
    color: var(--text);
    padding: 8px 10px;
    border-radius: 4px;
    font-family: inherit;
    font-size: 12px;
  }
  input[type="text"]:focus { outline: none; border-color: var(--accent); }
  button {
    background: #132922;
    color: var(--accent);
    border: 1px solid var(--accent);
    padding: 7px 10px;
    border-radius: 4px;
    cursor: pointer;
    font-family: inherit;
    font-size: 11px;
    font-weight: bold;
  }
  button:hover { background: var(--accent); color: #050807; }
  button.warn { border-color: var(--amber); color: var(--amber); background: #261d10; }
  button.warn:hover { background: var(--amber); color: #050807; }
</style>
</head>
<body>
<header>
  <div class="brand">MU-TH-UR 6000 // CRYPTO LAB</div>
  <div class="status-pill">
    <span>ÉTAPE: <b id="st-step">0</b></span>
    <span>FT DRY-RUN: <b id="st-ft">OFFLINE</b></span>
    <span>SOLDE: <b id="st-bal">0.00</b></span>
    <span>PNL: <b id="st-pnl">0.00%</b></span>
    <span>MODE: <b id="st-mode">EN PAUSE</b></span>
  </div>
</header>

<main>
  <div class="col">
    <div class="card" style="flex: 1;">
      <div class="card-header">
        <span>Vue navigateur</span>
        <span id="st-action" style="color: var(--amber);">En pause</span>
      </div>
      <div class="viewport-box">
        <img id="live-screen" alt="Capture du navigateur" />
      </div>
      <div class="url-bar" id="st-url">URL: --</div>
    </div>

    <div class="card">
      <div class="card-header">
        <span>Télémétrie Latente & Pilotage Freqtrade</span>
        <span id="st-ft-dec" style="color: var(--amber);">HOLD</span>
      </div>
      <div class="metrics-grid">
        <div class="metric"><div class="label">SOLDE DRY-RUN</div><div class="val" id="m-bal">0.00</div></div>
        <div class="metric"><div class="label">PNL GLOBAL</div><div class="val" id="m-pnl">0.00%</div></div>
        <div class="metric"><div class="label">POSITIONS</div><div class="val" id="m-pos">0</div></div>
        <div class="metric"><div class="label">ERREUR LATENTE</div><div class="val" id="m-err">0.000</div></div>
        <div class="metric"><div class="label">PAIRE / BOUGIE</div><div class="val" id="m-market">—</div></div>
        <div class="metric"><div class="label">APPRENTISSAGE MARCHÉ</div><div class="val" id="m-market-learn">0</div></div>
        <div class="metric"><div class="label">RETOURS DE TRADES</div><div class="val" id="m-trade-learn">0</div></div>
        <div class="metric"><div class="label">DERNIER RÉSULTAT / RÉCOMPENSE</div><div class="val" id="m-reward">—</div></div>
      </div>
      <canvas id="loss-chart" width="600" height="80"></canvas>
      <div class="neuron-strip" id="neuron-strip" title="64 premières composantes latentes"></div>
    </div>
  </div>

  <div class="col">
    <div class="card" style="flex: 1;">
      <div class="card-header">
        <span>Discussion & Pilotage</span>
        <div style="display:flex; gap:6px;">
          <button onclick="toggleOllama()" id="btn-ollama">OLLAMA: OFF</button>
          <button class="warn" onclick="togglePause()" id="btn-pause">REPRENDRE</button>
          <button onclick="clearGoal()">LIBRE</button>
        </div>
      </div>
      <div class="chat-log" id="chat-log"></div>
      <div class="disc-box" id="disc-list"></div>
      <form class="controls" onsubmit="sendCommand(event)">
        <input type="text" id="cmd-input" placeholder="Discute, donne un thème, une URL ou /seed https://..." />
        <button type="submit">ENVOYER</button>
      </form>
    </div>
  </div>
</main>

<script>
const strip = document.getElementById('neuron-strip');
for (let i = 0; i < 64; i++) {
  const cell = document.createElement('div');
  cell.className = 'neuron-cell';
  strip.appendChild(cell);
}

async function sendCommand(e) {
  e.preventDefault();
  const input = document.getElementById('cmd-input');
  const text = input.value.trim();
  if (!text) return;
  input.value = '';
  await fetch('/api/command', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({text})
  });
}

async function togglePause() {
  await fetch('/api/pause', {method: 'POST'});
}

async function toggleOllama() {
  await fetch('/api/ollama', {method: 'POST'});
}

async function clearGoal() {
  await fetch('/api/command', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({text: '/libre'})
  });
}

function drawChart(history) {
  const canvas = document.getElementById('loss-chart');
  const ctx = canvas.getContext('2d');
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  if (!history || history.length < 2) return;

  const errs = history.map(h => h.err);
  const maxVal = Math.max(...errs, 0.1);
  const minVal = Math.min(...errs, 0);

  ctx.strokeStyle = '#38f2af';
  ctx.lineWidth = 2;
  ctx.beginPath();
  history.forEach((pt, i) => {
    const x = (i / (history.length - 1)) * canvas.width;
    const norm = (pt.err - minVal) / (maxVal - minVal + 1e-6);
    const y = canvas.height - (norm * (canvas.height - 16) + 8);
    if (i === 0) ctx.moveTo(x, y);
    else ctx.lineTo(x, y);
  });
  ctx.stroke();
}

async function pollState() {
  try {
    const res = await fetch('/api/state');
    const data = await res.json();

    document.getElementById('st-step').textContent = data.step;
    document.getElementById('st-ft').textContent = data.ft_reachable ? (data.ft_dry_run ? 'DRY-RUN' : 'NON-DRY') : 'OFFLINE';
    document.getElementById('st-bal').textContent = data.ft_balance.toFixed(2);
    document.getElementById('m-bal').textContent = data.ft_balance.toFixed(2);
    document.getElementById('st-pnl').textContent = (data.ft_profit_pct >= 0 ? '+' : '') + data.ft_profit_pct.toFixed(2) + '%';
    document.getElementById('m-pnl').textContent = (data.ft_profit_pct >= 0 ? '+' : '') + data.ft_profit_pct.toFixed(2) + '%';
    document.getElementById('m-pos').textContent = data.ft_open_trades;
    document.getElementById('m-err').textContent = data.pred_err.toFixed(4);
    document.getElementById('st-ft-dec').textContent = data.last_ft_decision;
    document.getElementById('m-market').textContent = data.market_pair ? data.market_pair + ' · ' + data.market_timeframe : '—';
    document.getElementById('m-market-learn').textContent = data.market_updates + (data.market_loss == null ? '' : ' · ' + data.market_loss.toFixed(4));
    document.getElementById('m-trade-learn').textContent = data.trade_learning_updates;
    document.getElementById('m-reward').textContent = data.last_trade_reward == null ? '—' : data.last_trade_net.toFixed(3) + ' / ' + data.last_trade_reward.toFixed(3);
    document.getElementById('st-url').textContent = 'URL: ' + data.current_url;
    document.getElementById('st-action').textContent = data.last_action;
    document.getElementById('st-mode').textContent = data.paused ? 'EN PAUSE' : (data.goal ? 'CIBLÉ' : 'LIBRE');
    document.getElementById('btn-pause').textContent = data.paused ? 'REPRENDRE' : 'PAUSE';
    document.getElementById('btn-ollama').textContent = data.ollama_assist ? 'OLLAMA: ON' : 'OLLAMA: OFF';

    if (data.screenshot_b64) {
      document.getElementById('live-screen').src = 'data:image/jpeg;base64,' + data.screenshot_b64;
    }

    if (data.neurons_64) {
      const cells = strip.children;
      for (let i = 0; i < 64; i++) {
        const v = data.neurons_64[i] || 0;
        cells[i].style.background = v > 0.05 ? `rgba(66, 227, 168, ${0.2 + 0.8 * v})` : '#101c18';
      }
    }

    const discList = document.getElementById('disc-list');
    discList.replaceChildren(...(data.discoveries || []).map(d => {
      const item = document.createElement('div');
      item.className = 'disc-item';
      item.textContent = `[MD] ${d.title} -> discoveries/${d.file}`;
      return item;
    }));

    const logBox = document.getElementById('chat-log');
    logBox.replaceChildren(...data.logs.map(l => {
      const line = document.createElement('div');
      line.className = 'log-line';
      const ts = document.createElement('span');
      ts.className = 'ts';
      ts.textContent = `[${l.time}] `;
      const sender = document.createElement('span');
      sender.className = 'sender-' + l.sender;
      sender.textContent = l.sender + ': ';
      line.append(ts, sender, document.createTextNode(l.msg));
      return line;
    }));
    logBox.scrollTop = logBox.scrollHeight;

    drawChart(data.history);
  } catch (_) {}
}

setInterval(pollState, 900);
pollState();
</script>
</body>
</html>
"""


@app.get("/", response_class=HTMLResponse)
def index():
    return HTML_DASHBOARD


@app.get("/api/state")
def get_state():
    with STATE_LOCK:
        return dict(STATE)


@app.post("/api/pause")
def toggle_pause():
    with STATE_LOCK:
        STATE["paused"] = not STATE["paused"]
        status = "en pause" if STATE["paused"] else "actif"
    add_log("SYSTÈME", f"Agent {status}.")
    return {"paused": STATE["paused"]}


@app.post("/api/ollama")
def toggle_ollama():
    with STATE_LOCK:
        STATE["ollama_assist"] = not STATE["ollama_assist"]
        status = "activée" if STATE["ollama_assist"] else "désactivée"
    add_log("SYSTÈME", f"Assistance Ollama {status}.")
    return {"ollama_assist": STATE["ollama_assist"]}


@app.post("/api/command")
def handle_command(cmd: CommandInput):
    text = cmd.text.strip()
    add_log("TOI", text)

    if text.lower() in ("/libre", "libre", "reset", "stop objectif"):
        with STATE_LOCK:
            STATE["goal"] = ""
        add_log("AGENT", "Objectif effacé, exploration libre du monde crypto.")
    elif text.lower().startswith("/seed "):
        new_url = text[6:].strip()
        if new_url.lower().startswith(("http://", "https://")):
            with STATE_LOCK:
                if new_url not in STATE["seed_urls"]:
                    STATE["seed_urls"].append(new_url)
                STATE["pending_url"] = new_url
            add_log("AGENT", f"Lien de départ ajouté et ouvert : {new_url}")
    elif text.lower().startswith(("http://", "https://")):
        with STATE_LOCK:
            STATE["pending_url"] = text
        add_log("AGENT", f"Ouverture demandée : {text}")
    else:
        with STATE_LOCK:
            STATE["goal"] = text
        add_log("AGENT", f"Sujet / discussion enregistré : « {text} »")

    return {"ok": True}


@app.on_event("shutdown")
def on_shutdown():
    with STATE_LOCK:
        STATE["running"] = False


if __name__ == "__main__":
    t = threading.Thread(target=agent_worker, daemon=True)
    t.start()
    print(f"[COCKPIT] http://{HOST}:{PORT}")
    try:
        uvicorn.run(app, host=HOST, port=PORT, log_level="warning")
    finally:
        with STATE_LOCK:
            STATE["running"] = False
        t.join(timeout=5.0)
