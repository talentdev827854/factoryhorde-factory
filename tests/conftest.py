import hashlib
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "devtools"), str(ROOT / "tests")]

ROLE_MARKERS = {
    "analyst": "requirements analyst",
    "architect": "software architect",
    "developer": "You are the developer",
    "tester": "test engineer of",
    "debugger": "debugging engineer",
    "reviewer": "independent code reviewer of",
    "visual": "visual reviewer of",
}


def write_project(root: Path, files: dict[str, str]) -> Path:
    for name, content in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    return root


def write_input(folder: Path, fixture: str, checks: list[str] | None = None) -> dict:
    """Lay out /input the way the validator does for one task file."""
    task = json.loads((ROOT / "fixtures" / "tasks" / f"{fixture}.json").read_text(encoding="utf-8"))
    folder.mkdir(parents=True, exist_ok=True)
    specification = task["specification"].encode()
    (folder / "specification.md").write_bytes(specification)
    manifest = {
        "protocol_version": 1,
        "round_id": "33333333-3333-4333-8333-333333333333",
        "factory_job_id": "11111111-1111-4111-8111-111111111111",
        "judge_job_id": "22222222-2222-4222-8222-222222222222",
        "miner_hotkey": "5GrwvaEF5zXb26Fz9rcQpDWS57CtERHpNehXCPcNoHGKutQY",
        "specification_sha256": hashlib.sha256(specification).hexdigest(),
    }
    (folder / "task.json").write_text(json.dumps(manifest), encoding="utf-8")
    policy = {"protocol_version": 1, "mode": "review", "requirements": task["requirements"]}
    if checks:
        policy["checks"] = checks
    (folder / "evaluation.json").write_text(json.dumps(policy), encoding="utf-8")
    return task


class ScriptedModel:
    """Stands in for the Anthropic client: each role replays its scripted turns.

    A script is a list of runs; a run is a list of turns; a turn is either the final text (str) or a list
    of (tool name, input) calls. A role started more often than it has runs replays its last run.
    """

    def __init__(self, scripts: dict[str, list[list]]) -> None:
        self.scripts = scripts
        self.runs: dict[str, int] = {}
        self.requests: list[dict] = []
        self.messages = self

    def with_options(self, **options: object) -> "ScriptedModel":
        return self

    def create(self, **request):
        self.requests.append(request)
        role = next(name for name, marker in ROLE_MARKERS.items() if marker in request["system"])
        messages = request["messages"]
        if len(messages) == 1:
            self.runs[role] = self.runs.get(role, 0) + 1
        runs = self.scripts[role]
        turns = runs[min(self.runs[role], len(runs)) - 1]
        turn = turns[sum(m["role"] == "assistant" for m in messages)]
        if callable(turn):
            turn = turn()
        if isinstance(turn, str):
            content, stop = [SimpleNamespace(type="text", text=turn)], "end_turn"
        else:
            content = [
                SimpleNamespace(type="tool_use", id=f"toolu_{len(self.requests)}_{i}", name=name, input=arguments)
                for i, (name, arguments) in enumerate(turn)
            ]
            stop = "tool_use"
        usage = SimpleNamespace(input_tokens=100, output_tokens=50, cache_read_input_tokens=0, cache_creation_input_tokens=0)
        return SimpleNamespace(content=content, stop_reason=stop, usage=usage, model=request["model"])


def writes(files: dict[str, str]) -> list[tuple[str, dict]]:
    return [("write_file", {"path": path, "content": content}) for path, content in files.items()]


@pytest.fixture
def factory_env(tmp_path, monkeypatch):
    """Point the factory at temporary /input, /output and work folders, without streaming."""
    folders = SimpleNamespace(input=tmp_path / "input", output=tmp_path / "output", work=tmp_path / "work")
    folders.output.mkdir()
    monkeypatch.setenv("FACTORY_INPUT_DIR", str(folders.input))
    monkeypatch.setenv("FACTORY_OUTPUT_DIR", str(folders.output))
    monkeypatch.setenv("FACTORY_WORK_DIR", str(folders.work))
    monkeypatch.setenv("FACTORY_STREAM", "0")
    monkeypatch.setenv("FACTORY_BROWSER_CHECKS", "0")
    for name in ("ANTHROPIC_BASE_URL", "CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    return folders
