"""HTTP plumbing shared by every site handler (server-rendered apps, the React apps' JSON APIs, business sites)."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from urllib.parse import parse_qsl


@dataclass
class Response:
    status: int = 200
    body: str | bytes = ""
    location: str | None = None  # redirect target (303)
    url: str | None = None  # canonical URL of the rendered page when it differs from the request (failed POST)
    content_type: str = "text/html; charset=utf-8"
    headers: dict = field(default_factory=dict)

    def bytes(self) -> bytes:
        return self.body if isinstance(self.body, bytes) else self.body.encode()

    @property
    def text(self) -> str:
        return self.body.decode() if isinstance(self.body, bytes) else self.body


def json_response(payload, status: int = 200) -> Response:
    return Response(status, json.dumps(payload, ensure_ascii=False, default=str),
                    content_type="application/json; charset=utf-8", headers={"Cache-Control": "no-store"})


def parse_body(body: bytes | str | None, content_type: str | None) -> dict | None:
    """A request body as the ``form`` dict site handlers take: urlencoded forms and JSON objects."""
    if not body:
        return None
    text = body.decode() if isinstance(body, bytes) else body
    if (content_type or "").startswith("application/json"):
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            return {}
        return data if isinstance(data, dict) else {"_": data}
    return dict(parse_qsl(text, keep_blank_values=True))
