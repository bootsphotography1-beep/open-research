# Windows nightly job

This mode uses two researchers and a single inference slot. Each round takes two successive direction items from a numbered Markdown list. Researchers share a cited log. Local sync deduplicates findings and saves each item's follow-up for its next turn. The desktop job stops at 08:00 America/Chicago or on a STOP file. It uses the Chicago date the night began, including after midnight.

## Install

Use a Windows desktop on Pacific time, Python 3.11+ with the Python launcher, and OpenCode CLI 2.7.0. In PowerShell from the staging checkout, run these commands after installing OpenCode.

```powershell
$root = "$env:LOCALAPPDATA\OpenResearch"
New-Item -ItemType Directory -Force "$root\open_research","$root\directions" | Out-Null
py -3 -m venv "$root\venv"
& "$root\venv\Scripts\python.exe" -m pip install tzdata
Copy-Item open_research\*.py "$root\open_research"
Copy-Item windows\awake.py,windows\night.pyw,windows\install.ps1 $root
Set-Content -Encoding UTF8 "$root\directions\current.md" '1. Compare two approaches to accessible navigation.'
& "$root\install.ps1" -CheckMinutes 5 -PythonwPath "$root\venv\Scripts\pythonw.exe"
Start-ScheduledTask -TaskName 'Open Research Nightly'
```

The registered task starts at 21:00 Pacific and checks every five minutes for 11 hours, including a recovery margin for daylight saving and delivery retries. It also checks at sign-in. The Python launcher gates research on 23:00–08:00 Chicago. It acquires a temporary Windows system-awake request, allows the display to sleep and releases the request on stop. Waking a sleeping machine depends on hardware and existing wake-timer policy. No power plan is changed. After reboot the interactive task resumes at sign-in. Only one instance runs.

### Stop early

Run this one line in PowerShell as the signed-in user.

```powershell
New-Item -ItemType File -Force -Path (Join-Path (Get-Content "$env:LOCALAPPDATA\OpenResearch\active.txt") STOP)
```

The STOP file stays in this night's folder. The next night gets a new one. A running model process is cancelled and the report is finalized. In-progress HTTP reads may take a few seconds to close. To disable future starts use `Disable-ScheduledTask -TaskName 'Open Research Nightly'`.

### Settings and output

Settings and data live under `%LOCALAPPDATA%\OpenResearch`, outside the checkout. Edit `directions\current.md` before the next night. An unchanged, blank or missing file reuses the previous direction. An interrupted run keeps its own snapshot. Optional `desktop.json` properties are `output` (absolute path, default `runs` under the install folder) and `spacing` (seconds, default 720). Each run creates `YYYY-MM-DD-raw` with a checkpoint, event log, citations, round notes, direction and report. `active.txt` points at the latest folder.

Optional `directions\sources.json` can provide a trusted HTTPS reading list. Use an object with `direction` equal to the trimmed Markdown prompt and `urls` containing one array of public URLs per numbered item in order. Only supply sources you trust. Each turn reads up to four previously unvisited pages until two yield passages, including during model cooldowns. Excerpts are labeled and cited using the final page URL. Treat them as source material requiring review. Pages with no usable static text can yield nothing.

### Free usage and handoff

Each turn checks both official OpenCode catalogs. Only an Ember 1.5 Glimmer ID matching the allowed family with zero published charges may precede `opencode/muse-ember-1.1-free`. Missing, nonzero or unrecognized prices exclude the route. The free Muse ID is on the OpenCode free provider. The priced Go Muse alias is excluded. A Glimmer failure or throttle permits immediate fallback to free Muse if eligible. Per-model cooldowns persist in `quota.json`. Backoff starts at two minutes and doubles to two hours, with 1–30 seconds of jitter and any longer server interval respected.

The initial live probe returned a 4,298-second wait and no requests-per-minute figure. The conservative 12-minute spacing divides that observed wait into six slots, rounded up to a full minute. Each pair has a two-minute local sync window. A request can involve several model turns. The cooldown always wins over the nominal spacing.

The launcher marks completed folders `READY`. Optionally put a private HTTPS webhook in `review.url` for a separate review service. It receives only a ready event and must have its own access to the run files. Accepted delivery creates `QUEUED`; the reviewer should create `SENT` after delivering the summary. Without confirmation the launcher retries on later checks, at most hourly after acceptance. Keep private URLs, vault paths, prompts and review credentials out of version control.
