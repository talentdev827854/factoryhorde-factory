"""Websites a model built in bridge runs of the factory, checked in a real browser.

Each folder in fixtures/generated is a delivered site. Sites of the public fixtures are also graded by their
acceptance checks. Set FACTORY_SHOTS_DIR to keep the screenshots the visual review would be shown.
"""

import os
from pathlib import Path

import pytest
from acceptance import CHECKERS
from conftest import ROOT

from fhfactory.verify import verify

SITES = sorted(path.name for path in (ROOT / "fixtures" / "generated").iterdir() if path.is_dir())


@pytest.mark.parametrize("site", SITES)
def test_generated_site_passes_acceptance_and_the_browser_check(site, tmp_path):
    root = ROOT / "fixtures" / "generated" / site
    shots = Path(os.environ.get("FACTORY_SHOTS_DIR", tmp_path)) / site

    report = verify(root, tmp_path / "home", tmp_path / "scratch", screenshots=shots)

    if report.skipped:
        pytest.skip(f"browser unavailable: {report.skipped}")
    checks = CHECKERS[site](root) if site in CHECKERS else []
    assert ([check for check in checks if check.status != "pass"], report.errors, report.warnings) == ([], [], [])
    assert len(list(shots.glob("*.png"))) == 3 * len(list(root.glob("*.html")))
