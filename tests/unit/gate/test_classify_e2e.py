"""This repo's own `[e2e]` rules in `.fleet.toml`: a later edit that under-routes a real surface fails here."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

pytest.importorskip("tomllib")  # the classifier needs Python 3.11+; the app itself runs on 3.9+

from scripts.classify_e2e import classify, load_config  # noqa: E402

ROOT = Path(__file__).resolve().parents[3]
CONFIG = load_config(ROOT / ".fleet.toml")

# One path per declared rule, in the rules' own order.
PER_RULE = [
    ("app/webapp/static/app.js", "full"),
    ("src/web/static_versioning.py", "full"),
    ("src/shell_etag.py", "full"),
    ("tests/unit/analysis/test_aggregate.py", "skip"),
    ("tests/api/web/test_restart_route.py", "skip"),
    ("tests/test_build_info.py", "skip"),
    ("src/analysis/aggregate.py", "skip"),
    ("docs/install.md", "skip"),
    (".ratchets/security.json", "skip"),
]

# No rule names these, so the fail-safe runs the whole suite.
UNMATCHED = ["tests/conftest.py", "tests/e2e/sessions/test_requests_view.py", "requirements.txt"]


@pytest.mark.parametrize("path, tier", PER_RULE + [(path, "full") for path in UNMATCHED])
def test_representative_path_routes(path: str, tier: str) -> None:
    assert classify([path], CONFIG).tier == tier


def test_every_declared_rule_has_its_own_representative_path() -> None:
    def first_match(path: str) -> int:
        ext = Path(path).suffix.lstrip(".")
        return next(i for i, rule in enumerate(CONFIG.rules) if rule.matches(path, ext))

    assert [first_match(path) for path, _ in PER_RULE] == list(range(len(CONFIG.rules)))


def test_a_backend_change_with_its_tests_and_docs_skips_the_browser() -> None:
    assert classify(["src/analysis/aggregate.py", "tests/unit/analysis/test_aggregate.py", "docs/layout.md"], CONFIG).tier == "skip"


def test_one_front_end_path_in_a_backend_diff_runs_the_suite() -> None:
    assert classify(["src/analysis/aggregate.py", "app/webapp/static/styles/styles.css"], CONFIG).tier == "full"


def test_the_browser_suite_imports_no_unit_test_module() -> None:
    """`tests/test_*.py` routes `skip`, which holds only while no browser test loads one."""
    loaded = [ROOT / "tests" / "conftest.py", *(ROOT / "tests" / "e2e").rglob("*.py")]
    unit_import = re.compile(r"^\s*(?:from|import)\s+(?:tests\.(?:(?:unit|api)\.\w+\.)?)?test_|^\s*from\s+tests(?:\.(?:unit|api)\.\w+)?\s+import\s+test_", re.M)
    assert [path.name for path in loaded if unit_import.search(path.read_text(encoding="utf-8"))] == []
