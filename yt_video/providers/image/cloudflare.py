"""Cloudflare Workers AI provider (FLUX.1 schnell by default, FLUX.2 klein opt-in)."""
from __future__ import annotations

import base64
import io

import requests

from yt_video.providers.image.base import NON_RETRYABLE_STATUSES, NonRetryableProviderError
from yt_video.logging import get_logger

logger = get_logger(__name__)

DEFAULT_MODEL = "@cf/black-forest-labs/flux-1-schnell"
# FLUX.2 models take multipart form fields and an output size of 256-1920 px per side.
_FLUX2_MARKER = "/flux-2-"
_FLUX2_MIN_DIM = 256
_FLUX2_MAX_DIM = 1920


class CloudflareProvider:
    name = "cloudflare"

    def __init__(
        self,
        account_id: str | None,
        api_token: str | None,
        model: str = DEFAULT_MODEL,
        http_post=requests.post,
    ) -> None:
        self.model = model
        self._account_id = account_id
        self._token = api_token
        self._post = http_post

    def available(self) -> bool:
        return bool(self._account_id and self._token)

    def _body(self, prompt: str, width: int, height: int, seed: int) -> dict:
        """Request-body kwargs for the model family."""
        if _FLUX2_MARKER not in self.model:
            return {"json": {"prompt": prompt, "steps": 4}}
        # (None, value) tuples make requests send plain multipart form fields.
        return {"files": {
            "prompt": (None, prompt),
            "width": (None, str(_clamp(width))),
            "height": (None, str(_clamp(height))),
            "seed": (None, str(seed)),
        }}

    def generate(self, prompt: str, width: int, height: int, seed: int) -> bytes | None:
        url = f"https://api.cloudflare.com/client/v4/accounts/{self._account_id}/ai/run/{self.model}"
        try:
            response = self._post(
                url,
                headers={"Authorization": f"Bearer {self._token}"},
                timeout=120,
                **self._body(prompt, width, height, seed),
            )
            status = getattr(response, "status_code", None)
            if status in NON_RETRYABLE_STATUSES:
                raise NonRetryableProviderError(self.name, status)
            response.raise_for_status()
            raw = base64.b64decode(response.json()["result"]["image"])
            return _fit(raw, width, height)
        except NonRetryableProviderError:
            raise
        except Exception as exc:
            logger.warning("cloudflare fetch failed: %s", exc)
            return None


def _clamp(side: int) -> int:
    return max(_FLUX2_MIN_DIM, min(_FLUX2_MAX_DIM, int(side)))


def _fit(raw: bytes, width: int, height: int) -> bytes:
    """Cover-resize and center-crop to exactly width x height; return JPEG bytes."""
    from PIL import Image

    img = Image.open(io.BytesIO(raw)).convert("RGB")
    scale = max(width / img.width, height / img.height)
    new_size = (max(width, round(img.width * scale)), max(height, round(img.height * scale)))
    img = img.resize(new_size, Image.LANCZOS)
    left, top = (img.width - width) // 2, (img.height - height) // 2
    img = img.crop((left, top, left + width, top + height))
    out = io.BytesIO()
    img.save(out, "JPEG", quality=90)
    return out.getvalue()
