#Requires -Version 5.1
<#
.SYNOPSIS
    Pre-ship verification gate. One pass/fail pipeline, fail-fast.

.DESCRIPTION
    Stages:
      1. byte-compile      - every .py under app/ src/ tests/ parses
      2. pytest            - the unit suite (fixtures only), then the browser suite
                             as scripts/classify_e2e.py routes the diff against
                             .fleet.toml `[e2e]` (a backend, unit-test or prose
                             diff skips it; no verdict runs all of it), bracketed
                             by the runtime write probe
                             (fleet_ratchets.runtime_write_ratchet --snapshot before,
                             --probe after): any untracked or ignored file the tests
                             left under a code folder fails. After a browser run,
                             the request budget on webkit
                             (scripts/tools/webkit_budget_check.py): this repo's
                             browser tests use raw playwright.sync_api with no
                             pytest --browser option, so it prints [NOT RUN]
                             (exit 6), never a pass; exit 3 is a failure. A full
                             browser run writes per-test seconds to the JUnit XML
                             that .fleet.toml `[e2e] junit_xml` names
      3. structure ratchet - fleet_ratchets.structure_ratchet: file size, function
                             length, flat directories, the src -> app layer
                             contract and the root layout against the baseline;
                             exit 3 ("not confirmed") is a failure, never a pass
                             (docs/layout.md)
      4. instruction ratchet - fleet_ratchets.instruction_ratchet: the prompt-audit lint
                             rules and size caps over CLAUDE.md / AGENTS.md /
                             skills against the baseline; exit 3 is a failure
      5. doc refs ratchet    - fleet_ratchets.doc_refs_ratchet: README.md / CLAUDE.md / docs
                             naming a path, module, link or port that does not exist,
                             against the baseline; exit 3 is a failure
      6. dead code ratchet   - fleet_ratchets.dead_code_ratchet: Python functions, classes and
                             methods nothing refers to, against the baseline;
                             exit 3 is a failure
      7. static ratchet      - fleet_ratchets.static_ratchet: duplicated blocks (jscpd, needs
                             Node), unused imports/variables and likely-bug/security
                             patterns (ruff) against the baseline; exit 3 is a failure
      8. docs ratchet        - fleet_ratchets.docs_ratchet: README.md size and the history
                             markers (issue references, dated and changelog headings) in
                             README.md / docs against the baseline; exit 3 is a failure
      9. comment ratchet     - fleet_ratchets.comment_ratchet: issue references in product-code
                             comments (Python, JS, CSS, PowerShell) against the baseline;
                             exit 3 is a failure
     10. conventions ratchet - fleet_ratchets.conventions_ratchet: the no-window,
                             logging-not-print and no-drive-path rules over the
                             tracked .py files against the baseline; exit 3 is a failure
     11. runtime write ratchet - fleet_ratchets.runtime_write_ratchet: a write target resolving
                             under a code folder against the baseline; a new unresolvable
                             target is exit 3, a failure
     12. usage track ratchet - fleet_ratchets.usage_track_ratchet: a web control with no constant
                             tracking id, a <dialog> with no data-track-view, a built id or
                             an unwired usage log against the baseline; exit 3 is a failure
     13. ux surface ratchet  - fleet_ratchets.ux_surface_ratchet: a surface root with no
                             data-surface id, an id with no entry in docs/ux-surfaces.yaml, an
                             entry no element carries, a duplicate id or a dangling link against
                             the baseline; also a map that does not render, and a change that
                             commits the generated page; exit 3 is a failure
     14. request budget ratchet - fleet_ratchets.request_budget_ratchet: a fixed-rate browser poll,
                             a poll under 2 s, an undeclared fast or subprocess-spawning
                             server loop, a use of the default thread pool or a web app without
                             the request-timing middleware against the baseline; exit 3 is a
                             failure
     15. install standard ratchet - fleet_ratchets.install_standard_ratchet: an installer module
                             missing, undeclared or behind the scaffold's, an
                             [install.migrate] that does not parse, or docs/install.md
                             without its Install, Update or Migrate section, against the
                             baseline; exit 3 is a failure
     16. glossary ratchet      - fleet_ratchets.glossary_ratchet: a word the glossaries list
                             under _Avoid_ against the baseline; exit 3 is a failure
     17. personal data ratchet - fleet_ratchets.personal_data_ratchet: a local user path, an
                             email address, the owner's handle or a word from the
                             machine-local term list in a tracked file, against the
                             baseline; no term list to read is exit 3, a failure
     18. design lint and security ratchets - fleet_ratchets.design_lint_ratchet (run after
                             stage 13) and fleet_ratchets.security_ratchet; exit 3 is a failure
     19. port host ratchet     - fleet_ratchets.port_host_ratchet: a port or machine-local host
                             literal outside src/config.py, against the baseline; exit 3 is a failure
     20. clean tree ratchet    - fleet_ratchets.clean_tree_ratchet: a disposable start of the server
                             (scripts/clean_tree_smoke.py) that leaves `git status` changed, against
                             the baseline; exit 3 is a failure

    Verdict line: the last line on stdout is `GATE-RESULT: PASS` or
    `GATE-RESULT: FAIL`, on every path that can still run code. Never pipe the
    gate when its exit code matters (a pipeline reports its last command's
    status, so `... | tail -40` turns a red run green); a caller that cannot
    avoid a pipe asserts on that line. A run with no such line is not a pass.

    Anchors to the repo root, so run it from anywhere:
        powershell -File scripts/verify-before-ship.ps1
#>
[CmdletBinding()]
param()

$ErrorActionPreference = "Stop"

# gate-verdict:begin
# The verdict is the last stdout line of every path that can still run code. A
# terminating error under the "Stop" preference above would otherwise print to
# stderr only and exit 1, leaving a piped caller an empty, apparently clean run,
# so the trap reports it on stdout first. Exit codes stay 0 (pass) and 1 (fail).
function Write-GateResult($verdict) {
    Write-Host "GATE-RESULT: $verdict"
}

function Complete-Gate([int]$Code) {
    Write-GateResult $(if ($Code -eq 0) { "PASS" } else { "FAIL" })
    exit $Code
}

trap {
    Write-Host ""
    Write-Host "[FAIL] the gate aborted on an unhandled error:" -ForegroundColor Red
    Write-Host ("       {0}" -f $_.Exception.Message) -ForegroundColor Red
    Complete-Gate 1
}

function Invoke-Stage {
    param([string]$Name, [scriptblock]$Body)
    Write-Host ""
    Write-Host ">> $Name" -ForegroundColor Cyan
    & $Body
    if ($LASTEXITCODE -ne 0) {
        Write-Host "[FAIL] $Name (exit $LASTEXITCODE)" -ForegroundColor Red
        Complete-Gate 1
    }
    Write-Host "[PASS] $Name" -ForegroundColor Green
}
# gate-verdict:end

Set-Location (Join-Path $PSScriptRoot "..")

$py = ".\.venv\Scripts\python.exe"
if (-not (Test-Path $py)) {
    Write-Host "[FAIL] .venv not found at $py" -ForegroundColor Red
    Write-Host "       Create it and run: $py -m pip install -r requirements.txt -r requirements-dev.txt" -ForegroundColor Red
    Complete-Gate 1
}

# Box load lock: re-runs this script under the shared lock and exits with its
# code. The gate itself only ever exits 0 or 1, so the helper's exit 3 ("lock
# not taken in time") cannot be confused with it.
. (Join-Path $PSScriptRoot "box_lock_gate.ps1"); Enter-BoxLockGate

Invoke-Stage "byte-compile"      { & $py -m compileall -q app src tests }
# Runtime write probe, first half: what already sits untracked or ignored under
# the code folders, so the probe after the tests names only what they wrote.
$runtimeSnapshot = Join-Path ([IO.Path]::GetTempPath()) "runtime-write-snapshot-$PID.json"
Invoke-Stage "runtime write probe (snapshot)" { & $py -m fleet_ratchets.runtime_write_ratchet --snapshot $runtimeSnapshot }
Invoke-Stage "pytest (unit)"     { & $py -m pytest -q --ignore=tests/e2e }

# e2e-routing:begin
# The browser suite runs as scripts/classify_e2e.py routes the branch's diff against .fleet.toml
# `[e2e]`. No verdict (the classifier failed, or this interpreter predates tomllib) runs the whole
# suite. The verdict's browser list is not passed on: these tests drive their own Chromium and
# this pytest has no --browser option.
$e2e = @{ E2E_TIER = "full"; E2E_PYTEST_TARGET = "tests/e2e"; E2E_REASON = "no verdict from the classifier" }
$verdict = @{}
foreach ($line in (& $py "scripts/classify_e2e.py")) {
    if ($line -match '^(E2E_[A-Z_]+)=(.*)$') { $verdict[$matches[1]] = $matches[2] }
}
if ($verdict["E2E_TIER"]) { $e2e = $verdict }
$tier = $e2e["E2E_TIER"]
Write-Host ""
Write-Host ">> e2e routing: $tier - $($e2e['E2E_REASON'])" -ForegroundColor Cyan
if ($tier -eq "skip") {
    Write-Host "[SKIP] pytest (e2e) and request budget on webkit - the diff touches no browser surface" -ForegroundColor DarkGray
} else {
    # A `surface` verdict names several targets, space-separated.
    $e2eArgs = @("-q") + @($e2e["E2E_PYTEST_TARGET"] -split '\s+' | Where-Object { $_ })
    # A narrowed run would overwrite the whole suite's per-test timing.
    if ($tier -eq "full") { $e2eArgs += "--junitxml=.pytest_cache/e2e-junit.xml" }
    Invoke-Stage "pytest (e2e)" { & $py -m pytest @e2eArgs }

    # The nightly engine is WebKit; this stage reruns the request-budget tests on it. 0 passed;
    # 4 (WebKit not installed), 5 (no budget test) and 6 (pytest has no --browser option) are
    # "not run", printed as such and never as a pass; anything else, 3 (not confirmed) included, fails.
    Write-Host ""
    Write-Host ">> request budget on webkit" -ForegroundColor Cyan
    & $py "scripts/tools/webkit_budget_check.py"
    $webkitBudget = $LASTEXITCODE
    if ($webkitBudget -eq 0) {
        Write-Host "[PASS] request budget on webkit" -ForegroundColor Green
    } elseif ($webkitBudget -eq 4) {
        Write-Host "[NOT RUN] request budget on webkit - WebKit is not installed here, so the nightly's engine was not checked" -ForegroundColor Yellow
    } elseif ($webkitBudget -eq 5) {
        Write-Host "[NOT RUN] request budget on webkit - no request-budget test in this repo" -ForegroundColor Yellow
    } elseif ($webkitBudget -eq 6) {
        Write-Host "[NOT RUN] request budget on webkit - this repo's pytest has no --browser option, so the nightly's engine was not checked" -ForegroundColor Yellow
    } else {
        Write-Host "[FAIL] request budget on webkit (exit $webkitBudget)" -ForegroundColor Red
        Complete-Gate 1
    }
}
# e2e-routing:end
Invoke-Stage "runtime write probe" { & $py -m fleet_ratchets.runtime_write_ratchet --probe $runtimeSnapshot }
Invoke-Stage "structure ratchet" { & $py -m fleet_ratchets.structure_ratchet }
Invoke-Stage "instruction ratchet" { & $py -m fleet_ratchets.instruction_ratchet }
Invoke-Stage "doc refs ratchet" { & $py -m fleet_ratchets.doc_refs_ratchet }
Invoke-Stage "dead code ratchet" { & $py -m fleet_ratchets.dead_code_ratchet }
Invoke-Stage "static ratchet" { & $py -m fleet_ratchets.static_ratchet }
Invoke-Stage "docs ratchet" { & $py -m fleet_ratchets.docs_ratchet }
Invoke-Stage "comment ratchet" { & $py -m fleet_ratchets.comment_ratchet }
Invoke-Stage "conventions ratchet" { & $py -m fleet_ratchets.conventions_ratchet }
Invoke-Stage "runtime write ratchet" { & $py -m fleet_ratchets.runtime_write_ratchet }
Invoke-Stage "usage track ratchet" { & $py -m fleet_ratchets.usage_track_ratchet }
Invoke-Stage "ux surface ratchet" { & $py -m fleet_ratchets.ux_surface_ratchet }
# Design lint: a new design-system contract finding, or a vendored UI file edited here, fails the ship; exit 3 (not confirmed) fails too.
Invoke-Stage "design lint ratchet" { & $py -m fleet_ratchets.design_lint_ratchet }
Invoke-Stage "request budget ratchet" { & $py -m fleet_ratchets.request_budget_ratchet }
Invoke-Stage "install standard ratchet" { & $py -m fleet_ratchets.install_standard_ratchet }
Invoke-Stage "glossary ratchet" { & $py -m fleet_ratchets.glossary_ratchet }
Invoke-Stage "personal data ratchet" { & $py -m fleet_ratchets.personal_data_ratchet }
Invoke-Stage "security ratchet" { & $py -m fleet_ratchets.security_ratchet }
Invoke-Stage "port host ratchet" { & $py -m fleet_ratchets.port_host_ratchet }
Invoke-Stage "clean tree ratchet" { & $py -m fleet_ratchets.clean_tree_ratchet }

Write-Host ""
Write-Host "[PASS] all checks green - safe to ship." -ForegroundColor Green
Complete-Gate 0
