"""Open Research CLI."""
import argparse
import asyncio
import json
import os
import sys
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path

from . import runner


def stop_time(value, now=None):
    if not isinstance(value, str):
        raise ValueError("until must be a local time like 07:30")
    now = now or datetime.now()
    at = datetime.strptime(value, "%H:%M").time()
    target = datetime.combine(now.date(), at)
    if target <= now:
        target += timedelta(days=1)
    return target.timestamp()


@contextmanager
def lock(folder):
    """OS file locks release even after a crash."""
    with (folder / ".lock").open("a+b") as handle:
        handle.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise ValueError(f"cannot lock {folder}. Is another run active?") from exc
        yield


def main(argv=None):
    parser = argparse.ArgumentParser(description="Run six free research agents overnight.",
                                     argument_default=argparse.SUPPRESS)
    parser.add_argument("prompt", nargs="?", help="the question to investigate")
    parser.add_argument("--config", type=Path, help="JSON settings")
    parser.add_argument("--output", help="new run directory")
    parser.add_argument("--rounds", type=int, help="maximum rounds (default 12 without --until)")
    parser.add_argument("--until", help="stop at next local HH:MM")
    parser.add_argument("--research", type=float, help="research seconds per round (1800)")
    parser.add_argument("--sync", type=float, help="sync seconds per round (600)")
    parser.add_argument("--model", help="must match the free allowlist")
    parser.add_argument("--mock", action="store_true", help="simulate offline")
    parser.add_argument("--resume", type=Path, help="resume a run directory with original settings")
    flags = vars(parser.parse_args(argv))
    resume = flags.pop("resume", None)
    if resume:
        if flags:
            raise ValueError("--resume takes only the original run directory")
        folder = resume
        if not (folder / "state.json").is_file():
            raise ValueError(f"no checkpoint in {folder}")
    else:
        config = flags.pop("config", None)
        values = json.loads(config.read_text(encoding="utf-8-sig")) if config else {}
        if not isinstance(values, dict) or values.keys() - {
            "model", "prompt", "output", "research", "sync", "until", "rounds", "mock"
        }:
            raise ValueError("expected a JSON object with only documented settings")
        values.update(flags)
        if "until" in values:
            values["until"] = stop_time(values["until"])
        folder = Path(values.pop("output", datetime.now().strftime("runs/%Y%m%d-%H%M%S")))
        state = runner.new_run(values.pop("prompt", None), **values)
        try:
            folder.mkdir(parents=True)
        except FileExistsError as exc:
            raise ValueError(f"{folder} already exists. Use --resume or choose a new folder") from exc

    with lock(folder):
        if resume:
            state = json.loads((folder / "state.json").read_text(encoding="utf-8"))
        else:
            runner.save(state, folder)
        print(f"Run directory: {folder.resolve()}", flush=True)
        asyncio.run(runner.run(state, folder))
        print(f"{len(state['findings'])} findings. Report: {folder / 'morning-report.md'}")
        if not state["findings"]:
            print("No sourced findings. See Gaps and errors in the report.", file=sys.stderr)


def entry():
    try:
        main()
    except KeyboardInterrupt:
        sys.exit("Stopped. Use --resume with the printed run directory.")
    except (ValueError, OSError, KeyError, TypeError) as exc:
        sys.exit(f"open-research: {exc}")


if __name__ == "__main__":
    entry()
