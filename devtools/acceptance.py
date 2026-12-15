"""Black-box acceptance checks for the four public fixture tasks, one result per frozen requirement.

They are development tools: the test suite and `devtools/run_fixture.py` use them to grade a generated
project against the task's real requirements. They are not part of the factory and never ship in a project.
Website behavior needs Playwright with Chromium; without it those requirements are reported as "skip".
"""

import ast
import functools
import http.server
import json
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path


@dataclass
class Check:
    requirement: int  # 1-based index into the task's requirements
    status: str  # "pass", "fail" or "skip"
    detail: str = ""


def _result(requirement: int, passed: bool, detail: str = "") -> Check:
    return Check(requirement, "pass" if passed else "fail", detail)


def _stdlib_only(root: Path) -> bool:
    local = {p.stem for p in root.rglob("*.py")} | {p.parent.name for p in root.rglob("__init__.py")}
    for path in root.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names = []
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                names = [node.module]
            if any(n.split(".")[0] not in sys.stdlib_module_names | local for n in names):
                return False
    return True


def check_todo(project: Path) -> list[Check]:
    with tempfile.TemporaryDirectory() as temporary:
        work = Path(temporary) / "p"
        shutil.copytree(project, work)

        def cli(*args: str) -> subprocess.CompletedProcess[str]:
            return subprocess.run(
                [sys.executable, "main.py", *args], cwd=work, capture_output=True, text=True, timeout=20, check=False
            )

        def line_of(text: str) -> str:
            return next((line for line in cli("list").stdout.splitlines() if text in line), "")

        def identity(text: str) -> str:
            found = re.search(r"\d+", line_of(text))
            return found.group() if found else "1"

        if not (work / "main.py").is_file():
            return [_result(i, False, "main.py is missing") for i in range(1, 7)] + [
                _result(7, (work / "README.md").is_file())
            ]
        added = cli("add", "buy", "milk")
        cli("add", "feed", "cat")
        listed = cli("list").stdout
        stored = list(work.glob("*.json"))
        before = line_of("buy milk")
        done = cli("done", identity("buy milk"))
        after = line_of("buy milk")
        removed = cli("remove", identity("feed cat"))
        final = cli("list").stdout
        readme = (work / "README.md").read_text(encoding="utf-8") if (work / "README.md").is_file() else ""
        return [
            _result(1, _stdlib_only(work) and [p.name for p in work.glob("*.py") if not p.name.startswith("test")] == ["main.py"]),
            _result(2, bool(stored) and "buy milk" in listed and "feed cat" in listed, f"json files: {len(stored)}"),
            _result(3, added.returncode == 0 and "buy milk" in listed, added.stderr[-200:]),
            _result(4, "buy milk" in listed and "feed cat" in listed, listed[-200:]),
            _result(5, done.returncode == 0 and bool(after) and after != before, f"{before!r} -> {after!r}"),
            _result(6, removed.returncode == 0 and "feed cat" not in final and "buy milk" in final, final[-200:]),
            _result(7, "main.py" in readme and len(readme) > 80),
        ]


SAMPLELIB_PROBE = """
import json, sys
sys.path[:0] = [sys.argv[1], sys.argv[1] + "/src"]
out = {}
try:
    import samplelib
    out[1] = samplelib.mean([1, 2, 3]) == 2 and samplelib.mean([-1.5, 2.5]) == 0.5 and samplelib.mean([1, 2]) == 1.5
    try:
        samplelib.mean([])
        out[2] = False
    except ValueError:
        out[2] = True
    out[3] = (samplelib.unique([3, 1, 3, 2, 1]) == [3, 1, 2] and samplelib.unique([]) == []
              and samplelib.unique(["b", "a", "b"]) == ["b", "a"])
    numbers, values = [4, 2], [2, 2, 1]
    samplelib.mean(numbers); result = samplelib.unique(values)
    out[4] = numbers == [4, 2] and values == [2, 2, 1] and result is not values
except Exception as error:
    out["error"] = repr(error)
print(json.dumps(out))
"""


def check_samplelib(project: Path) -> list[Check]:
    run = subprocess.run(
        [sys.executable, "-c", SAMPLELIB_PROBE, str(project)], capture_output=True, text=True, timeout=30, check=False
    )
    try:
        observed = json.loads(run.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        observed = {"error": run.stderr[-300:]}
    detail = str(observed.get("error", ""))
    checks = [_result(i, observed.get(str(i)) is True, detail) for i in (1, 2, 3)]
    return [*checks, _result(4, observed.get("4") is True and _stdlib_only(project), detail)]


class _Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        pass


def _with_browser(project: Path, count: int, drive: Callable[[object, str, list[str]], list[Check]]) -> list[Check]:
    """Serve the site and hand a fresh page to `drive`; every requirement is skipped without a browser."""
    try:
        from playwright.sync_api import Error, sync_playwright
    except ImportError:
        return [Check(i, "skip", "playwright is not installed") for i in range(1, count + 1)]
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(_Quiet, directory=str(project)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(args=["--no-sandbox"])
            page = browser.new_page(viewport={"width": 1280, "height": 800})
            page.set_default_timeout(4000)
            problems: list[str] = []
            page.on("pageerror", lambda error: problems.append(str(error)))
            page.on("requestfailed", lambda request: problems.append(request.url))
            page.on("response", lambda r: problems.append(r.url) if r.status >= 400 and "favicon" not in r.url else None)
            try:
                return drive(page, base, problems)
            finally:
                browser.close()
    except Error as error:
        return [Check(i, "skip", f"browser unavailable: {str(error)[:120]}") for i in range(1, count + 1)]
    finally:
        server.shutdown()


def _attempt(requirement: int, action: Callable[[], bool]) -> Check:
    try:
        return _result(requirement, bool(action()))
    except Exception as error:  # a Playwright timeout or assertion is a failed requirement
        return _result(requirement, False, str(error)[:200])


def check_shopping_list(project: Path) -> list[Check]:
    if not (project / "index.html").is_file():
        return [_result(i, False, "index.html is missing") for i in range(1, 6)]

    def drive(page, base: str, problems: list[str]) -> list[Check]:
        page.goto(f"{base}/index.html")
        items = lambda: page.locator("li")  # noqa: E731
        row = lambda text: page.locator("li", has_text=text)  # noqa: E731

        def add(text: str) -> None:
            page.get_by_label("Item").fill(text)
            page.get_by_role("button", name="Add", exact=True).click()

        def loads() -> bool:
            return (
                page.get_by_role("heading", name="Shopping list").is_visible()
                and page.get_by_label("Item").is_visible()
                and page.get_by_role("button", name="Add", exact=True).is_visible()
                and not problems
            )

        def adds() -> bool:
            add("Milk")
            count = items().count()
            add("")
            return row("Milk").is_visible() and items().count() == count == 1

        def removes() -> bool:
            add("Eggs")
            row("Milk").get_by_role("button", name="Remove").click()
            return row("Milk").count() == 0 and row("Eggs").is_visible()

        def persists() -> bool:
            page.reload()
            return row("Eggs").is_visible() and row("Milk").count() == 0

        def mobile() -> bool:
            page.set_viewport_size({"width": 390, "height": 844})
            page.reload()
            overflow = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
            return overflow <= 1 and page.get_by_role("heading", name="Shopping list").is_visible()

        return [_attempt(i, step) for i, step in enumerate((loads, adds, removes, persists, mobile), 1)]

    return _with_browser(project, 5, drive)


def check_unit_converter(project: Path) -> list[Check]:
    missing = [n for n in ("index.html", "about.html", "css/style.css", "js/app.js") if not (project / n).is_file()]
    if missing:
        return [_result(i, False, f"missing {missing}") for i in range(1, 6)]

    def drive(page, base: str, problems: list[str]) -> list[Check]:
        page.goto(f"{base}/index.html")
        body = lambda: page.locator("body").inner_text()  # noqa: E731

        def convert(label: str, value: str, button: str) -> str:
            page.get_by_label(label, exact=True).fill(value)
            page.get_by_role("button", name=button, exact=True).click()
            return body()

        def loads() -> bool:
            return (
                page.get_by_role("heading", name="Unit converter").is_visible()
                and page.get_by_label("Kilometres", exact=True).is_visible()
                and page.get_by_label("Miles", exact=True).is_visible()
                and not problems
            )

        def pages() -> bool:
            page.locator('a[href$="about.html"]').first.click()
            page.wait_for_url("**/about.html")
            page.locator('a[href$="index.html"], a[href="./"], a[href="/"]').first.click()
            page.wait_for_load_state()
            return not problems and page.get_by_role("heading", name="Unit converter").is_visible()

        return [
            _attempt(1, loads),
            _attempt(2, lambda: "10 km = 6.21 mi" in convert("Kilometres", "10", "To miles")),
            _attempt(3, lambda: "10 mi = 16.09 km" in convert("Miles", "10", "To kilometres")),
            _attempt(4, lambda: "Enter a number" in convert("Miles", "abc", "To kilometres") and "Enter a number" in convert("Kilometres", "", "To miles")),
            _attempt(5, pages),
        ]

    return _with_browser(project, 5, drive)


CHECKERS: dict[str, Callable[[Path], list[Check]]] = {
    "todo": check_todo,
    "samplelib": check_samplelib,
    "shopping-list": check_shopping_list,
    "unit-converter": check_unit_converter,
}


def score(checks: list[Check]) -> float | None:
    """Share of the checked requirements that pass; None when none could be checked."""
    decided = [c for c in checks if c.status != "skip"]
    return sum(c.status == "pass" for c in decided) / len(decided) if decided else None
