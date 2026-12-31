# Windows nightly job

The Windows job uses **Mistral 5 Flash** (`mistral-5-0-flash`, `reasoning_effort=high`). It sends directions, retrieved passages and recent shared evidence to Mistral's chat completions API. This consumes API allowance and can cost money if pay-as-you-go is enabled. No billing settings are changed. Never put credentials in prompts, source files or configuration JSON.

Each round assigns three direction items to three pairs of investigators and reviewers. Research runs in a 30-minute window followed by a ten-minute local sync window. The scheduler merges citations, saves branch decisions and rotates through the numbered directions. Each team gets evidence from the reading list, prior excerpts and follow-up links. It accepts model claims only with URLs from the evidence supplied to that request. Review the source text before relying on any claim.

The desktop job stops at 08:00 America/Chicago or on a STOP file. It uses the Chicago date the night began, including after midnight.

## Install

Use a Windows desktop on Pacific time and Python 3.11+ with the Python launcher. Set `MISTRAL_API_KEY` for the scheduled user or use an existing Windows Credential Manager entry for Mistral Vibe (`ai.mistral.vibe`). The environment variable takes precedence. Vibe credentials used outside Vibe count against the API allocation. Install OpenCode CLI 2.7.0 for emergency Muse access. In PowerShell from the staging checkout, run these commands.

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

### Model limits and handoff

The first Mistral request runs alone. The scheduler uses advertised request and remaining token limits to size subsequent waves, up to six simultaneous requests. Without usable headers it stays serial. HTTP 429 pauses Mistral for the larger of the server's retry interval or exponential backoff plus jitter. A monthly allowance error (HTTP 402) records the provider's UTC reset when available. The job persists holds across restarts in `quota.json` and automatically returns to Mistral once eligible.

Only `opencode/muse-ember-1.1-free` may run as emergency backup. Each dispatch requires zero published prices and an isolated OpenCode profile. During a prolonged Mistral outage, new rounds rotate two direction items with one request at a time, 12-minute spacing and a two-minute sync. If Muse is also unavailable, the job still saves source excerpts and logs the gap. Check `events.jsonl` for actual model responses, rate limits and fallback use. The configured primary model in the report is not proof of successful inference.

The optional webhook is a separate review integration. No review credentials are included.

The launcher marks completed folders `READY`. Optionally put a private HTTPS webhook in `review.url` for a separate review service. It receives only a ready event and must have its own access to the run files. Accepted delivery creates `QUEUED`; the reviewer should create `SENT` after delivering the summary. Without confirmation the launcher retries on later checks, at most hourly after acceptance. Keep private URLs, vault paths, prompts and review credentials out of version control.
