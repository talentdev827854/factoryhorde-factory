"""The factory-v1 command: read /input, build, write /output, exit 0 when a project was delivered."""

import json
import shutil
import signal
import sys

from fhfactory.config import Config, Deadline
from fhfactory.llm import LLM, make_client
from fhfactory.log import log
from fhfactory.pipeline import Factory, StopRequested
from fhfactory.protocol import InputError, load_task

EXIT_BAD_INPUT = 2


def _stop(signum: int, frame: object) -> None:
    raise StopRequested("stop signal received")


def main(client: object | None = None) -> int:
    config = Config.from_env()
    deadline = Deadline(config.total_seconds)
    try:
        task = load_task(config.input_dir)
    except InputError as error:
        log("invalid_input", error=str(error))
        return EXIT_BAD_INPUT
    log("task_loaded", job=task.manifest["factory_job_id"], given_requirements=len(task.requirements), checks=task.checks)

    shutil.rmtree(config.work_dir, ignore_errors=True)
    llm = LLM(config, client or make_client(config), deadline)
    factory = Factory(config, task, llm, deadline)
    signal.signal(signal.SIGTERM, _stop)
    try:
        code = factory.run()
    except StopRequested:
        # A second signal while finishing: what is already in /output stays.
        code = 0 if factory.published else 1
    signal.signal(signal.SIGTERM, signal.SIG_DFL)
    report = {"job": task.manifest["factory_job_id"], "exit_code": code, **factory.summary}
    (config.work_dir / "report.json").write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    log("factory_report", **report)
    return code


if __name__ == "__main__":
    sys.exit(main())
