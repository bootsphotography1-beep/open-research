# Open Research

Give OpenCode a question before bed. Wake up to a Markdown report with sources, open questions and the paths each researcher explored.

The [Windows nightly job](windows/README.md) defaults to Mistral 5 Flash with high reasoning. It uses the Mistral API allowance and may incur charges if billing is enabled. Three pairs investigate and review sources, with free Muse as the emergency fallback. The standalone CLI below retains its six-agent, free-only OpenCode schedule. For either mode, creating an empty file named `STOP` inside the current run directory ends research early and writes the report.

## Quickstart

Use Python 3.11+ on Windows, macOS or Linux. The Python code needs only the standard library. Replace `python` with `python3` or `py -3` if needed.

```sh
git clone --branch staging https://github.com/bootsphotography1-beep/open-research.git
cd open-research
python -m open_research "What makes a city cooler during heat waves?" --mock --research 5 --sync 2 --rounds 2 --output runs/demo
```

Open `runs/demo/morning-report.md`. Mock mode works offline and uses fictional data. Each run needs a new directory. To install the optional `open-research` command in a virtual environment, run `python -m pip install .`.

### Run overnight

Install the [OpenCode CLI](https://opencode.ai/docs/). With Node and npm, use `npm install -g @opencode/cli`. The CLI adapter targets OpenCode v2.6.6. On Windows it uses the native executable from that npm package or an `opencode.exe` on PATH.

```sh
opencode --version
opencode models
python -m open_research "What makes a city cooler during heat waves? Compare published field measurements." --until 07:30 --output runs/heat
```

Look for `opencode/muse-ember-1.1-free` in the model list. No login, payment method or API key is needed by this tool. Availability varies by region and quota. Include public HTTPS source URLs in the prompt to give agents a starting point. Never submit secrets or sensitive research. OpenCode and the model provider receive prompts, retrieved material and prior findings. Read the [provider terms and privacy details](https://opencode.ai/docs/zen/) before running.

Leave the terminal open and keep the computer awake to work continuously. Closing the lid may suspend the run. After Ctrl+C or a reboot, resume with the **same** directory.

```sh
python -m open_research --resume runs/heat
```

The scheduler saves each returned result and phase change using atomic file replacement. It checks wall time when the machine wakes, skips expired work and preserves the original stop time. An in-flight request may repeat after a crash. Resume also regenerates reports from a finished checkpoint without calling the model. Only one process can own a run directory at once.

### Schedule and configuration

Use `python -m open_research --config research.example.json` or copy [the example](research.example.json) and edit it. CLI values override matching JSON keys.

| Option | JSON key | Meaning |
| --- | --- | --- |
| Positional question | `prompt` | Starting question, required for a new run |
| `--research` | `research` | Research seconds per round, default 1800 |
| `--sync` | `sync` | Sync seconds per round, default 600 |
| `--rounds` | `rounds` | Positive round cap, default 12 if no stop time is set |
| `--until` | `until` | Next local HH:MM on a 24-hour clock. With both limits, the first wins |
| `--output` | `output` | New directory, default `runs/YYYYMMDD-HHMMSS` |
| `--mock` | `mock` | Offline simulation, default false |
| `--model` | `model` | Only the exact free ID below is accepted |

## How it works

1. Three teams of two explore primary evidence, field examples and counterexamples. Each pairs an investigator with an independent fact checker. The first live worker checks availability before the other five start. Research passes are spaced five minutes apart, with a five-minute request ceiling and a hard phase deadline.
2. During sync, agents receive recent findings from all teams and open questions. They check another team's evidence and propose follow-ups. A local merge combines matching claims, unions sources and preserves agent and round provenance. It normalizes case, whitespace and terminal punctuation. Paraphrases can remain separate. If there is no evidence, the coordinator skips the review calls.
3. Each team follows a distinct proposal backed by a sourced reply, falling back to open questions or verification work. Every request includes the original question. The sync window ends on schedule even when review finishes early. A stop time can end a partial round.

Every model claim requires a URL recorded by a successful OpenCode webfetch in that turn. Nightly reading-list excerpts are collected separately and labeled. A fetch record does not establish that the page supports the claim. Check the links before relying on the report. Use a restricted network environment if private services are reachable from your machine. Tool permissions do not provide network isolation.

| Run file | Contents |
| --- | --- |
| `morning-report.md` | Findings ranked by agent and source counts, linked branch tree, open questions, gaps and source index |
| `rounds/round-001.md` and later | Directions, agent passes, errors and next steps |
| `findings.jsonl` | Deduplicated shared evidence, one JSON object per line |
| `state.json` | Local checkpoint including prompt, responses, timing and retry state |

## Standalone CLI free-only model policy

On December 29, 2026, OpenCode's CLI and [Go catalog](https://opencode.ai/zen/go/v1/models) did not list Ember 1.5 Glimmer. The Go entry `opencode-go/muse-ember-1.1` has nonzero prices. The active free fallback is **`opencode/muse-ember-1.1-free`** in the [OpenCode catalog](https://opencode.ai/zen/v1/models). [OpenCode's pricing page](https://opencode.ai/docs/zen/) describes it as free for a limited time. This uses OpenCode's free provider, outside the paid Go subscription.

- Startup and resume reject all other IDs, including Go aliases. Live requests check published input, output and cache pricing before the first pass and at most five minutes apart while dispatching. Missing or changed pricing blocks inference. A temporary catalog outage pauses dispatch.
- Each worker runs a standalone CLI in a temporary profile without inherited provider credentials. The main and small model are pinned, sharing is disabled and the permission list denies other tools, including shell, file edits and subagents. [Metered web search](https://opencode.ai/docs/console/websearch/) is disabled. Agents use direct page retrieval, so coverage depends on the links they can find.
- HTTP 429 pauses the run's entire group of agents. The coordinator honors OpenCode's retry interval with exponential backoff from 10 seconds to 15 minutes, waiting longer when requested. The cooldown survives resume. Stop times and round caps still apply. With exhausted quota the report can contain only gaps. Never switch to a paid alias to resolve a limit.

## Development

Run `python -m unittest discover -s tests -v` from the checkout. Tests use temporary directories and require no network. The implementation is on `staging` pending promotion to `main`.

[MIT license](LICENSE)
