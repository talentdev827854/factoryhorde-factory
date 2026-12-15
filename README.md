# FactoryHorde software factory

A miner's factory image for [FactoryHorde](https://github.com/backend-developers-ltd/factory-horde),
mechanism 1 of Bittensor subnet 12. The validator hands it an application specification; it writes a
working project. It is not built for any one task: it reads whatever specification arrives and decides
what kind of project to build (Python CLI, library or application, Node.js project, static website,
local HTTP service).

What is and is not verified is listed under [Status](#status). To set the project up on a new machine
and for the plan to reach first place, see [CONTINUING.md](CONTINUING.md). The research behind the design, and every
assumption made where FactoryHorde's documents leave something open, is in [docs/RESEARCH.md](docs/RESEARCH.md).

## How it works

```
/input/specification.md ─┐
/input/task.json         ├─► validate ─► analyst ─► architect ─► developer ─► publish
/input/evaluation.json  ─┘                                           │
                                                                     ▼
              publish ◄─ debugger ◄─ defects? ◄─ evaluate ◄─ test engineer
                 │                                  ▲   (model-free checks + run_checks.py)
                 ▼                                  │
              reviewer ─► defects? ─► debugger ─► evaluate ─► publish ─► /output
```

| Stage | Role | What it does |
| --- | --- | --- |
| 1 | Input validation (no model) | Checks `task.json`, the protocol version and the specification's SHA-256. Reads the frozen requirements and checks from `evaluation.json` when the validator supplies it. |
| 2 | Requirements analyst | Turns the specification into numbered, testable requirements, keeping the given ones word for word. |
| 3 | Software architect | Chooses the stack and the file layout. |
| 4 | Developer | Writes the project with file and shell tools and runs it. |
| 5 | Test engineer | Works in a separate folder and writes `run_checks.py`, which exercises the project through its real interface and prints `PASS`/`FAIL` per requirement. It is never delivered. |
| 6 | Evaluation (no model) | Runs the verifier and `run_checks.py`. See below. |
| 7 | Debugging agent | Gets the defects and fixes root causes. Stages 6 and 7 repeat up to `FACTORY_REPAIR_ROUNDS` times. |
| 8 | Independent reviewer | A fresh conversation on a copy of the project. It runs the project and returns a verdict per requirement plus concrete defects, which go through one more repair. |

The verifier (`src/fhfactory/verify.py`) does not use a model and does not rely on generated tests. It
checks what the judge's offline sandbox would trip over:

- Python files parse; imports are standard library, local or declared.
- JavaScript parses (`node --check`), including inline scripts of HTML pages.
- Every local script, stylesheet, image and link of a page exists; nothing is loaded from the internet.
- Pages load in headless Chromium at 1280, 768 and 390 pixels without JavaScript errors, failed requests,
  horizontal overflow or a blank screen (when the image is built with the browser).
- The project's own tests pass, when it ships any.
- No symlinks, at most 4096 files and 64 MiB, which are the judge's limits.

Three rules keep a run from scoring nothing:

- **Publish early.** The project goes to `/output` as soon as the developer finishes, and again after each
  evaluation. A stop, an outage or a spent budget still leaves a project.
- **Never publish a regression.** A later state replaces the published one only if it has no more defects.
- **Finish on time.** The factory stops itself after `FACTORY_TOTAL_SECONDS` (23 minutes by default,
  inside production's 30-minute generation window) and exits 0. A factory killed at the deadline fails.

## The contract it implements

This is FactoryHorde's `factory-v1` contract, as implemented by the executor (`executor/executor.py`).

| | |
| --- | --- |
| Command | `/usr/local/bin/factory-horde-factory` (the executor overrides the entrypoint with this path) |
| Input | `/input` read-only: `specification.md`, `task.json`, and `evaluation.json` in validator rounds |
| Output | `/output`: the project's files and nothing else |
| Model access | `ANTHROPIC_BASE_URL` (the inference proxy) and `CLAUDE_CODE_OAUTH_TOKEN` (a placeholder). The proxy holds the real key. |
| Sandbox | Read-only root, writable `/tmp` only, no capabilities, arbitrary UID, no network except the proxy |
| Exit code | `0` a project was published; `1` nothing could be built; `2` the input is invalid |
| Progress | Lines `{"event": "progress", "text": "..."}` on stdout, which the facilitator's runner shows to a customer |

No credential is in the image, in the repository or in a generated project. Shell commands that agents
run get an environment with every variable whose name contains `ANTHROPIC`, `CLAUDE`, `OPENROUTER`,
`API_KEY`, `TOKEN`, `SECRET` or `PASSWORD` removed.

## Configuration

All settings are environment variables. The executor sets none of them, so a round runs on the defaults
baked into the image; change them with `ENV` lines in the `Dockerfile`.

| Variable | Default | Meaning |
| --- | --- | --- |
| `FACTORY_MODEL` | `claude-opus-5-5` | Model for every role |
| `FACTORY_MODEL_<ROLE>` | | Model for one role: `ANALYST`, `ARCHITECT`, `DEVELOPER`, `TESTER`, `DEBUGGER`, `REVIEWER` |
| `FACTORY_MODEL_FALLBACKS` | `anthropic/claude-opus-5.5,claude-sonnet-5-5,anthropic/claude-sonnet-5.5` | Comma-separated models tried when one is unknown to the proxy or declines |
| `FACTORY_EFFORT`, `FACTORY_EFFORT_<ROLE>` | `low` for analyst and architect, `medium` otherwise | `output_config.effort`; empty sends none |
| `FACTORY_MAX_TOKENS` | `32000` | Output limit of one model call |
| `FACTORY_TOKEN_BUDGET` | `4000000` | Total tokens (input, output and cache) after which no further call is made |
| `FACTORY_COST_BUDGET_USD` | `0` (off) | Same, on the estimated cost |
| `FACTORY_TOTAL_SECONDS` | `1380` | The factory's own deadline |
| `FACTORY_FINALIZE_RESERVE_SECONDS` | `45` | Time kept free for the final publish |
| `FACTORY_REQUEST_TIMEOUT` | `300` | Seconds for one model call |
| `FACTORY_SDK_MAX_RETRIES`, `FACTORY_LLM_ATTEMPTS` | `2`, `3` | SDK retries per call, and spaced attempts on top of them |
| `FACTORY_REPAIR_ROUNDS` | `3` | Evaluate-and-repair rounds before the review |
| `FACTORY_MAX_STEPS_<ROLE>` | developer 40, tester 30, debugger 25, reviewer 20 | Tool rounds per run of a role |
| `FACTORY_COMMAND_TIMEOUT` | `120` | Longest shell command an agent may run |
| `FACTORY_STREAM` | `1` | Stream model replies |
| `FACTORY_PROMPT_CACHE` | `1` | Send `cache_control` so repeated conversation prefixes are billed as cache reads |
| `FACTORY_BROWSER_CHECKS` | `1` | Chromium checks of websites |
| `FACTORY_REVIEW_ROUNDS` | `2` | Review, fix, then review the fixes again; at most this many fix rounds after review, and only while time allows |
| `FACTORY_VISUAL_REVIEW` | `1` | Show the model screenshots of a website at 1280, 768 and 390px and repair what it faults |
| `FACTORY_PRICES` | | JSON `{"model": [input, output, cache_read]}` in USD per million tokens, for the cost estimate |

To spend less, set cheaper models per role, for example `FACTORY_MODEL_ANALYST=claude-haiku-5-5` and
`FACTORY_MODEL_TESTER=claude-sonnet-5-5`, and lower `FACTORY_REPAIR_ROUNDS`. Measure before and after
with `devtools/run_fixture.py`.

If the proxy's upstream rejects `output_config` or `cache_control`, the factory drops that field for the
rest of the run and carries on.

## Build and publish to GHCR

The validator pulls anonymously, by digest, for `linux/amd64`.

```sh
docker build --provenance=false --platform linux/amd64 -t ghcr.io/OWNER/factoryhorde-factory:v1 .
echo "$GITHUB_TOKEN" | docker login ghcr.io -u OWNER --password-stdin   # a token with write:packages
docker push ghcr.io/OWNER/factoryhorde-factory:v1
docker buildx imagetools inspect ghcr.io/OWNER/factoryhorde-factory:v1 --format '{{.Manifest.Digest}}'
```

1. Use a lowercase owner and package name; the validator rejects other characters.
2. On GitHub, open the package's settings and set its visibility to **public**. New packages are private,
   and a private image cannot be pulled by the validator, so that round is lost.
3. Check the anonymous pull: `docker logout ghcr.io && docker pull ghcr.io/OWNER/factoryhorde-factory@sha256:...`
4. The reference to commit is `ghcr.io/OWNER/factoryhorde-factory@sha256:<digest>`. Tags are not accepted.

`.github/workflows/publish.yml` does the same on every push to `main` or a `v*` tag, after the tests, and
prints the digest reference in the run summary. `--build-arg WITH_BROWSER=0` builds a smaller image
without Chromium; website checks then fall back to the static ones.

After changing dependencies, run `sh devtools/check.sh`: it refreshes `uv.lock` and the two hashed
`requirements*.lock` files the image installs from.

## Submit to FactoryHorde

FactoryHorde reuses the ComputeHorde miner hotkey on subnet 12. The factory image is committed on chain in
an `<F:ghcr.io/OWNER/PACKAGE@digest>` envelope beside ComputeHorde's `<M:...>` manifest.

Before the first commitment:

- The ComputeHorde miner on that hotkey must run a release with 512-byte commitments (ComputeHorde PR 880
  or newer). Older releases erase the `<F:...>` envelope or stop updating their manifest.
- Keep `COMMITMENT_MAX_BYTES=200`, so both writers stay inside the hotkey's commitment quota. That leaves
  110 bytes for `OWNER` plus `PACKAGE`.

On the miner server, with the hotkey and `coldkeypub.txt` in `~/.bittensor/wallets`:

```sh
mkdir -p ~/factory-horde/miner && cd ~/factory-horde/miner
RELEASE_SHA=$(git ls-remote https://github.com/backend-developers-ltd/factory-horde.git refs/heads/deploy-miner | cut -f1)
curl -fsSL "https://raw.githubusercontent.com/backend-developers-ltd/factory-horde/$RELEASE_SHA/miner/docker-compose.yml" -o docker-compose.yml
curl -fsSL "https://raw.githubusercontent.com/backend-developers-ltd/factory-horde/$RELEASE_SHA/production/miner.env.example" -o .env
# Fill in .env: wallet names, HOST_WALLET_DIR, three Pylon tokens, MINER_IMAGE (the published submitter
# digest) and FACTORY_IMAGE=ghcr.io/OWNER/factoryhorde-factory@sha256:<digest>
docker compose up -d --wait
docker compose run --rm submit
```

Then run the submitter every five minutes from cron, because a ComputeHorde manifest write can drop the
envelope from a stale read:

```
*/5 * * * * cd $HOME/factory-horde/miner && docker compose run --rm -T submit >> submit.log 2>&1
```

To release a new factory version, publish the image, set `FACTORY_IMAGE` to the new digest and run
`docker compose run --rm submit` again. The validator freezes the committed image at the start of each round.

## Run it yourself

From source, on one fixture or any task file (this calls the model and costs money):

```sh
export ANTHROPIC_API_KEY=...            # or ANTHROPIC_BASE_URL + CLAUDE_CODE_OAUTH_TOKEN for a proxy
uv sync --extra browser && uv run playwright install --only-shell chromium
uv run python devtools/run_fixture.py todo
uv run python devtools/run_fixture.py path/to/task.json
```

The image, exactly as a customer build runs it, through FactoryHorde's own runner (which starts the
inference proxy and applies the executor's Docker flags):

```sh
# in a factory-horde checkout
export OPENROUTER_API_KEY=sk-or-...
RUNNER_IMAGE=ghcr.io/OWNER/factoryhorde-factory:v1 python3 -m runner
# in another terminal
build=$(python3 -c 'import uuid; print(uuid.uuid4())')
jq -Rs '{specification: .}' specification.md | curl -s -X PUT "localhost:8080/builds/$build" -d @-
curl -s "localhost:8080/builds/$build"                      # until "status" is "completed"
curl -s -o project.zip "localhost:8080/builds/$build/artifact"
```

The factory has no interview command (`/usr/local/bin/factory-horde-interview`), so the runner builds
straight from the brief. See [docs/RESEARCH.md](docs/RESEARCH.md#not-implemented).

## Tests

```sh
sh devtools/check.sh          # refresh locks, then pytest
```

| File | What it covers |
| --- | --- |
| `tests/test_pipeline.py` | The whole factory from `/input` to `/output` with a scripted model: a partial project is repaired, an unfixable broken one is still delivered, a fix that makes things worse is not published, a spent budget and a stop signal keep the first build, a wrong specification hash is refused, commands never see credentials. The output is graded by the fixture's acceptance checks. |
| `tests/test_llm_http.py` | The model client through the real Anthropic SDK against a local HTTP server acting as the proxy: placeholder bearer token, streaming, fallback model, a rejected request field, rejected credentials, cost accounting. |
| `tests/test_checks.py` | The verifier and the acceptance checks on working, partial and broken variants of all four public fixtures; input validation; tools; publishing. |

`devtools/acceptance.py` holds the acceptance checks: one black-box check per frozen requirement of the
to-do CLI, `samplelib`, the shopping list and the unit converter. `tests/variants.py` holds a working, a
partial and a broken implementation of each, with the same kinds of defects as FactoryHorde's behavioral
controls. Website behavior tests need Playwright with Chromium and skip without it; the JavaScript syntax
test needs Node.js.

## Measuring performance and cost

```sh
uv run python devtools/run_fixture.py --all
uv run python devtools/run_fixture.py --all --image ghcr.io/OWNER/factoryhorde-factory@sha256:... --network NETWORK
```

For each task this runs the factory, grades `/output` with the acceptance checks and prints one row:
exit code, acceptance score, seconds, model calls, total tokens, estimated cost, remaining defects and why
it stopped early, if it did. Results and each run's log, input, output and work folder go to `runs/`.

Every run also ends with a `factory_report` JSON line on stdout (and `report.json` in the work folder)
holding the same figures per role: calls, input, output and cache tokens, seconds and cost.

The cost is an estimate from the token counts the proxy reports and Anthropic's list prices in
`config.py`. A proxy in front of another provider may bill differently; set `FACTORY_PRICES` to its rates.

## Status

Verified here:

- 41 tests pass on Python 3.11 under WSL Ubuntu 24.04. The 6 that need Chromium are skipped there and run
  in CI.
- The image of commit `59cc900` runs in Docker 29.6 with the executor's flags (read-only root, 2 GB, 1 CPU,
  512 processes, no capabilities, an internal network whose only other member is a stand-in proxy). Its
  Chromium checks a site in 6 to 9 seconds. The recorded model answers of the ten bridge runs below were
  replayed through it, matched to their roles, with the pipeline source of the next commit mounted in: all
  ten exit 0, nine deliver the graded project byte for byte and notes-api differs only in README wording.
  It also finishes with `noexec` on `/tmp`, a 64 MB `/tmp` and an arbitrary UID, and on `docker stop` it
  keeps the published project and exits within 4 seconds. Replays say nothing about a live model's
  quality, time or cost; answers that were never recorded (visual review, second review) were neutral.
- The model client was exercised through the real Anthropic SDK against a local stand-in for the proxy.
- One end-to-end run per fixture with a real model answering through `devtools/bridge.py` (Claude
  Fable 5.2 agents replying by hand, not the production model or proxy), on the code before the
  visual review and prompt changes that the runs led to:

  | Fixture | Exit | Acceptance | Model calls | Tokens (est.) | Cost (est.) | Repair rounds |
  |---|---|---|---|---|---|---|
  | todo | 0 | 7/7 | 11 | 58,257 | $0.49 | 1, after review |
  | samplelib | 0 | 4/4 | 8 | 18,995 | $0.15 | 0 |
  | shopping-list | 0 | 5/5 (graded in CI) | 9 | 41,272 | $0.34 | 0 |
  | unit-converter | 0 | 5/5 (graded in CI) | 15 | 95,450 | $0.66 | 1, after review |

  The two sites are kept in `fixtures/generated` and graded by `tests/test_generated.py` in CI, where
  Chromium runs; the factory's browser check finds no error or warning in them, and CI uploads their
  screenshots as the `screenshots` artifact.

  Tokens are characters / 4 and the cost applies Opus 5.5 list prices to them, without prompt caching.
  Run times are not comparable: every reply took a person-in-the-loop round trip.
- Six harder tasks (`fixtures/tasks`: notes-api, csvstat, intervals, expr-lib, recipes-site,
  budget-app), one bridge run each, graded by a separate strict agent that runs the delivery the way the
  judge does (met / partial / unmet). All six scored full marks: 60 of 60 requirements met; visual
  estimates 0.85 and 0.9 for the two sites. In CI both sites load in Chromium with no error,
  no overflow and no small text at 390, 768 and 1280px. Estimated cost $0.59 to $2.08 per task
  ($6.25 for all six): test engineer 35%, developer 31%, reviewer 15%, debugger 11%. The reviewer found
  4 real defects across the four non-website tasks; the judges then listed only defects outside the
  requirements (robustness and security details), which a stricter real judge may still count.
- Live runs of the published image (commit `0324776`) with Claude Opus 5.5 through OpenRouter and the
  executor's flags, one run per task:

  | Task | Graded | Time | Model calls | Tokens | Billed |
  |---|---|---|---|---|---|
  | todo | 7/7, acceptance checks | 2 min 58 s | 12 | 93,560 | $0.54 |
  | budget-app | 8.5/9, our own strict browser test | 10 min 43 s | 24 | 436,723 | $1.38 |

  The factory approved both with no defect found, so it missed two in budget-app: a Cancel button that was
  always visible (`display` overriding `hidden`), and a CSV import that dropped one of two identical
  entries. The browser check now reports the first, and the prompts now ask for full round trips with
  identical records. The visual reviewer had only seen the empty page; it now also gets pictures of the
  site in use. With these changes (commit `0746cd2`) a second budget-app run met 9/9 in the same browser
  test in 17 min 6 s for $2.03 (53 calls, 963,769 tokens): the visual reviewer found three layout defects,
  the debugger fixed them and the second review confirmed it. The changes came from this very task, so the
  better score is no independent evidence.
- Five more live runs, one per task, with commit `5238293`, each graded by a separate strict agent that saw
  only the task and the delivery:

  | Task | Graded | Time | Billed | What cost points |
  |---|---|---|---|---|
  | notes-api | 9/10 | 4 min 8 s | $0.77 | 500 instead of 400/404 and an HTML 501 on extreme requests |
  | csvstat | 9.5/10 | 3 min 49 s | $0.74 | numbers from 1e21 up printed wrongly |
  | intervals | 10.5/11 | 4 min 18 s | $0.81 | `total` crashes beyond 2^63-1 integers |
  | expr-lib | 8.5/9 | 4 min 27 s | $0.82 | wrong error position for a missing closing parenthesis |
  | recipes-site | 11/11, visual 0.75 | 9 min 41 s | $1.60 | no space between the header and the content |

  In notes-api a title with an unpaired surrogate also left the service failing until a restart. The
  recipes-site run had no visual review, because the test's own spending cap stopped it. The factory had
  approved all five. The reviewer is now told to attack every input instead of repeating normal cases; that
  change was first used in the three runs below.
- Three live runs of tasks written after the last prompt change and never used to tune it, with commit
  `f998ba8`, graded the same way:

  | Task | Graded | Time | Billed | What cost points |
  |---|---|---|---|---|
  | rooms-api | 9.5/10 | 5 min 44 s | $1.10 | paths such as `//` answer 500 or 200 instead of 404 |
  | dupes-cli | 10/10 | 4 min 57 s | $0.85 | nothing; on Windows it finds no duplicates |
  | flashcards-site | 11/11, visual 0.93 | 17 min 27 s | $2.14 | nothing; a double tap can answer a card unseen |

  The attacking reviewer found one real defect, in flashcards-site. The debugger then worked on it, with no
  time left for a second review.
- `devtools/check_matrix.py`: of the 8 defective hand-written fixture projects, the model-free checks
  flag 1 (the broken unit converter). Behavioral defects are found only by the test engineer's script and the
  reviewer, so those two stages carry the repair loop.

Not verified, and to do before committing the image on chain:

- **Few live runs.** Eleven runs of ten tasks say little about how results vary between runs or task types.
- **The upstream runner.** The image has run with the executor's flags, not through FactoryHorde's runner.
- **Fallback models.** OpenRouter accepts the Anthropic spelling `claude-opus-5-5`; the fallback models in
  the list have never been needed, so they are untested.
- **Never judged.** The project has not been through FactoryHorde's judge.
