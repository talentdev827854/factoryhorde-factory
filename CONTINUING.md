# Restoring this repository and making it a top FactoryHorde miner

This guide is for whoever picks the project up next, whether that is you, another developer or a coding
agent. Part 1 gets a working checkout on a new machine. Part 2 is the plan for turning it into the
highest-scoring factory on subnet 12, mechanism 1.

Read [README.md](README.md) first for the design, and [docs/RESEARCH.md](docs/RESEARCH.md) for what
FactoryHorde actually runs and every assumption this code makes.

## Where things stand (2026-12-15)

| Area | State |
| --- | --- |
| Pipeline: analyst → architect → developer → test engineer → debugger → reviewer | Written |
| Model-free verifier, early publishing, time and token budgets | Written |
| Test suite | 35 passed, 2 skipped (Chromium did not start under WSL, so the browser-driven website checks never ran there) |
| Run against a real model | Once per fixture through `devtools/bridge.py` with Claude agents answering by hand: todo 7/7, samplelib 4/4, both websites delivered but not graded (no browser). See the README's Status table. **Never** with the production model through the proxy |
| Visual review of websites (screenshots to the model) | Written, covered by a scripted test only; no real screenshot has been reviewed |
| Docker image | Built in CI and run with the executor's flags on replayed model answers, never with a live model |
| Judged by FactoryHorde's judge | **Never** |
| Committed on chain | **No** |

Treat every quality claim in this repository as untested until Part 2, step 1 is done.

---

# Part 1: Restoring the repository

## 1.1 What you need

| Tool | Why | Version |
| --- | --- | --- |
| Linux or WSL 2 with Ubuntu 22.04/24.04 | The factory runs in a Linux container; tests use `/bin/sh` and process groups | |
| git | Clone and commit | any |
| [uv](https://docs.astral.sh/uv/) | Python environment and lockfile | 0.5 or newer |
| Python | The project | 3.11 or newer (uv can install it: `uv python install 3.12`) |
| Docker with buildx | Build and run the image the validator runs | 24 or newer |
| Node.js 24 | Optional locally; the JavaScript syntax test skips without it | 24 |
| A model key | Real runs: an OpenRouter key (as production uses) or an Anthropic API key | |

Windows works only through WSL. Run every command below inside the Linux shell.

## 1.2 Clone and test

```sh
git clone https://github.com/talentdev827854/factoryhorde-factory.git
cd factoryhorde-factory
sh devtools/check.sh
```

`devtools/check.sh` refreshes `uv.lock` and the two hashed lock exports the image installs from
(`requirements.lock`, `requirements-browser.lock`). It then installs the environment and runs pytest.
Expect `32 passed, 2 skipped`, or `34 passed` once Chromium works:

```sh
uv sync --extra browser
uv run playwright install --with-deps --only-shell chromium   # --with-deps needs sudo for system libraries
PYTHONPATH=src uv run --no-sync pytest -rs
```

If `git status` shows changed lock files after `check.sh`, a dependency moved. Commit them together.

### Problems seen on the original machine (WSL on Windows Server)

| Symptom | Cause | Fix |
| --- | --- | --- |
| `uv sync` fails with `Cannot allocate memory (os error 12)` while copying files | The project sits on the Windows drive (`/mnt/c`) and uv copies in parallel | `export UV_PROJECT_ENVIRONMENT=$HOME/.venvs/fhfactory UV_LINK_MODE=hardlink UV_CONCURRENT_INSTALLS=1 UV_CONCURRENT_DOWNLOADS=1`, or clone into the Linux home directory instead of `/mnt/c` |
| `node: Exec format error` | WSL picks up the Windows `node.exe` | Install Linux Node.js 24, or put Playwright's bundled node first: `PATH=$(dirname $(find ~/.venvs -path '*playwright/driver/node' -type f \| head -1)):$PATH` |
| Website tests skipped: "Chromium is not installed" | Chromium's system libraries are missing | `uv run playwright install --with-deps --only-shell chromium` with sudo |
| `uv` not found inside `wsl -e ...` | Non-login shells do not load `~/.local/bin` | Use `wsl -e bash -lc '...'` |

## 1.3 Get the upstream sources beside it

You will keep reading FactoryHorde's code, because its judge and executor define what scores:

```sh
cd ..
git clone https://github.com/backend-developers-ltd/factory-horde.git
```

Files you will need often:

| Path in `factory-horde` | Why |
| --- | --- |
| `spec/file-protocol.md` | The factory-v1 contract, sandbox flags, output limits, scoring and weights |
| `judge/README.md`, `judge/judge.py`, `judge/skills/*.md` | How projects are graded, and the judge's own instructions per project type |
| `judge/visual/visual-v1.json` | The exact visual rubric for websites |
| `executor/executor.py` (`prepare()`) | The exact `docker create` flags your container runs with |
| `localnet/README.md`, `localnet/fixtures/behavioral/` | A local chain with validator, executor and judge, and the controls |
| `runner/README.md` | Running a factory image locally, exactly as a customer build runs it |
| `production/*.env.example` | Production's limits: 30 min generation, 2 GB memory, 512 PIDs, 1 GB `/tmp` |

Watch this repository. When `judge/`, `executor/` or `spec/` change, scoring can change too.

## 1.4 Model credentials for real runs

Production's inference proxy forwards `/v1/messages` to OpenRouter's Anthropic-compatible endpoint with the
validator's OpenRouter key. To get the same behavior locally, choose one of the following.

**A. OpenRouter directly, the closest to production:**

```sh
export ANTHROPIC_BASE_URL=https://openrouter.ai/api
export CLAUDE_CODE_OAUTH_TOKEN=sk-or-...        # sent as "Authorization: Bearer", as the proxy does
```

**B. The Anthropic API:**

```sh
export ANTHROPIC_API_KEY=sk-ant-...
```

**C. FactoryHorde's own runner, with a real proxy and the executor's Docker flags** (section 1.6).

Never put a key in a file inside this repository. `.env` is in `.gitignore`, but the safest place is your
shell or a secrets manager.

**First thing to check with option A:** which model names OpenRouter accepts on this endpoint. The
factory asks for `claude-opus-5-5`, then `claude-sonnet-5-5`. OpenRouter may want different names, for
example with an `anthropic/` prefix. Check with:

```sh
curl -s https://openrouter.ai/api/v1/models | python3 -c "import json,sys; [print(m['id']) for m in json.load(sys.stdin)['data'] if 'claude' in m['id']]"
```

Then set the names that work, for example `FACTORY_MODEL=anthropic/claude-opus-...` and
`FACTORY_MODEL_FALLBACKS=...`, and bake them into the `Dockerfile` with `ENV` lines. The executor passes
no settings, so whatever the image contains is what runs in a round.

## 1.4a Testing without a model key

`devtools/bridge.py` is a stand-in for the proxy that hands every model request to an operator, who can
be a person or a coding agent such as Claude Code:

```sh
python devtools/bridge.py serve /tmp/bridge --port 8770 &
ANTHROPIC_BASE_URL=http://127.0.0.1:8770 CLAUDE_CODE_OAUTH_TOKEN=bridge FACTORY_STREAM=0 \
  FACTORY_TOTAL_SECONDS=14400 FACTORY_REQUEST_TIMEOUT=3000 FACTORY_SDK_MAX_RETRIES=0 \
  uv run python devtools/run_fixture.py todo &
python devtools/bridge.py next /tmp/bridge     # shows the waiting request
# write /tmp/bridge/reply.json, then:
python devtools/bridge.py reply /tmp/bridge
```

Have the operator answer strictly as the model the system prompt addresses, seeing the project only
through tool results. This finds workflow and prompt defects and gives acceptance scores. It does not
measure the production model, real token counts or time, so it does not replace section 1.5.

## 1.5 First real run

Each run costs money. One fixture first:

```sh
uv run python devtools/run_fixture.py todo
```

Output goes to `runs/todo/`:

- `factory.log`: every agent step, model call failure, published checkpoint, and the final
  `factory_report` line with tokens, cost and time per role
- `output/`: the project as the validator would collect it
- `work/report.json`: the same report as a file
- `work/qa/run_checks.py`: the test engineer's checks

The script grades `output/` with `devtools/acceptance.py` and prints one row with the acceptance score,
seconds, model calls, tokens and estimated cost. Then run all four fixtures:

```sh
uv run python devtools/run_fixture.py --all
```

Keep `runs/summary.json` from every version you release, and compare against it.

## 1.6 Build and run the image

```sh
docker build --provenance=false --platform linux/amd64 -t factoryhorde-factory:dev .
```

Run it through FactoryHorde's runner. This starts a proxy holding your OpenRouter key and gives the
container the executor's flags (read-only root, no capabilities, proxy-only network):

```sh
cd ../factory-horde
export OPENROUTER_API_KEY=sk-or-...
RUNNER_IMAGE=factoryhorde-factory:dev python3 -m runner          # needs Python 3.14 and Docker
# second terminal:
build=$(python3 -c 'import uuid; print(uuid.uuid4())')
jq -Rs '{specification: .}' some-specification.md | curl -s -X PUT "localhost:8080/builds/$build" -d @-
curl -s "localhost:8080/builds/$build"                           # until "completed"; shows progress lines
curl -s -o project.zip "localhost:8080/builds/$build/artifact"
```

Or run the image on the fixtures with the executor's flags and production's limits:

```sh
uv run python devtools/run_fixture.py --all --image factoryhorde-factory:dev --network <network-with-a-proxy>
```

With `--network bridge` and `ANTHROPIC_BASE_URL` pointing straight at OpenRouter, this tests everything
except network isolation.

## 1.7 Publish and commit on chain

This is covered in the README sections [Build and publish to GHCR](README.md#build-and-publish-to-ghcr)
and [Submit to FactoryHorde](README.md#submit-to-factoryhorde). In short:

1. Push to `main`. `.github/workflows/publish.yml` runs the tests, builds `linux/amd64` and pushes
   `ghcr.io/talentdev827854/factoryhorde-factory:sha-<commit>`. The run summary shows the
   `@sha256:` reference.
2. On GitHub, open Packages, then `factoryhorde-factory`, then Package settings, and set visibility to
   **Public**. This is needed once. A private image cannot be pulled, so the round is lost.
3. Check that an anonymous pull works: `docker logout ghcr.io; docker pull ghcr.io/talentdev827854/factoryhorde-factory@sha256:...`
4. On the miner server, set `FACTORY_IMAGE=` to that reference and run `docker compose run --rm submit`.
   Cron keeps it in place every 5 minutes.

Before the first commitment, the ComputeHorde miner on the same hotkey must run a release with 512-byte
commitments (ComputeHorde PR 880 or newer), and the submitter keeps `COMMITMENT_MAX_BYTES=200`. Older
ComputeHorde releases erase the `<F:…>` envelope.

---

# Part 2: Becoming the top miner

## 2.1 How winning works

These rules come from FactoryHorde's code (`spec/file-protocol.md`, `validator/src/validator/weighing.py`):

- **Every miner gets every task in a round.** The round score is the mean of the task scores.
- **A task score** is the judge's weighted mean of requirement verdicts: met = 1, partial = 0.5,
  unmet = 0. Websites with the `visual-v1` check get four more categories: render, layout, finish and imagery.
- **A miner without an accepted score on every task is excluded from the round.** Causes include no
  output, a crash, a stop past the deadline, a project the judge cannot run, or a pull failure.
- **The best miner gets 90% of the weight.** All other eligible miners share 10%. Ties are broken
  deterministically by a hash.
- **Only the newest completed round counts.**
- **Mechanism 1 receives emission only after the subnet owner changes the split.** Check the current
  split before spending heavily.

Two things follow from this. **Reliability comes first:** one failed task costs a whole round, and a
round is all or nothing. **After that, only first place matters:** second place earns roughly what tenth
place earns. Improvements should target the tasks and categories where you lose points to the leader.

## 2.2 Phase 0: real numbers (do this first)

1. Section 1.4: confirm the model names through OpenRouter and bake them into the image.
2. Section 1.5: run all four fixtures twice. Record score, time, tokens and cost.
3. Read every `factory.log` end to end. Look for:
   - agents that hit `max_steps` or the time share (`agent_step` count, `stage_done` with `stopped`)
   - `llm_field_dropped`, meaning the proxy rejects `output_config` or `cache_control`
   - `llm_model_rejected`, meaning a model name is wrong
   - repair rounds that do not reduce defects
   - total time. It must stay well under 23 minutes on the slowest fixture, because real tasks are bigger.
4. Fix whatever breaks first. Prompts written without ever seeing a real run will need changes.

## 2.3 Phase 1: never fail a task

Every item below protects against a round exclusion. Test each one in the image (section 1.6), not from source.

| Risk | How to test | Where to fix |
| --- | --- | --- |
| Out of time at 30 minutes | Use a large specification, `FACTORY_TOTAL_SECONDS` default, and the production limits (1 CPU, 2 GB) | `config.py` defaults, `pipeline.TIME_SHARE` |
| `/tmp` is mounted `noexec` | `docker run ... --tmpfs /tmp:rw,nosuid,nodev,noexec,size=1g` | `tools.run` already goes through `/bin/sh`; check Playwright's Chromium and `npm` |
| `/tmp` only 64 MB (executor default if an operator does not set it) | `--tmpfs /tmp:size=64m` | Skip Chromium checks when free space is low, as `verify` does with other missing tools |
| Proxy outage or 5xx storm | Stop the proxy mid-run | `llm.LLM.complete` retries, then publishes what it has |
| SIGTERM at the deadline | `docker stop -t 60` during the debugger stage | `cli._stop`; check `/output` holds whole files |
| A project the judge cannot run (undeclared dependency, missing entry point) | Run the judge (section 2.4) | `agents.JUDGING` rules and `verify._check_python` |
| Image cannot be pulled | Anonymous `docker pull` of the committed digest | Package visibility; digest pinned |

Run FactoryHorde's localnet acceptance with your image as one of the miners (`factory-horde/localnet/README.md`,
"Packaged candidate acceptance"). It runs the real validator, executor and judge on a local chain. This is
the most faithful test you can run before going live.

## 2.4 Phase 2: score with the real judge, not with your own checks

`devtools/acceptance.py` only covers the four public fixtures, and real tasks will be new. The judge is
the ground truth. You can use it in two ways:

1. **localnet** (above): the full pipeline, with scores in the round records.
2. **The facilitator's public subnet dashboard.** Once you are live, scores of every miner per round are
   reported there (`SCORE_REPORT_URL` in `production/validator.env.example`). Compare yourself with the leader
   on each task.

For each lost point, read the judge's evidence: `evaluation/step-N.decision.json`, `step-N.observation.json`,
`assessment.json` and `review.json` in the round folder. They show which command the judge ran and why it
gave `partial` or `unmet`. Turn every recurring reason into either a rule in `agents.JUDGING` or a check
in `verify.py`.

## 2.5 Phase 3: raise quality where points are lost

### Functional requirements (every task)

- **Exact strings.** The judge checks labels, headings, messages and output formats literally. The
  analyst already copies requirements word for word; add a verifier check that greps the project for
  every quoted string in the specification.
- **Error paths count like the main path.** The fixtures grade "empty input adds nothing" and "Enter a
  number" as separate requirements. Make the tester write at least one negative check per requirement.
- **Persistence is checked with a fresh read** (reload the page, run the CLI again). The tester's
  instructions say this; confirm in the logs that its `run_checks.py` actually does it.
- **Documentation requirements** ("README describes installation and usage") are judged by reading the
  file. The judge cites the command that read it. Keep READMEs short, accurate and complete.

### Websites with `visual-v1` (likely the largest gap)

The four visual categories can weigh as much as all functional requirements together. The rubric is fixed
in `judge/visual/visual-v1.json`:

- **render**, measured by an audit:
  - R1: no failed requests
  - R2: no horizontal overflow at 1280, 768 or 390 pixels
  - R3: no overlapping text
  - R4: at most 20% of characters smaller than 12px
  - R5: no axe-core contrast failures on 3 or more elements

  `browser_check.py` covers R1, R2 and R4. **Add R3 and R5:** ship axe-core in the image (the judge
  pins axe-core 4.14.1) and compute line-box overlaps the way `judge/site_audit.py` does. You can copy
  the approach; read their license first.
- **layout**, **finish** and **imagery**, judged by majority vote of five vision samples on three
  screenshots. These are the questions:
  - Layout:
    - L1: consistent margins
    - L2: even, generous spacing
    - L3: mobile readable without zoom
    - L4: composed, not a plain document
  - Finish:
    - F1: limited, consistent palette
    - F2: clear heading and body typography
    - F3: consistent buttons and cards
    - F4: looks professionally designed
  - Imagery:
    - P1: an image of at least 100×100 px must exist, otherwise unmet
    - I1: fits the brief
    - I2: integrated and sized well
    - I3: not blurry
    - I4: placed in a hero area or cards
  - Caps: mobile overflow caps layout at partial (C1); a broken image caps imagery at partial (C2).

  **Upgrade:** after the developer finishes a website, take the same three screenshots (1280×800 first
  screen, 390×844 first screen, 1280×800 one screen down), send them to a vision model with exactly these
  questions, and give the "no" answers to the debugger. The judge cannot score what this loop does not
  look at.
- Imagery needs a real picture. Without network access, use inline SVG illustrations or generate a PNG
  or SVG in the factory and bundle it. A blank colored box does not pass I1.

### Other project types

The judge has guides for CLI, Python library, HTTP service and static website (`judge/skills/`). Write
a matching set of instructions for the developer, one per project type, and pick it from the analyst's
`project_type`. An HTTP service must start in the background, bind to localhost and expose the routes
the specification names.

## 2.6 Phase 4: prepare for unknown tasks

FactoryHorde's draft plans two or three new tasks a day, varied so that nobody can memorize them. Build
your own set of 20 to 40 tasks in `fixtures/tasks/`, in the validator's format, covering:

- CLIs with persistence, subcommands and error codes
- Python libraries with edge cases and exceptions
- single-page and multi-page websites, some with `"checks": ["visual-v1"]`
- local HTTP JSON APIs with create/read/update/delete and validation
- small Node.js projects with `npm test`
- specifications that name exact files, labels and output strings

`devtools/run_fixture.py path/to/task.json` runs any of them. Only the four public ones have automated
acceptance checks. Grade the rest with localnet's judge (section 2.4), or add a checker to
`devtools/acceptance.py` for the ones you rerun often. Run the whole set before every release, and do not
release a version that scores lower on any task class.

## 2.7 Phase 5: architecture upgrades, roughly by expected gain

1. **Visual self-review loop for websites** (section 2.5). Done in `pipeline.Factory.visual_review`; it
   still needs a real run to tune `agents.VISUAL_REVIEWER` against the judge's verdicts.
2. **Run the tester in parallel with the developer.** The tester needs only the specification, not the
   code. This saves several minutes, which can go to repair rounds. Run both in threads in
   `pipeline.Factory._work`, and give each its own `LLM` usage bucket (the budget check is shared).
3. **Use Claude Code as the developer.** The executor's proxy was designed for Claude Code
   (`CLAUDE_CODE_OAUTH_TOKEN` placeholder), and the judge's Dockerfile shows how to package it
   (`@anthropic-ai/claude-code` binary, `DISABLE_AUTOUPDATER=1`, `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1`).
   A mature agent harness may beat the custom loop in `agents.run_agent`. Compare on your task set before
   switching. Keep the verifier, the publish rules and the review either way.
4. **Best of two for small tasks.** When the first build finishes early with time left, build a second
   version from the same plan, evaluate both, and publish the one with fewer defects and better review
   verdicts.
5. **Checks per requirement from the reviewer.** Done: verdicts short of "met" go to the debugger.
6. **Model and effort per role.** Once scores are measured, try cheaper models for analyst, architect and
   tester, and `high` effort for developer and debugger. Change one setting at a time and measure on the
   whole task set.
7. **Prompt caching.** `cache_control` is sent; check `cache_read_tokens` in `factory_report`. If it is
   zero through OpenRouter, the proxy or upstream ignores it, and long agent loops cost much more than
   they need to.
8. **Interview command** (`/usr/local/bin/factory-horde-interview`) for the facilitator's customers. It
   does not affect validator scores, but it makes your factory usable by paying customers. The contract
   lives in `factory-horde-demo-miners`.

## 2.8 Cost and speed

At the moment the validator's operator pays for generation inference through its own proxy. The draft
specification plans per-miner encrypted submissions with miner-supplied credentials, and then every token
is your money. Track `estimated_cost_usd` per task from now on, so you already know your cost per point
when that changes. Speed matters now: unused time is better spent on another repair or review round
than left on the clock.

## 2.9 Release routine

For every version:

1. `sh devtools/check.sh` passes.
2. `devtools/run_fixture.py` on the whole task set, from the **image**, not from source. Compare with the
   previous release's `runs/summary.json`. No class may regress.
3. Push to `main` and let CI publish. Note the digest.
4. Set the package to public if it is new, then do an anonymous pull.
5. Update `FACTORY_IMAGE` on the miner server and run the submitter.
6. Keep the previous digest written down. To roll back, commit it again.
7. Tag the commit `vX.Y.Z` with the digest in the tag message.

The validator freezes the image at the start of each round. A new commitment takes effect from the next round.

## 2.10 What to watch

- Commits to `backend-developers-ltd/factory-horde`, especially `judge/`, `executor/`, `spec/`,
  `production/` and `envs/candidate/release.json`
- The facilitator's subnet dashboard: your score, the leader's score and which tasks you lose
- Announcements in the ComputeHorde channel of the Bittensor Discord: emission split, task cadence, and
  private submissions (which change how you submit and who pays for inference)
- Your ComputeHorde miner's release, because the two share the hotkey's commitment

---

## Security notes

- No key belongs in this repository, in the image or in a generated project. `tools.clean_env` strips
  variables with `ANTHROPIC`, `CLAUDE`, `OPENROUTER`, `API_KEY`, `TOKEN`, `SECRET` or `PASSWORD` in their
  names from every command an agent runs. Keep it that way.
- The GitHub token that created this repository was shared in a chat. Revoke it at
  <https://github.com/settings/tokens> and create a new fine-grained token limited to this repository if
  you need one.
- Generated projects are untrusted code. The factory runs them only inside its own container, and that is
  why the image runs as a non-root user with no capabilities.
