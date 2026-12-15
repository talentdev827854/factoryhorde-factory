"""Websites a model built in bridge runs of the factory, graded in a real browser.

Set FACTORY_SHOTS_DIR to keep the screenshots the visual review would be shown.
"""

import os
from pathlib import Path

import pytest
from acceptance import CHECKERS
from conftest import ROOT

from fhfactory.verify import verify


@pytest.mark.parametrize("fixture", ["shopping-list", "unit-converter"])
def test_generated_site_passes_acceptance_and_the_browser_check(fixture, tmp_path):
    root = ROOT / "fixtures" / "generated" / fixture
    checks = CHECKERS[fixture](root)
    if any(check.status == "skip" for check in checks):
        pytest.skip("Chromium is not available")
    shots = Path(os.environ.get("FACTORY_SHOTS_DIR", tmp_path)) / fixture

    report = verify(root, tmp_path / "home", tmp_path / "scratch", screenshots=shots)

    assert ([check for check in checks if check.status != "pass"], report.errors, report.warnings, report.skipped) == ([], [], [], [])
    assert len(list(shots.glob("*.png"))) == 3 * len(list(root.glob("*.html")))
