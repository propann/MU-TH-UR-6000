import ast
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
AGENT_SRC = (ROOT / "weyland_crypto_agent.py").read_text(encoding="utf-8")
TOOL_SRC = (ROOT / "tools" / "freqtrade_controller.py").read_text(encoding="utf-8")


class TraderOfflineTests(unittest.TestCase):
    def test_sources_compile(self):
        compile(AGENT_SRC, "weyland_crypto_agent.py", "exec")
        compile(TOOL_SRC, "tools/freqtrade_controller.py", "exec")

    def test_dry_run_guard_blocks_non_dryrun(self):
        ns = {}
        exec(compile(TOOL_SRC, "tools/freqtrade_controller.py", "exec"), ns)
        tool = ns["FreqtradeTool"](api_url="http://127.0.0.1:8085", allow_simulated_orders=True)
        with patch.object(tool, "get_snapshot", return_value={"reachable": True, "dry_run": False}):
            ok_b, msg_b = tool.force_buy("BTC/USDT")
            ok_s, msg_s = tool.force_sell("BTC/USDT")
        self.assertFalse(ok_b)
        self.assertFalse(ok_s)
        self.assertIn("dry_run", msg_b)

    def test_dry_run_allows_force_buy_and_sell(self):
        ns = {}
        exec(compile(TOOL_SRC, "tools/freqtrade_controller.py", "exec"), ns)
        tool = ns["FreqtradeTool"](api_url="http://127.0.0.1:8085", allow_simulated_orders=True)
        with patch.object(tool, "get_snapshot", return_value={"reachable": True, "dry_run": True}), \
             patch.object(tool, "_http_json", return_value=(True, {"status": "ok"})) as mocked_http:
            ok_b, _ = tool.force_buy("ETH/USDT", stakeamount=50)
            ok_s, _ = tool.force_sell(1)
        self.assertTrue(ok_b)
        self.assertTrue(ok_s)
        self.assertEqual(mocked_http.call_count, 2)
        self.assertEqual(mocked_http.call_args_list[0].args, ("POST", "/api/v1/forceenter"))
        self.assertEqual(mocked_http.call_args_list[1].args, ("POST", "/api/v1/forceexit"))

    def test_observation_mode_blocks_orders(self):
        ns = {}
        exec(compile(TOOL_SRC, "tools/freqtrade_controller.py", "exec"), ns)
        tool = ns["FreqtradeTool"](allow_simulated_orders=False)
        with patch.object(tool, "_http_json") as transport:
            self.assertFalse(tool.force_buy("BTC/USDT")[0])
            self.assertFalse(tool.force_sell(1)[0])
            transport.assert_not_called()

    def test_false_string_dry_run_fails_closed(self):
        ns = {}
        exec(compile(TOOL_SRC, "tools/freqtrade_controller.py", "exec"), ns)
        tool = ns["FreqtradeTool"](allow_simulated_orders=True)
        with patch.object(tool, "_http_json", return_value=(True, {"dry_run": "false"})) as transport:
            self.assertFalse(tool.force_buy("BTC/USDT")[0])
            self.assertEqual(transport.call_count, 1)
            self.assertEqual(transport.call_args.args, ("GET", "/api/v1/show_config"))

    def test_no_remote_api_or_auth_fallback(self):
        ns = {}
        exec(compile(TOOL_SRC, "tools/freqtrade_controller.py", "exec"), ns)
        with self.assertRaises(ValueError):
            ns["FreqtradeTool"](api_url="https://example.org")
        tool = ns["FreqtradeTool"](username="", password="")
        with patch.object(tool._opener, "open") as transport:
            self.assertFalse(tool._http_json("GET", "/api/v1/status")[0])
            transport.assert_not_called()

    def test_no_bulk_exit(self):
        ns = {}
        exec(compile(TOOL_SRC, "tools/freqtrade_controller.py", "exec"), ns)
        tool = ns["FreqtradeTool"](allow_simulated_orders=True)
        with patch.object(tool, "get_snapshot", return_value={"reachable": True, "dry_run": True, "open_trades": []}), \
             patch.object(tool, "_http_json") as transport:
            self.assertFalse(tool.force_sell("all")[0])
            transport.assert_not_called()

    def test_cockpit_avoids_inner_html(self):
        tree = ast.parse(AGENT_SRC)
        html = next(
            ast.literal_eval(n.value)
            for n in tree.body
            if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "HTML_DASHBOARD" for t in n.targets)
        )
        self.assertNotIn(".innerHTML", html)
        self.assertIn("textContent", html)


if __name__ == "__main__":
    unittest.main()
