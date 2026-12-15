"""The factory's workflow: analyse, design, build, test, repair, review, and publish the best state seen.

The project is published as soon as it exists and again whenever a later state checks out at least as
well, so a stop, a spent budget or an outage at any point still leaves the best project in /output.
"""

import base64
import shutil
import sys
import time
import traceback
from dataclasses import asdict, dataclass, field
from pathlib import Path

from fhfactory import agents
from fhfactory.config import Config, Deadline, OutOfTime
from fhfactory.llm import LLM, BudgetExceeded, LLMUnavailable, Refused
from fhfactory.log import log, progress
from fhfactory.output import publish
from fhfactory.protocol import Task
from fhfactory.tools import Toolbox, clip, run
from fhfactory.verify import Report, project_files, verify

READ_ONLY_TOOLS = ("read_file", "list_files", "run_command")
# Share of the total time one run of a role may use before it is told to wrap up.
TIME_SHARE = {"developer": 0.40, "tester": 0.20, "debugger": 0.15, "reviewer": 0.12}
# Seconds that must be left to start a stage; with less, the factory publishes what it has.
MIN_SECONDS = {"developer": 120, "tester": 240, "debugger": 150, "reviewer": 180}
MAX_SCREENSHOTS = 8
MAX_IN_USE_SCREENSHOTS = 4
# The API refuses larger pictures, and one refused picture would cost the whole visual review.
MAX_SCREENSHOT_PIXELS = 7000
MAX_SCREENSHOT_BYTES = 3_000_000


class StopRequested(Exception):
    """The executor asked the factory to stop (SIGTERM)."""


STOPPING = (OutOfTime, BudgetExceeded, LLMUnavailable, Refused, StopRequested)


# A failed run of the checks is repeated only while this much time is left.
RECHECK_MIN_SECONDS = 300


def usable_screenshot(path: Path) -> bool:
    """Whether a picture the test engineer's script made can be sent to the model."""
    if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_SCREENSHOT_BYTES:
        return False
    header = path.read_bytes()[:24]
    size = [int.from_bytes(header[i : i + 4], "big") for i in (16, 20)]
    return header.startswith(b"\x89PNG") and 0 < min(size) and max(size) <= MAX_SCREENSHOT_PIXELS


@dataclass
class Evaluation:
    """What the model-free checks and the tester's script say about the project right now."""

    report: Report
    harness_ran: bool = False
    harness_failures: list[str] = field(default_factory=list)
    harness_output: str = ""

    @property
    def defects(self) -> int:
        return len(self.report.errors) + len(self.harness_failures)

    def text(self) -> str:
        parts = [f"Automated checks:\n{self.report.text()}"]
        if self.harness_failures:
            parts.append("Test engineer's run_checks.py:\n" + clip(self.harness_output, 6000))
        return "\n\n".join(parts)


@dataclass
class Factory:
    config: Config
    task: Task
    llm: LLM
    deadline: Deadline
    summary: dict = field(default_factory=dict)

    def __post_init__(self) -> None:
        work = self.config.work_dir
        self.project = work / "project"
        self.qa = work / "qa"
        self.best = work / "best"
        self.review = work / "review"
        self.scratch = work / "scratch"
        self.home = work / "home"
        self.shots = work / "shots"
        for folder in (self.project, self.qa, self.scratch, self.home):
            folder.mkdir(parents=True, exist_ok=True)
        self.requirements: list[dict] = []
        self.brief = ""
        self.harness_output = ""
        self.notes: list[str] = []
        self.website = False
        self.best_defects: int | None = None
        self.published: list[str] = []
        self.summary.update(stages=[], rounds=[], stopped=None)

    # -- helpers ---------------------------------------------------------------------------------

    def _toolbox(self, root: Path, names: tuple[str, ...] | None = None, readable: tuple[Path, ...] = ()) -> Toolbox:
        box = Toolbox(root=root, home=self.home, command_timeout=self.config.command_timeout, readable=readable)
        if names:
            box.names = names
        return box

    def _stage(self, name: str, started: float, **details: object) -> None:
        entry = {"stage": name, "seconds": round(time.monotonic() - started, 1), **details}
        self.summary["stages"].append(entry)
        log("stage_done", **entry)

    def _agent(self, role: str, template: str, prompt: str, toolbox: Toolbox, json_reply: bool = False) -> agents.AgentRun:
        self.deadline.require(MIN_SECONDS[role] + self.config.finalize_reserve_seconds)
        started = time.monotonic()
        result = agents.run_agent(
            self.llm,
            role,
            agents.system_prompt(template, self.website),
            prompt,
            toolbox,
            self.config.max_steps[role],
            self.config.total_seconds * TIME_SHARE[role],
            json_reply,
        )
        self._stage(role, started, steps=result.steps, stopped=result.stopped)
        return result

    def _requirements_text(self) -> str:
        return "\n".join(
            f"{r['id']}: {r['text']}" + (f"\n    How to observe it: {r['verify']}" if r["verify"] else "")
            for r in self.requirements
        )

    def _context(self) -> str:
        return f"# Specification\n\n{self.task.specification}\n\n# Requirements\n\n{self._requirements_text()}"

    # -- stages ----------------------------------------------------------------------------------

    def analyse(self) -> None:
        progress("Reading the specification")
        started = time.monotonic()
        given = "\n".join(f"- {text}" for text in self.task.requirements) or "(none given)"
        extras = f"\nThe judge also runs these fixed checks: {', '.join(self.task.checks)}." if self.task.checks else ""
        analysis = agents.ask_json(
            self.llm,
            "analyst",
            agents.system_prompt(agents.ANALYST, False),
            f"# Specification\n\n{self.task.specification}\n\n# Acceptance requirements given with the task\n\n{given}{extras}",
        ) or {}
        found = [
            {"id": str(r.get("id") or f"R{i}"), "text": str(r["text"]), "verify": str(r.get("verify", ""))}
            for i, r in enumerate(analysis.get("requirements") or [], 1)
            if isinstance(r, dict) and r.get("text")
        ]
        if not found:
            # Without a usable analysis the given requirements, or the specification itself, still stand.
            texts = self.task.requirements or [self.task.specification.strip()]
            found = [{"id": f"R{i}", "text": text, "verify": ""} for i, text in enumerate(texts, 1)]
        self.requirements = found
        kind = str(analysis.get("project_type", "other"))
        self.website = kind == "static-website" or "visual-v1" in self.task.checks
        notes = [f"Project type: {kind}"]
        for key in ("constraints", "risks"):
            items = [str(item) for item in analysis.get(key) or []]
            if items:
                notes.append(f"{key.capitalize()}:\n" + "\n".join(f"- {item}" for item in items))
        self.brief = "\n\n".join(notes)
        self.summary.update(project_type=kind, requirements=[r["text"] for r in found])
        self._stage("analyst", started, requirements=len(found), project_type=kind)

    def design(self) -> None:
        progress("Planning the project")
        started = time.monotonic()
        message = self.llm.complete(
            "architect",
            agents.system_prompt(agents.ARCHITECT, self.website),
            [{"role": "user", "content": f"{self._context()}\n\n# Analyst's notes\n\n{self.brief}"}],
        )
        self.brief += f"\n\n# Architect's plan\n\n{agents.text_of(message)}"
        self._stage("architect", started)

    def develop(self) -> None:
        progress("Writing the code")
        self._agent(
            "developer",
            agents.DEVELOPER,
            f"{self._context()}\n\n{self.brief}\n\nBuild the project now.",
            self._toolbox(self.project),
        )

    def write_checks(self) -> None:
        progress("Writing independent checks")
        self._agent(
            "tester",
            agents.TESTER,
            f"{self._context()}\n\nWrite and run run_checks.py now.",
            self._toolbox(self.qa, readable=(self.project,)),
        )

    def _run_checks(self) -> tuple[list[str], str]:
        """The failures run_checks.py reports, and everything it printed."""
        timeout = max(30, min(300, self.deadline.remaining() - self.config.finalize_reserve_seconds))
        code, output = run(f'"{sys.executable}" run_checks.py', self.qa, timeout, self.home)
        failures = [line for line in output.splitlines() if line.startswith("FAIL")]
        if code != 0 and not failures:
            failures = [f"run_checks.py exited with code {code} without a result"]
        return failures, output

    def evaluate(self) -> Evaluation:
        started = time.monotonic()
        report = verify(
            self.project,
            self.home,
            self.scratch,
            self.config.command_timeout,
            self.config.browser_checks,
            self.task.specification,
            self.shots,
        )
        evaluation = Evaluation(report)
        if (self.qa / "run_checks.py").is_file():
            failures, output = self._run_checks()
            if failures and self.deadline.remaining() > RECHECK_MIN_SECONDS + self.config.finalize_reserve_seconds:
                # A check that passes when repeated is unstable: the reviewer hears of it, but it counts as no
                # defect, so it can neither start a repair nor hold back a good one.
                first, (failures, output) = failures, self._run_checks()
                if not failures:
                    log("unstable_checks", failed_once=first)
                    report.warnings.extend(f"A check failed once and passed when repeated: {line}" for line in first)
            evaluation.harness_ran = True
            evaluation.harness_output = self.harness_output = output
            evaluation.harness_failures = failures
        self._stage(
            "evaluate",
            started,
            errors=len(report.errors),
            warnings=len(report.warnings),
            harness_failures=len(evaluation.harness_failures),
            harness_passed=sum(line.startswith("PASS") for line in evaluation.harness_output.splitlines()),
            harness_skipped=sum(line.startswith("SKIP") for line in evaluation.harness_output.splitlines()),
            skipped=report.skipped,
        )
        return evaluation

    def checkpoint(self, evaluation: Evaluation | None) -> None:
        """Keep and publish this state unless an earlier one had fewer defects."""
        if not project_files(self.project):
            return
        defects = evaluation.defects if evaluation else None
        if defects is not None and self.best_defects is not None and defects > self.best_defects:
            log("checkpoint_skipped", defects=defects, best=self.best_defects)
            return
        shutil.rmtree(self.best, ignore_errors=True)
        shutil.copytree(self.project, self.best, symlinks=True)
        self.best_defects = defects
        self.published = publish(self.best, self.config.output_dir)
        log("published", files=len(self.published), defects=defects)

    def repair(self, findings: str, label: str) -> None:
        progress(label)
        self._agent(
            "debugger",
            agents.DEBUGGER,
            f"{self._context()}\n\n# Files in the project\n\n"
            + "\n".join(path.relative_to(self.project).as_posix() for path in project_files(self.project)[:200])
            + f"\n\n# Defects to fix\n\n{findings}\n\nFix them now.",
            self._toolbox(self.project),
        )

    def review_project(self, earlier: list[str] | None = None) -> list[str]:
        progress("Reviewing the fixes" if earlier else "Reviewing the result")
        shutil.rmtree(self.review, ignore_errors=True)
        shutil.copytree(self.project, self.review)
        started = time.monotonic()
        result = self._agent(
            "reviewer",
            agents.REVIEWER,
            f"{self._context()}\n\nFiles in the project:\n"
            + "\n".join(path.relative_to(self.review).as_posix() for path in project_files(self.review)[:200])
            + (f"\n\nThe test engineer's checks last printed:\n{clip(self.harness_output, 3000)}" if self.harness_output else "")
            + (
                "\n\nAutomated notes, which may be false alarms; report one as a defect only if you confirm it:\n"
                + "\n".join(f"- {note}" for note in self.notes)
                if self.notes
                else ""
            )
            + (
                "\n\nAn earlier review found the defects below and an engineer has since tried to fix them. "
                "Check first that each is fixed and that the fixes broke nothing else:\n"
                + "\n".join(f"- {defect}" for defect in earlier)
                if earlier
                else ""
            )
            + "\n\nReview the project in the working directory now.",
            self._toolbox(self.review, READ_ONLY_TOOLS),
            json_reply=True,
        )
        verdict = agents.parse_json(result.text) or {}
        defects = [str(d) for d in verdict.get("defects") or [] if d]
        if not defects:
            # A requirement judged short of met is a defect even when the reviewer listed none.
            defects = [
                f"Requirement {v.get('id')} is {v['verdict']}: {v.get('evidence', '')}"
                for v in verdict.get("verdicts") or []
                if isinstance(v, dict) and str(v.get("verdict", "")).lower() in ("partial", "unmet")
            ]
        self.summary["review"] = {
            "approve": bool(verdict.get("approve")) and not defects,
            "verdicts": verdict.get("verdicts") or [],
            "defects": defects,
            "parsed": bool(verdict),
            "seconds": round(time.monotonic() - started, 1),
        }
        self.summary["reviews"] = self.summary.get("reviews", 0) + 1
        return defects

    def visual_review(self) -> list[str]:
        """Show the model the screenshots of the last browser check and ask what a visual audit would fault."""
        in_use = [path for path in sorted((self.qa / "shots").glob("*-*.png")) if usable_screenshot(path)]
        shots = [*in_use[:MAX_IN_USE_SCREENSHOTS], *sorted(self.shots.glob("*.png"))][:MAX_SCREENSHOTS]
        if not (self.website and self.config.visual_review and shots):
            return []
        self.deadline.require(MIN_SECONDS["reviewer"] + self.config.finalize_reserve_seconds)
        progress("Checking how the pages look")
        started = time.monotonic()
        content: list[dict] = []
        for shot in shots:
            content.append({"type": "text", "text": f"{shot.stem.rsplit('-', 1)[0]} at {shot.stem.rsplit('-', 1)[1]}px wide:"})
            data = base64.standard_b64encode(shot.read_bytes()).decode()
            content.append({"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": data}})
        content.append({"type": "text", "text": f"{self._context()}\n\nList the visual defects now."})
        answer = agents.ask_json(self.llm, "reviewer", agents.system_prompt(agents.VISUAL_REVIEWER, True), content) or {}
        issues = [str(i) for i in answer.get("issues") or [] if i]
        self.summary["visual_review"] = {"screenshots": len(shots), "issues": issues}
        self._stage("visual_review", started, issues=len(issues))
        return [f"Visual: {issue}" for issue in issues]

    # -- the workflow ----------------------------------------------------------------------------

    def _work(self) -> None:
        self.analyse()
        self.design()
        self.develop()
        self.checkpoint(None)
        try:
            self.write_checks()
        except (OutOfTime, BudgetExceeded) as error:
            log("tester_skipped", reason=str(error))
        evaluation = self.evaluate()
        self.checkpoint(evaluation)
        for round_number in range(1, self.config.repair_rounds + 1):
            warnings = len(evaluation.report.warnings)
            self.summary["rounds"].append({"round": round_number, "defects": evaluation.defects, "warnings": warnings})
            if not evaluation.defects:
                # Warnings alone start no repair: the reviewer sees them and decides which are real.
                break
            self.repair(evaluation.text(), f"Fixing {evaluation.defects} problem(s), round {round_number}")
            evaluation = self.evaluate()
            self.checkpoint(evaluation)
        self.notes = evaluation.report.warnings
        defects = self.review_project()
        try:
            defects += self.visual_review()
        except (LLMUnavailable, Refused) as error:
            # A proxy that takes no images must not end the run.
            log("visual_review_skipped", reason=str(error)[:200])
        for review_round in range(1, self.config.review_rounds + 1):
            if not defects:
                break
            self.repair("The independent review found:\n" + "\n".join(f"- {d}" for d in defects), "Fixing review findings")
            self.checkpoint(self.evaluate())
            # A fix is checked again only while another fix would still fit in the time left.
            needed = MIN_SECONDS["reviewer"] + MIN_SECONDS["debugger"] + self.config.finalize_reserve_seconds
            if review_round == self.config.review_rounds or self.deadline.remaining() < needed:
                break
            defects = self.review_project(defects)
        self.summary["remaining_defects"] = self.best_defects

    def run(self) -> int:
        """Run the workflow and return the process exit code: 0 when a project was published."""
        try:
            self._work()
        except STOPPING as error:
            self.summary["stopped"] = f"{type(error).__name__}: {error}"
            log("stopped_early", reason=self.summary["stopped"])
        except Exception as error:
            # A bug or an unexpected reply must not cost the project that is already built.
            self.summary["stopped"] = f"crash: {type(error).__name__}: {error}"
            log("crashed", reason=self.summary["stopped"], trace=traceback.format_exc()[-2000:])
        if self.best_defects is None and not self.published:
            # Nothing was ever checked: an unfinished project is still worth more than none.
            self.checkpoint(None)
        total = self.llm.total()
        self.summary.update(
            published_files=self.published,
            seconds=round(self.deadline.elapsed(), 1),
            usage={role: asdict(usage) for role, usage in self.llm.usage.items()},
            total_tokens=total.total_tokens(),
            estimated_cost_usd=round(total.cost_usd, 4),
            unpriced_calls=total.unpriced_calls,
            model_calls=total.calls,
            models=sorted(self.llm.resolved_models),
        )
        progress("Finished" if self.published else "No project could be built")
        return 0 if self.published else 1
