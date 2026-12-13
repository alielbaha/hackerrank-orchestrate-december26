"""Gemini Developer API transport and auditable usage receipts."""

import base64
from collections import defaultdict
from concurrent.futures import Future
from dataclasses import replace
import json
import os
from threading import Lock, Timer
from time import monotonic, sleep
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


class ModelError(RuntimeError):
    def __init__(self, category, code, *, retry_after=0):
        self.category = category
        self.code = code
        self.retry_after = retry_after
        super().__init__(f"{category}: {code}")


def strict_json(text):
    def unique(fields):
        obj = dict(fields)
        if len(fields) != len(obj):
            raise ValueError("Duplicate JSON field")
        return obj

    def reject(_):
        raise ValueError("Nonfinite JSON number")

    return json.loads(text, object_pairs_hook=unique, parse_constant=reject)


class Gemini:
    def __init__(self, api_key=None, *, endpoint=None, timeout=60, spacing=0):
        self.api_key = api_key or os.getenv("GEMINI_API_KEY")
        self.endpoint = endpoint or "https://generativelanguage.googleapis.com/v1beta"
        self.timeout = timeout
        self.spacing = spacing
        self.next_call = defaultdict(float)
        self.schedule = Lock()

    def wait_for_turn(self, model):
        while True:
            with self.schedule:
                now = monotonic()
                wait = self.next_call[model] - now
                if wait <= 0:
                    self.next_call[model] = now + self.spacing
                    return
            sleep(min(wait, 30))

    def generate(self, model, prompt, context, assets, schema, thinking):
        if not self.api_key:
            raise ModelError("configuration", "missing_GEMINI_API_KEY")
        if not model or any(not (char.isascii() and (char.isalnum() or char in "-_.")) for char in model):
            raise ModelError("configuration", "invalid_model_id")
        parts = [{"text": json.dumps(context, ensure_ascii=False, allow_nan=False)}]
        for asset in assets:
            part = {"inlineData": {"mimeType": asset.mime, "data": base64.b64encode(asset.data).decode("ascii")}}
            if asset.mime == "video/mp4":
                part["videoMetadata"] = {"fps": 24}
            parts.extend(({"text": f"Evidence input {asset.id}"}, part))
        config = {"responseMimeType": "application/json", "responseJsonSchema": schema,
                  "maxOutputTokens": 16384 if "batch" in context else 8192, "temperature": 0}
        if thinking:
            config["thinkingConfig"] = {"thinkingLevel": thinking}
        request = Request(f"{self.endpoint}/models/{model}:generateContent", method="POST",
                          data=json.dumps({"systemInstruction": {"parts": [{"text": prompt}]},
                                           "contents": [{"role": "user", "parts": parts}],
                                           "generationConfig": config}).encode(),
                          headers={"Content-Type": "application/json", "x-goog-api-key": self.api_key})
        self.wait_for_turn(model)
        try:
            with urlopen(request, timeout=self.timeout) as response:
                output = json.load(response)
        except HTTPError as exc:
            status = exc.code
            quota, wait = [], 0
            if status == 429:
                try:
                    details = json.load(exc).get("error", {}).get("details", [])
                    quota = [violation.get("quotaId", "").casefold() for item in details
                             for violation in item.get("violations", [])]
                    wait = max((float(item["retryDelay"].removesuffix("s")) for item in details
                                if "retryDelay" in item), default=0)
                except (OSError, ValueError, AttributeError):
                    pass
            exc.close()
            category = ("quota" if any("perday" in name or "perday" in name.replace("_", "") for name in quota) else
                        "retryable" if status in {408, 429, 500, 502, 503, 504} else "request")
            if status == 429 and category == "retryable":
                with self.schedule:
                    self.next_call[model] = max(self.next_call[model], monotonic() + min(60, max(wait, 2)))
            raise ModelError(category, status, retry_after=wait) from None
        except (OSError, URLError):
            raise ModelError("retryable", "transport") from None
        except ValueError:
            raise ModelError("response", "invalid_envelope") from None
        item, = output.get("candidates", [])[:1] or [{}]
        content = "".join(part.get("text", "") for part in item.get("content", {}).get("parts", [])
                          if not part.get("thought"))
        return content, output.get("usageMetadata"), item.get("finishReason")


class BatchedGemini:
    """Coalesce concurrent calls with the same schema and preserve per-item evidence."""

    def __init__(self, transport, *, size=4, wait=0.6):
        self.transport, self.size, self.wait = transport, size, wait
        self.pending = defaultdict(list)
        self.lock = Lock()

    def generate(self, model, prompt, context, assets, schema, thinking):
        group = (model, prompt, json.dumps(schema), thinking)
        future = Future()
        entry = (future, context, assets)
        with self.lock:
            self.pending[group].append(entry)
            if len(self.pending[group]) == 1:
                Timer(self.wait, self.flush, args=(group, future)).start()
        return future.result()

    def flush(self, group, first):
        with self.lock:
            queue = self.pending.get(group)
            if not queue or queue[0][0] is not first:
                return
            batch = []
            total = 0
            while queue and len(batch) < self.size:
                count = sum(len(asset.data) for asset in queue[0][2])
                if batch and total + count > 11_000_000:
                    break
                total += count
                batch.append(queue.pop(0))
            if queue:
                Timer(0, self.flush, args=(group, queue[0][0])).start()
            else:
                del self.pending[group]
        model, prompt, schema_text, thinking = group
        schema = json.loads(schema_text)
        try:
            if len(batch) == 1:
                future, context, assets = batch[0]
                future.set_result(self.transport.generate(model, prompt, context, assets, schema, thinking))
                return
            inputs, media = [], []
            for index, (_, context, assets) in enumerate(batch):
                inputs.append({"index": index, "context": context})
                media.extend(replace(asset, id=f"{index}/{asset.id}") for asset in assets)
            wrapper = {"type": "object", "properties": {"results": {"type": "array", "items": {
                "type": "object", "properties": {"index": {"type": "integer"}, "response": schema},
                "required": ["index", "response"]}}}, "required": ["results"]}
            body, usage, finish = self.transport.generate(
                model, prompt + "\nProcess the batch entries independently. Use only the context and media for "
                "each entry. An input name PREFIX/ID belongs to entry PREFIX and its local witness ID is ID. "
                "Return exactly one indexed response for each entry.", {"batch": inputs}, media, wrapper, thinking)
            extracted = {}
            if finish == "STOP":
                try:
                    rows = strict_json(body)["results"]
                    extracted = {row["index"]: row["response"] for row in rows}
                    if len(extracted) != len(rows):
                        extracted = {}
                except (KeyError, TypeError, ValueError):
                    pass
            for index, (future, _, _) in enumerate(batch):
                receipt = usage if index == 0 else {"sharedBatchCall": True}
                future.set_result((json.dumps(extracted.get(index)), receipt, finish))
        except Exception as exc:
            for index, (future, _, _) in enumerate(batch):
                if not future.done():
                    if index and isinstance(exc, ModelError):
                        shared = ModelError(exc.category, exc.code, retry_after=exc.retry_after)
                        shared.shared_batch = True
                        future.set_exception(shared)
                    else:
                        future.set_exception(exc)


class ModelCalls:
    def __init__(self, transport, models, *, delay=sleep, attempts=3):
        self.transport = transport
        self.models = models
        self.delay = delay
        self.attempts = attempts
        self.exhausted = set()

    def run(self, record, task, prompt, context, assets, schema, validate, *, role="reasoning"):
        choices = self.models[role]
        previous = None
        failure = ModelError("quota", "all_configured_models_exhausted")
        for attempt in range(self.attempts):
            model, thinking = choices[min(attempt, len(choices) - 1)]
            provider = "OpenAI" if model.startswith("gpt-") else "Google Gemini"
            if model in self.exhausted:
                continue
            usage = finish = None
            try:
                repair = {"previous_failure": previous} if previous else {}
                content, usage, finish = self.transport.generate(model, prompt, {**context, **repair},
                                                                 assets, schema, thinking)
                if finish != "STOP":
                    raise ModelError("response", finish or "no_candidate")
                result = validate(strict_json(content))
            except ModelError as exc:
                failure = exc
                if getattr(exc, "shared_batch", False):
                    usage = {"sharedBatchCall": True}
            except (ValueError, TypeError, KeyError) as exc:
                failure = ModelError("validation", str(exc) if isinstance(exc, ValueError) and not
                                     isinstance(exc, json.JSONDecodeError) else type(exc).__name__)
            else:
                record("model_call", task=task, provider=provider, model=model, status="ok",
                       usage=usage, finish=finish, attempt=attempt + 1, effort=thinking)
                return result
            record("model_call", task=task, provider=provider, model=model, status=failure.category,
                   code=failure.code, usage=usage, finish=finish, attempt=attempt + 1, effort=thinking)
            if failure.category == "configuration" or failure.code in {401, 403}:
                raise failure
            if failure.category == "quota":
                self.exhausted.add(model)
            previous = str(failure)
            if failure.category == "retryable" and attempt + 1 < self.attempts:
                self.delay(min(30, max(2 ** attempt, failure.retry_after)))
        raise failure
