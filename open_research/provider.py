"""Only public zero-price Ember routes. Never inherit credentials or paid search."""
import asyncio
import json
import os
import re
import shutil
import tempfile
import time
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.request import Request, urlopen

from .sync import _url, parse_reply

MODEL = "opencode/muse-ember-1.1-free"
CATALOG = "https://opencode.ai/zen/v1/models"
CATALOGS = {"opencode": CATALOG, "opencode-go": CATALOG.replace("/v1/", "/go/v1/")}
GLIMMER = re.compile(r"opencode(?:-go)?/(?:muse-)?ember-1\.5-glimmer(?:-free)?")


class RateLimit(Exception):
    def __init__(self, delay=0):
        self.delay = delay
        super().__init__("OpenCode free usage limit reached")


def validate(model):
    if model != MODEL:
        raise ValueError(f"refusing model {model!r}. Only {MODEL} is allowed")


def check_prices(catalog, model=MODEL):
    """Fail closed if the model disappears, changes schema or gains a charge."""
    def free(value):
        if isinstance(value, dict):
            return bool(value) and all(map(free, value.values()))
        return type(value) in (int, float) and value == 0

    try:
        rows = [row for row in catalog["data"] if row["id"] == model.split("/")[1]]
        cost = rows[0]["cost"]
        if (len(rows) == 1 and cost["text"]["input"]["price"] == 0
                and cost["text"]["output"]["price"] == 0 and free(cost)):
            return
    except (KeyError, TypeError, IndexError):
        pass
    raise ValueError(f"cannot confirm zero pricing for {model}. Live calls disabled")


def available(catalogs):
    """Never guess a live ID. Require the exact family and a zero price in this catalog."""
    models = []
    for name, data in catalogs.items():
        for row in data.get("data", []):
            model = f"{name}/{row.get('id')}"
            if model != MODEL and not GLIMMER.fullmatch(model):
                continue
            try:
                check_prices(data, model)
            except ValueError:
                continue
            models.append(model)
    return sorted(models, key=lambda m: (m == MODEL, not m.startswith("opencode-go/")))


def discover():
    catalogs = {}
    for name, url in CATALOGS.items():
        try:
            req = Request(url, headers={"User-Agent": "Open-Research/0.2"})
            with urlopen(req, timeout=8) as response:
                catalogs[name] = json.load(response)
        except (OSError, ValueError):
            continue
    return available(catalogs)


def verify_prices():
    request = Request(CATALOG, headers={"User-Agent": "Open-Research/0.1"})
    with urlopen(request, timeout=12) as response:
        check_prices(json.load(response))


def executable():
    found = shutil.which("opencode")
    if not found:
        raise ValueError("install the OpenCode CLI or run with --mock")
    path = Path(found).absolute()
    if os.name == "nt" and path.suffix.lower() != ".exe":
        # Launch the actual executable, never interpolate a prompt into cmd.exe.
        path = path.parent / "node_modules" / "@opencode" / "cli" / "bin" / "opencode.exe"
        if not path.is_file():
            raise ValueError("put opencode.exe on PATH or install @opencode/cli")
    return str(path)


def environment(home, model=MODEL):
    if model != MODEL and not GLIMMER.fullmatch(model):
        raise ValueError("Unsupported model")
    keep = {"PATH", "SYSTEMROOT", "WINDIR", "PATHEXT", "COMSPEC", "LANG", "LC_ALL",
            "SSL_CERT_FILE", "SSL_CERT_DIR"}
    env = {k: v for k, v in os.environ.items() if k.upper() in keep}
    for name in ("HOME", "USERPROFILE", "TEMP", "TMP", "TMPDIR"):
        env[name] = str(home)
    for name in ("APPDATA", "LOCALAPPDATA", "XDG_CONFIG_HOME", "XDG_DATA_HOME",
                 "XDG_CACHE_HOME", "XDG_STATE_HOME"):
        env[name] = str(home / name.lower())
    for name in ("AUTOUPDATE", "PROJECT_CONFIG", "CLAUDE_CODE", "EXTERNAL_SKILLS",
                 "DEFAULT_PLUGINS"):
        env["OPENCODE_DISABLE_" + name] = "1"
    env["OPENCODE_CONFIG_CONTENT"] = json.dumps({
        "model": model, "small_model": model, "enabled_providers": [model.split("/")[0]],
        "websearch": False, "share": "disabled", "update": "disable",
        "permissions": [
            {"action": "*", "resource": "*", "effect": "deny"},
            {"action": "webfetch", "resource": "https://*", "effect": "allow"},
        ],
    })
    return env


def failure(agent, reason):
    return {"agent": agent, "findings": [], "questions": [], "next": "", "error": reason}


def retry_delay(error):
    if not isinstance(error, dict):
        return 0
    ms = error.get("retryAfterMs")
    delay = ms / 1000 if type(ms) in (int, float) else 0
    headers = (error.get("response") or {}).get("headers") or {}
    if isinstance(headers, dict):
        for key, value in headers.items():
            if key.lower() == "retry-after":
                try:
                    seconds = (int(value) if str(value).isdigit()
                               else parsedate_to_datetime(value).timestamp() - time.time())
                    delay = max(delay, seconds)
                except (TypeError, ValueError, OverflowError):
                    pass
    return delay


def decode(output, agent):
    """Keep claims only when OpenCode logged a successful fetch of the cited page."""
    pages, chunks = set(), []
    for line in output.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            if re.search(r"\b429\b|rate.limit|free usage limit|too many requests", line, re.I):
                raise RateLimit()
            continue
        if not isinstance(event, dict):
            continue
        if event.get("type") == "error":
            error = event.get("error") or {}
            if re.search(r"\b429\b|rate.limit|free.limit|free usage limit|too many requests",
                         str(error), re.I):
                raise RateLimit(retry_delay(error))
            return failure(agent, "OpenCode provider error")
        part = event.get("part") or {}
        if event.get("type") == "text":
            chunks.append(part.get("text", ""))
        if part.get("tool") == "webfetch":
            state = part.get("state", {})
            if state.get("status") == "completed":
                pages.add(_url(state.get("input", {}).get("url")))
    reply = parse_reply("\n".join(chunks), agent)
    for item in reply["findings"]:
        item["urls"] = [url for url in item["urls"] if url in pages]
    reply["findings"] = [item for item in reply["findings"] if item["urls"]]
    if not reply["findings"] and not reply["error"]:
        reply["error"] = "No finding backed by a successful webfetch"
    return reply


async def ask(agent, message, model=MODEL):
    if model != MODEL and model not in await asyncio.to_thread(discover):
        raise ValueError("Glimmer is unavailable at zero cost")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as directory:
        home = Path(directory)
        process = await asyncio.create_subprocess_exec(
            executable(), "run", "--standalone", "--format", "json", "--title",
            "Research", "--model", model, cwd=home, env=environment(home, model),
            creationflags=0x08000000 if os.name == "nt" else 0,
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        try:
            output, _ = await process.communicate(message.encode("utf-8"))
        finally:
            if process.returncode is None:
                try:
                    process.kill()
                except ProcessLookupError:
                    pass
                await process.wait()
        return decode(output.decode("utf-8", "replace"), agent)
