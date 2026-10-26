"""A scripted OpenAI-compatible chat-completions server for tests (stdlib only).

``POST /v1/chat/completions`` returns the next scripted assistant message. Scripts are chosen per request:

- ``server.script(key, [msg, ...])`` registers a script for any conversation whose messages contain ``key``
  (a substring of some message's content). The reply is ``script[n]``, where ``n`` is the number of assistant
  messages already in the request. Concurrent conversations therefore never steal each other's turns.
- ``server.enqueue(msg, ...)`` is a plain FIFO, used when no keyed script matches.

A message is a dict like ``{"content": "hi"}`` or ``{"tool_calls": [("wallet_pay", {"to": "p_ankit"})]}``;
``(name, args)`` tool-call tuples are expanded to OpenAI wire format. Every request body is kept in
``server.requests``.
"""

from __future__ import annotations

import itertools
import json
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def _wire_message(msg: dict, counter) -> dict:
    out = {"role": "assistant", "content": msg.get("content")}
    calls = []
    for call in msg.get("tool_calls") or []:
        if isinstance(call, tuple):
            name, args = call
            call = {"id": f"call_{next(counter)}", "type": "function",
                    "function": {"name": name, "arguments": json.dumps(args)}}
        calls.append(call)
    if calls:
        out["tool_calls"] = calls
    return out


class MockOpenAIServer:
    def __init__(self) -> None:
        self.requests: list[dict] = []
        self._scripts: list[tuple[str, list[dict]]] = []
        self._queue: deque[dict] = deque()
        self._lock = threading.Lock()
        self._ids = itertools.count(1)
        self._httpd: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    # -- scripting --------------------------------------------------------------------------------------------

    def script(self, key: str, messages: list[dict]) -> None:
        with self._lock:
            self._scripts.append((key, list(messages)))

    def enqueue(self, *messages: dict) -> None:
        with self._lock:
            self._queue.extend(messages)

    def reset(self) -> None:
        with self._lock:
            self._scripts.clear()
            self._queue.clear()
            self.requests.clear()

    def _reply(self, body: dict) -> dict:
        messages = body.get("messages") or []
        text = "\n".join(m["content"] for m in messages if isinstance(m.get("content"), str))
        turn = sum(1 for m in messages if m.get("role") == "assistant")
        with self._lock:
            self.requests.append(body)
            for key, script in self._scripts:
                if key in text:
                    if turn >= len(script):
                        raise LookupError(f"script {key!r} has no turn {turn}")
                    msg = script[turn]
                    break
            else:
                if not self._queue:
                    raise LookupError("no scripted response left")
                msg = self._queue.popleft()
            message = _wire_message(msg, self._ids)
        return {
            "id": f"chatcmpl-mock-{next(self._ids)}",
            "object": "chat.completion",
            "created": int(time.time()),
            "model": body.get("model", "mock"),
            "choices": [{"index": 0, "message": message, "logprobs": None,
                         "finish_reason": "tool_calls" if message.get("tool_calls") else "stop"}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
        }

    # -- server -----------------------------------------------------------------------------------------------

    @property
    def base_url(self) -> str:
        assert self._httpd is not None
        host, port = self._httpd.server_address[:2]
        return f"http://{host}:{port}/v1"

    def start(self) -> "MockOpenAIServer":
        server = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args) -> None:  # keep test output quiet
                pass

            def _send(self, status: int, payload: dict) -> None:
                data = json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self) -> None:
                if self.path.rstrip("/") == "/v1/models":
                    self._send(200, {"object": "list", "data": [{"id": "mock", "object": "model"}]})
                else:
                    self._send(404, {"error": {"message": "not found"}})

            def do_POST(self) -> None:
                if self.path.rstrip("/") != "/v1/chat/completions":
                    self._send(404, {"error": {"message": f"no route {self.path}"}})
                    return
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                if body.get("stream"):
                    self._send(400, {"error": {"message": "mock server does not stream"}})
                    return
                try:
                    self._send(200, server._reply(body))
                except LookupError as exc:
                    self._send(500, {"error": {"message": str(exc), "type": "mock_script_exhausted"}})

        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._thread = threading.Thread(target=self._httpd.serve_forever, name="mock-openai", daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        if self._httpd is not None:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None

    def __enter__(self) -> "MockOpenAIServer":
        return self.start()

    def __exit__(self, *exc) -> None:
        self.stop()
