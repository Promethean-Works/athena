"""The few Cloudflare API calls publishing an app needs. Blocking: call from a worker thread."""

import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

API = "https://api.cloudflare.com/client/v4"
TIMEOUT = 30


class CloudflareError(Exception):
    """Cloudflare refused or couldn't be reached. The message is for the admin."""


def call(token: str, method: str, path: str, body: dict | None = None, **query: str) -> Any:
    """The `result` of an API call."""
    url = API + path + (f"?{urllib.parse.urlencode(query)}" if query else "")
    request = urllib.request.Request(
        url,
        data=None if body is None else json.dumps(body).encode(),
        method=method,
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            answer = json.load(response)
    except urllib.error.HTTPError as exc:
        raise CloudflareError(f"Cloudflare: {_message(exc.read()) or exc.reason}") from None
    except (OSError, ValueError) as exc:
        raise CloudflareError(f"Couldn't reach Cloudflare: {exc}") from None
    if not answer.get("success", False):
        raise CloudflareError(f"Cloudflare: {_message(json.dumps(answer).encode())}")
    return answer.get("result")


def _message(raw: bytes) -> str:
    try:
        errors = json.loads(raw).get("errors") or []
    except (ValueError, AttributeError):
        return ""
    return "; ".join(str(e.get("message", "")) for e in errors if isinstance(e, dict))
