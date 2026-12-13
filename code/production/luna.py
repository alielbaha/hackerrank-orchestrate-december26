"""Stateless GPT-6 Luna calls through the official Responses SDK."""

import base64
import json
import os
from pathlib import Path
from threading import Lock
from time import monotonic, sleep

from production.gemini import ModelError


def credential(name, root):
    value = os.getenv(name)
    if value:
        return value
    path = Path(root) / ".env"
    if not path.is_file():
        return None
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        key, delimiter, value = line.strip().removeprefix("export ").partition("=")
        if delimiter and key.strip() == name:
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
                value = value[1:-1]
            return value or None
    return None


class Luna:
    def __init__(self, api_key, *, client=None, timeout=150):
        self.client = client
        self.api_key = api_key
        self.timeout = timeout
        self._blocked_until = 0.0
        self._schedule = Lock()

    def connect(self):
        if not self.api_key:
            raise ModelError("configuration", "missing_OPENAI_API_KEY")
        try:
            from openai import OpenAI
        except ImportError:
            raise ModelError("configuration", "missing_openai_sdk") from None
        try:
            return OpenAI(api_key=self.api_key, base_url="https://api.openai.com/v1",
                          timeout=self.timeout, max_retries=0)
        except Exception:
            raise ModelError("configuration", "openai_client_initialization") from None

    def generate(self, model, prompt, context, assets, schema, thinking):
        if thinking != "high":
            raise ModelError("configuration", "luna_requires_high_effort")
        if self.client is None:
            self.client = self.connect()
        content = [{"type": "input_text", "text": json.dumps(context, ensure_ascii=False, allow_nan=False)}]
        for asset in assets:
            if asset.mime not in {"image/png", "image/jpeg", "image/webp"}:
                raise ModelError("configuration", "unsupported_luna_input")
            encoded = base64.b64encode(asset.data).decode("ascii")
            content.extend(({"type": "input_text", "text": f"Evidence input {asset.id}"},
                            {"type": "input_image", "image_url": f"data:{asset.mime};base64,{encoded}",
                             "detail": "original"}))
        while True:
            with self._schedule:
                delay = self._blocked_until - monotonic()
            if delay <= 0:
                break
            sleep(min(delay, 30))
        try:
            result = self.client.responses.create(
                model=model, instructions=prompt, input=[{"role": "user", "content": content}],
                reasoning={"effort": "high"}, store=False, max_output_tokens=24000,
                text={"format": {"type": "json_schema", "name": "campaign_evidence",
                                  "strict": True, "schema": schema}},
            )
        except Exception as exc:
            status = getattr(exc, "status_code", None)
            code = getattr(exc, "code", None)
            if code in {"insufficient_quota", "billing_hard_limit_reached"}:
                raise ModelError("quota", code) from None
            if status == 429:
                headers = getattr(getattr(exc, "response", None), "headers", {})
                try:
                    retry_after = min(90.0, max(2.0, float(headers.get("retry-after", 5))))
                except (TypeError, ValueError):
                    retry_after = 5.0
                with self._schedule:
                    self._blocked_until = max(self._blocked_until, monotonic() + retry_after)
                raise ModelError("retryable", 429, retry_after=retry_after) from None
            if status in {408, 409, 429, 500, 502, 503, 504} or type(exc).__name__ in {
                    "APIConnectionError", "APITimeoutError"}:
                raise ModelError("retryable", status or "transport") from None
            raise ModelError("request", status or type(exc).__name__) from None
        usage = None
        if result.usage is not None:
            totals = result.usage
            thoughts = getattr(totals.output_tokens_details, "reasoning_tokens", 0) or 0
            usage = {
                "promptTokenCount": totals.input_tokens,
                "candidatesTokenCount": max(0, totals.output_tokens - thoughts),
                "thoughtsTokenCount": thoughts,
                "cachedContentTokenCount": getattr(totals.input_tokens_details, "cached_tokens", 0) or 0,
                "totalTokenCount": totals.total_tokens,
            }
        status = result.status
        if status == "completed":
            status = "STOP" if result.output_text else "refusal_or_empty"
        elif status == "incomplete":
            status = getattr(result.incomplete_details, "reason", None) or "incomplete"
        return result.output_text, usage, status


class HybridTransport:
    def __init__(self, luna, gemini):
        self.luna = luna
        self.gemini = gemini

    def generate(self, model, prompt, context, assets, schema, thinking):
        backend = self.luna if model.startswith("gpt-") else self.gemini
        return backend.generate(model, prompt, context, assets, schema, thinking)
