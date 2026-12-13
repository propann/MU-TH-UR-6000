import os
import io
import time
import random
import threading
import base64
import hashlib
import urllib.request
import json
import torch
import torch.nn as nn
import torch.nn.functional as F
from torchvision import transforms
from PIL import Image
from playwright.sync_api import sync_playwright
from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from pydantic import BaseModel
import uvicorn

# ==========================================
# 1. CONFIGURATION & MATÉRIEL
# ==========================================
DEVICE = torch.device("cuda" if torch.cuda.is_available() else "cpu")
IMG_SIZE = 128              # Résolution compacte (128x128) pour CPU ou petit GPU
LATENT_DIM = 192            # Espace latent compact creux (LpWorldModel + Sub-JEPA)
TEXT_DIM = 128              # Projection sémantique ultra-légère
MARKOV_STATES = 32          # Nombre de prototypes d'états web pour la chaîne MCJEPA
MAX_CANDIDATES = 24         # Nombre max d'éléments interactifs DOM extraits par page
NOVELTY_THRESHOLD = 0.08    # Seuil de décodage sélectif VL-JEPA + filtre No-Change
WEIGHTS_PATH = "weights/weyland_jepa_v8_weights.pt"
DISCOVERIES_DIR = "discoveries"
OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://localhost:11434/api/generate")
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "llama3.2")
PORT = 8080

EXPLORATION_SEEDS = [
    "architecture réseau IPv6",
    "synthétiseur analogique",
    "système Linux Debian",
    "astronomie exoplanètes",
    "histoire de Lyon",
    "électronique microcontrôleur",
    "algorithme apprentissage automatique",
    "photographie argentique"
]


# ==========================================
# 2. BRIQUE 1 : Sub-JEPA (Projections Orthogonales QR)
# ==========================================
class SubJEPALoss(nn.Module):
    """
    Sub-JEPA (Kai Zhao et al., 2026) :
    Projette le vecteur latent sur K sous-espaces orthogonaux figés obtenus par décomposition QR
    et aligne chaque sous-espace sur une distribution isotrope via fonction caractéristique empirique.
    """
    def __init__(self, latent_dim=LATENT_DIM, num_subspaces=6, sub_dim=32, num_knots=17, t_max=3.0):
        super().__init__()
        self.num_subspaces = num_subspaces
        self.sub_dim = sub_dim

        rand_mat = torch.randn(latent_dim, latent_dim)
        q_mat, _ = torch.linalg.qr(rand_mat)
        self.register_buffer("ortho_basis", q_mat)

        t = torch.linspace(0, t_max, num_knots)
        self.register_buffer("t", t)
        self.register_buffer("target_cf", torch.exp(-0.5 * (t ** 2)))

    def forward(self, z):
        batch_size, dim = z.shape
        if batch_size < 4:
            return torch.tensor(0.0, device=z.device)

        z_ortho = z @ self.ortho_basis
        total_reg = 0.0

        for k in range(self.num_subspaces):
            start = k * self.sub_dim
            end = min(start + self.sub_dim, dim)
            sub_z = z_ortho[:, start:end]

            sub_z = (sub_z - sub_z.mean(dim=0, keepdim=True)) / (sub_z.std(dim=0, keepdim=True) + 1e-5)

            angles = sub_z.unsqueeze(-1) * self.t.view(1, 1, -1)
            cf_real = torch.cos(angles).mean(dim=0)
            cf_imag = torch.sin(angles).mean(dim=0)
            cf_mag = torch.sqrt(cf_real ** 2 + cf_imag ** 2 + 1e-8)

            total_reg = total_reg + F.mse_loss(cf_mag, self.target_cf.unsqueeze(0).expand_as(cf_mag))

        return total_reg / self.num_subspaces


# ==========================================
# 3. BRIQUE 2 : LpWorldModel (Parcimonie + Jaccard Temporel)
# ==========================================
class RepReLU(nn.Module):
    """
    Reparameterized ReLU (LpWorldModel — Kuang, Le Lidec, Maes, Balestriero, LeCun, 2026) :
    Force une représentation latente creuse où ~70-80 % des coordonnées sont exactement nulles.
    """
    def __init__(self, latent_dim=LATENT_DIM, init_threshold=0.15):
        super().__init__()
        self.threshold = nn.Parameter(torch.full((1, latent_dim), init_threshold))

    def forward(self, x):
        return F.relu(x - F.softplus(self.threshold))


def compute_lp_and_jaccard_loss(z_t, z_t1, p_norm=1.0):
    sparsity_loss = torch.mean(torch.abs(z_t) ** p_norm) + torch.mean(torch.abs(z_t1) ** p_norm)
    a_t = torch.tanh(5.0 * z_t)
    a_t1 = torch.tanh(5.0 * z_t1)
    intersection = torch.sum(torch.min(a_t, a_t1), dim=-1)
    union = torch.sum(torch.max(a_t, a_t1), dim=-1) + 1e-6
    jaccard_dist = torch.mean(1.0 - (intersection / union))
    return 0.5 * sparsity_loss, jaccard_dist


# ==========================================
# 4. BRIQUE 3 : ENCODEUR DE TEXTE ULTRA-LÉGER
# ==========================================
class FastTextEncoder(nn.Module):
    def __init__(self, out_dim=TEXT_DIM, buckets=4096):
        super().__init__()
        self.buckets = buckets
        self.register_buffer("_device_anchor", torch.empty(0))
        self.proj = nn.Sequential(
            nn.Linear(buckets, 256),
            nn.GELU(),
            nn.Linear(256, out_dim),
            nn.LayerNorm(out_dim)
        )

    def _hash_text(self, text_list):
        mat = torch.zeros((len(text_list), self.buckets), dtype=torch.float32)
        for i, txt in enumerate(text_list):
            clean = "".join(c.lower() if c.isalnum() else " " for c in (txt or ""))
            tokens = [t for t in clean.split() if len(t) > 1]
            ngrams = tokens + [f"{tokens[j]}_{tokens[j+1]}" for j in range(len(tokens) - 1)]
            if not ngrams:
                continue
            for tok in ngrams:
                h = int(hashlib.md5(tok.encode("utf-8")).hexdigest(), 16) % self.buckets
                mat[i, h] += 1.0
            mat[i] = F.normalize(mat[i], p=2, dim=0)
        return mat

    def forward(self, text_list):
        bow = self._hash_text(text_list).to(self._device_anchor.device)
        return F.normalize(self.proj(bow), p=2, dim=-1)


# ==========================================
# 5. BRIQUE 4 : MODULATION AdaLN-Zero & ENCODEUR CREUX
# ==========================================
class AdaLNZeroBlock(nn.Module):
    def __init__(self, hidden_dim, cond_dim):
        super().__init__()
        self.norm = nn.LayerNorm(hidden_dim, elementwise_affine=False)
        self.mlp = nn.Sequential(
            nn.Linear(hidden_dim, hidden_dim * 2),
            nn.GELU(),
            nn.Linear(hidden_dim * 2, hidden_dim)
        )
        self.ada_modulation = nn.Sequential(
            nn.SiLU(),
            nn.Linear(cond_dim, hidden_dim * 3)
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
            RepReLU(latent_dim)
        )

    def forward(self, img):
        return self.conv(img)


class CandidateActionPredictor(nn.Module):
    def __init__(self, latent_dim=LATENT_DIM, action_dim=9):
        super().__init__()
        self.action_proj = nn.Sequential(
            nn.Linear(action_dim, latent_dim),
            nn.GELU(),
            nn.Linear(latent_dim, latent_dim)
        )
        self.block1 = AdaLNZeroBlock(latent_dim, latent_dim)
        self.block2 = AdaLNZeroBlock(latent_dim, latent_dim)
        self.out_proj = nn.Linear(latent_dim, latent_dim)

    def forward(self, z_t, action_vec):
        cond = self.action_proj(action_vec)
        h = self.block1(z_t, cond)
        h = self.block2(h, cond)
        return F.relu(z_t + self.out_proj(h))


# ==========================================
# 6. BRIQUE 5 : DECISION-ALIGNED HEAD & CHAÎNE MARKOV AUTO-APPRENANTE (v8)
# ==========================================
class DecisionAlignedHead(nn.Module):
    """
    GUI-JEPA Decision-Aligned Structural Head (Wang et al., 2026) :
    Évalue l'utilité causale directe de chaque action candidate (et peut aussi
    recevoir une distillation supervisée depuis Ollama lorsqu'un blocage survient).
    """
    def __init__(self, latent_dim=LATENT_DIM):
        super().__init__()
        self.net = nn.Sequential(
            nn.Linear(latent_dim * 3, 256),
            nn.LayerNorm(256),
            nn.GELU(),
            nn.Linear(256, 1)
        )

    def forward(self, z_t, z_t1_pred, goal_latent):
        delta = z_t1_pred - z_t
        feat = torch.cat([delta, z_t1_pred * goal_latent, goal_latent], dim=-1)
        return self.net(feat).squeeze(-1)


class MarkovLatentChain(nn.Module):
    """
    MCJEPA / HMM-JEPA v8 :
    Correction audit v7 : les 32 prototypes d'états web sont désormais entraînés par
    une perte différentiable d'attraction (Soft K-Means + régularisation d'équilibre)
    afin de regrouper automatiquement les pages par archétypes (Accueil, Recherche, Article).
    """
    def __init__(self, latent_dim=LATENT_DIM, num_states=MARKOV_STATES):
        super().__init__()
        self.num_states = num_states
        self.prototypes = nn.Parameter(F.normalize(torch.randn(num_states, latent_dim), dim=-1))
        self.register_buffer("trans_counts", torch.ones(num_states, num_states) * 0.1)

    def state_distribution(self, z):
        z_norm = F.normalize(z + 1e-6, dim=-1)
        p_norm = F.normalize(self.prototypes, dim=-1)
        return F.softmax(10.0 * (z_norm @ p_norm.T), dim=-1)  # [B, K]

    def prototype_loss(self, z):
        """Force les prototypes à épouser la distribution des états latents observés."""
        z_norm = F.normalize(z.detach() + 1e-6, dim=-1)
        p_norm = F.normalize(self.prototypes, dim=-1)
        sim = z_norm @ p_norm.T  # [B, K]
        probs = F.softmax(10.0 * sim, dim=-1)
        # 1. Attraction vers le prototype le plus proche
        align = -(probs * sim).sum(dim=-1).mean()
        # 2. Entropie marginale pour éviter qu'un seul prototype absorbe tout
        avg_probs = probs.mean(dim=0)
        balance = (avg_probs * torch.log(avg_probs + 1e-8)).sum()
        return align + 0.1 * balance

    @torch.no_grad()
    def update_transitions(self, z_t, z_t1):
        q_t = self.state_distribution(z_t)
        q_t1 = self.state_distribution(z_t1)
        batch_outer = torch.einsum("bi,bj->ij", q_t, q_t1)
        self.trans_counts.mul_(0.98).add_(batch_outer)

    def transition_matrix(self):
        return self.trans_counts / (self.trans_counts.sum(dim=-1, keepdim=True) + 1e-6)

    @torch.no_grad()
    def multi_step_reachability(self, z_t1_preds, goal_latent, horizon=3):
        q_next = self.state_distribution(z_t1_preds)
        q_goal = self.state_distribution(goal_latent)
        A = self.transition_matrix()
        A_h = torch.matrix_power(A, max(1, horizon - 1))
        q_future = q_next @ A_h
        return (q_future * q_goal).sum(dim=-1)


# ==========================================
# 7. PONT OPTIONNEL DE DISTILLATION OLLAMA (EXPERT DE SECOURS)
# ==========================================
def ask_ollama_mentor(goal_text, page_title, candidate_labels):
    """
    Interroge une instance Ollama locale uniquement en cas de chute de WM-Trust
    ou de blocage prolongé, afin de distiller le bon choix d'action dans le JEPA.
    Retourne l'indice de l'action conseillée ou None si Ollama est hors-ligne.
    """
    if not candidate_labels:
        return None
    menu = "\n".join(f"{i}: {lbl}" for i, lbl in enumerate(candidate_labels[:12]))
    prompt = (
        f"Objectif de navigation: {goal_text or 'explorer un sujet interessant'}\n"
        f"Page actuelle: {page_title}\n"
        f"Actions possibles:\n{menu}\n"
        f"Reponds uniquement par le numero entier (0 a {min(11, len(candidate_labels)-1)}) de la meilleure action."
    )
    payload = json.dumps({
        "model": OLLAMA_MODEL,
        "prompt": prompt,
        "stream": False,
        "options": {"temperature": 0.1, "num_predict": 8}
    }).encode("utf-8")
    req = urllib.request.Request(OLLAMA_URL, data=payload, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=2.5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            raw = data.get("response", "").strip()
            digits = "".join(ch for ch in raw if ch.isdigit())
            if digits:
                idx = int(digits)
                if 0 <= idx < min(12, len(candidate_labels)):
                    return idx
    except Exception:
        return None
    return None


# ==========================================
# 8. ARCHITECTURE COMPLÈTE WEYLAND-JEPA v8
# ==========================================
class WeylandJEPAv8(nn.Module):
    def __init__(self):
        super().__init__()
        self.encoder = SparseVisualEncoder()
        self.predictor = CandidateActionPredictor()
        self.text_encoder = FastTextEncoder()
        self.text_to_latent = nn.Linear(TEXT_DIM, LATENT_DIM)
        self.decision_head = DecisionAlignedHead(LATENT_DIM)
        self.markov_chain = MarkovLatentChain(LATENT_DIM, MARKOV_STATES)
        self.sub_jepa = SubJEPALoss(latent_dim=LATENT_DIM, num_subspaces=6, sub_dim=32)
        self.logit_scale = nn.Parameter(torch.tensor(2.6592))

    @torch.no_grad()
    def get_latent_profile(self, obs):
        self.eval()
        z = self.encoder(obs).squeeze(0)
        active_mask = (z > 1e-4).float()
        sparsity_pct = round((1.0 - active_mask.mean().item()) * 100.0, 1)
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

    def compute_loss(self, obs_t, action_vec, obs_t1, page_texts):
        z_t = self.encoder(obs_t)
        z_t1_target = self.encoder(obs_t1)
        z_t1_pred = self.predictor(z_t, action_vec)

        # 1. Prédiction dynamique latente
        pred_loss = F.mse_loss(z_t1_pred, z_t1_target.detach())

        # 2. Alignement contrastif symétrique InfoNCE Vision <-> Texte
        z_vis_norm = F.normalize(z_t1_target.detach() + 1e-6, p=2, dim=-1)
        z_txt_norm = F.normalize(self.text_to_latent(self.text_encoder(page_texts)), p=2, dim=-1)
        scale = self.logit_scale.exp().clamp(max=50.0)
        logits = scale * (z_vis_norm @ z_txt_norm.T)
        labels = torch.arange(logits.shape[0], device=logits.device)
        align_loss = 0.5 * (F.cross_entropy(logits, labels) + F.cross_entropy(logits.T, labels))

        # 3. Entraînement de la Decision-Aligned Head (GUI-JEPA)
        pos_scores = self.decision_head(z_t.detach(), z_t1_pred, z_txt_norm.detach())
        neg_txt = torch.roll(z_txt_norm.detach(), shifts=1, dims=0)
        neg_scores = self.decision_head(z_t.detach(), z_t1_pred, neg_txt)
        decision_loss = F.softplus(-pos_scores).mean() + F.softplus(neg_scores).mean()

        # 4. Régularisation orthogonale Sub-JEPA
        reg_loss = 0.5 * (self.sub_jepa(z_t) + self.sub_jepa(z_t1_target))

        # 5. Régularisation creuse LpWorldModel + Jaccard temporel
        lp_loss, jaccard_loss = compute_lp_and_jaccard_loss(z_t, z_t1_target)

        # 6. Apprentissage différentiable des prototypes Markov + mise à jour transitions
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
    def plan_next_action(
        self,
        obs_t,
        candidate_actions,
        candidate_texts,
        candidate_keys,
        recent_keys,
        goal_text="",
        epsilon=0.15
    ):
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
            device=z_t.device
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
        else:
            if random.random() < epsilon:
                idx = random.randrange(n)
                return idx, curiosity_scores[idx].item(), 0.0
            adjusted_scores = curiosity_scores - repeat_penalty
            probs = F.softmax(adjusted_scores / 0.5, dim=0)
            idx = torch.multinomial(probs, 1).item()
            return idx, curiosity_scores[idx].item(), 0.0


# ==========================================
# 9. ÉTAT PARTAGÉ & EXPORT DE FICHES OBSIDIAN (v8)
# ==========================================
STATE = {
    "running": True,
    "paused": True,
    "ollama_assist": False,
    "step": 0,
    "skipped_updates": 0,
    "discoveries_count": 0,
    "pred_err": 0.0,
    "align_err": 0.0,
    "subjepa_err": 0.0,
    "jaccard_err": 0.0,
    "wm_trust": 100.0,
    "sparsity_pct": 0.0,
    "neurons_64": [0.0] * 64,
    "goal": "",
    "pending_url": None,
    "current_url": "Initialisation...",
    "page_title": "",
    "last_action": "Démarrage...",
    "last_impact": 0.0,
    "goal_match": 0.0,
    "screenshot_b64": "",
    "history": [],
    "discoveries": [],
    "logs": []
}
STATE_LOCK = threading.Lock()


def add_log(sender, message):
    with STATE_LOCK:
        ts = time.strftime("%H:%M:%S")
        STATE["logs"].append({"time": ts, "sender": sender, "msg": message})
        if len(STATE["logs"]) > 60:
            STATE["logs"].pop(0)


def save_discovery_note(goal, url, title, excerpt, match_pct):
    """Enregistre une fiche Markdown horodatée compatible Obsidian lorsqu'un objectif est atteint."""
    os.makedirs(DISCOVERIES_DIR, exist_ok=True)
    slug = "".join(c if c.isalnum() else "_" for c in (title or "page")[:35]).strip("_")
    fname = f"{time.strftime('%Y%m%d_%H%M%S')}_{slug}.md"
    fpath = os.path.join(DISCOVERIES_DIR, fname)
    md_content = (
        f"---\n"
        f"source: WEYLAND-JEPA v8 // NOSTROMO-6000\n"
        f"date: {json.dumps(time.strftime('%Y-%m-%d %H:%M:%S'))}\n"
        f"objectif: {json.dumps(goal, ensure_ascii=False)}\n"
        f"score_heuristique: {match_pct:.1f}\n"
        f"url: {json.dumps(url, ensure_ascii=False)}\n"
        f"---\n\n"
        f"# {title or 'Page découverte'}\n\n"
        f"> **URL :** {url}  \n"
        f"> **Objectif actif :** {goal} (score heuristique : {match_pct:.1f} %)\n\n"
        f"## Extrait capturé\n\n"
        f"{excerpt}\n"
    )
    with open(fpath, "w", encoding="utf-8") as f:
        f.write(md_content)
    return fname


# ==========================================
# 10. ENVIRONNEMENT NAVIGATEUR PLAYWRIGHT (AVEC GESTION MULTI-ONGLETS)
# ==========================================
ROLE_MAP = {"A": 0.2, "BUTTON": 0.4, "INPUT": 0.6, "SELECT": 0.8, "SCROLL": 1.0}


class CockpitWebEnv:
    def __init__(self, playwright, start_url="https://fr.wikipedia.org/wiki/Sp%C3%A9cial:Page_au_hasard"):
        self.start_url = start_url
        self.browser = playwright.chromium.launch(headless=True)
        self.context = self.browser.new_context(viewport={"width": 1024, "height": 768})
        self.page = self.context.new_page()
        # Bascule automatique si un lien ouvre un nouvel onglet (target="_blank")
        self.context.on("page", self._on_new_page)
        self.transform = transforms.Compose([
            transforms.Resize((IMG_SIZE, IMG_SIZE)),
            transforms.ToTensor(),
            transforms.Normalize(mean=[0.485, 0.456, 0.406], std=[0.229, 0.224, 0.225])
        ])
        self.page.goto(self.start_url, wait_until="domcontentloaded", timeout=15000)

    def _on_new_page(self, new_page):
        try:
            new_page.wait_for_load_state("domcontentloaded", timeout=8000)
            old_page = self.page
            self.page = new_page
            if old_page and old_page != new_page:
                old_page.close()
        except Exception:
            pass

    def observe(self):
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
        js_script = """
        () => {
            const els = Array.from(document.querySelectorAll('a[href], button, input[type="text"], input[type="search"], input:not([type]), select, [role="button"]'));
            const results = [];
            for (const el of els) {
                const rect = el.getBoundingClientRect();
                if (rect.width >= 8 && rect.height >= 8 &&
                    rect.top >= 0 && rect.left >= 0 &&
                    rect.bottom <= window.innerHeight && rect.right <= window.innerWidth) {
                    const style = window.getComputedStyle(el);
                    if (style.visibility !== 'hidden' && style.display !== 'none') {
                        results.push({
                            tag: el.tagName,
                            x1: rect.left / window.innerWidth,
                            y1: rect.top / window.innerHeight,
                            x2: rect.right / window.innerWidth,
                            y2: rect.bottom / window.innerHeight,
                            cx: (rect.left + rect.width / 2),
                            cy: (rect.top + rect.height / 2),
                            href: el.getAttribute('href') || '',
                            text: (el.innerText || el.getAttribute('aria-label') || el.getAttribute('placeholder') || el.getAttribute('name') || '').trim().slice(0, 60)
                        });
                    }
                }
            }
            return results;
        }
        """
        try:
            raw_items = self.page.evaluate(js_script)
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
                    # En mode libre : rebondit sur un mot du titre ou pioche dans les graines variées
                    title_words = [w for w in (page_title or "").split() if len(w) > 4]
                    query_str = random.choice(title_words) if title_words and random.random() < 0.5 else random.choice(EXPLORATION_SEEDS)
                label = f"INPUT: saisir « {query_str[:22]} »"
                meta.append({"type": "type", "cx": item["cx"], "cy": item["cy"], "query": query_str, "label": label})
                texts.append(f"rechercher {item['text']} {query_str}")
                keys.append(f"INPUT:{round(item['x1'],2)}:{round(item['y1'],2)}:{query_str}")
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
                self.page.goto(self.start_url, wait_until="domcontentloaded", timeout=10000)
        except Exception:
            try:
                self.page.goto(self.start_url, wait_until="domcontentloaded", timeout=10000)
            except Exception:
                pass

    def close(self):
        self.browser.close()


# ==========================================
# 11. THREAD D'APPRENTISSAGE & EXPORT DÉCOUVERTES
# ==========================================
def agent_worker():
    os.makedirs(os.path.dirname(WEIGHTS_PATH), exist_ok=True)
    os.makedirs(DISCOVERIES_DIR, exist_ok=True)
    model = WeylandJEPAv8().to(DEVICE)
    if os.path.exists(WEIGHTS_PATH):
        model.load_state_dict(torch.load(WEIGHTS_PATH, map_location=DEVICE, weights_only=True))
        add_log("SYSTÈME", f"Mémoire v8 chargée ({WEIGHTS_PATH}) sur {DEVICE}.")
    else:
        add_log("SYSTÈME", f"Unité NOSTROMO-6000 v8 prête sur {DEVICE} (Markov Auto-Prototypes + Export Markdown + Pont Ollama).")

    optimizer = torch.optim.AdamW(model.parameters(), lr=3e-4, weight_decay=1e-4)
    replay_buffer = []
    recent_keys = []
    saved_urls = set()
    MAX_BUFFER = 256
    MAX_RECENT_KEYS = 24
    batch_size = 16
    last_trust = 100.0

    with sync_playwright() as p:
        env = CockpitWebEnv(p)
        obs_t, b64, url, title = env.observe()
        _, sparsity_pct, neurons_64 = model.get_latent_profile(obs_t)
        with STATE_LOCK:
            STATE["screenshot_b64"] = b64
            STATE["current_url"] = url
            STATE["page_title"] = title
            STATE["sparsity_pct"] = sparsity_pct
            STATE["neurons_64"] = neurons_64

        while True:
            with STATE_LOCK:
                if not STATE["running"]:
                    break
                paused = STATE["paused"]
                goal = STATE["goal"]
                ollama_assist = STATE["ollama_assist"]
                pending_url = STATE["pending_url"]
                if pending_url:
                    STATE["pending_url"] = None

            if pending_url:
                try:
                    add_log("AGENT", f"Navigation directe vers : {pending_url}")
                    env.page.goto(pending_url, wait_until="domcontentloaded", timeout=15000)
                    obs_t, b64, url, title = env.observe()
                    _, sparsity_pct, neurons_64 = model.get_latent_profile(obs_t)
                    recent_keys.clear()
                    with STATE_LOCK:
                        STATE["screenshot_b64"] = b64
                        STATE["current_url"] = url
                        STATE["page_title"] = title
                        STATE["sparsity_pct"] = sparsity_pct
                        STATE["neurons_64"] = neurons_64
                except Exception as e:
                    add_log("ERREUR", f"Impossible d'ouvrir l'URL : {e}")

            if paused:
                time.sleep(0.25)
                continue

            # 1. Extraction candidats DOM + Planification hybride
            cand_tensor, cand_meta, cand_texts, cand_keys = env.extract_candidates(goal_text=goal, page_title=title)
            idx, impact, match_score = model.plan_next_action(
                obs_t, cand_tensor, cand_texts, cand_keys, recent_keys, goal_text=goal
            )

            # Pont de secours Ollama uniquement si activé ET confiance causale basse (< 55%)
            if ollama_assist and last_trust < 55.0:
                mentor_idx = ask_ollama_mentor(goal, title, [m["label"] for m in cand_meta])
                if mentor_idx is not None:
                    idx = mentor_idx
                    add_log("MENTOR", f"Distillation Ollama -> action #{idx} ({cand_meta[idx]['label']})")

            chosen_vec = cand_tensor[idx:idx + 1]
            chosen_info = cand_meta[idx]
            chosen_key = cand_keys[idx]

            recent_keys.append(chosen_key)
            if len(recent_keys) > MAX_RECENT_KEYS:
                recent_keys.pop(0)

            # 2. Exécution dans le navigateur
            env.execute(chosen_info)
            obs_t1, b64, url, title = env.observe()

            # 3. Audit causal WM-Trust + Filtre No-Change
            real_change, wm_trust = model.predict_and_measure_delta(obs_t, chosen_vec, obs_t1)
            last_trust = wm_trust
            _, sparsity_pct, neurons_64 = model.get_latent_profile(obs_t1)

            pred_err, align_err, subjepa_err, jaccard_err = 0.0, 0.0, 0.0, 0.0
            skipped = False

            if real_change >= NOVELTY_THRESHOLD:
                replay_buffer.append((obs_t.cpu(), chosen_vec.cpu(), obs_t1.cpu(), title))
                if len(replay_buffer) > MAX_BUFFER:
                    replay_buffer.pop(0)

                if len(replay_buffer) >= batch_size:
                    model.train()
                    batch = random.sample(replay_buffer, batch_size)
                    b_obs_t = torch.cat([x[0] for x in batch]).to(DEVICE)
                    b_act = torch.cat([x[1] for x in batch]).to(DEVICE)
                    b_obs_t1 = torch.cat([x[2] for x in batch]).to(DEVICE)
                    b_txt = [x[3] for x in batch]

                    optimizer.zero_grad()
                    loss, pred_err, align_err, subjepa_err, jaccard_err = model.compute_loss(
                        b_obs_t, b_act, b_obs_t1, b_txt
                    )
                    loss.backward()
                    optimizer.step()
            else:
                skipped = True

            # 4. Capture automatique de fiche Markdown si l'objectif correspond au titre de la page
            if goal and url not in saved_urls:
                goal_tokens = [w.lower() for w in goal.split() if len(w) > 2]
                title_low = (title or "").lower()
                if goal_tokens and any(tok in title_low for tok in goal_tokens):
                    excerpt = env.extract_text_excerpt()
                    if len(excerpt) > 80:
                        saved_urls.add(url)
                        fname = save_discovery_note(goal, url, title, excerpt, match_score * 100)
                        with STATE_LOCK:
                            STATE["discoveries_count"] += 1
                            STATE["discoveries"].insert(0, {"file": fname, "title": title[:45], "url": url})
                            STATE["discoveries"] = STATE["discoveries"][:10]
                        add_log("ARCHIVE", f"Fiche découverte créée : {fname}")

            obs_t = obs_t1

            with STATE_LOCK:
                STATE["step"] += 1
                step_num = STATE["step"]
                if skipped:
                    STATE["skipped_updates"] += 1
                else:
                    STATE["pred_err"] = round(pred_err, 4)
                    STATE["align_err"] = round(align_err, 4)
                    STATE["subjepa_err"] = round(subjepa_err, 4)
                    STATE["jaccard_err"] = round(jaccard_err, 4)
                STATE["wm_trust"] = wm_trust
                STATE["sparsity_pct"] = sparsity_pct
                STATE["neurons_64"] = neurons_64
                STATE["current_url"] = url
                STATE["page_title"] = title
                STATE["last_action"] = chosen_info["label"]
                STATE["last_impact"] = round(impact, 2)
                STATE["goal_match"] = round(match_score * 100, 1)
                STATE["screenshot_b64"] = b64

                if pred_err > 0:
                    STATE["history"].append({
                        "step": step_num,
                        "err": round(pred_err, 4),
                        "impact": round(impact, 2)
                    })
                    if len(STATE["history"]) > 80:
                        STATE["history"].pop(0)

            if step_num % 5 == 0:
                mode_tag = f"Cible: {match_score*100:.0f}%" if goal else f"Curiosité: {impact:.2f}"
                eco_tag = " [Filtre No-Change]" if skipped else f" [Trust {wm_trust:.0f}%]"
                add_log("AGENT", f"[{step_num}] {chosen_info['label']} ({mode_tag}){eco_tag}")

            if step_num % 100 == 0:
                torch.save(model.state_dict(), WEIGHTS_PATH)
                add_log("SYSTÈME", f"Checkpoint sauvegardé (Step {step_num}).")

        torch.save(model.state_dict(), WEIGHTS_PATH)
        env.close()


# ==========================================
# 12. INTERFACE WEB (COCKPIT MU-TH-UR v8)
# ==========================================
app = FastAPI()


class CommandInput(BaseModel):
    text: str


HTML_DASHBOARD = """<!DOCTYPE html>
<html lang="fr">
<head>
<meta charset="UTF-8">
<title>WEYLAND-JEPA v8 // NOSTROMO-6000</title>
<style>
  :root {
    --bg: #070a09;
    --panel: #0d1311;
    --border: #1e352d;
    --accent: #38f2af;
    --amber: #ffb84d;
    --text: #d7ebe3;
    --muted: #6c8c80;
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
    background: #0a0f0d;
  }
  .brand { color: var(--accent); font-weight: bold; letter-spacing: 1.5px; }
  .status-pill { display: flex; gap: 16px; font-size: 12px; color: var(--muted); }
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
    background: #040605;
    position: relative;
    overflow: hidden;
  }
  .viewport-box img { max-width: 100%; max-height: 100%; object-fit: contain; border: 1px solid #162620; }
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
  .metric { background: #080c0b; border: 1px solid #172923; padding: 8px; border-radius: 4px; }
  .metric .label { font-size: 10px; color: var(--muted); }
  .metric .val { font-size: 16px; font-weight: bold; color: var(--accent); margin-top: 4px; }
  .neuron-strip {
    display: grid;
    grid-template-columns: repeat(64, 1fr);
    gap: 2px;
    padding: 6px 12px 10px 12px;
    background: #080c0b;
    border-top: 1px solid #13241e;
  }
  .neuron-cell { height: 14px; border-radius: 2px; background: #101c18; transition: background 0.2s; }
  canvas { width: 100%; height: 85px; display: block; background: #070b0a; }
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
  .log-line .sender-MENTOR { color: #f7768e; font-weight: bold; }
  .disc-box {
    max-height: 110px;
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
  <div class="brand">WEYLAND-JEPA v8 // NOSTROMO-6000</div>
  <div class="status-pill">
    <span>ÉTAPE: <b id="st-step">0</b></span>
    <span>WM-TRUST: <b id="st-trust">100%</b></span>
    <span>FICHES MD: <b id="st-disc">0</b></span>
    <span>MODE: <b id="st-mode">CURIOSITÉ</b></span>
    <span>OBJECTIF: <b id="st-goal">Libre</b></span>
  </div>
</header>

<main>
  <div class="col">
    <div class="card" style="flex: 1;">
      <div class="card-header">
        <span>Vision Navigateur Temps Réel</span>
        <span id="st-action" style="color: var(--amber);">En attente...</span>
      </div>
      <div class="viewport-box">
        <img id="live-screen" alt="Flux visuel navigateur" />
      </div>
      <div class="url-bar" id="st-url">URL: --</div>
    </div>

    <div class="card">
      <div class="card-header">
        <span>Courbe Latente (GUI-JEPA Decision + MCJEPA + LpWM)</span>
        <span>Parcimonie: <b id="st-sparse">0%</b> | InfoNCE: <b id="st-align">0.000</b></span>
      </div>
      <div class="metrics-grid">
        <div class="metric"><div class="label">ERREUR PRÉDICTION</div><div class="val" id="m-err">0.000</div></div>
        <div class="metric"><div class="label">CONFIANCE CAUSALE</div><div class="val" id="m-trust">100%</div></div>
        <div class="metric"><div class="label">FICHES CAPTURÉES</div><div class="val" id="m-disc">0</div></div>
        <div class="metric"><div class="label">NO-CHANGE FILTRÉS</div><div class="val" id="m-skip">0</div></div>
      </div>
      <canvas id="loss-chart" width="600" height="85"></canvas>
      <div class="neuron-strip" id="neuron-strip" title="Neurones latents actifs (LpWorldModel)"></div>
    </div>
  </div>

  <div class="col">
    <div class="card" style="flex: 1;">
      <div class="card-header">
        <span>Canal MU-TH-UR & Pensée Latente</span>
        <div style="display:flex; gap:6px;">
          <button onclick="toggleOllama()" id="btn-ollama">OLLAMA: OFF</button>
          <button class="warn" onclick="togglePause()" id="btn-pause">PAUSE</button>
          <button onclick="clearGoal()">LIBRE</button>
        </div>
      </div>
      <div class="chat-log" id="chat-log"></div>
      <div class="disc-box" id="disc-list" title="Fiches Markdown sauvegardées dans discoveries/">
        <span style="color: var(--muted);">Aucune fiche découverte enregistrée pour le moment...</span>
      </div>
      <form class="controls" onsubmit="sendCommand(event)">
        <input type="text" id="cmd-input" placeholder="Donne un objectif (ex: Linux Debian) ou colle une URL https://..." />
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

  ctx.strokeStyle = '#162922';
  ctx.lineWidth = 1;
  ctx.beginPath();
  ctx.moveTo(0, canvas.height / 2);
  ctx.lineTo(canvas.width, canvas.height / 2);
  ctx.stroke();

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
    document.getElementById('st-trust').textContent = data.wm_trust + '%';
    document.getElementById('m-trust').textContent = data.wm_trust + '%';
    document.getElementById('st-disc').textContent = data.discoveries_count;
    document.getElementById('m-disc').textContent = data.discoveries_count;
    document.getElementById('st-sparse').textContent = data.sparsity_pct + '%';
    document.getElementById('m-skip').textContent = data.skipped_updates;
    document.getElementById('m-err').textContent = data.pred_err.toFixed(4);
    document.getElementById('st-align').textContent = data.align_err.toFixed(4);
    document.getElementById('st-url').textContent = 'URL: ' + data.current_url;
    document.getElementById('st-action').textContent = data.last_action;
    document.getElementById('st-goal').textContent = data.goal || 'Libre';
    document.getElementById('st-mode').textContent = data.paused ? 'EN PAUSE' : (data.goal ? 'OBJECTIF' : 'CURIOSITÉ');
    document.getElementById('btn-pause').textContent = data.paused ? 'REPRENDRE' : 'PAUSE';
    document.getElementById('btn-ollama').textContent = data.ollama_assist ? 'OLLAMA: ON' : 'OLLAMA: OFF';

    if (data.screenshot_b64) {
      document.getElementById('live-screen').src = 'data:image/jpeg;base64,' + data.screenshot_b64;
    }

    if (data.neurons_64) {
      const cells = strip.children;
      for (let i = 0; i < 64; i++) {
        const v = data.neurons_64[i] || 0;
        cells[i].style.background = v > 0.05 ? `rgba(56, 242, 175, ${0.2 + 0.8 * v})` : '#101c18';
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
  } catch (e) {}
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
        status = "mise en pause" if STATE["paused"] else "reprise"
    add_log("SYSTÈME", f"Exploration {status}.")
    return {"paused": STATE["paused"]}


@app.post("/api/ollama")
def toggle_ollama():
    with STATE_LOCK:
        STATE["ollama_assist"] = not STATE["ollama_assist"]
        status = "activé (secours si Trust < 55%)" if STATE["ollama_assist"] else "désactivé (100% autonome)"
    add_log("SYSTÈME", f"Pont Ollama {status}.")
    return {"ollama_assist": STATE["ollama_assist"]}


@app.post("/api/command")
def handle_command(cmd: CommandInput):
    text = cmd.text.strip()
    add_log("TOI", text)

    if text.lower() in ("/libre", "libre", "reset", "stop objectif"):
        with STATE_LOCK:
            STATE["goal"] = ""
        add_log("AGENT", "Objectif effacé. Je repasse en exploration libre par curiosité.")
    elif text.startswith("http://") or text.startswith("https://"):
        with STATE_LOCK:
            STATE["pending_url"] = text
        add_log("AGENT", f"Compris, je charge {text} pour l'observer.")
    else:
        with STATE_LOCK:
            STATE["goal"] = text
        add_log("AGENT", f"Nouvel objectif verrouillé : « {text} ». Export automatique des découvertes activé.")

    return {"ok": True}


if __name__ == "__main__":
    t = threading.Thread(target=agent_worker, daemon=True)
    t.start()
    print(f"[COCKPIT] Unité NOSTROMO-6000 v8 prête sur http://localhost:{PORT}")
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")
