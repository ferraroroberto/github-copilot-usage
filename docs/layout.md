# Layout

```
github-copilot-usage/
├── app/                       # the UI process: server, tray, entry point
│   ├── __main__.py            # `python -m app` — argparse, uvicorn, optional browser open
│   ├── server.py              # FastAPI routes (JSON API + serves the dashboard); no parsing logic
│   ├── listeners.py           # the one socket served: the bind src/remote_bind.py resolves (HTTPS on every interface once remote access is on and a password is set, else loopback over HTTP), on one event loop
│   ├── tray.py                # optional Windows tray icon (pystray) that owns the listeners
│   ├── health_check_run.py    # the health check's child process: the real API in process over the copy, discovery replaced by a replay, billing off, outbound sockets blocked
│   ├── build_info.py          # short commit + process start time for the footer
│   ├── version.py             # single source of the version reported by /health
│   └── webapp/
│       └── static/            # the vanilla-JS SPA: index.html (the four tab panes under one page header), app.js, rows.js (the one list-row renderer: sessions, insights, requests and the drill-down all draw the vendored action-row through it), requests.js (the request explorer view), request-list.js (the session sheet's request rows and their inline detail), sessions.js (the Sessions list: its rows, empty state and model filter), filters.js (the Sessions "Filters & sort" sheet), load-toast.js (the "Loading data" toast with its elapsed seconds that a period switch raises while its load runs), url-state.js (the page's address as the record of what is on show, so Back/Forward move between views), insights.js (the insights card, session diagnostics and the context drill-down), features.js (Settings → Available features: the switches and what hides while a block is off), access-row.js (the shared switch row: switch, hint and footnote from one endpoint), security.js (Settings → Security: the group's markup, the vendored Password row bound to it and the Remote access row), remote.js (the Remote access row in that group), sign-in-gate.js (opens the vendored sign-in sheet on a 401 and repeats the call), data-structure.js (Settings → Data structure: the group's markup, the vendored viewer bound to it and its copy fallback), billing.js (the official billing card and its 60 s re-ask interval), health-check.js (Settings → Data sources: the read-model health check row and its result sentence), models.js (model colours by provider family and the Settings sheet that merges models and overrides a colour), charts.js (the four trend charts: credits per model, tokens in/out, tokens per credit, cache read/write), timeline.js (trend windows, the focused date range and the coverage note), tokens.js (token figures as printed: a count the source did not record is a dash, never 0), sections.js (collapsible cards), session-name.js (the rename row of the session sheet), styles.css, PWA manifest + icons, vendored Chart.js
│
├── src/                       # logic layer (never imports `app`)
│   ├── config.py              # config.json + env loading, thread-safe settings
│   ├── features.py            # the feature blocks switched per machine: their ids, what each needs here, the switch
│   ├── installer.py           # vendored byte-for-byte; what `setup.bat` runs: venv, requirements, configs topped up after a backup, a required and an optional checklist, all declared in `.fleet.toml` `[install]`
│   ├── installer_migrate.py   # vendored byte-for-byte; `setup.bat -MigrateFrom`: stop the old copy, copy the declared files, rebind, install, start, verify the clone serves
│   ├── installer_declaration.py # vendored byte-for-byte; parses `.fleet.toml` `[install.migrate]` and `[install.endpoint]`, and resolves the port this machine serves
│   ├── installer_inplace.py   # vendored byte-for-byte; `setup.bat -Replace` (run from a fresh clone beside the install) and `-InPlace` (from the install): rename the install to a dated backup, put the fresh clone at its path, migrate from the backup
│   ├── ports_scan.py          # vendored: who listens on a TCP port; a failed or partial scan is unknown, never free
│   ├── remote_access.py       # this app's half of the remote-access rule: what the server resolved for Settings, the signed-in device sessions and the sign-in gate's decision
│   ├── local_caller.py        # vendored: whether a request really comes from this PC, a loopback peer with no proxy or tunnel forwarding header
│   ├── remote_bind.py         # vendored: where the app listens and over which certificate, from remote_access, the app password and the pair in webapp/certificates/
│   ├── password.py            # vendored: the app password's salted hash, its check and its setter
│   ├── security_routes.py     # vendored: GET/POST /api/security/password, the server half of Settings → Security
│   ├── login_lockout.py       # vendored: the wait a device gets after repeated wrong passwords
│   ├── safe_outbound.py       # vendored byte-for-byte; SSRF-safe fetch: public addresses only, every redirect hop re-checked, the address pinned
│   ├── webhook_replay.py      # vendored byte-for-byte; ReplayGuard: refuses a webhook delivery id seen inside the freshness window or a stale signed timestamp
│   ├── no_window.py           # vendored: the subprocess flag that keeps a Windows console window from opening
│   ├── discovery.py           # finds Copilot's session-log folders per editor variant and OS
│   ├── vscode_parser.py       # read-only, mtime-cached parser for VS Code chat session logs
│   ├── cli_parser.py          # read-only, mtime-cached parser for Copilot CLI session logs
│   ├── cli_session_store.py   # read-only reader for the Copilot CLI's session-store.db per-call usage
│   ├── read_model.py          # the persisted read model: parsed records in an indexed SQLite file in the runtime-data folder, re-parsing only new or changed sources
│   ├── health_check.py        # the Settings health check: an online backup of the read model into a temporary folder, a child process over it, one bounded result file
│   ├── refresh.py             # the shared snapshot of parsed records: one joined rebuild, reused for a few seconds, survives a cancelled request, never overwritten by an older build, plus the summary cached on a content fingerprint
│   ├── aggregate.py           # period bucketing, per-model and per-session rollups, CSV export
│   ├── model_labels.py        # conservative model-label grouping, exact aliases, provider families and the validation of the model settings
│   ├── request_explorer.py    # the request explorer query: filters, sorting, paging and facet counts over the parsed requests (the path used when the read model cannot answer)
│   ├── session_explorer.py    # the session list's model filter: which sessions used a model, its share of each and the model options
│   ├── index_queries.py       # the request explorer and the session list as SQL over the read model, read from the scan the snapshot came from
│   ├── prompt_composition.py  # one reading of a request's logged composition: label, category and estimated tokens
│   ├── context_drilldown.py   # who carries the prompt tokens: top projects, models, sessions and requests, with coverage
│   ├── session_diagnostics.py # per-session heuristic flags: large prompt, growing prompt, high non-user share
│   ├── insights.py            # deterministic local insights with a stable type, severity and linkable evidence
│   ├── static_versioning.py   # content-hash cache busting: the ?v= stamp, CachingStaticFiles and the stamped index.html
│   ├── build_info.py          # vendored byte-for-byte; the git sha of the checkout, which restart_check reads
│   ├── health_routes.py       # vendored byte-for-byte; `GET /healthz` and `GET /api/version` as one router, identity passed from app/build_info.py
│   ├── ps_script.py           # vendored byte-for-byte; starts a PowerShell script under any execution policy without overriding it; `tray.bat` starts the tray helper through it
│   ├── restart_check.py       # vendored byte-for-byte; `python -m src.restart_check restart --port <port>`: runs this repo's `tray.bat --restart` by absolute path and exits non-zero unless a different process serves `HEAD`
│   ├── self_restart.py        # vendored byte-for-byte; the build readout's restart: `/api/restart` router and the detached runner of this repo's `tray.bat --restart`
│   ├── self_update.py         # vendored byte-for-byte; the update half (inspect, pull) `self_restart.py` calls
│   ├── shell_etag.py          # vendored byte-for-byte; the shell's weak ETag and the 200-or-304 answer for a conditional GET
│   ├── security_headers.py    # response headers refusing framing, sniffing and the Referer, on every HTTP response
│   ├── request_timing.py      # vendored byte-for-byte; the request-timing middleware the request-budget ratchet requires
│   ├── pools.py               # the named thread pools by class of blocking work (snapshot rebuilds, schema reads, the app password check), each timed by the request-timing middleware
│   ├── billing.py             # optional GitHub billing API client (needs a token; absent → visible reason)
│   ├── billing_state.py       # the billing card's declared state and its one derive function (docs/billing-state.md)
│   ├── pace_alert.py          # optional Telegram message once per cycle when the projection reaches the allowance
│   ├── data_structure.py      # which of the app's own databases Settings → Data structure shows, each path resolved as its writer resolves it
│   ├── schema_routes.py       # vendored byte-for-byte; reads a SQLite file's tables and links read-only, creating nothing beside it and sending no row
│   ├── usage_log.py           # vendored byte-for-byte; the local view/tap log: `/api/usage/*` router, SQLite store and foreground-time rollup
│   ├── runtime_data.py        # vendored byte-for-byte; the runtime-data root and its `FLEET_DATA_ROOT` / `<APP>_DATA_DIR` overrides
│   └── usage_store.py         # the usage database path, resolved through `runtime_data`; creates nothing
│
├── tests/                     # pytest suite, fixtures only — no real logs or credentials; test_python_floor.py holds the 3.9 promise; e2e/ drives the dashboard in a phone-sized browser when Playwright is installed, through one shared Chromium context and a keep-alive test server so a run leaves few TIME_WAIT sockets, and names a drained port pool as its own failure (conftest.py); e2e/budget/ runs the vendored runtime request check on the main page, a visible and a hidden minute on a fake clock against `[request_budget] visible_requests_per_minute` in `.fleet.toml`; e2e/conftest.py keeps this machine's config, .env, logs and remote-access setting out of every browser module; e2e/_geometry.py is vendored byte-for-byte and measures hit targets, overlap and page overflow where test_dashboard_controls_ui.py calls it on every tab; e2e/_surface.py is vendored byte-for-byte and captures a sheet, menu or toast for the design review where a test calls `surface(page, "<surface id>")`
├── scripts/
│   ├── start.bat, start.sh    # foreground launch (Windows / macOS and Linux); start.bat resolves the repo root from its own folder
│   ├── verify-before-ship.ps1 # the local gate; stage list and order are CLAUDE.md's "Verification gate" section, kept in sync with this script's own header comment
│   ├── structure_ratchet.py, structure_layout.py, structure_band.py        # vendored byte-for-byte; see "Structure ratchet" below
│   ├── instruction_ratchet.py, instruction_frontmatter.py, instruction_repeats.py # vendored byte-for-byte; holds the instruction files to the prompt-audit rules
│   ├── doc_refs_ratchet.py    # vendored byte-for-byte; fails on dangling doc references
│   ├── dead_code_ratchet.py   # vendored byte-for-byte; fails on new unreferenced definitions
│   ├── static_ratchet.py      # vendored byte-for-byte; fails on new duplicates, unused names and bug patterns
│   ├── docs_ratchet.py        # vendored byte-for-byte; fails on a growing README or new history markers in the docs
│   ├── comment_ratchet.py     # vendored byte-for-byte; fails on new issue references in code comments
│   ├── conventions_ratchet.py, conventions_readers.py, conventions_state.py # vendored byte-for-byte; fails on new spawns without creationflags, library prints, drive paths and a bare StaticFiles
│   ├── runtime_write_ratchet.py, runtime_write_resolve.py   # vendored byte-for-byte; fails on a write target resolving under a code folder instead of the runtime-data root
│   ├── usage_track_ratchet.py, usage_track_scan.py          # vendored byte-for-byte; fails on a web control with no tracking id or an unwired usage log
│   ├── ux_surface_ratchet.py, ux_surface_map.py             # vendored byte-for-byte; fails a surface with no `data-surface` id and renders the map
│   ├── design_lint_ratchet.py                               # vendored byte-for-byte; fails a new design contract finding or an in-app vendored edit
│   ├── request_budget_ratchet.py, request_budget_scan.py    # vendored byte-for-byte; fails on new fixed-rate polls, short sleeps, undeclared server loops, default-pool use and a missing timing middleware
│   ├── install_standard_ratchet.py                          # vendored byte-for-byte; fails on a stale installer module, a migration table that does not parse or a playbook section gone
│   ├── personal_data_ratchet.py                             # vendored byte-for-byte; fails on a local path, email, handle or listed personal word in a tracked file
│   ├── box_lock_gate.ps1      # vendored byte-for-byte; the shared load lock the gate enters before running any stage
│   ├── classify_e2e.py        # vendored byte-for-byte; maps a diff to an e2e tier from `.fleet.toml` `[e2e]` rules
│   ├── gen_icons.py           # regenerates the PWA icon family under app/webapp/static/
│   ├── gen_tailscale_cert.py  # issues or renews the tailnet certificate in webapp/certificates/ through the tailscale command; the server runs it at start (a copy of the scaffold's, made to run on 3.9)
│   ├── design_review_synthetic.py # the throwaway dashboard `[design.review.synthetic]` in `.fleet.toml` boots: invented records, a temp data folder, a free loopback port, no outbound connection and no restart write
│   ├── tray_lifecycle.ps1     # detect / stop / start / verify the tray, called by `tray.bat`
│   └── tray_match.ps1         # the command-line match it uses, blind to which spelling of the fleet root a process carries
└── docs/                      # durable reference (this file; start-here.md for a first install; quick-reference.md for how it runs; install.md for a new machine and what to copy)
```

Root files: `setup.bat` (runs the vendored `src/installer.py`: venv, requirements, configs, checklist; `-MigrateFrom`, `-Replace` and `-InPlace` move an existing install), `tray.bat` (resident Windows tray, self-bootstrapping), `requirements*.txt`, `config.example.json`, `.env.example`, `.fleet.toml` (shape and vendored manifest), `.structure-ratchet-baseline.json`.

## Where new code goes

- A new route or response shape → `app/server.py`; keep it a thin wrapper over a `src/` function.
- Anything that reads logs, buckets periods, computes credits or talks to an API → `src/`. `src/` is import-free of `app/`, which the ratchet enforces, so the logic stays testable without FastAPI.
- A new front-end asset → `app/webapp/static/`; vendor third-party libraries under `static/vendor/`, never a CDN.
- A new test → `tests/`, built on fixtures.

## Structure ratchet

`scripts/structure_ratchet.py` fails the gate when a file passes 1,000 lines, a function 100 lines, a directory 40 modules, when `src/` imports `app/`, or when a root folder falls outside the declared shape. It needs Python 3.11+ (`tomllib`); the app itself still runs on 3.9+. Existing offenders are recorded in `.structure-ratchet-baseline.json` at their size and may not grow; the baseline is currently empty. Exit 3 means "not confirmed" and fails the gate like exit 1.

## Declared exceptions

`shape = "webapp-tray"` in `.fleet.toml`, with an empty `extra_roots`: every root folder is one the preset lists, so no exception is declared.
