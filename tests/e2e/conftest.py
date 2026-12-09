"""What every browser module shares: no module sees this machine, and the design review's capture mode."""

from __future__ import annotations

from typing import Iterator

import pytest

from scripts.design_review_synthetic import isolated_machine

try:
    # In capture mode only the tests that call surface() run; pytest looks for the hook here.
    from tests.e2e._surface import pytest_collection_modifyitems  # noqa: F401
except ImportError:  # playwright is not installed: the browser modules skip themselves with that reason
    pass


@pytest.fixture(autouse=True, scope="module")
def _this_machine_stays_out(tmp_path_factory: pytest.TempPathFactory) -> Iterator[None]:
    """Neither a test nor a captured screenshot reads this machine's config.json, .env, logs or app password."""
    with isolated_machine(tmp_path_factory.mktemp("machine")):
        yield
