# Start here: install and run github-copilot-usage

This page takes the dashboard from a fresh clone to a page showing your own Copilot usage, one step at a time. Each step has a command, a check that it worked, and what to do if it did not. How the app works once it runs: [quick-reference.md](quick-reference.md). Updating and moving to another PC: [install.md](install.md).

The commands are for Windows (PowerShell). Run them from the repo folder after step 2. On macOS and Linux, do steps 1 and 2 with `python3 --version` (3.9 or newer) in place of `py -3 --version`, then run `bash scripts/start.sh` in place of steps 3 and 4: it creates `.venv`, installs the requirements, starts the dashboard in that terminal, opens it in the browser and prints `dashboard at http://127.0.0.1:8377/`. In the later steps, use `curl` for the web requests.

## 1. Check the prerequisites

You need Windows 10 or 11, `git`, and Python 3.11 or newer. You also need GitHub Copilot used on this PC, in VS Code (any variant) or the Copilot CLI: its session logs are what the dashboard reads.

```powershell
git --version
py -3 --version
```

- **Check:** both print a version, and Python is 3.11 or newer.
- **If it fails:** install the missing tool from [git-scm.com](https://git-scm.com/) or [python.org](https://www.python.org/downloads/), open a new terminal and run the check again. If the PC only offers Python 3.9 or 3.10, do step 2, then run `scripts\start.bat` in place of steps 3 and 4: the dashboard runs, without the local usage log.

## 2. Clone

```powershell
git clone https://github.com/ferraroroberto/github-copilot-usage.git
cd github-copilot-usage
```

- **Check:** `git log --oneline -1` prints one commit.
- **If it fails:** read git's message. A proxy or network error means git cannot reach github.com from this PC; "already exists" means the folder is there, so use it or clone somewhere else.

## 3. Set up

```powershell
.\setup.bat
```

It creates `.venv`, installs the requirements, and creates `config.json` and `.env` from their samples. It never overwrites what is already configured.

- **Check:** the run ends with `Setup complete: every required item is ok.` and exits 0.
- **If it fails:** the **Install steps** list shows `failed` against the step, or the **Required** list marks an item `missing` or `unknown`. Fix it and run `.\setup.bat` again. A `failed` requirements step is usually a proxy that blocks the package index (pip's error is above the list). An optional feature marked `off` is not a failure.

## 4. Start the app

```powershell
.\tray.bat
```

The server runs under a tray icon. The first run also installs the two tray packages.

- **Check:** the last line is `[ok] tray running - dashboard at http://127.0.0.1:8377/` followed by the version and build.
- **If it fails:** `port 8377 is in use` means another program holds the port: set another `port` in `config.json`, use it in place of 8377 below, and run `.\tray.bat` again. For `did not come up within 10s`, run `.\.venv\Scripts\python.exe -m app` to see the error in the terminal (the tray itself writes no log), then stop it with Ctrl+C.

## 5. Confirm the build

```powershell
Invoke-RestMethod http://127.0.0.1:8377/health
git rev-parse --short HEAD
```

- **Check:** the first answers `status` `ok`, and its `git_sha` equals the second.
- **If it fails:** no answer means the server is not running, so repeat step 4. A different `git_sha` means an older process still serves: run `.\tray.bat --restart`.

## 6. Sign in to Copilot and read your usage (human)

Sign in to GitHub Copilot on this PC and send at least one chat message: in VS Code from the Copilot menu, or in the Copilot CLI with `copilot` and then `/login`. Then make the app re-read the logs, list its sources and open the page:

```powershell
Invoke-RestMethod -Method Post http://127.0.0.1:8377/api/refresh
(Invoke-RestMethod "http://127.0.0.1:8377/api/summary?period=all").sources | Format-Table ide, kind, session_files, requests
Start-Process http://127.0.0.1:8377/
```

- **Check:** at least one row has `requests` above 0, and the **Data sources** card on the page's Overview tab shows the same sources.
- **If it fails:** no row for your editor means its storage folder was not found: add it under **Settings → Extra storage roots** ([where the data comes from](../README.md#where-the-data-comes-from)). A row with session files but 0 requests holds only chats with no billing data: send a new message and run the commands again.

## 7. Set your credit allowance (human)

In VS Code's Copilot menu, read the total in **Credits X / Y used**. Put that number in place of 300:

```powershell
Invoke-RestMethod -Method Post http://127.0.0.1:8377/api/config -ContentType application/json -Body '{"monthly_credits": 300}'
```

The same setting is in the page's Settings dialog, with the day your billing cycle resets.

- **Check:** `(Invoke-RestMethod http://127.0.0.1:8377/api/config).monthly_credits` prints your number.
- **If it fails:** a `400` answer names the refused setting: send a whole number without separators.

## 8. Optional: secrets (human)

Only for the [official billing card](../README.md#optional-official-billing-card) (`GITHUB_COPILOT_BILLING_PAT`) or the [Telegram pace alert](../README.md#optional-telegram-pace-alert) (`COPILOT_USAGE_TELEGRAM_BOT_TOKEN` and `COPILOT_USAGE_TELEGRAM_CHAT_ID`). Those sections say where each value comes from. Type the values yourself, save, then restart:

```powershell
notepad .env
.\tray.bat --restart
```

- **Check:** `(Invoke-RestMethod http://127.0.0.1:8377/api/features).blocks | Format-Table id, available, reason` shows `billing_card` or `pace_alert` as available. It never prints a value.
- **If it fails:** the `reason` column names the key that is missing.

## 9. Optional: open it from your phone (human)

Needs only a password. Remote access is on by default and stays on this PC until one is set. Set it in **Settings → Security → Password** and take **Restart now**, or from a terminal:

```powershell
.\.venv\Scripts\python.exe -m src.password set
.\tray.bat --restart
```

- **Check:** `Invoke-RestMethod -SkipCertificateCheck https://127.0.0.1:8377/api/remote` shows `live` as true and a `url`; open that URL on the phone and sign in. With Tailscale on this PC the certificate is the trusted tailnet one and `state` is `tailnet`; without it `state` is `self-signed` and the phone's browser asks you to tap **Proceed** once.
- **If it fails:** the `hint` field says what is missing (no password yet, or the certificate could not be made). `remote_access: false` in the settings file keeps the server on this PC only.

## Next

- How the app works behind the screens: [quick-reference.md](quick-reference.md).
- Update, migrate, uninstall, start at log on: [install.md](install.md).

## For an agent

Work steps 1 to 5 in order and run each success check before the next step. Steps 6 to 9 are **human**: 6 (signing in to GitHub Copilot, without which there are no logs to read), 7 (the credit total only the owner can see), 8 (secrets) and 9 (phone and Tailscale account; also the owner's decision to expose the dashboard). Stop and ask the owner at each; steps 8 and 9 are done only if the owner wants them. Never invent a secret, never write a value into `.env` the owner has not given, and never delete a file to get past a failed step.
