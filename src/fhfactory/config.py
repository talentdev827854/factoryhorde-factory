"""Settings, all from environment variables so one image serves validator rounds and customer builds.

The executor passes no settings of its own (only ANTHROPIC_BASE_URL and CLAUDE_CODE_OAUTH_TOKEN), so the
defaults here are what a round runs with. Bake other values into the image with ENV.
"""

import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path

ROLES = ("analyst", "architect", "developer", "tester", "debugger", "reviewer")

# USD per million tokens: (input, output, cache read). Anthropic list prices; a proxy may bill differently.
DEFAULT_PRICES: dict[str, tuple[float, float, float]] = {
    "claude-fable-5-2": (8.0, 40.0, 0.20),
    "claude-opus-5-5": (4.0, 20.0, 0.20),
    "claude-sonnet-5-5": (2.0, 10.0, 0.10),
    "claude-haiku-5-5": (0.10, 0.50, 0.01),
}
# OpenRouter, which production's proxy forwards to, lists the same models under its own spelling.
DEFAULT_PRICES.update({f"anthropic/{name[:-2]}.{name[-1]}": price for name, price in list(DEFAULT_PRICES.items())})
DEFAULT_FALLBACKS = "anthropic/claude-opus-5.5,claude-sonnet-5-5,anthropic/claude-sonnet-5.5"

DEFAULT_EFFORT = {
    "analyst": "low",
    "architect": "low",
    "developer": "medium",
    "tester": "medium",
    "debugger": "medium",
    "reviewer": "medium",
}

DEFAULT_MAX_STEPS = {"developer": 40, "tester": 30, "debugger": 25, "reviewer": 20}


class OutOfTime(Exception):
    """The factory's own time budget no longer allows this work."""


@dataclass
class Deadline:
    total_seconds: float
    started: float = field(default_factory=time.monotonic)

    def remaining(self) -> float:
        return self.total_seconds - (time.monotonic() - self.started)

    def elapsed(self) -> float:
        return time.monotonic() - self.started

    def require(self, seconds: float) -> None:
        if self.remaining() < seconds:
            raise OutOfTime(f"{self.remaining():.0f}s left, {seconds:.0f}s needed")


def _role_map(prefix: str, default: dict[str, str] | str) -> dict[str, str]:
    base = os.environ.get(prefix)
    values = {}
    for role in ROLES:
        fallback = default if isinstance(default, str) else default.get(role, "")
        values[role] = os.environ.get(f"{prefix}_{role.upper()}", base if base is not None else fallback)
    return values


@dataclass
class Config:
    input_dir: Path
    output_dir: Path
    work_dir: Path
    models: dict[str, str]
    model_fallbacks: list[str]
    efforts: dict[str, str]
    max_steps: dict[str, int]
    max_tokens: int
    token_budget: int
    cost_budget_usd: float
    total_seconds: float
    finalize_reserve_seconds: float
    request_timeout: float
    sdk_max_retries: int
    llm_attempts: int
    repair_rounds: int
    command_timeout: int
    stream: bool
    prompt_cache: bool
    browser_checks: bool
    visual_review: bool
    review_rounds: int
    prices: dict[str, tuple[float, float, float]]

    @classmethod
    def from_env(cls) -> "Config":
        env = os.environ
        prices = dict(DEFAULT_PRICES)
        for model, values in json.loads(env.get("FACTORY_PRICES", "{}")).items():
            prices[model] = tuple(values)
        steps = {
            role: int(env.get(f"FACTORY_MAX_STEPS_{role.upper()}", default))
            for role, default in DEFAULT_MAX_STEPS.items()
        }
        return cls(
            input_dir=Path(env.get("FACTORY_INPUT_DIR", "/input")),
            output_dir=Path(env.get("FACTORY_OUTPUT_DIR", "/output")),
            work_dir=Path(env.get("FACTORY_WORK_DIR", "/tmp/factory")),
            models=_role_map("FACTORY_MODEL", "claude-opus-5-5"),
            model_fallbacks=[m for m in env.get("FACTORY_MODEL_FALLBACKS", DEFAULT_FALLBACKS).split(",") if m],
            efforts=_role_map("FACTORY_EFFORT", DEFAULT_EFFORT),
            max_steps=steps,
            max_tokens=int(env.get("FACTORY_MAX_TOKENS", "32000")),
            token_budget=int(env.get("FACTORY_TOKEN_BUDGET", "4000000")),
            cost_budget_usd=float(env.get("FACTORY_COST_BUDGET_USD", "0")),
            total_seconds=float(env.get("FACTORY_TOTAL_SECONDS", "1380")),
            finalize_reserve_seconds=float(env.get("FACTORY_FINALIZE_RESERVE_SECONDS", "45")),
            request_timeout=float(env.get("FACTORY_REQUEST_TIMEOUT", "300")),
            sdk_max_retries=int(env.get("FACTORY_SDK_MAX_RETRIES", "2")),
            llm_attempts=int(env.get("FACTORY_LLM_ATTEMPTS", "3")),
            repair_rounds=int(env.get("FACTORY_REPAIR_ROUNDS", "3")),
            command_timeout=int(env.get("FACTORY_COMMAND_TIMEOUT", "120")),
            stream=env.get("FACTORY_STREAM", "1") == "1",
            prompt_cache=env.get("FACTORY_PROMPT_CACHE", "1") == "1",
            browser_checks=env.get("FACTORY_BROWSER_CHECKS", "1") == "1",
            visual_review=env.get("FACTORY_VISUAL_REVIEW", "1") == "1",
            review_rounds=int(env.get("FACTORY_REVIEW_ROUNDS", "2")),
            prices=prices,
        )
