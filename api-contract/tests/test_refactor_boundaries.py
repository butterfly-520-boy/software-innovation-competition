"""Regression checks of shared price policy, entry points and module boundaries."""
import ast
from datetime import datetime
import json
from pathlib import Path
import subprocess
import sys

from dynamic_backend.price_data import fresh_at

ROOT = Path(__file__).resolve().parents[1]


def test_price_window_matches_android_fixture():
    path = ROOT.parent / "android/app/src/test/resources/contracts/quote-window.json"
    fixture = json.loads(path.read_text(encoding="utf-8"))
    now = datetime.fromisoformat(fixture["now"])
    for stamp, expected in fixture["cases"]:
        assert fresh_at(datetime.fromisoformat(stamp), now) is expected, stamp


def test_live_entry_does_not_load_mock_or_pilot():
    code = """
import live_server, sys
paths = live_server.app.openapi()['paths']
assert paths and all(p.startswith('/v1/live/') for p in paths)
assert not {'mock_api', 'mock_routes', 'mock_store', 'fixtures', 'real_api', 'real_sources'} & sys.modules.keys()
"""
    subprocess.run([sys.executable, "-c", code], cwd=ROOT, check=True)


def test_internal_imports_do_not_form_cycles():
    graph = {}
    for path in (ROOT / "dynamic_backend").glob("*.py"):
        deps = graph[path.stem] = set()
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8-sig"))):
            if isinstance(node, ast.ImportFrom) and node.level == 1:
                if node.module:
                    deps.add(node.module.split(".")[0])
                else:
                    deps.update(alias.name for alias in node.names)
    checked = set()

    def visit(name, chain):
        assert name not in chain, " -> ".join([*chain, name])
        if name in checked:
            return
        for dependency in graph.get(name, ()):
            visit(dependency, [*chain, name])
        checked.add(name)

    for name in graph:
        visit(name, [])
