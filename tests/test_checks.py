"""The model-free verifier and the fixture acceptance checks, on working, partial and broken projects."""

import hashlib
import json

import pytest
from acceptance import CHECKERS, score
from conftest import write_input, write_project
from variants import VARIANTS

from fhfactory.output import publish
from fhfactory.protocol import InputError, load_task
from fhfactory.tools import Toolbox
from fhfactory.verify import tool_works, verify


def checked(tmp_path, files: dict[str, str]):
    project = write_project(tmp_path / "project", files)
    return verify(project, tmp_path, tmp_path / "scratch", browser=False)


@pytest.mark.parametrize("fixture", ["todo", "samplelib"])
def test_acceptance_ranks_working_above_partial_above_broken(tmp_path, fixture):
    scores = {
        variant: score(CHECKERS[fixture](write_project(tmp_path / variant, files)))
        for variant, files in VARIANTS[fixture].items()
    }

    assert scores["working"] == 1.0
    assert scores["working"] > scores["partial"] > scores["broken"]


@pytest.mark.parametrize("fixture", ["shopping-list", "unit-converter"])
def test_site_acceptance_in_a_browser(tmp_path, fixture):
    pytest.importorskip("playwright")
    scores = {
        variant: score(CHECKERS[fixture](write_project(tmp_path / variant, files)))
        for variant, files in VARIANTS[fixture].items()
    }
    if scores["working"] is None:
        pytest.skip("Chromium is not installed")

    assert scores["working"] == 1.0
    assert scores["working"] > scores["partial"] > scores["broken"]


@pytest.mark.parametrize("fixture", list(VARIANTS))
def test_verifier_accepts_every_working_project(tmp_path, fixture):
    report = checked(tmp_path, VARIANTS[fixture]["working"])

    assert (report.errors, report.warnings) == ([], [])


def test_verifier_finds_the_missing_script_of_the_broken_converter(tmp_path):
    report = checked(tmp_path, VARIANTS["unit-converter"]["broken"])

    assert report.errors == ['index.html: <script src="js/converter.js"> points to a file that does not exist']


def test_verifier_rejects_resources_from_the_internet(tmp_path):
    page = VARIANTS["shopping-list"]["working"]["index.html"].replace(
        "<script>", '<script src="https://cdn.jsdelivr.net/npm/widget.js"></script>\n<script>', 1
    )

    report = checked(tmp_path, {"index.html": page})

    assert len(report.errors) == 1 and "from the internet" in report.errors[0]


def test_verifier_reports_python_defects(tmp_path):
    files = {
        "app.py": "import requests\n\nprint(requests.__version__)\n",
        "broken.py": "def f(:\n",
        "test_app.py": "def test_fails():\n    assert 1 == 2\n",
    }

    report = checked(tmp_path, files)

    assert [e.split(":")[0].split("\n")[0] for e in report.errors] == [
        "broken.py does not parse",
        "the project's own Python tests fail",
    ]
    assert [w.split(",")[0] for w in report.warnings] == ["app.py imports requests"]


def test_verifier_reports_javascript_syntax_errors(tmp_path):
    if not tool_works("node"):
        pytest.skip("node is not installed")

    report = checked(tmp_path, {"index.js": "function ( {\n"})

    assert len(report.errors) == 1 and report.errors[0].startswith("index.js has a JavaScript syntax error")


def test_empty_project_is_an_error(tmp_path):
    assert checked(tmp_path, {}).errors == ["the project is empty"]


def test_publish_replaces_the_previous_checkpoint_and_leaves_caches_out(tmp_path):
    output = write_project(tmp_path / "output", {"old.py": "", "pkg/stale.py": ""})
    project = write_project(
        tmp_path / "project", {"main.py": "print(1)\n", "pkg/a.py": "", "__pycache__/main.pyc": "", "node_modules/x/i.js": ""}
    )

    published = publish(project, output)

    assert published == ["main.py", "pkg/a.py"]
    assert sorted(p.relative_to(output).as_posix() for p in output.rglob("*") if p.is_file()) == ["main.py", "pkg/a.py"]


def test_tools_stay_inside_their_root_and_kill_slow_commands(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    toolbox = Toolbox(root=root, home=tmp_path, command_timeout=1)

    results = [
        toolbox.call("write_file", {"path": "../escape.txt", "content": "x"}),
        toolbox.call("write_file", {"path": "a/b.txt", "content": "x"}),
        toolbox.call("read_file", {"path": "a/b.txt"}),
        toolbox.call("format_disk", {}),
    ]
    slow, failed = toolbox.call("run_command", {"command": "sleep 30", "timeout_seconds": 30})

    assert results == [
        ("ValueError: ../escape.txt is outside the working directory", True),
        ("wrote a/b.txt (1 bytes)", False),
        ("x", False),
        ("unknown tool format_disk", True),
    ]
    assert slow.startswith("exit code: 124") and not failed
    assert not (tmp_path / "escape.txt").exists()


def test_task_is_loaded_with_its_frozen_requirements(tmp_path):
    fixture = write_input(tmp_path, "todo", checks=["visual-v1"])

    task = load_task(tmp_path)

    assert (task.specification, task.requirements, task.checks) == (
        fixture["specification"],
        fixture["requirements"],
        ["visual-v1"],
    )


@pytest.mark.parametrize(
    "change, message",
    [
        ({"protocol_version": 2}, "unsupported protocol_version 2"),
        ({"specification_sha256": "0" * 64}, "specification.md does not match task.json's specification_sha256"),
        ({"miner_hotkey": ""}, "task.json lacks miner_hotkey"),
    ],
)
def test_invalid_manifest_is_refused(tmp_path, change, message):
    write_input(tmp_path, "todo")
    manifest = json.loads((tmp_path / "task.json").read_text())
    (tmp_path / "task.json").write_text(json.dumps({**manifest, **change}))

    with pytest.raises(InputError, match=message):
        load_task(tmp_path)


def test_duplicate_manifest_keys_are_refused(tmp_path):
    write_input(tmp_path, "todo")
    digest = hashlib.sha256((tmp_path / "specification.md").read_bytes()).hexdigest()
    (tmp_path / "task.json").write_text(f'{{"protocol_version": 1, "protocol_version": 1, "specification_sha256": "{digest}"}}')

    with pytest.raises(InputError, match="duplicate JSON key 'protocol_version'"):
        load_task(tmp_path)


def test_text_the_specification_quotes_but_the_project_lacks_is_a_warning(tmp_path):
    page = '<title>Unit converter</title><meta name="viewport" content="width=device-width"><h1>Unit converter</h1>'
    root = write_project(tmp_path / "project", {"index.html": page})
    specification = 'The heading is "Unit converter", the button says "To miles" and "10 km = 6.21 mi" is shown.'

    report = verify(root, tmp_path / "home", tmp_path / "scratch", browser=False, specification=specification)

    assert [warning.split("`")[1] for warning in report.warnings] == ["To miles"]


def test_edit_file_replaces_exactly_one_occurrence(tmp_path):
    root = write_project(tmp_path / "project", {"main.py": "a = 1\nb = 1\n"})
    box = Toolbox(root=root, home=tmp_path / "home", command_timeout=30)

    results = [
        box.call("edit_file", {"path": "main.py", "old_text": "a = 1", "new_text": "a = 2"}),
        box.call("edit_file", {"path": "main.py", "old_text": "= ", "new_text": "=="}),
    ]

    assert (results, (root / "main.py").read_text(encoding="utf-8")) == (
        [
            ("edited main.py", False),
            ("ValueError: old_text occurs 2 times in the file; it must occur exactly once", True),
        ],
        "a = 2\nb = 1\n",
    )


def test_code_spans_and_commands_are_not_mistaken_for_required_text(tmp_path):
    root = write_project(tmp_path / "project", {"tool.py": "def evaluate(text): ...\n"})
    specification = (
        "Run it as `python tool.py FILE --json`. `evaluate` and `parse` are exported, with the usual "
        'precedence where `^` binds tighter. An empty value `""` is allowed.'
    )

    report = verify(root, tmp_path / "home", tmp_path / "scratch", browser=False, specification=specification)

    assert [warning.split("`")[1] for warning in report.warnings] == ["parse"]


def test_published_scripts_with_a_shebang_stay_executable(tmp_path):
    project = write_project(tmp_path / "project", {"bin/tool.js": "#!/usr/bin/env node\n", "lib.js": "export {}\n"})

    publish(project, tmp_path / "output")

    modes = {name: (tmp_path / "output" / name).stat().st_mode & 0o777 for name in ("bin/tool.js", "lib.js")}
    assert modes == {"bin/tool.js": 0o755, "lib.js": 0o644}
