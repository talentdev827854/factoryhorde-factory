"""One JSON object per line on stdout. Only {"event": "progress", "text": ...} lines reach a customer."""

import json
import sys


def log(event: str, **fields: object) -> None:
    print(json.dumps({"event": event, **fields}, default=str), flush=True)


def progress(text: str) -> None:
    """Shown to the customer by the facilitator's runner, which keeps at most 500 lines of 500 characters."""
    sys.stdout.write(json.dumps({"event": "progress", "text": text[:500]}) + "\n")
    sys.stdout.flush()
