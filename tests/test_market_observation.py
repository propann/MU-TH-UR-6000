"""Boucle marché/feedback : toutes les données sont synthétiques, sans réseau."""
import importlib.util
import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch

from tools.freqtrade_controller import FreqtradeTool
from tools.market_observation import (
    MARKET_FEATURES, bot_features, choose_pair, closed_trade_reward,
    consecutive, parse_candles,
)

NOW = 1_800_000_000
STEP = 300


def fixture(last_ts=None, pair="BTC/USDC", timeframe="5m"):
    last_ts = NOW - STEP if last_ts is None else last_ts
    rows = [
        [(last_ts - (5 - i) * STEP) * 1000, 100 + i, 102 + i, 99 + i, 101 + i, 10 + i]
        for i in range(6)
    ]
    return {"pair": pair, "timeframe": timeframe,
            "columns": ["__date_ts", "open", "high", "low", "close", "volume"], "data": rows}


class MarketTests(unittest.TestCase):
    def test_parse_closed_and_sorted(self):
        data = fixture()
        data["data"].append([NOW * 1000, 200, 201, 199, 200, 99])
        data["data"].reverse()
        m = parse_candles(data, "BTC/USDC", "5m", NOW)
        self.assertEqual(m.candle_ts, NOW - STEP)
        self.assertEqual(m.close, 106)
        self.assertEqual(len(m.features), MARKET_FEATURES)
        self.assertTrue(all(-1 <= x <= 1 for x in m.features))

    def test_missing_stale_gap_wrong_pair(self):
        self.assertIsNone(parse_candles(fixture(NOW - STEP * 5), "BTC/USDC", "5m", NOW))
        self.assertIsNone(parse_candles(fixture(), "ETH/USDC", "5m", NOW))
        self.assertIsNone(parse_candles({}, "BTC/USDC", "5m", NOW))
        data = fixture()
        data["data"][2][0] -= STEP * 1000
        self.assertIsNone(parse_candles(data, "BTC/USDC", "5m", NOW))

    def test_transition_dedup_and_no_gaps(self):
        old = parse_candles(fixture(), "BTC/USDC", "5m", NOW)
        new = parse_candles(fixture(NOW), "BTC/USDC", "5m", NOW + STEP)
        self.assertTrue(consecutive(old, new))
        self.assertFalse(consecutive(old, old))
        self.assertFalse(consecutive(new, old))

    def test_pair_from_bot_not_random(self):
        pairs = ["BTC/USDC", "ETH/USDC"]
        self.assertEqual(choose_pair(pairs, "ETH", "BTC", 0), "ETH/USDC")
        self.assertEqual(choose_pair(pairs, "Marché", "Cours", 1), "ETH/USDC")
        self.assertIsNone(choose_pair([], "BTC", "", 0))

    def test_bot_features_reflect_pair_position(self):
        snap = {"profit_pct": -2, "open_trades": [{"pair": "BTC/USDC"}]}
        self.assertEqual(bot_features(snap, "BTC/USDC", 50), (1/3, -0.4, 0.5, 1.0))
        self.assertEqual(bot_features(snap, "ETH/USDC", 50)[-1], 0.0)

    def test_realized_loss_is_negative_and_profit_positive(self):
        trade = {"trade_id": 14, "pair": "BTC/USDC", "is_open": False}
        self.assertLess(closed_trade_reward({**trade, "profit_abs": -0.03}, 14, "BTC/USDC"), 0)
        self.assertGreater(closed_trade_reward({**trade, "profit_abs": 0.03}, 14, "BTC/USDC"), 0)
        self.assertEqual(closed_trade_reward({**trade, "profit_abs": 0}, 14, "BTC/USDC"), 0)

    def test_reward_uses_money_not_percentage(self):
        trade = {"trade_id": 14, "pair": "BTC/USDC", "is_open": False, "profit_abs": -3.5, "profit_ratio": 0.5}
        self.assertEqual(closed_trade_reward(trade, 14, "BTC/USDC"), -2)
        self.assertIsNone(closed_trade_reward({"trade_id": 14, "pair": "BTC/USDC", "is_open": False, "profit_ratio": 0.5}, 14, "BTC/USDC"))

    def test_never_reward_unclosed_other_or_invalid_trade(self):
        trade = {"trade_id": 14, "pair": "BTC/USDC", "is_open": True, "profit_abs": -0.1}
        self.assertIsNone(closed_trade_reward(trade, 14, "BTC/USDC"))
        trade["is_open"] = False
        self.assertIsNone(closed_trade_reward(trade, 15, "BTC/USDC"))
        self.assertIsNone(closed_trade_reward(trade, 14, "ETH/USDC"))
        self.assertIsNone(closed_trade_reward({**trade, "profit_abs": "NaN"}, 14, "BTC/USDC"))

    def test_reward_rejects_reused_trade_id(self):
        trade = {"trade_id": 14, "pair": "BTC/USDC", "is_open": False, "profit_abs": -1, "open_timestamp": 3000}
        self.assertIsNone(closed_trade_reward(trade, 14, "BTC/USDC", 2000))
        self.assertEqual(closed_trade_reward(trade, 14, "BTC/USDC", 3000), -1)

    def test_read_tools_use_real_api_routes(self):
        ft = FreqtradeTool(username="", password="")
        with patch.object(ft, "_http_json", return_value=(True, {"whitelist": ["BTC/USDC"]})) as api:
            self.assertEqual(ft.get_whitelist(), ["BTC/USDC"])
            api.assert_called_once_with("GET", "/api/v1/whitelist")
        with patch.object(ft, "_http_json", return_value=(True, {})) as api:
            ft.get_trade(14)
            api.assert_called_once_with("GET", "/api/v1/trade/14")
        with patch.object(ft, "_http_json") as api:
            self.assertFalse(ft.get_trade("all")[0])
            api.assert_not_called()


@unittest.skipUnless(all(importlib.util.find_spec(x) for x in ("torch", "torchvision", "playwright", "fastapi", "PIL")), "PyTorch et dépendances non installés")
class TensorTests(unittest.TestCase):
    def test_market_and_policy_backprop_without_network(self):
        import torch
        import weyland_crypto_agent as agent
        model = agent.WeylandCryptoBrain().to(agent.DEVICE)
        obs = torch.randn(1, 3, agent.IMG_SIZE, agent.IMG_SIZE, device=agent.DEVICE)
        market = parse_candles(fixture(), "BTC/USDC", "5m", NOW)
        snap = {"profit_pct": 0.0, "open_trades": []}
        context = model.market_context(obs, "BTC", snap, market, 80)
        loss = model.learn_market_transition(context, market)
        loss.backward()
        self.assertTrue(torch.isfinite(loss).item())
        self.assertTrue(any(p.grad is not None for p in model.market_predictor.parameters()))
        model.zero_grad()
        _, _, decision = model.decide_trading_action(context, "BTC", True, False)
        # Fixer l'action BUY autorisée pour vérifier la récompense positive et négative.
        features, bias, allowed, _ = decision
        buy = (features, bias, allowed, 1)
        gain = model.train_trading_policy(buy, 0.5)
        loss_trade = model.train_trading_policy(buy, -0.5)
        self.assertGreater(gain.item(), 0)
        self.assertLess(loss_trade.item(), 0)
        gain.backward()
        self.assertTrue(any(p.grad is not None for p in model.trading_head.parameters()))
        _, _, hold = model.decide_trading_action(context, "BTC", False, False)
        self.assertEqual(hold[3], 0)
        # Vérifier la sérialisation de contexte et la reprise du checkpoint.
        with tempfile.TemporaryDirectory() as folder:
            dest = str(Path(folder) / "market.pt")
            with patch.object(agent, "WEIGHTS_PATH", dest):
                agent.write_checkpoint({"format_version": 2, "model": model.state_dict(),
                                        "pending_trades": {14: ("BTC/USDC", 3000, [buy])},
                                        "last_decision": {("BTC/USDC", "5m"): NOW}})
            loaded = torch.load(dest, weights_only=True, map_location="cpu")
            self.assertEqual(loaded["pending_trades"][14][:2], ("BTC/USDC", 3000))
            self.assertEqual(loaded["last_decision"][("BTC/USDC", "5m")], NOW)
