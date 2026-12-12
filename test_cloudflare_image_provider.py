"""Cloudflare Workers AI image provider — request shape and response parsing."""

import base64
from io import BytesIO

from services import image_service
import config as config_mod


class _FakeResponse:
    def __init__(self, status_code, payload):
        self.status_code = status_code
        self._payload = payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self):
        return self._payload


def _png_b64(w=64, h=36):
    from PIL import Image
    buf = BytesIO()
    Image.new("RGB", (w, h), (10, 120, 200)).save(buf, "PNG")
    return base64.b64encode(buf.getvalue()).decode()


def _set_creds(monkeypatch, account="acct123", token="tok456"):
    cfg = config_mod.config
    monkeypatch.setattr(cfg, "CLOUDFLARE_ACCOUNT_ID", account, raising=False)
    monkeypatch.setattr(cfg, "CLOUDFLARE_API_TOKEN", token, raising=False)
    monkeypatch.setattr(
        cfg, "CLOUDFLARE_IMAGE_MODEL", "@cf/black-forest-labs/flux-2-klein-4b", raising=False
    )


def test_cloudflare_posts_multipart_and_decodes(monkeypatch):
    _set_creds(monkeypatch)
    b64 = _png_b64()
    seen = {}

    def fake_post(url, headers=None, files=None, timeout=None):
        seen.update(url=url, headers=headers, files=files)
        return _FakeResponse(200, {"success": True, "result": {"image": b64}})

    monkeypatch.setattr(image_service.requests, "post", fake_post)
    data = image_service._fetch_cloudflare("a bull market", 1920, 1080, 7)

    assert data == base64.b64decode(b64)
    assert seen["url"].endswith(
        "/accounts/acct123/ai/run/@cf/black-forest-labs/flux-2-klein-4b"
    )
    assert seen["headers"]["Authorization"] == "Bearer tok456"
    assert seen["files"]["width"] == (None, "1920")
    assert seen["files"]["height"] == (None, "1080")
    assert seen["files"]["seed"] == (None, "7")


def test_cloudflare_clamps_dimensions(monkeypatch):
    _set_creds(monkeypatch)
    seen = {}

    def fake_post(url, headers=None, files=None, timeout=None):
        seen["files"] = files
        return _FakeResponse(200, {"success": True, "result": {"image": _png_b64()}})

    monkeypatch.setattr(image_service.requests, "post", fake_post)
    image_service._fetch_cloudflare("x", 3840, 100, 1)
    assert seen["files"]["width"] == (None, "1920")
    assert seen["files"]["height"] == (None, "256")


def test_cloudflare_skips_without_credentials(monkeypatch):
    _set_creds(monkeypatch, account=None, token=None)

    def boom(*a, **k):
        raise AssertionError("should not call the API without credentials")

    monkeypatch.setattr(image_service.requests, "post", boom)
    assert image_service._fetch_cloudflare("x", 1920, 1080, 1) is None


def test_cloudflare_returns_none_on_429_and_api_error(monkeypatch):
    _set_creds(monkeypatch)
    monkeypatch.setattr(
        image_service.requests, "post",
        lambda *a, **k: _FakeResponse(429, {"success": False}),
    )
    assert image_service._fetch_cloudflare("x", 1920, 1080, 1) is None

    monkeypatch.setattr(
        image_service.requests, "post",
        lambda *a, **k: _FakeResponse(200, {"success": False, "errors": [{"code": 5006}]}),
    )
    assert image_service._fetch_cloudflare("x", 1920, 1080, 1) is None


def test_cloudflare_registered_and_cache_tag(monkeypatch):
    _set_creds(monkeypatch)
    monkeypatch.setattr(
        config_mod.config, "IMAGE_PROVIDERS", ["cloudflare", "pollinations"], raising=False
    )
    assert image_service._IMAGE_PROVIDERS["cloudflare"] is image_service._fetch_cloudflare
    assert image_service._provider_cache_tag().startswith(
        "cloudflare-@cf/black-forest-labs/flux-2-klein-4b,"
    )
