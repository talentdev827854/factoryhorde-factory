"""A stand-in for the inference proxy that lets an operator (a person or an agent) answer as the model.

    python devtools/bridge.py serve DIR --port 8765      # the endpoint the factory talks to
    python devtools/bridge.py next DIR                   # print the request that is waiting
    python devtools/bridge.py reply DIR                  # send DIR/reply.json as the model's answer

reply.json is {"text": "...", "tool_calls": [{"name": "write_file", "input": {...}}]}. An input value of
{"$file": "name"} is replaced by the contents of DIR/files/name, so file bodies need no JSON escaping.
Run the factory with FACTORY_STREAM=0. Token counts are estimates (characters / 4); timings mean nothing.
"""

import argparse
import hashlib
import json
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

WAIT_SECONDS = 100


def render(content) -> str:
    if isinstance(content, str):
        return content
    parts = []
    for block in content:
        kind = block.get("type")
        if kind == "text":
            parts.append(block["text"])
        elif kind == "tool_result":
            body = block.get("content")
            flag = " (error)" if block.get("is_error") else ""
            parts.append(f"[result of {block['tool_use_id']}{flag}]\n{render(body) if body else ''}")
        elif kind == "tool_use":
            parts.append(f"[called {block['name']} as {block['id']}]")
        elif kind == "image":
            parts.append("[image]")
    return "\n\n".join(parts)


def tokens(value) -> int:
    return len(json.dumps(value)) // 4


class Handler(BaseHTTPRequestHandler):
    folder: Path
    seen: dict[str, int] = {}
    count = 0

    def log_message(self, *args) -> None:
        pass

    def do_POST(self) -> None:
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if not self.path.startswith("/v1/messages"):
            self.send_error(404)
            return
        Handler.count += 1
        number = Handler.count
        messages = request["messages"]
        key = hashlib.sha256(json.dumps([request.get("system"), messages[0]]).encode()).hexdigest()
        already = Handler.seen.get(key, 0)
        lines = [f"=== request {number} ==="]
        if not already:
            lines.append(f"--- SYSTEM ---\n{render(request.get('system') or '')}")
            for tool in request.get("tools") or []:
                lines.append(f"--- TOOL {tool['name']} ---\n{tool.get('description', '')}\n{json.dumps(tool['input_schema'])}")
        for message in messages[already:]:
            if message["role"] == "user":
                lines.append(f"--- USER ---\n{render(message['content'])}")
        Handler.seen[key] = len(messages) + 1
        answer = self.folder / f"reply-{number}.json"
        (self.folder / "pending.txt").write_text("\n\n".join(lines), encoding="utf-8")
        while not answer.exists():
            time.sleep(0.5)
        reply = json.loads(answer.read_text(encoding="utf-8"))
        (self.folder / "pending.txt").unlink()
        content = [{"type": "text", "text": reply["text"]}] if reply.get("text") else []
        for index, call in enumerate(reply.get("tool_calls") or []):
            content.append({"type": "tool_use", "id": f"toolu_{number}_{index}", "name": call["name"], "input": call["input"]})
        body = json.dumps(
            {
                "id": f"msg_{number}",
                "type": "message",
                "role": "assistant",
                "model": request["model"],
                "content": content,
                "stop_reason": "tool_use" if reply.get("tool_calls") else "end_turn",
                "stop_sequence": None,
                "usage": {"input_tokens": tokens(request), "output_tokens": tokens(content)},
            }
        ).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def serve(folder: Path, port: int) -> int:
    Handler.folder = folder
    (folder / "files").mkdir(parents=True, exist_ok=True)
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
    return 0


def show_next(folder: Path) -> int:
    ends = time.monotonic() + WAIT_SECONDS
    while time.monotonic() < ends:
        pending = folder / "pending.txt"
        number = len(list(folder.glob("reply-*.json"))) + 1
        if pending.exists() and pending.read_text(encoding="utf-8").startswith(f"=== request {number} "):
            sys.stdout.write(pending.read_text(encoding="utf-8") + "\n")
            return 0
        if (folder / "finished").exists():
            print("FINISHED: the factory has exited; no more requests.", (folder / "finished").read_text())
            return 0
        time.sleep(1)
    print("WAIT: nothing is pending yet; call next again.")
    return 0


def resolve(folder: Path, value):
    if isinstance(value, dict):
        if set(value) == {"$file"}:
            return (folder / "files" / value["$file"]).read_text(encoding="utf-8")
        return {key: resolve(folder, item) for key, item in value.items()}
    return value


def send_reply(folder: Path) -> int:
    reply = json.loads((folder / "reply.json").read_text(encoding="utf-8-sig"))
    calls = reply.get("tool_calls") or []
    reply["text"] = resolve(folder, reply.get("text") or "")
    if not isinstance(reply["text"], str):
        # A JSON answer written as an object instead of a string.
        reply["text"] = json.dumps(reply["text"])
    if not reply.get("text") and not calls:
        print("ERROR: the reply needs text or tool_calls")
        return 1
    for call in calls:
        if not isinstance(call.get("name"), str) or not isinstance(call.get("input"), dict):
            print("ERROR: every tool call needs a name and an input object")
            return 1
        call["input"] = resolve(folder, call["input"])
    number = len(list(folder.glob("reply-*.json"))) + 1
    target = folder / f"reply-{number}.json"
    temporary = folder / "reply.tmp"
    temporary.write_text(json.dumps({"text": reply.get("text", ""), "tool_calls": calls}), encoding="utf-8")
    temporary.rename(target)
    print(f"sent reply {number}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=("serve", "next", "reply"))
    parser.add_argument("folder", type=Path)
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    if args.command == "serve":
        return serve(args.folder, args.port)
    return show_next(args.folder) if args.command == "next" else send_reply(args.folder)


if __name__ == "__main__":
    raise SystemExit(main())
