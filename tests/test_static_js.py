"""Статические проверки фронтенда приложения.

Регрессия интерфейса: classList.add(cond ? "picked" : "") бросал
SyntaxError на неверном ответе — интерфейс «зависал».
"""

import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
JS = sorted(ROOT.glob("apps/*/static/app.js"))


@pytest.mark.parametrize("path", JS, ids=lambda p: p.parent.parent.name)
def test_no_empty_class_token(path):
    src = path.read_text(encoding="utf-8")
    bad = re.findall(r"classList\.(?:add|remove)\([^()]*:\s*\"\"\s*\)", src)
    assert not bad, bad


@pytest.mark.parametrize("path", JS, ids=lambda p: p.parent.parent.name)
def test_js_syntax(path):
    node = shutil.which("node")
    if not node:
        pytest.skip("node не установлен")
    r = subprocess.run([node, "--check", str(path)], capture_output=True,
                       text=True)
    assert r.returncode == 0, r.stderr
