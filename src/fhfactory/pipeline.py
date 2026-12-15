"""The factory's workflow: analyse, design, build, test, repair, review, and publish the best state seen.

The project is published as soon as it exists and again whenever a later state checks out at least as
well, so a stop, a spent budget or an outage at any point still leaves the best project in /output.
"""

import shutil
import sys
import time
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


class StopRequested(Exception):
    """The executor asked the factory to stop (SIGTERM)."""


STOPPING = (OutOfTime, BudgetExceeded, LLMUnavailable, Refused, StopRequested)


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
        for folder in (self.project, self.qa, self.scratch, self.home):
            folder.mkdir(parents=True, exist_ok=True)
        self.requirements: list[dict] = []
        self.brief = ""
        self.website = False
        self.best_defects: int | None = None
        self.published: list[str] = []
        self.summary.update(stages=[], rounds=[], stopped=None)

    # -- helpers ---------------------------------------------------------------------------------

    def _toolbox(self, root: Path, names: tuple[str, ...] | None = None) -> Toolbox:
        box = Toolbox(root=root, home=self.home, command_timeout=self.config.command_timeout)
        if names:
            box.names = names
        return box

    def _stage(self, name: str, started: float, **details: object) -> None:
        entry = {"stage": name, "seconds": round(time.monotonic() - started, 1), **details}
        self.summary["stages"].append(entry)
        log("stage_done", **entry)

    def _agent(self, role: str, template: str, prompt: str, toolbox: Toolbox) -> agents.AgentRun:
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
        )
        self._stage(role, started, steps=result.steps, stopped=result.stopped)
        return result

    def _requirements_text(self) -> str:
        return "\n".join(f"{r['id']}: {r['text']}" for r in self.requirements)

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
            f"{self._context()}\n\nHow each requirement can be observed:\n"
            + "\n".join(f"{r['id']}: {r['verify']}" for r in self.requirements if r["verify"])
            + "\n\nWrite and run run_checks.py now.",
            self._toolbox(self.qa),
        )

    def evaluate(self) -> Evaluation:
        started = time.monotonic()
        report = verify(self.project, self.home, self.scratch, self.config.command_timeout, self.config.browser_checks)
        evaluation = Evaluation(report)
        if (self.qa / "run_checks.py").is_file():
            timeout = max(30, min(300, self.deadline.remaining() - self.config.finalize_reserve_seconds))
            code, output = run(f'"{sys.executable}" run_checks.py', self.qa, timeout, self.home)
            evaluation.harness_ran = True
            evaluation.harness_output = output
            evaluation.harness_failures = [line for line in output.splitlines() if line.startswith("FAIL")]
            if code != 0 and not evaluation.harness_failures:
                evaluation.harness_failures = [f"run_checks.py exited with code {code} without a result"]
        self._stage(
            "evaluate",
            started,
            errors=len(report.errors),
            warnings=len(report.warnings),
            harness_failures=len(evaluation.harness_failures),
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
            f"{self._context()}\n\n# Defects to fix\n\n{findings}\n\nFix them now.",
            self._toolbox(self.project),
        )

    def review_project(self) -> list[str]:
        progress("Reviewing the result")
        shutil.rmtree(self.review, ignore_errors=True)
        shutil.copytree(self.project, self.review)
        started = time.monotonic()
        result = self._agent(
            "reviewer",
            agents.REVIEWER,
            f"{self._context()}\n\nReview the project in the working directory now.",
            self._toolbox(self.review, READ_ONLY_TOOLS),
        )
        verdict = agents.parse_json(result.text) or {}
        defects = [str(d) for d in verdict.get("defects") or [] if d]
        self.summary["review"] = {
            "approve": bool(verdict.get("approve")) and not defects,
            "verdicts": verdict.get("verdicts") or [],
            "defects": defects,
            "parsed": bool(verdict),
            "seconds": round(time.monotonic() - started, 1),
        }
        return defects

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
            self.summary["rounds"].append({"round": round_number, "defects": evaluation.defects})
            if not evaluation.defects:
                break
            self.repair(evaluation.text(), f"Fixing {evaluation.defects} problem(s), round {round_number}")
            evaluation = self.evaluate()
            self.checkpoint(evaluation)
        defects = self.review_project()
        if defects:
            self.repair("The independent reviewer found:\n" + "\n".join(f"- {d}" for d in defects), "Fixing review findings")
            self.checkpoint(self.evaluate())
        self.summary["remaining_defects"] = self.best_defects

    def run(self) -> int:
        """Run the workflow and return the process exit code: 0 when a project was published."""
        try:
            self._work()
        except STOPPING as error:
            self.summary["stopped"] = f"{type(error).__name__}: {error}"
            log("stopped_early", reason=self.summary["stopped"])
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
