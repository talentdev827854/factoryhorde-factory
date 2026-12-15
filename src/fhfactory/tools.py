"""The tools agents work with: files below one root and bounded shell commands run from it."""

import os
import signal
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

MAX_TOOL_OUTPUT = 12_000
MAX_READ_BYTES = 200_000
IGNORED_DIRS = {"node_modules", ".venv", "venv", "__pycache__", ".pytest_cache", ".git", ".mypy_cache", ".ruff_cache"}
# Never handed to generated code or to commands a model chose.
SECRET_ENV_MARKERS = ("ANTHROPIC", "CLAUDE", "OPENROUTER", "API_KEY", "TOKEN", "SECRET", "PASSWORD")

SCHEMAS = {
    "write_file": {
        "description": "Create or replace a text file. Parent folders are created. Paths are relative to the working directory.",
        "input_schema": {
            "type": "object",
            "properties": {"path": {"type": "string"}, "content": {"type": "string"}},
            "required": ["path", "content"],
        },
    },
    "edit_file": {
        "description": (
            "Replace one exact piece of text in an existing file. old_text must occur exactly once; include "
            "enough surrounding text to make it unique. Prefer this to rewriting a whole file for a small change."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"path": {"type": "string"}, "old_text": {"type": "string"}, "new_text": {"type": "string"}},
            "required": ["path", "old_text", "new_text"],
        },
    },
    "read_file": {
        "description": "Read a text file, relative to the working directory.",
        "input_schema": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]},
    },
    "delete_file": {
        "description": "Delete a file, relative to the working directory.",
        "input_schema": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]},
    },
    "list_files": {
        "description": "List every file below the working directory with its size.",
        "input_schema": {"type": "object", "properties": {}},
    },
    "run_command": {
        "description": (
            "Run a command with /bin/sh (plain POSIX sh, no bash extensions) from the working directory and "
            "get its exit code, stdout and stderr. For a local server, let the system pick a free port. "
            "There is no internet and nothing can be installed. Start servers in the background with output "
            "redirected, and keep every command short: it is killed at the timeout."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "command": {"type": "string"},
                "timeout_seconds": {"type": "integer", "description": "Default 60, at most the factory's limit."},
            },
            "required": ["command"],
        },
    },
}


def clean_env(home: Path) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not any(marker in k.upper() for marker in SECRET_ENV_MARKERS)}
    # Playwright looks for its browsers under HOME, which is replaced below.
    env.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(Path.home() / ".cache" / "ms-playwright"))
    env.update(HOME=str(home), PYTHONDONTWRITEBYTECODE="1", PYTHONUNBUFFERED="1", NO_COLOR="1", CI="1")
    # `python` in a command is the interpreter the factory itself runs on.
    env["PATH"] = os.pathsep.join([str(Path(sys.executable).parent), env.get("PATH", "")])
    return env


def clip(text: str, limit: int = MAX_TOOL_OUTPUT) -> str:
    if len(text) <= limit:
        return text
    half = limit // 2
    return f"{text[:half]}\n... [{len(text) - limit} characters omitted] ...\n{text[-half:]}"


def run(command: str, cwd: Path, timeout: float, home: Path) -> tuple[int, str]:
    """Run a shell command in its own process group, killing the whole group at the timeout."""
    posix = os.name == "posix"
    process = subprocess.Popen(
        ["/bin/sh", "-c", command] if posix else command,
        shell=not posix,
        cwd=cwd,
        env=clean_env(home),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        errors="replace",
        start_new_session=posix,
    )
    try:
        output, _ = process.communicate(timeout=timeout)
        return process.returncode, output
    except subprocess.TimeoutExpired:
        if posix:
            os.killpg(process.pid, signal.SIGKILL)
        else:
            process.kill()
        output, _ = process.communicate()
        return 124, f"{output}\n[killed after {timeout:.0f}s]"


@dataclass
class Toolbox:
    """Tools bound to one root. `names` selects which of them a role gets."""

    root: Path
    home: Path
    command_timeout: int
    names: tuple[str, ...] = tuple(SCHEMAS)
    # Folders outside the root that read_file may also read, such as the project for the test engineer.
    readable: tuple[Path, ...] = ()

    @property
    def schemas(self) -> list[dict]:
        return [{"name": name, **SCHEMAS[name]} for name in self.names]

    def _path(self, relative: object, reading: bool = False) -> Path:
        if not isinstance(relative, str) or not relative.strip():
            raise ValueError("path must be a non-empty string")
        path = (self.root / relative).resolve()
        allowed = [self.root.resolve(), *(folder.resolve() for folder in self.readable if reading)]
        if not any(path == folder or folder in path.parents for folder in allowed):
            raise ValueError(f"{relative} is outside the working directory")
        return path

    def files(self) -> list[tuple[str, int]]:
        found = []
        for path in sorted(self.root.rglob("*")):
            relative = path.relative_to(self.root)
            if path.is_file() and not path.is_symlink() and not IGNORED_DIRS.intersection(relative.parts):
                found.append((relative.as_posix(), path.stat().st_size))
        return found

    def call(self, name: str, arguments: object) -> tuple[str, bool]:
        """Run one tool call. Returns its result text and whether it is an error."""
        if name not in self.names:
            return f"unknown tool {name}", True
        if not isinstance(arguments, dict):
            return "tool input must be a JSON object", True
        try:
            return getattr(self, f"_{name}")(arguments), False
        except (ValueError, OSError, UnicodeDecodeError) as error:
            return f"{type(error).__name__}: {error}", True

    def _write_file(self, arguments: dict) -> str:
        content = arguments.get("content")
        if not isinstance(content, str):
            raise ValueError("content must be a string")
        path = self._path(arguments.get("path"))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8", newline="\n")
        return f"wrote {path.relative_to(self.root.resolve()).as_posix()} ({len(content.encode())} bytes)"

    def _edit_file(self, arguments: dict) -> str:
        old, new = arguments.get("old_text"), arguments.get("new_text")
        if not isinstance(old, str) or not isinstance(new, str) or not old:
            raise ValueError("old_text must be a non-empty string and new_text a string")
        path = self._path(arguments.get("path"))
        content = path.read_text(encoding="utf-8")
        found = content.count(old)
        if found != 1:
            raise ValueError(f"old_text occurs {found} times in the file; it must occur exactly once")
        path.write_text(content.replace(old, new), encoding="utf-8", newline="\n")
        return f"edited {path.relative_to(self.root.resolve()).as_posix()}"

    def _read_file(self, arguments: dict) -> str:
        path = self._path(arguments.get("path"), reading=True)
        if path.stat().st_size > MAX_READ_BYTES:
            raise ValueError("file is too large to read whole; inspect it with run_command")
        return path.read_text(encoding="utf-8")

    def _delete_file(self, arguments: dict) -> str:
        self._path(arguments.get("path")).unlink()
        return "deleted"

    def _list_files(self, arguments: dict) -> str:
        return "\n".join(f"{name}  {size} bytes" for name, size in self.files()) or "(no files)"

    def _run_command(self, arguments: dict) -> str:
        command = arguments.get("command")
        if not isinstance(command, str) or not command.strip():
            raise ValueError("command must be a non-empty string")
        requested = arguments.get("timeout_seconds")
        timeout = min(requested, self.command_timeout) if isinstance(requested, int) and requested > 0 else 60
        code, output = run(command, self.root, timeout, self.home)
        return f"exit code: {code}\n{clip(output)}"
