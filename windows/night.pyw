"""Windows entry point. Deploy alongside awake.py and the open_research package."""
import asyncio
import os
import time
from pathlib import Path
from urllib.request import Request, urlopen

from awake import awake
from open_research import nightly as n
from open_research.__main__ import lock
from open_research.report import _write

HOME = Path(__file__).resolve().parent
CONFIG = n.read_json(HOME / "desktop.json", {})
ROOT = Path(CONFIG.get("output", HOME / "runs"))
os.environ["PATH"] += os.pathsep + str(Path(os.environ["APPDATA"]) / "npm")


def deliver(folder):
    hook = HOME / "review.url"
    if not hook.exists() or (folder / "SENT").exists():
        return
    sent = folder / "QUEUED"
    if sent.exists() and time.time() - sent.stat().st_mtime < 3600:
        return
    try:
        url = hook.read_text(encoding="utf-8").strip()
        if not url.startswith("https://"):
            raise ValueError("expected HTTPS webhook")
        request = Request(url, data=b'{"event":"ready"}', headers={"Content-Type": "application/json"})
        with urlopen(request, timeout=15) as response:
            if 200 <= response.status < 300:
                sent.touch()
                n.log(folder, "review_queued", status=response.status)
    except Exception as exc:
        # Never log the bearer URL, including in errors.
        n.log(folder, "review_failed", reason=type(exc).__name__)


def direction(folder):
    for path in (folder / "direction.md", HOME / "directions/current.md",
                 HOME / "directions/previous.md"):
        if path.exists() and (prompt := path.read_text(encoding="utf-8-sig").strip()):
            _write(HOME / "directions/previous.md", prompt + "\n")
            return prompt
    raise ValueError("Missing direction")


def execute(folder, end):
    folder.mkdir(parents=True, exist_ok=True)
    if (folder / "READY").exists():
        deliver(folder)
        return
    with lock(folder):
        prompt = direction(folder)
        sources = n.read_json(HOME / "directions/sources.json", {})
        urls = sources.get("urls", []) if sources.get("direction") == prompt else []
        _write(HOME / "active.txt", str(folder) + "\n")
        with awake():
            n.log(folder, "keep_awake_acquired")
            asyncio.run(n.run(folder, end, prompt, urls, HOME / "quota.json",
                              spacing=CONFIG.get("spacing", 720)))
        n.log(folder, "keep_awake_released")
        (folder / "READY").touch()
        deliver(folder)


def main():
    ROOT.mkdir(parents=True, exist_ok=True)
    with lock(HOME):
        # Recover a crash or an extended sleep across the cutoff, even at logon.
        for state_path in sorted(ROOT.glob("????-??-??-raw/state.json")):
            folder = state_path.parent
            if (folder / "READY").exists():
                deliver(folder)
            elif (state := n.read_json(state_path, {})).get("until", 0) <= time.time():
                execute(folder, state["until"])
        interval = n.window()
        if interval:
            day, end = interval
            execute(ROOT / (day + "-raw"), end)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        n.log(HOME, "launcher_error", error=type(exc).__name__, code=getattr(exc, "winerror", None))
        raise
