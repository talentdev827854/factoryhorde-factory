# What FactoryHorde specifies, and what this factory assumes

Sources, all read from `backend-developers-ltd/factory-horde` at `master` on 2026-12-15:
`README.md`, `spec/draft-specification-2.md`, `spec/file-protocol.md`, `spec/agent-run-contract.md`,
`judge/README.md` with `judge/skills/*.md` and `judge/visual/visual-v1.json`, `executor/executor.py`,
`runner/README.md`, `miner/README.md`, `production/*`, `localnet/fixtures/behavioral/*` and
`spec/evidence/agent-judge-acceptance.json`.

`draft-specification-2.md` is the product intent. `file-protocol.md`, the executor and the judge are what
runs. Where they differ, this factory follows what runs.

## Implemented in FactoryHorde today

| Topic | What the code does | Consequence for this factory |
| --- | --- | --- |
| Submission | A public GHCR image pinned by SHA-256 digest, committed on chain as `<F:ghcr.io/OWNER/PACKAGE@digest>` | Publish a public image; commit its digest |
| Command and mounts | Entrypoint overridden with `/usr/local/bin/factory-horde-factory`; `/input` read-only, `/output` writable | `docker/factory-horde-factory` |
| Input | `specification.md`, `task.json` (protocol version 1, job and round IDs, miner hotkey, specification SHA-256) and `evaluation.json` (the frozen `requirements`, `weights`, `checks`, `category_weights`) | `protocol.py` validates the first two and reads the requirements and checks from the third |
| Sandbox | `--read-only`, tmpfs `/tmp`, `--cap-drop ALL`, `no-new-privileges`, an operator-chosen UID, memory, CPU and PID limits. Production: 2 GB, 1 CPU, 512 PIDs, 1 GB `/tmp` | Everything is written below `/tmp/factory`; `HOME=/tmp/home`; nothing assumes UID 1000 |
| Network | One internal network whose only other member is the inference proxy. The proxy forwards `/v1/messages*` to OpenRouter's Anthropic-compatible endpoint and answers 404 to everything else | No package can be installed during a build. Generated projects avoid dependencies; the image carries the runtimes |
| Credentials | `ANTHROPIC_BASE_URL` and the placeholder `CLAUDE_CODE_OAUTH_TOKEN=inference-proxy`; the proxy replaces the `Authorization` header | `llm.py` sends the token as a bearer token to that base URL |
| Time | Production: 30 minutes of generation, then 5 of confirmation. A factory that has not exited cleanly by the cutoff is not judged | Own deadline of 23 minutes, early publishing, exit 0 |
| Output rules | A nonempty `/output`; no symlinks or special files; at most 4096 files and 64 MiB | `output.py`, `verify.py` |
| Judging | A Claude-driven judge runs the project in an offline sandbox (Python 3.14, Node.js 24 with npm, POSIX shell, headless Chromium with Playwright) and grades each requirement met (1), partial (0.5) or unmet (0) from observed behavior. It may install declared PyPI wheels and npm packages | Agent instructions; the image has the same runtimes |
| Visual check | `visual-v1`, when a task lists it: an audit at 1280, 768 and 390 pixels (failed requests, overflow, overlapping text, text under 12px, contrast) plus a checklist on layout, finish and imagery | `agents.WEBSITE` guidance; `browser_check.py` measures failed requests, overflow and small text |
| Scoring and weights | Round score is the mean over all tasks. The best miner gets 90% of the weight, the rest share 10%. A miner without an accepted score on every task is excluded | One failed task costs the round, hence "always deliver something" |
| Customer builds | The facilitator's runner runs the same command with a placeholder `task.json`, shows `progress` lines, and optionally an interview command | Progress lines are emitted; no interview command |

## Proposed in the draft specification, not implemented

- **Private, per-validator encrypted submissions** with miner-supplied model credentials. Today the image
  is public and the validator's operator pays for inference through its own proxy. If this ships, the
  factory needs no change, but the submission step will.
- **Pi with OpenRouter free models as the baseline miner.** The published baseline image only checks Pi's
  version and writes a fixed greeting.
- **Sustained development on one application** (feature additions, bug fixes, refactoring over time).
  Only one-shot generation of small applications is evaluated now. This factory has no mode for
  continuing an existing repository.
- **TEE-based confidential execution.**
- **Minimum quality thresholds and dust emissions.** The implemented rule is winner 90%, others 10%.

## Open decisions in the draft

The draft's section 7 leaves these to be resolved: resource limits, timeouts and spending caps; the proxy's
supported providers; non-model network access; task generation, diversity and frequency; partial credit,
usability and visual quality, reproducibility and disputes; the reward formula and emission allocation;
adding validators. Mechanism 1 receives emission only once the subnet owner changes the emission split.

## Assumptions made here

Each is a guess where the sources are silent. None is a FactoryHorde requirement.

1. **Model names.** The factory asks for `claude-opus-5-5`, then `claude-sonnet-5-5`. The judge uses
   Claude Code aliases through the same proxy, which suggests Anthropic model IDs pass, but no document
   lists the names the proxy accepts. Both are settings.
2. **Request fields.** `output_config` (effort) and top-level `cache_control` are sent and dropped on a
   400, since the upstream is OpenRouter and not Anthropic's own API. The server-side `fallbacks` beta is
   not sent for the same reason; a refusal moves to the next configured model instead.
3. **`/tmp` allows running interpreters on files in it.** Docker's tmpfs defaults add `noexec` unless the
   executor's option string overrides it, which is not documented. Commands therefore go through
   interpreters (`python file.py`, `node file.js`, `sh -c`), which works either way. A generated project
   that must execute a compiled binary from `/tmp` could not be tested.
4. **`/tmp` is at least a few hundred megabytes.** The executor's default is 64 MB; production sets 1 GB.
   With 64 MB, Chromium checks and larger projects would fail, and the factory would fall back to static
   checks or stop with what it has.
5. **The time limit is not in the input.** `task.json` carries no deadline. 23 minutes is derived from
   production's 30-minute window and would be too long on a deployment with a shorter one.
6. **`evaluation.json` stays readable by the factory.** The validator writes it into the same input
   folder the factory mounts. If that changes, the analyst derives requirements from the specification alone.
7. **A SIGTERM is a request to stop.** The factory publishes what it has and exits within the 60-second
   grace period. Whether the validator then counts the run as clean is not specified.
8. **The to-do fixture.** The to-do task file is not in the repository; `fixtures/tasks/todo.json` is
   rebuilt from the task recorded in `spec/evidence/agent-judge-acceptance.json`.

## Not implemented

- **The interview command** (`/usr/local/bin/factory-horde-interview`). Its contract is defined in
  `factory-horde-demo-miners`, which was not publicly readable. It only affects customer conversations
  in the facilitator, not validator rounds or scores.
- **Image generation and stock photos.** The runner's build proxy offers `POST /v1/images` and
  `/stock/pixabay/` to customer builds that qualify; the validator's proxy does not. Websites use inline
  SVG for imagery.
- **Other language toolchains.** The judge packages only Python, Node.js, a shell and Chromium, so the
  image carries the same.
