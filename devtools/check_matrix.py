"""How well the model-free checks tell good projects from bad ones, on the hand-written fixture variants.

    uv run python devtools/check_matrix.py

For each fixture's working, partial and broken project it prints the acceptance score (the truth) next to
what verify() reports. A defective project with no error and no warning is one only the model-written
checks or the reviewer can catch.
"""

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tests"), str(Path(__file__).parent)]

from acceptance import CHECKERS, score  # noqa: E402
from variants import VARIANTS  # noqa: E402

from fhfactory.verify import verify  # noqa: E402


def main() -> int:
    print("fixture | variant | acceptance | skipped | verify errors | verify warnings | verify skipped")
    for fixture, variants in VARIANTS.items():
        specification = json.loads((ROOT / "fixtures" / "tasks" / f"{fixture}.json").read_text(encoding="utf-8"))["specification"]
        for variant, files in variants.items():
            with tempfile.TemporaryDirectory() as folder:
                root = Path(folder) / "project"
                for name, content in files.items():
                    (root / name).parent.mkdir(parents=True, exist_ok=True)
                    (root / name).write_text(content, encoding="utf-8")
                checks = CHECKERS[fixture](root)
                graded = [c for c in checks if c.status != "skip"]
                report = verify(root, Path(folder) / "home", Path(folder) / "scratch", specification=specification)
                truth = f"{score(checks):.2f}" if graded else "n/a"
                print(
                    f"{fixture} | {variant} | {truth} | {len(checks) - len(graded)} | {len(report.errors)} | "
                    f"{len(report.warnings)} | {'; '.join(report.skipped) or '-'}"
                )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
