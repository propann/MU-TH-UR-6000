"""Contrôles hors ligne : pas de navigateur, de GPU ni d'appel réseau."""
import ast
import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
SOURCE = (ROOT / "weyland_jepa.py").read_text(encoding="utf-8")
TREE = ast.parse(SOURCE)


class OfflineTests(unittest.TestCase):
    def test_python_compiles(self):
        compile(SOURCE, "weyland_jepa.py", "exec")

    def test_cockpit_is_local_and_paused(self):
        state_node = next(n for n in TREE.body if isinstance(n, ast.Assign)
                          and any(isinstance(t, ast.Name) and t.id == "STATE" for t in n.targets))
        state = {ast.literal_eval(k): ast.literal_eval(v)
                 for k, v in zip(state_node.value.keys, state_node.value.values)
                 if ast.literal_eval(k) in {"paused", "ollama_assist"}}
        self.assertTrue(state["paused"])
        self.assertFalse(state["ollama_assist"])
        run = next(n for n in ast.walk(TREE) if isinstance(n, ast.Call)
                   and isinstance(n.func, ast.Attribute) and n.func.attr == "run"
                   and isinstance(n.func.value, ast.Name) and n.func.value.id == "uvicorn")
        self.assertEqual(ast.literal_eval(next(k.value for k in run.keywords if k.arg == "host")), "127.0.0.1")

    def test_discovery_frontmatter(self):
        fn = next(n for n in TREE.body if isinstance(n, ast.FunctionDef) and n.name == "save_discovery_note")
        code = compile(ast.Module(body=[fn], type_ignores=[]), "notes", "exec")
        with tempfile.TemporaryDirectory() as folder:
            ns = {"os": os, "time": time, "json": json, "DISCOVERIES_DIR": folder}
            exec(code, ns)
            goal = 'IPv6: "réseau"\nseconde ligne'
            name = ns["save_discovery_note"](goal, "https://example.org", "Test", "Extrait", 32.5)
            content = (Path(folder) / name).read_text(encoding="utf-8")
            line = next(line for line in content.splitlines() if line.startswith("objectif: "))
            self.assertEqual(json.loads(line.split(": ", 1)[1]), goal)
            self.assertIn("score_heuristique: 32.5", content)
            self.assertIn("## Extrait capturé", content)

    def test_banner_is_valid_xml(self):
        ElementTree.parse(ROOT / "assets" / "nostromo.svg")

    def test_cockpit_does_not_insert_raw_html(self):
        html = next(ast.literal_eval(n.value) for n in TREE.body if isinstance(n, ast.Assign)
                    and any(isinstance(t, ast.Name) and t.id == "HTML_DASHBOARD" for t in n.targets))
        self.assertNotIn(".innerHTML", html)
        self.assertIn("textContent", html)


if __name__ == "__main__":
    unittest.main()
