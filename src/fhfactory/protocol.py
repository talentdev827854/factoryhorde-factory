"""The factory-v1 input contract: /input/specification.md, task.json and the optional evaluation.json."""

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path

PROTOCOL_VERSION = 1
MAX_RECORD_BYTES = 1024 * 1024
MANIFEST_FIELDS = ("factory_job_id", "judge_job_id", "miner_hotkey", "round_id", "specification_sha256")


class InputError(Exception):
    """The input volume does not hold a valid task."""


@dataclass
class Task:
    specification: str
    manifest: dict[str, object]
    # Frozen scoring policy the validator publishes beside the task; absent in customer builds.
    requirements: list[str] = field(default_factory=list)
    weights: list[int] = field(default_factory=list)
    checks: list[str] = field(default_factory=list)


def _unique_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    record: dict[str, object] = {}
    for key, value in pairs:
        if key in record:
            raise InputError(f"duplicate JSON key {key!r}")
        record[key] = value
    return record


def _read(path: Path) -> bytes:
    if path.is_symlink() or not path.is_file():
        raise InputError(f"{path.name} is missing or not a regular file")
    data = path.read_bytes()
    if len(data) > MAX_RECORD_BYTES:
        raise InputError(f"{path.name} is larger than {MAX_RECORD_BYTES} bytes")
    return data


def _read_json(path: Path) -> dict[str, object]:
    try:
        record = json.loads(_read(path), object_pairs_hook=_unique_keys)
    except (ValueError, UnicodeDecodeError) as error:
        raise InputError(f"{path.name} is not valid JSON: {error}") from error
    if not isinstance(record, dict):
        raise InputError(f"{path.name} is not a JSON object")
    return record


def _strings(value: object) -> list[str]:
    return [item for item in value if isinstance(item, str)] if isinstance(value, list) else []


def load_task(input_dir: Path) -> Task:
    raw = _read(input_dir / "specification.md")
    try:
        specification = raw.decode("utf-8")
    except UnicodeDecodeError as error:
        raise InputError("specification.md is not UTF-8") from error
    if not specification.strip():
        raise InputError("specification.md is empty")

    manifest = _read_json(input_dir / "task.json")
    if manifest.get("protocol_version") != PROTOCOL_VERSION:
        raise InputError(f"unsupported protocol_version {manifest.get('protocol_version')!r}")
    for name in MANIFEST_FIELDS:
        if not isinstance(manifest.get(name), str) or not manifest[name]:
            raise InputError(f"task.json lacks {name}")
    digest = hashlib.sha256(raw).hexdigest()
    if manifest["specification_sha256"] != digest:
        raise InputError("specification.md does not match task.json's specification_sha256")

    task = Task(specification=specification, manifest=manifest)
    policy_path = input_dir / "evaluation.json"
    if policy_path.exists():
        policy = _read_json(policy_path)
        task.requirements = _strings(policy.get("requirements"))
        weights = policy.get("weights")
        if isinstance(weights, list) and all(isinstance(w, int) for w in weights):
            task.weights = weights
        task.checks = _strings(policy.get("checks"))
    return task
