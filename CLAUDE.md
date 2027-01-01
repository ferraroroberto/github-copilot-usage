# Project Instructions

## This repository

Standalone, public, local-only dashboard for GitHub Copilot usage: a FastAPI JSON API + vanilla-JS SPA on `127.0.0.1:8377`, parsing the session logs Copilot itself writes (VS Code chat sessions, optional Copilot CLI, optional GitHub billing API). `README.md` carries setup, layout, data sources and honest limitations.

**Standalone by design** — this repo is shared publicly and with colleagues on locked-down corporate machines:

- No references to any private infrastructure, other local repos, or machine-specific paths.
- No CDNs or external assets — vendor what the frontend needs (`app/webapp/static/vendor/`).
- Anything that can be absent on a given machine (Copilot CLI, billing PAT, tray extras, a particular editor variant) must degrade gracefully with a visible reason, never crash the page or the server.

## Constraints worth knowing

- **Python 3.9+ compatibility** (old corporate interpreters): `from __future__ import annotations` everywhere, `Optional[T]`/`List[T]` typing, no `match` statements.
- **Runtime deps stay at four** (fastapi, uvicorn, httpx, cryptography; the last only makes and reads the self-signed HTTPS certificate in `src/remote_bind.py`). Tray extras (pystray, pillow) live only in `requirements-tray.txt`; dev tooling in `requirements-dev.txt`. A new runtime dependency needs a strong reason (every wheel is proxy pain).
- **Parsers are read-only, zero subprocesses, mtime-cached** — never write to or lock Copilot's own files; re-parse only when mtime/size changes (the SPA polls every 30 s).
- **Period bucketing uses local dates deliberately** ("today" = today at your desk); the optional billing API card is the UTC-exact counterpart. Don't "fix" one to match the other.
- **Credits are the primary unit** (1 credit = 1 premium-request unit = $0.01 under GitHub's AI-credits model); USD is always derived, never stored.
- **Where the server listens is the vendored `src/remote_bind.py`'s call, never the app's:** loopback over HTTP until remote access is on and an app password is set, then every interface over HTTPS, and every caller that is not this PC signs in (`src/web/remote_access.py`, `POST /api/login`); "this PC" is the vendored `src/local_caller.py`'s call, so a loopback request carrying a proxy or tunnel forwarding header signs in too. Never bind `0.0.0.0` any other way, and never open an `/api` route to a non-loopback caller without the session check.
- **Static assets are served through `CachingStaticFiles`** (`src/web/static_versioning.py`), never a bare `StaticFiles`: one content hash is stamped as `?v=` onto the shell's asset URLs and the ES-module imports, `.js`/`.css` are immutable, and `index.html` always revalidates, so an installed phone PWA picks up a new build on a normal reload. No service worker.

## Run / restart

- **Dev (foreground):** `.venv\Scripts\python.exe -m app` (`--open` also launches the browser; `--port N` overrides).
- **Resident (Windows tray):** `tray.bat` — self-bootstrapping (creates `.venv`, installs core + tray deps) and idempotent. **`.\.venv\Scripts\python.exe -m src.restart_check restart --port 8377` (`./.venv/Scripts/python.exe` in Git Bash; same in every shell; run it in the foreground) is the canonical safe restart:** it runs this checkout's `tray.bat --restart` by absolute path and exits non-zero unless a different process serves `HEAD`; detection and kill are scoped to this repo's `.venv` path in the process command line — never blanket-kill python/pythonw. Never type the bare `tray.bat --restart`: it is not found from any shell here (by hand only `.\tray.bat` in PowerShell, `./tray.bat` in Git Bash), and Git Bash `cmd.exe /c "tray.bat --restart"` exits 0 having restarted nothing.
- **Build confirmation:** `GET http://127.0.0.1:8377/health` returns 200 and carries `version` (single source: `app/version.py`) and `git_sha`, the checkout's short commit; a restart is confirmed by that sha changing, not only by the process start time.

## Verification gate

```
powershell -File scripts/verify-before-ship.ps1
```

That runs `compileall -q app src tests`, `pytest -q` (the unit suite, then the browser suite as `scripts/classify_e2e.py` routes the diff against `.fleet.toml` `[e2e]`) and the ratchets below. **The exact stage count and order are declared once, in `scripts/verify-before-ship.ps1`'s own header comment.** Each ratchet is a vendored script configured in its `.fleet.toml` table; the rule, its exit codes and how to fix a hit are in `docs/<name>-ratchet.md`.

- `[static_ratchet]`: `docs/ratchets/code/static-ratchet.md`.
- `[comment_ratchet]`: `docs/ratchets/code/comment-ratchet.md`.
- `[docs_ratchet]`: `docs/ratchets/writing/docs-ratchet.md`.
- `[structure_ratchet]`: `docs/ratchets/code/structure-ratchet.md`. Limits, baseline and Python requirement: `docs/layout.md`.
- `[instruction_ratchet]`: `docs/ratchets/writing/instruction-ratchet.md`.
- `[doc_refs_ratchet]`: `docs/ratchets/writing/doc-refs-ratchet.md`.
- `[dead_code_ratchet]`: `docs/ratchets/code/dead-code-ratchet.md`.
- `[conventions_ratchet]`: `docs/ratchets/code/conventions-ratchet.md`. The rule list and the `must_use` helper routing live in the table (the single source); `secret-compare` and `git-wrapper` stay off because the repo has no helper to route through.
- `[runtime_write_ratchet]`: `docs/ratchets/safety/runtime-write-ratchet.md`.
- `[usage_track_ratchet]`: `docs/ratchets/web/usage-track-ratchet.md`.
- `[ux_surface_ratchet]`: `docs/ratchets/web/ux-surface-ratchet.md`.
- `[design_lint_ratchet]`: `docs/ratchets/web/design-lint-ratchet.md`.
- `[request_budget_ratchet]`: `docs/ratchets/web/request-budget-ratchet.md`. Local: blocking work goes on a named pool in `src/web/pools.py` and browser polls on the vendored `startPoll`.
- `[install_standard_ratchet]`: `docs/ratchets/machine/install-standard-ratchet.md`.
- `[personal_data_ratchet]`: `docs/ratchets/safety/personal-data-ratchet.md`.
- `[glossary_ratchet]`: `docs/ratchets/writing/glossary-ratchet.md`.
- `[security_ratchet]`: `docs/ratchets/safety/security-ratchet.md`. semgrep, pip-audit and gitleaks are isolated tools on `PATH`.
- `[port_host_ratchet]`: `docs/ratchets/machine/port-host-ratchet.md`. Local: `src/config.py` is the one resolver.
- `[clean_tree_ratchet]`: `docs/ratchets/machine/clean-tree-ratchet.md`. Local: the smoke is `scripts/clean_tree_smoke.py`, a disposable start isolated from this PC.

There is no CI — the gate is local. For changes with a runtime surface, additionally hit `/api/summary?period=all` on a running instance and load `/` in a browser (both themes) before calling it done.


## UX surface

- design spec applies: yes
- paths:
  - app/webapp/static/**/*.css
  - app/webapp/static/**/*.{js,html}
- key views:
  - /    (four tabs: Overview, Trends, Breakdown, Sessions; session-detail, requests and settings dialogs)

Chart palettes are CVD-validated (provider-family hues in a fixed order, one lightness step per model rank, a model keeps its color, a fourth model of a family folds into gray); if you touch chart colors (`app/webapp/static/breakdown/models.js`), re-validate for both themes before shipping.

The light palette matches `design.md` exactly; the dark palette matches `design.dark.md` (GitHub's dark palette, deliberately mirrored — see `app/webapp/static/styles/styles.css:1-2`).

### UX surface map

A change to a surface a person can reach updates its entry in `docs/ux-surfaces.yaml` in the same change. The vendored row menu builds its own element, so its id is stamped at the call site in `app.js`.
### Design-system conformance exceptions

`/design-sync` (fleet-config `design_lint.py`) emits findings that are **accepted exceptions**, not drift to fix; each is a `[[design.accepted]]` entry in `.fleet.toml` (the lint reports it as ACCEPTED), and everything else, including the nav contract, is `design_lint contracts` PASS:

- **hit-target WARN (`.model-dot`, 10×10px)** — `.model-dot` is a decorative colour swatch (`<span>` inside the model-name button of the models table, `app/webapp/static/app.js`), not a pointer target of its own, so the 44px floor (design.md Touch targets) doesn't apply; the lint flags it only because "del" in "model" trips its interactive-selector heuristic. The genuinely interactive compact controls (the vendored `.icon-button`, which includes the sheet's `.detail-close`) carry the invisible `::before` hit-area expansion.
- **glyph-icons WARN (the `Settings → …` prose arrow in `index.html`)** — low materiality; it is copy, not an icon, and matches the docs' wording.

Navigation is the vendored `_vendored/shell/nav/` bottom-tab pill (four tabs, each a `.pane` in `app/webapp/static/index.html`), opened by one vendored `home-head` page header: the tab's title, a context line, the freshness readout that opens the Refresh menu, the theme toggle and the Settings gear (Settings is never a tab). Every sheet (session, context, requests, Settings, extra storage roots, models) is the vendored `modal`, the Settings pane is the vendored `settings-group`, a field in a row is the vendored `row-control` (the `row-box` contract fails a boxed one) and the search and toolbar fields outside rows reach the 44px floor in `styles.css` (an input has no `::before` to grow), every tappable row is the vendored `action-row` drawn by `rows.js`, a name that opens what it names is the vendored `reference-link`, and the toast and the Refresh menu are the vendored `toast` and `row-menu`. The period control and the focus bar sit under the header and apply to every tab. The installed PWA uses the window as its scroller; `index.html` carries the nav's standalone head (`viewport-fit=auto`, `black-translucent`). Never re-author a vendored component; re-vendor it.

**App icons — self-contained, no `brand_gen`.** The PWA icon family (`icon-180/192/512`, distinct `icon-512-maskable`, multi-size `favicon.ico`) + `app/webapp/static/manifest.webmanifest` come from `scripts/gen_icons.py`, a standalone Pillow-only script reproducing `app/webapp/static/icons/favicon.svg` (the Lucide `chart-column` glyph, `#F0F0F0` stroke 2.6 on a `#0A0A0A` tile, no accent colour). The tray loads the generated `icon-512.png`, so web and tray icons share that one definition. It must not import project-scaffolding's `brand_gen`: this repo is public and may not reference other local repos. The generated assets are committed; regenerate after a brand change with `.venv\Scripts\python.exe scripts\gen_icons.py`. (`design_lint`'s app-icon-family check keys on the `brand_gen` contract name + a `render_set()` call in `scripts/`, which this script deliberately lacks, so the finding is an accepted exception.)

## Naming

Before naming anything, read the fleet glossary (`docs/fleet-glossary.md`) and this repo's `GLOSSARY.md`. The glossary ratchet (`fleet_ratchets.glossary_ratchet`) in the gate fails a new use of a word either lists under _Avoid_.
