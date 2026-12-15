"""Load every root page of a static site in headless Chromium and report what a visitor would hit.

Run as its own process (`browser_check.py SITE_ROOT RESULT_JSON [SCREENSHOT_DIR]`) so a stuck browser cannot stall the
factory. The widths are the ones the judge's visual audit measures.
"""

import functools
import http.server
import json
import sys
import threading
from pathlib import Path

WIDTHS = ((1280, 800), (768, 1024), (390, 844))
OVERFLOW_TOLERANCE_PX = 1
MIN_FONT_PX = 12
MAX_SMALL_TEXT_SHARE = 0.2
MAX_SHOT_HEIGHT = 2400

SMALL_TEXT_SHARE = """
() => {
  let total = 0, small = 0;
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    const text = node.textContent.trim();
    const element = node.parentElement;
    if (!text || !element || !element.getClientRects().length) continue;
    total += text.length;
    if (parseFloat(getComputedStyle(element).fontSize) < MIN_FONT) small += text.length;
  }
  return total ? small / total : 0;
}
""".replace("MIN_FONT", str(MIN_FONT_PX))

# `hidden` is only a default style: any author `display` rule shows the element again.
SHOWN_THOUGH_HIDDEN = """
() => [...document.querySelectorAll('[hidden]:not([hidden="until-found"])')]
  .filter(e => e.getClientRects().length && getComputedStyle(e).visibility !== 'hidden')
  .map(e => e.tagName.toLowerCase() + (e.id ? '#' + e.id : e.className ? '.' + String(e.className).split(' ')[0] : ''))
"""


class _Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        pass


def check(root: Path, screenshots: Path | None = None) -> dict[str, object]:
    try:
        from playwright.sync_api import Error, sync_playwright
    except ImportError:
        return {"unavailable": "playwright is not installed"}
    errors: list[str] = []
    warnings: list[str] = []
    pages = sorted(path.name for path in root.glob("*.html"))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(_Quiet, directory=str(root)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(args=["--no-sandbox"])
            for name in pages:
                for width, height in WIDTHS:
                    context = browser.new_context(viewport={"width": width, "height": height}, service_workers="block")
                    page = context.new_page()
                    problems: list[str] = []
                    page.on("pageerror", lambda error, p=problems: p.append(f"JavaScript error: {error}"))
                    page.on(
                        "console",
                        lambda message, p=problems: p.append(f"console error: {message.text}")
                        if message.type == "error"
                        else None,
                    )
                    page.on(
                        "requestfailed",
                        lambda request, p=problems: None
                        if request.url.endswith("/favicon.ico")
                        else p.append(f"request failed: {request.url}"),
                    )
                    page.on(
                        "response",
                        lambda response, p=problems: p.append(f"HTTP {response.status}: {response.url}")
                        if response.status >= 400 and not response.url.endswith("/favicon.ico")
                        else None,
                    )
                    try:
                        page.goto(f"{base}/{name}", wait_until="load", timeout=20_000)
                        page.wait_for_timeout(300)
                        overflow = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
                        blank = page.evaluate("!document.body || !document.body.innerText.trim()")
                        small_share = page.evaluate(SMALL_TEXT_SHARE)
                        problems.extend(
                            f"{element} has the hidden attribute but is visible, because a CSS display rule overrides it"
                            for element in page.evaluate(SHOWN_THOUGH_HIDDEN)
                        )
                        if screenshots:
                            tall = min(page.evaluate("document.documentElement.scrollHeight"), MAX_SHOT_HEIGHT)
                            page.screenshot(
                                path=screenshots / f"{Path(name).stem}-{width}.png",
                                full_page=True,
                                clip={"x": 0, "y": 0, "width": width, "height": max(tall, height)},
                            )
                    except Error as error:
                        problems.append(f"page did not load: {error}")
                        overflow, blank, small_share = 0, False, 0
                    context.close()
                    where = f"{name} at {width}px"
                    # The same defect shows at every width; report it once per page.
                    errors.extend(f"{name}: {p}" for p in problems if f"{name}: {p}" not in errors)
                    if overflow > OVERFLOW_TOLERANCE_PX:
                        errors.append(f"{where} is {overflow}px wider than the screen (horizontal scrolling)")
                    if blank:
                        errors.append(f"{where} renders no text")
                    if small_share > MAX_SMALL_TEXT_SHARE:
                        warnings.append(f"{where}: {small_share:.0%} of the text is smaller than {MIN_FONT_PX}px")
            browser.close()
    except Error as error:
        return {"unavailable": f"Chromium could not start: {str(error)[:200]}"}
    finally:
        server.shutdown()
    return {"errors": errors, "warnings": warnings}


if __name__ == "__main__":
    shots = Path(sys.argv[3]) if len(sys.argv) > 3 else None
    Path(sys.argv[2]).write_text(json.dumps(check(Path(sys.argv[1]), shots)), encoding="utf-8")
