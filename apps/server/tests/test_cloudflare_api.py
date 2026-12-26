"""Errors from Cloudflare, as the admin reads them."""

import io
import json
import urllib.error
import urllib.request
from email.message import Message

import pytest

from athena.tunnel import cloudflare_api
from athena.tunnel.cloudflare_api import CloudflareError


def refuse(monkeypatch: pytest.MonkeyPatch, code: int, message: str) -> None:
    def urlopen(request, timeout):
        body = json.dumps({"success": False, "errors": [{"message": message}]}).encode()
        raise urllib.error.HTTPError(request.full_url, code, "nope", Message(), io.BytesIO(body))

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)


@pytest.mark.parametrize(
    ("path", "permission"),
    [
        ("/accounts/a/access/apps", "Access: Apps and Policies → Edit"),
        ("/accounts/a/cfd_tunnel/t/configurations", "Cloudflare Tunnel → Edit"),
        ("/zones/z/dns_records", "Zone → DNS → Edit"),
        ("/zones", "Zone → Zone → Read"),
    ],
)
def test_names_the_missing_permission(
    monkeypatch: pytest.MonkeyPatch, path: str, permission: str
) -> None:
    refuse(monkeypatch, 403, "Authentication error")
    with pytest.raises(
        CloudflareError, match=f"Authentication error. The API token needs .*{permission}"
    ):
        cloudflare_api.call("t", "GET", path)


def test_other_errors_stay_as_they_are(monkeypatch: pytest.MonkeyPatch) -> None:
    refuse(monkeypatch, 400, "Invalid API Token")
    with pytest.raises(CloudflareError) as error:
        cloudflare_api.call("t", "GET", "/zones")
    assert str(error.value) == "Cloudflare: Invalid API Token"
