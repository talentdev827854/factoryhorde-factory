"""Model access through the FactoryHorde inference proxy, with budgets, fallbacks and usage accounting.

The executor gives a factory ANTHROPIC_BASE_URL (the proxy) and CLAUDE_CODE_OAUTH_TOKEN (a placeholder that
makes the request OAuth-shaped). The proxy swaps in the real credential, so none ever exists in this process.
"""

import os
import time
from dataclasses import dataclass, field

import anthropic

from fhfactory.config import Config, Deadline, OutOfTime
from fhfactory.log import log

# Request fields a proxy in front of another provider may not accept; dropped on a 400 and not sent again.
OPTIONAL_FIELDS = {"output_config": ("output_config", "effort"), "cache_control": ("cache_control",)}
MIN_CALL_SECONDS = 20


class LLMUnavailable(Exception):
    """No model call can succeed: bad credentials, no usable model or repeated upstream failure."""


class BudgetExceeded(Exception):
    """The configured token or cost budget is spent."""


class Refused(Exception):
    """Every configured model declined the request."""


@dataclass
class Usage:
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    seconds: float = 0.0
    cost_usd: float = 0.0
    unpriced_calls: int = 0

    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens + self.cache_read_tokens + self.cache_write_tokens


def make_client(config: Config) -> anthropic.Anthropic:
    """The proxy route when the executor's variables are set; the SDK's own credential lookup otherwise."""
    options: dict[str, object] = {"max_retries": config.sdk_max_retries, "timeout": config.request_timeout}
    token = os.environ.get("CLAUDE_CODE_OAUTH_TOKEN")
    if token:
        # Sent as "Authorization: Bearer", which is the header the proxy replaces.
        options["auth_token"] = token
    if os.environ.get("ANTHROPIC_BASE_URL"):
        options["base_url"] = os.environ["ANTHROPIC_BASE_URL"]
    return anthropic.Anthropic(**options)


@dataclass
class LLM:
    config: Config
    client: anthropic.Anthropic
    deadline: Deadline
    usage: dict[str, Usage] = field(default_factory=dict)
    dropped_fields: set[str] = field(default_factory=set)
    dead_models: set[str] = field(default_factory=set)
    resolved_models: set[str] = field(default_factory=set)

    def total(self) -> Usage:
        total = Usage()
        for usage in self.usage.values():
            for name in vars(total):
                setattr(total, name, getattr(total, name) + getattr(usage, name))
        return total

    def _check_budget(self) -> None:
        total = self.total()
        if total.total_tokens() >= self.config.token_budget:
            raise BudgetExceeded(f"token budget of {self.config.token_budget} spent")
        if self.config.cost_budget_usd and total.cost_usd >= self.config.cost_budget_usd:
            raise BudgetExceeded(f"cost budget of ${self.config.cost_budget_usd:.2f} spent")

    def _models(self, role: str) -> list[str]:
        ordered = [self.config.models[role], *self.config.model_fallbacks]
        return [m for i, m in enumerate(ordered) if m and m not in ordered[:i] and m not in self.dead_models]

    def _request(self, role: str, model: str, system: str, messages: list, tools: list | None) -> dict:
        request: dict[str, object] = {
            "model": model,
            "max_tokens": self.config.max_tokens,
            "system": system,
            "messages": messages,
        }
        if tools:
            request["tools"] = tools
        effort = self.config.efforts[role]
        if effort and "output_config" not in self.dropped_fields:
            request["output_config"] = {"effort": effort}
        if self.config.prompt_cache and "cache_control" not in self.dropped_fields:
            request["cache_control"] = {"type": "ephemeral"}
        return request

    def _send(self, request: dict, timeout: float):
        client = self.client.with_options(timeout=timeout)
        if self.config.stream:
            with client.messages.stream(**request) as stream:
                return stream.get_final_message()
        return client.messages.create(**request)

    def _record(self, role: str, model: str, message, seconds: float) -> None:
        usage = self.usage.setdefault(role, Usage())
        reported = message.usage
        counts = {
            "input_tokens": reported.input_tokens or 0,
            "output_tokens": reported.output_tokens or 0,
            "cache_read_tokens": getattr(reported, "cache_read_input_tokens", None) or 0,
            "cache_write_tokens": getattr(reported, "cache_creation_input_tokens", None) or 0,
        }
        for name, value in counts.items():
            setattr(usage, name, getattr(usage, name) + value)
        usage.calls += 1
        usage.seconds += seconds
        self.resolved_models.add(message.model or model)
        price = self.config.prices.get(model)
        if price is None:
            usage.unpriced_calls += 1
            return
        per_input, per_output, per_cache_read = price
        usage.cost_usd += (
            counts["input_tokens"] * per_input
            + counts["output_tokens"] * per_output
            + counts["cache_read_tokens"] * per_cache_read
            + counts["cache_write_tokens"] * per_input * 1.25
        ) / 1_000_000

    def _drop_optional(self, request: dict, error: anthropic.BadRequestError, named_only: bool) -> bool:
        """Remove what the upstream rejected: the fields its message names, else every optional field."""
        text = str(error).lower()
        present = [name for name in OPTIONAL_FIELDS if name in request]
        chosen = [name for name in present if any(word in text for word in OPTIONAL_FIELDS[name])]
        if not chosen and not named_only:
            chosen = present
        for name in chosen:
            del request[name]
            self.dropped_fields.add(name)
            log("llm_field_dropped", field=name, reason=str(error)[:200])
        return bool(chosen)

    def complete(self, role: str, system: str, messages: list, tools: list | None = None):
        """One model reply for a role, trying fallback models when one is unknown or declines.

        Raises:
            OutOfTime, BudgetExceeded, LLMUnavailable, Refused
        """
        self._check_budget()
        models = self._models(role)
        if not models:
            raise LLMUnavailable("no usable model is left")
        refused = False
        for model in models:
            request = self._request(role, model, system, messages, tools)
            failures = 0
            while True:
                timeout = min(self.config.request_timeout, self.deadline.remaining() - self.config.finalize_reserve_seconds)
                if timeout < MIN_CALL_SECONDS:
                    raise OutOfTime("no time left for another model call")
                started = time.monotonic()
                try:
                    message = self._send(request, timeout)
                except anthropic.BadRequestError as error:
                    if self._drop_optional(request, error, named_only=True):
                        continue
                    if "model" in str(error).lower():
                        self.dead_models.add(model)
                        log("llm_model_rejected", model=model, reason=str(error)[:200])
                        break
                    if self._drop_optional(request, error, named_only=False):
                        continue
                    raise LLMUnavailable(f"request rejected: {error}") from error
                except anthropic.NotFoundError as error:
                    self.dead_models.add(model)
                    log("llm_model_rejected", model=model, reason=str(error)[:200])
                    break
                except (anthropic.AuthenticationError, anthropic.PermissionDeniedError) as error:
                    raise LLMUnavailable(f"credentials rejected: {error}") from error
                except (anthropic.APIStatusError, anthropic.APIConnectionError) as error:
                    # The SDK already retried; a few more spaced attempts cover a longer proxy outage.
                    failures += 1
                    log("llm_call_failed", role=role, model=model, attempt=failures, reason=str(error)[:200])
                    if failures >= self.config.llm_attempts:
                        raise LLMUnavailable(f"model calls keep failing: {error}") from error
                    time.sleep(min(2**failures, 15))
                    continue
                self._record(role, model, message, time.monotonic() - started)
                if message.stop_reason == "refusal":
                    refused = True
                    log("llm_refusal", role=role, model=model)
                    break
                return message
        if refused:
            raise Refused(f"every model declined the {role} request")
        raise LLMUnavailable("no configured model is available through the proxy")
