"""The ship gate runs every ratchet the repo declares, and the static ratchet
reports an undetectable tree as NOT CONFIRMED (exit 3) rather than a pass."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import fleet_ratchets
import pytest

_RATCHETS = __import__("pathlib").Path(fleet_ratchets.__path__[0])

ROOT = Path(__file__).resolve().parent.parent


def _enabled_ratchets():
    """Names of the `[<name>_ratchet]` tables in .fleet.toml with `enabled = true`."""
    text = (ROOT / ".fleet.toml").read_text(encoding="utf-8")
    tables = re.split(r"^\[(\w+_ratchet)\]\s*$", text, flags=re.M)[1:]
    return [
        name
        for name, body in zip(tables[0::2], tables[1::2])
        if re.search(r"^enabled\s*=\s*true\b", body, flags=re.M)
    ]


def test_gate_runs_every_enabled_ratchet():
    gate = (ROOT / "scripts" / "verify-before-ship.ps1").read_text(encoding="utf-8")
    names = _enabled_ratchets()
    assert "static_ratchet" in names
    for name in names:
        stage = re.compile(r'^Invoke-Stage\s+"[^"]+"\s+\{\s*&\s*\$py\s+(?:-P\s+)?-m\s+fleet_ratchets\.%s\s*\}\s*$' % name, re.M)
        assert stage.search(gate), "%s has no gate stage" % name


def test_gate_writes_the_junit_file_the_e2e_timing_source_names():
    """`[e2e] junit_xml` and the gate's `--junitxml` drifting apart would leave test timing unreadable."""
    fleet = (ROOT / ".fleet.toml").read_text(encoding="utf-8")
    declared = re.search(r'^junit_xml\s*=\s*"([^"]+)"', fleet, flags=re.M)
    assert declared, ".fleet.toml [e2e] declares no junit_xml"
    assert '"--junitxml=%s"' % declared.group(1) in _routing_block()


def _routing_block() -> str:
    gate = (ROOT / "scripts" / "verify-before-ship.ps1").read_text(encoding="utf-8")
    match = re.search(r"# e2e-routing:begin\n(.*?)# e2e-routing:end", gate, re.DOTALL)
    assert match, "the gate lost its e2e-routing block"
    return match.group(1)


@pytest.mark.skipif(sys.platform != "win32" or not shutil.which("powershell"), reason="the gate is a PowerShell script")
@pytest.mark.parametrize(
    "verdict, runs_browser",
    [
        (["E2E_TIER=skip", "E2E_PYTEST_TARGET="], False),
        (["E2E_TIER=full", "E2E_PYTEST_TARGET=tests/e2e"], True),
        ([], True),  # a classifier that answers nothing never narrows
    ],
)
def test_gate_runs_the_browser_suite_as_the_classifier_routes_it(verdict, runs_browser):
    """The gate's routing block, run for real with the interpreter replaced by a recorder."""
    answer = "; ".join("'%s'" % line for line in verdict)
    scenario = "\n".join([
        "function Fake-Py { if ($args[0] -eq 'scripts/classify_e2e.py') { %s } "
        'else { Write-Host "RAN $args"; $global:LASTEXITCODE = 0 } }' % answer,
        "function Invoke-Stage { param($Name, $Body) & $Body }",
        "$py = 'Fake-Py'; $global:LASTEXITCODE = 0",
        _routing_block(),
    ])
    run = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", scenario],
        cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace",
        stdin=subprocess.DEVNULL, timeout=60, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    assert run.returncode == 0, run.stdout + run.stderr
    suite_runs = [line.split() for line in run.stdout.splitlines() if line.startswith("RAN -m pytest")]
    assert any("tests/e2e" in words for words in suite_runs) is runs_browser, run.stdout


def test_static_ratchet_without_npx_is_not_confirmed():
    env = {k: v for k, v in os.environ.items() if k.upper() != "PATH"}
    env["PATH"] = ""
    env["PYTHONUTF8"] = "1"
    proc = subprocess.run(
        [sys.executable, str(_RATCHETS / "static_ratchet.py")],
        cwd=str(ROOT), env=env, capture_output=True, text=True, timeout=60,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    assert proc.returncode == 3
    assert "NOT CONFIRMED" in proc.stdout + proc.stderr
