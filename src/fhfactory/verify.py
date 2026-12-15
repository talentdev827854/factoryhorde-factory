"""Checks of the generated project that no model takes part in.

They mirror what the judge observes in its offline sandbox: files that parse, pages whose local assets
exist, nothing fetched from the internet, the project's own tests, and pages that load in Chromium without
errors or horizontal overflow. An "error" is a defect to repair; a "warning" is advice for the next agent.
"""

import ast
import functools
import html
import json
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path

from fhfactory.tools import IGNORED_DIRS, clean_env, clip, run

MAX_FILES = 4096
MAX_BYTES = 64 * 1024 * 1024
EXTERNAL = ("http://", "https://", "//")
SKIPPED_SCHEMES = ("data:", "mailto:", "tel:", "javascript:", "blob:", "#")
ASSET_ATTRIBUTES = {
    "script": ("src",),
    "link": ("href",),
    "img": ("src",),
    "source": ("src",),
    "video": ("src", "poster"),
    "audio": ("src",),
    "iframe": ("src",),
    "a": ("href",),
}
JS_SUFFIXES = (".js", ".mjs", ".cjs")
CODE_SPAN = re.compile(r"`([^`\n]+)`")
QUOTED = re.compile(r'"([^"\n]{3,60})"|“([^”\n]{3,60})”')
MAX_QUOTED_WARNINGS = 10


@dataclass
class Report:
    kinds: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors

    def text(self) -> str:
        lines = [f"ERROR: {e}" for e in self.errors] + [f"warning: {w}" for w in self.warnings]
        return "\n".join(lines) or "no defects found"


class _Page(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.references: list[tuple[str, str, str]] = []
        self.inline_scripts: list[str] = []
        self.has_viewport = False
        self.has_title = False
        self._script: list[str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = {name: value or "" for name, value in attrs}
        for attribute in ASSET_ATTRIBUTES.get(tag, ()):
            if values.get(attribute):
                self.references.append((tag, attribute, values[attribute].strip()))
        if tag == "meta" and values.get("name", "").lower() == "viewport":
            self.has_viewport = True
        if tag == "title":
            self.has_title = True
        if tag == "script" and not values.get("src") and values.get("type", "text/javascript") in (
            "",
            "text/javascript",
            "module",
            "application/javascript",
        ):
            self._script = []

    def handle_data(self, data: str) -> None:
        if self._script is not None:
            self._script.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag == "script" and self._script is not None:
            self.inline_scripts.append("".join(self._script))
            self._script = None


@functools.cache
def tool_works(name: str) -> bool:
    """Whether a tool is installed and actually runs; being on the PATH is not enough."""
    if shutil.which(name) is None:
        return False
    try:
        return subprocess.run([name, "--version"], capture_output=True, timeout=20, check=False).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def project_files(root: Path) -> list[Path]:
    return [
        path
        for path in sorted(root.rglob("*"))
        if path.is_file() and not IGNORED_DIRS.intersection(path.relative_to(root).parts)
    ]


def _check_tree(root: Path, files: list[Path], report: Report) -> None:
    if not files:
        report.errors.append("the project is empty")
    for path in root.rglob("*"):
        if path.is_symlink():
            report.errors.append(f"{path.relative_to(root).as_posix()} is a symlink; the judge rejects them")
    if len(files) > MAX_FILES:
        report.errors.append(f"{len(files)} files; the judge accepts at most {MAX_FILES}")
    if sum(path.stat().st_size for path in files) > MAX_BYTES:
        report.errors.append("the project is larger than 64 MiB")


def _declared_python_dependencies(root: Path) -> str:
    return "".join(
        path.read_text(encoding="utf-8", errors="replace").lower().replace("_", "-")
        for path in (root / "requirements.txt", root / "pyproject.toml", root / "setup.py", root / "setup.cfg")
        if path.is_file()
    )


def _check_python(root: Path, files: list[Path], report: Report) -> None:
    local = {path.stem for path in files if path.suffix == ".py"} | {
        path.parent.name for path in files if path.name == "__init__.py"
    }
    declared = _declared_python_dependencies(root)
    for path in files:
        if path.suffix != ".py":
            continue
        name = path.relative_to(root).as_posix()
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=name)
        except (SyntaxError, UnicodeDecodeError) as error:
            report.errors.append(f"{name} does not parse: {error}")
            continue
        for node in ast.walk(tree):
            modules = []
            if isinstance(node, ast.Import):
                modules = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                modules = [node.module]
            for module in modules:
                top = module.split(".")[0]
                if top in sys.stdlib_module_names or top in local:
                    continue
                if top.lower().replace("_", "-") not in declared:
                    report.warnings.append(
                        f"{name} imports {top}, which is neither standard library nor declared in "
                        "requirements.txt or pyproject.toml; the judge can only install declared dependencies"
                    )


def _node_check(script: Path, label: str, home: Path, report: Report) -> None:
    code, output = run(f'node --check "{script}"', script.parent, 30, home)
    if code != 0:
        report.errors.append(f"{label} has a JavaScript syntax error:\n{clip(output, 1500)}")


def _check_javascript(root: Path, files: list[Path], home: Path, report: Report) -> None:
    scripts = [path for path in files if path.suffix in JS_SUFFIXES]
    if not scripts:
        return
    if not tool_works("node"):
        report.skipped.append("JavaScript syntax (node is not installed)")
        return
    for path in scripts:
        _node_check(path, path.relative_to(root).as_posix(), home, report)


def _check_package_json(root: Path, report: Report) -> None:
    path = root / "package.json"
    if not path.is_file():
        return
    try:
        package = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as error:
        report.errors.append(f"package.json is not valid JSON: {error}")
        return
    for group in ("dependencies", "devDependencies"):
        for name, version in (package.get(group) or {}).items():
            if isinstance(version, str) and version.startswith(("file:", "git", "http", "link:")):
                report.warnings.append(f"package.json {group}.{name} is not a registry version; the judge cannot install it")


def _check_site(root: Path, files: list[Path], home: Path, scratch: Path, report: Report) -> None:
    has_node = tool_works("node")
    for path in files:
        if path.suffix not in (".html", ".htm"):
            continue
        name = path.relative_to(root).as_posix()
        page = _Page()
        page.feed(path.read_text(encoding="utf-8", errors="replace"))
        for tag, attribute, target in page.references:
            if target.startswith(SKIPPED_SCHEMES):
                continue
            if target.startswith(EXTERNAL):
                if tag != "a":
                    report.errors.append(
                        f"{name}: <{tag} {attribute}> loads {target} from the internet; the judge runs offline, "
                        "so the request fails. Bundle the resource in the project"
                    )
                continue
            clean = target.split("#")[0].split("?")[0]
            if not clean:
                continue
            resolved = (root / clean.lstrip("/")) if clean.startswith("/") else (path.parent / clean)
            if resolved.is_dir():
                resolved = resolved / "index.html"
            if not resolved.is_file():
                report.errors.append(f"{name}: <{tag} {attribute}=\"{target}\"> points to a file that does not exist")
        if not page.has_viewport:
            report.warnings.append(f"{name} has no <meta name=\"viewport\">; it will not fit a 390px mobile screen")
        if not page.has_title:
            report.warnings.append(f"{name} has no <title>")
        if has_node:
            for index, source in enumerate(page.inline_scripts):
                if source.strip():
                    script = scratch / f"inline-{path.stem}-{index}.mjs"
                    script.write_text(source, encoding="utf-8")
                    _node_check(script, f"{name} inline script {index + 1}", home, report)
    for path in files:
        if path.suffix == ".css" and any(marker in path.read_text(encoding="utf-8", errors="replace") for marker in ("url(http", "@import url(http", "url(//")):
            report.errors.append(f"{path.relative_to(root).as_posix()} loads a resource from the internet; bundle it instead")


def _check_quoted_texts(root: Path, files: list[Path], specification: str, report: Report) -> None:
    """Texts the specification puts in quotes or backticks are usually exact names, labels or messages."""
    # Code spans first, so a quote inside one is not paired with a quote outside it. A span with a space
    # is usually a command line or an example, which no file contains.
    spans = CODE_SPAN.findall(specification)
    prose = CODE_SPAN.sub(" ", specification)
    quoted = {span for span in spans if " " not in span and 2 <= len(span) <= 60}
    quoted |= {next(group for group in match.groups() if group) for match in QUOTED.finditer(prose)}
    # A quote with a number in it is mostly an example of computed output.
    quoted = {
        text
        for text in quoted
        if any(character.isalpha() for character in text) and not any(character.isdigit() for character in text)
    }
    if not quoted:
        return
    corpus = "\n".join(
        f"{path.relative_to(root).as_posix()}\n{path.read_text(encoding='utf-8', errors='replace')}"
        for path in files
        if path.stat().st_size < 1_000_000
    )
    missing = sorted(text for text in quoted if text not in corpus and html.escape(text) not in corpus)
    for text in missing[:MAX_QUOTED_WARNINGS]:
        report.warnings.append(
            f"the specification quotes `{text}`, but no project file contains that exact text. If it is a "
            "file name, label, message, command or identifier the project must have, use it exactly; "
            "ignore this if it is only an example of user input"
        )


def _browser_check(root: Path, home: Path, scratch: Path, screenshots: Path | None, report: Report) -> None:
    script = Path(__file__).with_name("browser_check.py")
    result_path = scratch / "browser.json"
    result_path.unlink(missing_ok=True)
    command = [sys.executable, str(script), str(root), str(result_path)]
    if screenshots:
        shutil.rmtree(screenshots, ignore_errors=True)
        screenshots.mkdir(parents=True)
        command.append(str(screenshots))
    try:
        subprocess.run(
            command,
            cwd=scratch,
            timeout=150,
            capture_output=True,
            env=clean_env(home),
            check=False,
        )
        result = json.loads(result_path.read_text(encoding="utf-8"))
    except (subprocess.TimeoutExpired, OSError, ValueError) as error:
        report.skipped.append(f"browser check ({type(error).__name__})")
        return
    if result.get("unavailable"):
        report.skipped.append(f"browser check ({result['unavailable']})")
        return
    report.errors.extend(result["errors"])
    report.warnings.extend(result["warnings"])


def _run_project_tests(root: Path, files: list[Path], home: Path, timeout: int, report: Report) -> None:
    """Run the tests the project itself ships, when it ships any."""
    names = [path.name for path in files]
    if any(name.startswith("test_") and name.endswith(".py") or name.endswith("_test.py") for name in names):
        code, output = run(f'"{sys.executable}" -m pytest -q -x -p no:cacheprovider', root, timeout, home)
        if code not in (0, 5):
            report.errors.append(f"the project's own Python tests fail:\n{clip(output, 3000)}")
    package = root / "package.json"
    if package.is_file() and tool_works("npm"):
        try:
            manifest = json.loads(package.read_text(encoding="utf-8"))
        except ValueError:
            return
        needs_install = bool(manifest.get("dependencies") or manifest.get("devDependencies"))
        script = (manifest.get("scripts") or {}).get("test", "")
        if script and "no test specified" not in script:
            if needs_install and not (root / "node_modules").is_dir():
                report.skipped.append("npm test (dependencies cannot be installed without a registry)")
                return
            code, output = run("npm test --silent", root, timeout, home)
            if code != 0:
                report.errors.append(f"npm test fails:\n{clip(output, 3000)}")


def verify(
    root: Path,
    home: Path,
    scratch: Path,
    command_timeout: int = 120,
    browser: bool = True,
    specification: str = "",
    screenshots: Path | None = None,
) -> Report:
    scratch.mkdir(parents=True, exist_ok=True)
    report = Report()
    files = project_files(root)
    _check_tree(root, files, report)
    _check_quoted_texts(root, files, specification, report)
    suffixes = {path.suffix for path in files}
    is_site = any(path.suffix in (".html", ".htm") for path in files)
    if ".py" in suffixes:
        report.kinds.append("python")
        _check_python(root, files, report)
    if (root / "package.json").is_file() or (suffixes.intersection(JS_SUFFIXES) and not is_site):
        report.kinds.append("node")
    _check_package_json(root, report)
    _check_javascript(root, files, home, report)
    if is_site:
        report.kinds.append("website")
        _check_site(root, files, home, scratch, report)
        if browser:
            _browser_check(root, home, scratch, screenshots, report)
        else:
            report.skipped.append("browser check (disabled)")
    _run_project_tests(root, files, home, command_timeout, report)
    return report
