# Quick reference: how github-copilot-usage works

The app is a local dashboard for one person's GitHub Copilot usage. It reads the session logs Copilot writes on this PC, never changes them, and shows credits, tokens and sessions in a web page. Installing it: [start-here.md](start-here.md).

## Processes

| Process | Started by | Does |
|---|---|---|
| Server under the tray | `tray.bat` (Windows) | one process: the JSON API, the web page, the tray icon and, while its feature is on, the pace-alert check every 30 minutes |
| Server in a terminal | `scripts\start.bat`, `scripts/start.sh`, or `.venv\Scripts\python.exe -m app` | the same server, without the tray icon |

There is no separate worker, database server or scheduled job. The server parses the logs inside its own process; an open page asks again every 30 seconds. It starts short-lived child processes for a few things: `git` to read its own commit and to check once at start whether the checkout is behind its remote ([Update automatically](../README.md#what-you-get)), `tailscale` while that option is on, the [health check](../README.md#what-you-get) while one runs, and `tray.bat --restart` when you restart from the page.

## Ports

| Port | Serves | Notes |
|---|---|---|
| 8377 | the page and the API on `127.0.0.1`, plain HTTP | `port` in `config.json`, or `COPILOT_USAGE_PORT` |
| 8377 | the same, over HTTPS on the Tailscale address | only with `tailnet_access` on ([phone](../README.md#open-from-your-phone-tailscale)) |
| 8377 | the same, over HTTP on the private network address | only with `lan_access` on ([local network](../README.md#open-from-your-local-network)) |

It never binds `0.0.0.0`.

## Where state lives

**Copilot's logs, which the app only reads.** `<product-dir>` is an editor's folder under `%APPDATA%` (Windows), `~/Library/Application Support` (macOS) or `~/.config` (Linux).

| Log | Location |
|---|---|
| VS Code chat sessions | `<product-dir>/User/workspaceStorage/<hash>/chatSessions/` |
| VS Code chats without a workspace | `<product-dir>/User/globalStorage/emptyWindowChatSessions/` |
| Copilot CLI | `~/.copilot/session-store.db` and `~/.copilot/session-state/` |

Discovery, extra roots and what each source records: [where the data comes from](../README.md#where-the-data-comes-from).

**What the app writes.** The data folder is outside the repo: `C:\sqlite\github-copilot-usage\` on Windows and `~/.local/share/sqlite/github-copilot-usage/` elsewhere, moved by `GITHUB_COPILOT_USAGE_DATA_DIR` or `FLEET_DATA_ROOT`.

| State | Location | Kept across an update |
|---|---|---|
| settings and session names | `config.json` in the repo folder | yes: setup only adds missing keys, after a backup |
| secrets | `.env` in the repo folder | yes, never committed |
| usage log (the dashboard's own views and taps) | `usage.sqlite3` in the data folder | yes; needs Python 3.11 or newer |
| parsed requests | `read_model.sqlite3` in the data folder | yes, and rebuilt from the logs if lost |
| last pace alert sent, last health check, Tailscale certificate | `pace-alert.json`, `health_check.json`, `tailnet.crt` and `tailnet.key` in the data folder | yes |
| last restart from the page, update setting | `restart/` in the data folder | yes |

The server writes no log file: run it in a terminal to read its messages. What moves to another PC: [install.md](install.md#what-moves-and-what-stays).

## Restart matrix

| You changed | Restart |
|---|---|
| Python under `app/` or `src/`, or a pulled update | `.\tray.bat --restart`; a terminal server: stop it and start it again |
| files under `app/webapp/static/` | the same: the version stamp on asset URLs is computed at start |
| `config.json` or `.env` by hand | the same: both are read once |
| a setting in the page, including a feature switch | nothing |
| Tailscale access or local network access | the same restart: the addresses are bound at server start |
| `requirements.txt` | `.\setup.bat`, then `.\tray.bat --restart` |
| `requirements-tray.txt` | `.\.venv\Scripts\python.exe -m pip install -r requirements-tray.txt`, then `.\tray.bat --restart` |
| Copilot wrote new logs | nothing: the page picks them up |
| docs or tests | nothing |

The tray menu's **Restart server** reopens the listeners inside the running process: it loads neither new code nor a hand-edited file. To restart and prove the new build serves, run `.\.venv\Scripts\python.exe -m src.restart_check restart --port 8377` (Windows). The running build is `git_sha` on `GET /health`; compare it with `git rev-parse --short HEAD`.

## Go deeper

- [install.md](install.md): update, migrate, uninstall.
- [layout.md](layout.md): the folders and where new code goes.
- [billing-state.md](billing-state.md): the official billing card's states.
- [ux-surface-map.md](ux-surface-map.md): every tab, sheet, dialog and state of the page.
- [README](../README.md): features, data sources and limits, token definitions, configuration keys, API and privacy.
