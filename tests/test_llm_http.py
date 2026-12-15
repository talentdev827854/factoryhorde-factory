"""The model client against a local HTTP server that plays the inference proxy, through the real SDK."""

import http.server
import json
import threading

import pytest

from fhfactory.config import Config, Deadline
from fhfactory.llm import LLM, LLMUnavailable, make_client

MESSAGES = [{"role": "user", "content": "hi"}]


def reply(model: str) -> dict:
    return {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": model,
        "content": [{"type": "text", "text": "hello"}],
        "stop_reason": "end_turn",
        "stop_sequence": None,
        "usage": {"input_tokens": 1000, "output_tokens": 500},
    }


def stream_of(model: str) -> bytes:
    start = {**reply(model), "content": [], "stop_reason": None, "usage": {"input_tokens": 1000, "output_tokens": 0}}
    events = [
        {"type": "message_start", "message": start},
        {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
        {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "hello"}},
        {"type": "content_block_stop", "index": 0},
        {"type": "message_delta", "delta": {"stop_reason": "end_turn", "stop_sequence": None}, "usage": {"output_tokens": 500}},
        {"type": "message_stop"},
    ]
    return "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events).encode()


class Proxy(http.server.BaseHTTPRequestHandler):
    seen: list[dict] = []
    unknown_models: set[str] = set()
    rejected_field: str | None = None
    status: int = 200

    def log_message(self, format: str, *args: object) -> None:
        pass

    def _send(self, status: int, body: bytes, content_type: str = "application/json") -> None:
        self.send_response(status)
        self.send_header("content-type", content_type)
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _error(self, status: int, kind: str, message: str) -> None:
        self._send(status, json.dumps({"type": "error", "error": {"type": kind, "message": message}}).encode())

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        Proxy.seen.append({"path": self.path, "authorization": self.headers.get("authorization"), "body": body})
        if Proxy.status != 200:
            self._error(Proxy.status, "authentication_error", "invalid credentials")
        elif Proxy.rejected_field and Proxy.rejected_field in body:
            self._error(400, "invalid_request_error", f"{Proxy.rejected_field}: Extra inputs are not permitted")
        elif body["model"] in Proxy.unknown_models:
            self._error(404, "not_found_error", f"model: {body['model']}")
        elif body.get("stream"):
            self._send(200, stream_of(body["model"]), "text/event-stream")
        else:
            self._send(200, json.dumps(reply(body["model"])).encode())


@pytest.fixture
def proxy(monkeypatch):
    Proxy.seen, Proxy.unknown_models, Proxy.rejected_field, Proxy.status = [], set(), None, 200
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Proxy)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("ANTHROPIC_BASE_URL", f"http://127.0.0.1:{server.server_address[1]}")
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "inference-proxy")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("FACTORY_SDK_MAX_RETRIES", "0")
    monkeypatch.setenv("FACTORY_LLM_ATTEMPTS", "1")
    monkeypatch.setenv("FACTORY_STREAM", "0")
    yield Proxy
    server.shutdown()


def client() -> LLM:
    config = Config.from_env()
    return LLM(config, make_client(config), Deadline(config.total_seconds))


def test_request_goes_to_the_proxy_with_the_placeholder_token(proxy):
    llm = client()

    message = llm.complete("developer", "system", MESSAGES)

    assert message.content[0].text == "hello"
    assert [(s["path"], s["authorization"]) for s in proxy.seen] == [("/v1/messages", "Bearer inference-proxy")]
    assert proxy.seen[0]["body"]["output_config"] == {"effort": "medium"}
    # 1000 input and 500 output tokens of claude-opus-5-5 at $4 and $20 per million.
    assert (llm.total().total_tokens(), round(llm.total().cost_usd, 4)) == (1500, 0.014)


def test_streamed_reply_is_assembled(proxy, monkeypatch):
    monkeypatch.setenv("FACTORY_STREAM", "1")
    llm = client()

    message = llm.complete("developer", "system", MESSAGES)

    assert (message.content[0].text, message.stop_reason, llm.total().output_tokens) == ("hello", "end_turn", 500)
    assert proxy.seen[0]["body"]["stream"] is True


def test_unknown_model_falls_back_to_the_next(proxy, monkeypatch):
    monkeypatch.setenv("FACTORY_MODEL_FALLBACKS", "claude-sonnet-5-5,claude-haiku-5-5")
    proxy.unknown_models = {"claude-opus-5-5"}
    llm = client()

    llm.complete("developer", "system", MESSAGES)
    llm.complete("reviewer", "system", MESSAGES)

    assert [s["body"]["model"] for s in proxy.seen] == ["claude-opus-5-5", "claude-sonnet-5-5", "claude-sonnet-5-5"]
    assert llm.resolved_models == {"claude-sonnet-5-5"}


def test_field_the_upstream_rejects_is_dropped_for_good(proxy):
    proxy.rejected_field = "output_config"
    llm = client()

    llm.complete("developer", "system", MESSAGES)
    llm.complete("developer", "system", MESSAGES)

    assert ["output_config" in s["body"] for s in proxy.seen] == [True, False, False]
    assert ["cache_control" in s["body"] for s in proxy.seen] == [True, True, True]


def test_rejected_credentials_stop_the_factory(proxy):
    proxy.status = 401

    with pytest.raises(LLMUnavailable):
        client().complete("developer", "system", MESSAGES)
