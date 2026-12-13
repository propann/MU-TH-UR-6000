import base64
import json
import math
import os
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request

DEFAULT_FT_API_URL = os.environ.get("FREQTRADE_API_URL", "http://127.0.0.1:8085")
DEFAULT_FT_USER = os.environ.get("FREQTRADE_API_USER", "")
DEFAULT_FT_PASS = os.environ.get("FREQTRADE_API_PASS", "")
DEFAULT_FT_CONFIG = os.environ.get("FREQTRADE_CONFIG", "config.json")
DEFAULT_FT_WORKDIR = os.environ.get("FREQTRADE_WORKDIR", ".")
DEFAULT_FT_BIN = os.environ.get("FREQTRADE_BIN", "freqtrade")

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class FreqtradeTool:
    """
    Outil d'interface avec une instance Freqtrade déjà en place en mode dry-run :
    - Interroge l'API REST locale (/api/v1/status, /api/v1/balance, /api/v1/profit, /api/v1/forceenter, /api/v1/forceexit, /api/v1/trades)
    - Propose des commandes CLI d'analyse bornées réservées à l'opérateur
    - Exige explicitement un statut dry-run avant toute exécution d'ordre simulé
    """

    def __init__(
        self,
        api_url=DEFAULT_FT_API_URL,
        username=DEFAULT_FT_USER,
        password=DEFAULT_FT_PASS,
        config_path=DEFAULT_FT_CONFIG,
        workdir=DEFAULT_FT_WORKDIR,
        ft_bin=DEFAULT_FT_BIN,
        allow_simulated_orders=None,
    ):
        self.api_url = api_url.rstrip("/")
        parsed = urllib.parse.urlsplit(self.api_url)
        if (parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "::1"}
                or parsed.username or parsed.password or parsed.path or parsed.query or parsed.fragment):
            raise ValueError("Freqtrade: URL HTTP de boucle locale uniquement")
        self.allow_simulated_orders = (
            os.environ.get("FREQTRADE_ALLOW_SIMULATED_ORDERS") == "1"
            if allow_simulated_orders is None else allow_simulated_orders is True
        )
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
        self.username = username
        self.password = password
        self.config_path = config_path
        self.workdir = workdir
        self.ft_bin = ft_bin
        self._token = None
        self._token_exp = 0.0

    def _http_json(self, method, path, payload=None, auth=True, timeout=6.0):
        url = f"{self.api_url}{path}"
        headers = {"Content-Type": "application/json"}
        if auth:
            tok = self._ensure_token()
            if not tok:
                return False, {"error": "Authentification Freqtrade indisponible"}
            headers["Authorization"] = f"Bearer {tok}"

        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with self._opener.open(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8")
                return True, json.loads(raw) if raw.strip() else {}
        except urllib.error.HTTPError as exc:
            if exc.code == 401:
                self._token = None
                self._token_exp = 0.0
            return False, {"error": f"HTTP {exc.code}"}
        except Exception as exc:
            return False, {"error": f"Erreur API : {type(exc).__name__}"}

    def _ensure_token(self):
        if self._token and time.time() < self._token_exp:
            return self._token
        if not self.username or not self.password:
            return None
        b64_creds = base64.b64encode(
            f"{self.username}:{self.password}".encode("utf-8")
        ).decode("ascii")
        req = urllib.request.Request(
            f"{self.api_url}/api/v1/token/login",
            data=b"",
            headers={"Authorization": f"Basic {b64_creds}", "Content-Length": "0"},
            method="POST",
        )
        try:
            with self._opener.open(req, timeout=4.0) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                tok = data.get("access_token")
                if tok:
                    self._token = tok
                    self._token_exp = time.time() + 600.0
                    return tok
        except Exception:
            return None
        return None

    def get_snapshot(self):
        """Récupère l'état du bot, le solde dry-run et les positions ouvertes."""
        ok_cfg, cfg = self._http_json("GET", "/api/v1/show_config", auth=True)
        if not ok_cfg or not isinstance(cfg, dict) or cfg.get("dry_run") is not True:
            return {
                "reachable": bool(ok_cfg and isinstance(cfg, dict)),
                "dry_run": False,
                "error": "API Freqtrade indisponible ou dry_run non confirmé",
                "open_trades": [],
                "balance": 0.0,
                "profit_pct": 0.0,
            }

        dry_run = cfg.get("dry_run") is True
        ok_st, open_trades = self._http_json("GET", "/api/v1/status", auth=True)
        ok_bal, bal_data = self._http_json("GET", "/api/v1/balance", auth=True)
        ok_prf, prf_data = self._http_json("GET", "/api/v1/profit", auth=True)

        if not (ok_st and isinstance(open_trades, list) and all(isinstance(t, dict) for t in open_trades) and ok_bal and isinstance(bal_data, dict)
                and ok_prf and isinstance(prf_data, dict)):
            return {"reachable": False, "dry_run": False, "error": "Télémétrie incomplète",
                    "open_trades": [], "balance": 0.0, "profit_pct": 0.0}
        try:
            total_bal = float(bal_data.get("total", bal_data.get("value", 0.0)) or 0.0)
            profit_pct = float(prf_data.get("profit_all_percent", prf_data.get("profit_closed_percent", 0.0)) or 0.0)
            closed_count = int(prf_data.get("closed_trade_count", 0) or 0)
            if not math.isfinite(total_bal) or not math.isfinite(profit_pct):
                raise ValueError("Non-finite telemetry")
        except (TypeError, ValueError, OverflowError):
            return {"reachable": False, "dry_run": False, "error": "Télémétrie invalide",
                    "open_trades": [], "balance": 0.0, "profit_pct": 0.0}

        return {
            "reachable": True,
            "dry_run": dry_run,
            "state": cfg.get("state", "unknown"),
            "stake_currency": cfg.get("stake_currency", ""),
            "strategy": cfg.get("strategy", ""),
            "timeframe": cfg.get("timeframe", ""),
            "open_trades": open_trades if (ok_st and isinstance(open_trades, list)) else [],
            "balance": round(total_bal, 2),
            "profit_pct": round(profit_pct, 2),
            "closed_trades": closed_count,
        }

    def _simulated_snapshot(self):
        if not self.allow_simulated_orders:
            return None
        snap = self.get_snapshot()
        if snap.get("reachable") is not True or snap.get("dry_run") is not True:
            return None
        return snap

    def force_buy(self, pair, stakeamount=None):
        """Demande un ordre long simulé, jamais un ordre réel."""
        snap = self._simulated_snapshot()
        if snap is None:
            return False, "Refusé : simulation non armée ou dry_run non confirmé"
        if not isinstance(pair, str) or not pair or any(c.isspace() for c in pair):
            return False, "Paire invalide"
        body = {"pair": pair, "side": "long"}
        if stakeamount is not None:
            try:
                amount = float(stakeamount)
                if not math.isfinite(amount) or amount <= 0:
                    raise ValueError
            except (TypeError, ValueError):
                return False, "Montant invalide"
            body["stakeamount"] = amount
        return self._http_json("POST", "/api/v1/forceenter", payload=body, auth=True)

    def force_sell(self, trade_id_or_pair, amount=None):
        """Clôture une position simulée identifiée, jamais toutes les positions."""
        snap = self._simulated_snapshot()
        if snap is None:
            return False, "Refusé : simulation non armée ou dry_run non confirmé"
        value = str(trade_id_or_pair)
        if not value.isdigit():
            matches = [t.get("trade_id") for t in snap.get("open_trades", [])
                       if isinstance(t, dict) and t.get("pair") == value]
            if len(matches) != 1:
                return False, "Position simulée non identifiée de façon unique"
            value = str(matches[0])
        if not value.isdigit() or int(value) <= 0:
            return False, "Identifiant de position invalide"
        payload = {"tradeid": value}
        if amount is not None:
            try:
                qty = float(amount)
                if not math.isfinite(qty) or qty <= 0:
                    raise ValueError
            except (TypeError, ValueError):
                return False, "Quantité invalide"
            payload["amount"] = qty
        return self._http_json("POST", "/api/v1/forceexit", payload=payload, auth=True)

    def get_whitelist(self):
        ok, data = self._http_json("GET", "/api/v1/whitelist")
        if not ok or not isinstance(data, dict) or not isinstance(data.get("whitelist"), list):
            return []
        return [p for p in data["whitelist"] if isinstance(p, str) and "/" in p]

    def get_trade(self, trade_id):
        if not str(trade_id).isdigit() or int(trade_id) <= 0:
            return False, {"error": "Identifiant invalide"}
        return self._http_json("GET", f"/api/v1/trade/{int(trade_id)}")

    def get_pair_candles(self, pair="BTC/USDT", timeframe="5m", limit=60):
        """Récupère les dernières bougies d'une paire via l'API Freqtrade pour analyse maison."""
        q = urllib.parse.urlencode({"pair": pair, "timeframe": timeframe, "limit": int(limit)})
        return self._http_json("GET", f"/api/v1/pair_candles?{q}", auth=True)

    def run_cli_analysis(self, subcommand, extra_args=None, timeout=45):
        """
        Exécute une commande Freqtrade hors-ligne/analyse (ex: backtesting, list-strategies, test-pairlist)
        avec garde-fou de sous-commandes autorisées.
        """
        allowed = {"backtesting", "list-strategies", "test-pairlist"}
        if subcommand not in allowed:
            return False, f"Sous-commande non autorisée : {subcommand}"

        cmd = [self.ft_bin, subcommand]
        if subcommand in {"backtesting", "test-pairlist"} and self.config_path:
            cmd.extend(["--config", self.config_path])
        if extra_args:
            return False, "Arguments CLI libres désactivés dans ce prototype"

        try:
            proc = subprocess.run(
                cmd,
                cwd=self.workdir,
                capture_output=True,
                text=True,
                timeout=timeout,
            )
            out = (proc.stdout or proc.stderr or "").strip()
            return proc.returncode == 0, out[-1200:]
        except FileNotFoundError:
            return False, f"Binaire introuvable : {self.ft_bin}"
        except subprocess.TimeoutExpired:
            return False, "Temps limite dépassé lors de la commande Freqtrade"
        except Exception as exc:
            return False, str(exc)
