"""The whole factory, from /input to /output, with a scripted model in place of the inference proxy.

The generated project is graded by the acceptance checks of the real fixture task, never by the script.
"""

import json
from pathlib import Path

import pytest
from acceptance import CHECKERS, score
from conftest import ROOT, ScriptedModel, write_input, writes
from variants import VARIANTS

from fhfactory import agents, pipeline
from fhfactory.cli import main
from fhfactory.pipeline import StopRequested
from fhfactory.verify import Report

APPROVE = json.dumps({"verdicts": [], "defects": [], "approve": True})
REJECT = json.dumps({"verdicts": [], "defects": ["done does not store completion"], "approve": False})


def harness(fixture: str) -> str:
    """A run_checks.py as the test engineer would write it: one PASS/FAIL line per requirement."""
    return f"""import sys
from pathlib import Path

sys.path.insert(0, {str(ROOT / "devtools")!r})
from acceptance import CHECKERS

failed = 0
for check in CHECKERS[{fixture!r}](Path("../project").resolve()):
    print(check.status.upper(), f"R{{check.requirement}}", check.detail)
    failed += check.status == "fail"
raise SystemExit(1 if failed else 0)
"""


def scripts(fixture: str, task: dict, built: str, debugger: list[list], review: str = APPROVE) -> dict:
    requirements = [{"id": f"R{i}", "text": text, "verify": "run it"} for i, text in enumerate(task["requirements"], 1)]
    return {
        "analyst": [[json.dumps({"project_type": "python-cli", "requirements": requirements})]],
        "architect": [["Stack: Python standard library."]],
        "developer": [[writes(VARIANTS[fixture][built]), "Built."]],
        "tester": [[writes({"run_checks.py": harness(fixture)}), [("run_command", {"command": "python run_checks.py"})], "Done."]],
        "debugger": debugger,
        "reviewer": [[[("list_files", {})], review]],
    }


def output_files(folder: Path) -> dict[str, str]:
    return {p.relative_to(folder).as_posix(): p.read_text(encoding="utf-8") for p in sorted(folder.rglob("*")) if p.is_file()}


def report(folders) -> dict:
    return json.loads((folders.work / "report.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("fixture", ["todo", "samplelib"])
def test_partial_project_is_repaired(factory_env, fixture):
    task = write_input(factory_env.input, fixture)
    fix = [[writes(VARIANTS[fixture]["working"]), "Fixed."]]

    code = main(client=ScriptedModel(scripts(fixture, task, "partial", fix)))

    summary = report(factory_env)
    assert (code, [r["defects"] > 0 for r in summary["rounds"]], summary["remaining_defects"], summary["review"]["approve"]) == (
        0,
        [True, False],
        0,
        True,
    )
    assert output_files(factory_env.output) == VARIANTS[fixture]["working"]
    assert score(CHECKERS[fixture](factory_env.output)) == 1.0


def test_broken_project_that_cannot_be_fixed_is_still_delivered(factory_env):
    task = write_input(factory_env.input, "todo")

    code = main(client=ScriptedModel(scripts("todo", task, "broken", [["I could not fix it."]], REJECT)))

    summary = report(factory_env)
    assert code == 0
    assert output_files(factory_env.output) == VARIANTS["todo"]["broken"]
    assert summary["remaining_defects"] > 0
    assert summary["review"]["approve"] is False
    assert score(CHECKERS["todo"](factory_env.output)) < 0.5


def test_fix_that_makes_things_worse_is_not_published(factory_env):
    task = write_input(factory_env.input, "samplelib")
    breaks_it = [[writes(VARIANTS["samplelib"]["broken"]), "Rewrote it."]]

    code = main(client=ScriptedModel(scripts("samplelib", task, "working", breaks_it, REJECT)))

    assert code == 0
    assert output_files(factory_env.output) == VARIANTS["samplelib"]["working"]
    assert report(factory_env)["remaining_defects"] == 0


def test_spent_token_budget_keeps_the_first_build(factory_env, monkeypatch):
    task = write_input(factory_env.input, "todo")
    # Each scripted call reports 150 tokens: analyst, architect and the developer's two calls spend 600.
    monkeypatch.setenv("FACTORY_TOKEN_BUDGET", "600")

    code = main(client=ScriptedModel(scripts("todo", task, "working", [["unused"]])))

    summary = report(factory_env)
    assert (code, summary["total_tokens"], summary["stopped"].split(":")[0]) == (0, 600, "BudgetExceeded")
    assert output_files(factory_env.output) == VARIANTS["todo"]["working"]


def test_stop_request_publishes_what_exists(factory_env):
    task = write_input(factory_env.input, "todo")

    def stop():
        raise StopRequested("stop signal received")

    script = scripts("todo", task, "working", [["unused"]])
    script["developer"] = [[writes(VARIANTS["todo"]["working"]), stop]]

    code = main(client=ScriptedModel(script))

    assert code == 0
    assert output_files(factory_env.output) == VARIANTS["todo"]["working"]
    assert report(factory_env)["stopped"] == "StopRequested: stop signal received"


def test_mismatched_specification_hash_is_refused(factory_env):
    write_input(factory_env.input, "todo")
    (factory_env.input / "specification.md").write_text("Build something else.", encoding="utf-8")

    assert main(client=ScriptedModel({})) == 2
    assert output_files(factory_env.output) == {}


def test_commands_never_see_credentials(factory_env, monkeypatch):
    task = write_input(factory_env.input, "todo")
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-very-secret")
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "inference-proxy-token")
    script = scripts("todo", task, "working", [["unused"]])
    script["developer"] = [[writes(VARIANTS["todo"]["working"]), [("run_command", {"command": "env"})], "Built."]]
    model = ScriptedModel(script)

    main(client=model)

    sent = json.dumps([r["messages"] for r in model.requests], default=str)
    assert "PATH=" in sent
    assert "sk-or-very-secret" not in sent and "inference-proxy-token" not in sent
    assert "sk-or-very-secret" not in json.dumps(output_files(factory_env.output))


def test_website_task_gets_design_guidance(factory_env):
    task = write_input(factory_env.input, "shopping-list", checks=["visual-v1"])
    script = scripts("shopping-list", task, "working", [["unused"]])
    script["tester"] = [["No browser here."]]
    model = ScriptedModel(script)

    code = main(client=model)

    developer = next(r for r in model.requests if "You are the developer" in r["system"])
    assert code == 0
    assert agents.WEBSITE in developer["system"]
    assert output_files(factory_env.output) == VARIANTS["shopping-list"]["working"]


def test_visual_review_findings_reach_the_debugger(factory_env, monkeypatch):
    task = write_input(factory_env.input, "shopping-list", checks=["visual-v1"])

    def verify_with_screenshot(root, home, scratch, timeout, browser, specification, screenshots):
        screenshots.mkdir(parents=True, exist_ok=True)
        (screenshots / "index-390.png").write_bytes(b"png")
        return Report()

    monkeypatch.setattr(pipeline, "verify", verify_with_screenshot)
    plan = scripts("shopping-list", task, "working", [["Fixed."]])
    plan["tester"] = [["No checks."]]
    plan["visual"] = [[json.dumps({"issues": ["the heading overlaps the form at 390px"]})]]
    model = ScriptedModel(plan)

    code = main(client=model)

    repairs = [r["messages"][0]["content"] for r in model.requests if "debugging engineer" in r["system"]]
    assert code == 0
    assert report(factory_env)["visual_review"] == {"screenshots": 1, "issues": ["the heading overlaps the form at 390px"]}
    assert [text.split("# Defects to fix")[1].strip() for text in repairs] == [
        "The independent review found:\n- Visual: the heading overlaps the form at 390px\n\nFix them now."
    ]


def test_requirement_the_reviewer_finds_unmet_is_repaired_and_checked_again(factory_env):
    task = write_input(factory_env.input, "todo")
    review = json.dumps({"verdicts": [{"id": "R5", "verdict": "partial", "evidence": "done prints but does not save"}], "defects": []})
    plan = scripts("todo", task, "working", [["Fixed."]], review)
    plan["reviewer"].append([[("list_files", {})], APPROVE])
    model = ScriptedModel(plan)

    main(client=model)

    repairs = [r["messages"][0]["content"] for r in model.requests if "debugging engineer" in r["system"]]
    reviews = list(dict.fromkeys(r["messages"][0]["content"] for r in model.requests if "code reviewer" in r["system"]))
    finding = "Requirement R5 is partial: done prints but does not save"
    assert [text.split("# Defects to fix")[1].strip() for text in repairs] == [
        f"The independent review found:\n- {finding}\n\nFix them now."
    ]
    assert [f"- {finding}" in text for text in reviews] == [False, True]
    assert (report(factory_env)["reviews"], report(factory_env)["review"]["approve"]) == (2, True)


def test_review_written_as_prose_is_asked_for_again(factory_env):
    """A verdict that does not parse must not pass for an approval."""
    task = write_input(factory_env.input, "todo")
    plan = scripts("todo", task, "working", [["Looked into it."]])
    plan["reviewer"] = [[[("list_files", {})], "done does not store completion.", REJECT], [APPROVE]]

    code = main(client=ScriptedModel(plan))

    summary = report(factory_env)
    assert (code, [s["stage"] for s in summary["stages"]].count("debugger"), summary["reviews"], summary["review"]["parsed"]) == (0, 1, 2, True)


def test_check_that_fails_only_once_starts_no_repair(factory_env):
    task = write_input(factory_env.input, "todo")
    plan = scripts("todo", task, "working", [["unused"]])
    flaky = """from pathlib import Path

runs = Path("runs.txt")
count = len(runs.read_text()) if runs.exists() else 0
runs.write_text("x" * (count + 1))
print("FAIL R1 timed out" if count == 0 else "PASS R1")
raise SystemExit(count == 0)
"""
    plan["tester"] = [[writes({"run_checks.py": flaky}), "Done."]]
    model = ScriptedModel(plan)

    code = main(client=model)

    summary = report(factory_env)
    assert (code, summary["rounds"], "debugger" in model.runs) == (0, [{"round": 1, "defects": 0, "warnings": 1}], False)
    assert any("failed once and passed when repeated: FAIL R1 timed out" in r["messages"][0]["content"] for r in model.requests)


def test_only_pictures_the_api_accepts_reach_the_visual_review(tmp_path):
    def png(name, width, height):
        path = tmp_path / name
        path.write_bytes(b"\x89PNG\r\n\x1a\n" + bytes(8) + width.to_bytes(4, "big") + height.to_bytes(4, "big"))
        return path

    (tmp_path / "text-390.png").write_text("not a picture")
    found = [
        pipeline.usable_screenshot(path)
        for path in (png("a-390.png", 390, 3201), png("b-390.png", 390, 9000), tmp_path / "text-390.png", tmp_path / "none-1.png")
    ]
    assert found == [True, False, False, False]
