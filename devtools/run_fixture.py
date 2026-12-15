"""Run the factory on fixture tasks and measure the result: score, time, tokens and estimated cost.

    uv run python devtools/run_fixture.py todo                 # one fixture, factory run from source
    uv run python devtools/run_fixture.py --all                # all four
    uv run python devtools/run_fixture.py --all --image ghcr.io/OWNER/factoryhorde-factory@sha256:...
    uv run python devtools/run_fixture.py path/to/task.json    # any task file in the validator's format

Model access comes from the environment: ANTHROPIC_BASE_URL with CLAUDE_CODE_OAUTH_TOKEN for a FactoryHorde
proxy, or ANTHROPIC_API_KEY for the Anthropic API. With --image the container gets the executor's Docker
flags; give its network with --network (a proxy-only network in a real deployment). Every run costs money.
"""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).parent))

from acceptance import CHECKERS, score  # noqa: E402

PLACEHOLDER_HOTKEY = "5GrwvaEF5zXb26Fz9rcQpDWS57CtERHpNehXCPcNoHGKutQY"


def prepare(task_file: Path, run_dir: Path) -> None:
    task = json.loads(task_file.read_text(encoding="utf-8"))
    shutil.rmtree(run_dir, ignore_errors=True)
    for name in ("input", "output", "work"):
        (run_dir / name).mkdir(parents=True)
    specification = task["specification"].encode()
    (run_dir / "input" / "specification.md").write_bytes(specification)
    manifest = {
        "protocol_version": 1,
        "round_id": "00000000-0000-4000-8000-000000000001",
        "factory_job_id": "00000000-0000-4000-8000-000000000002",
        "judge_job_id": "00000000-0000-4000-8000-000000000003",
        "miner_hotkey": PLACEHOLDER_HOTKEY,
        "specification_sha256": hashlib.sha256(specification).hexdigest(),
    }
    (run_dir / "input" / "task.json").write_text(json.dumps(manifest), encoding="utf-8")
    policy = {"protocol_version": 1, "mode": "review", **{k: v for k, v in task.items() if k != "specification"}}
    (run_dir / "input" / "evaluation.json").write_text(json.dumps(policy), encoding="utf-8")


def run_local(run_dir: Path) -> tuple[int, str]:
    env = {
        **os.environ,
        "FACTORY_INPUT_DIR": str(run_dir / "input"),
        "FACTORY_OUTPUT_DIR": str(run_dir / "output"),
        "FACTORY_WORK_DIR": str(run_dir / "work"),
        "PYTHONPATH": str(ROOT / "src"),
    }
    done = subprocess.run([sys.executable, "-m", "fhfactory"], env=env, capture_output=True, text=True, check=False)
    return done.returncode, done.stdout + done.stderr


def run_image(run_dir: Path, image: str, network: str) -> tuple[int, str]:
    """The executor's `docker create` flags, with production's memory, process and /tmp limits."""
    user = f"{os.getuid()}:{os.getgid()}" if os.name == "posix" else "1000:1000"
    command = [
        "docker", "run", "--rm", "--platform", "linux/amd64", "--network", network, "--read-only",
        "--tmpfs", "/tmp:rw,nosuid,nodev,size=1g", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
        "--user", user, "--memory", "2g", "--cpus", "1", "--pids-limit", "512",
        "--entrypoint", "/usr/local/bin/factory-horde-factory",
        "--mount", f"type=bind,src={run_dir / 'input'},dst=/input,readonly",
        "--mount", f"type=bind,src={run_dir / 'output'},dst=/output",
        "--env", "ANTHROPIC_BASE_URL", "--env", "CLAUDE_CODE_OAUTH_TOKEN", image,
    ]  # fmt: skip
    done = subprocess.run(command, capture_output=True, text=True, check=False)
    return done.returncode, done.stdout + done.stderr


def factory_report(log: str) -> dict:
    for line in reversed(log.splitlines()):
        if line.startswith('{"event": "factory_report"'):
            return json.loads(line)
    return {}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("tasks", nargs="*", help="fixture names or task JSON files")
    parser.add_argument("--all", action="store_true", help="run the four public fixtures")
    parser.add_argument("--image", help="run this factory image with Docker instead of the source tree")
    parser.add_argument("--network", default="bridge", help="Docker network for --image")
    parser.add_argument("--runs", type=Path, default=ROOT / "runs")
    args = parser.parse_args()
    names = sorted(CHECKERS) if args.all else args.tasks
    if not names:
        parser.error("name a fixture or pass --all")

    rows = []
    for name in names:
        task_file = Path(name) if name.endswith(".json") else ROOT / "fixtures" / "tasks" / f"{name}.json"
        run_dir = (args.runs / task_file.stem).resolve()
        prepare(task_file, run_dir)
        started = time.monotonic()
        code, log = run_image(run_dir, args.image, args.network) if args.image else run_local(run_dir)
        seconds = time.monotonic() - started
        (run_dir / "factory.log").write_text(log, encoding="utf-8")
        report = factory_report(log)
        checker = CHECKERS.get(task_file.stem)
        checks = checker(run_dir / "output") if checker and code == 0 else []
        for check in checks:
            print(f"  {task_file.stem} R{check.requirement}: {check.status} {check.detail}")
        rows.append(
            {
                "task": task_file.stem,
                "exit": code,
                "acceptance": score(checks) if checks else None,
                "skipped_checks": sum(c.status == "skip" for c in checks),
                "seconds": round(seconds),
                "model_calls": report.get("model_calls"),
                "tokens": report.get("total_tokens"),
                "cost_usd": report.get("estimated_cost_usd"),
                "remaining_defects": report.get("remaining_defects"),
                "stopped": report.get("stopped"),
            }
        )
    (args.runs / "summary.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")
    columns = list(rows[0])
    print(" | ".join(columns))
    for row in rows:
        print(" | ".join(str(row[c]) for c in columns))
    return 0 if all(row["exit"] == 0 for row in rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
