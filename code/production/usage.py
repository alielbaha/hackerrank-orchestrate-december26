"""Render the required report from completed run receipts."""

from collections import defaultdict
from decimal import Decimal


# Standard USD per million noncached input, audio input, and output tokens.
RATES = {
    "gpt-6-luna": ("0.10", "0.10", "0.50"),
    "gemini-3.5-flash-lite": ("0.30", "0.30", "2.50"),
    "gemini-3.1-flash-lite": ("0.25", "0.50", "1.50"),
    "gemini-3-flash-preview": ("0.50", "1.00", "3.00"),
    "gemini-3.5-flash": ("1.50", "1.50", "9.00"),
}


def usage_report(events, request_count, csv_sha256, rate_overrides=None):
    rates = {**RATES, **(rate_overrides or {})}
    totals = defaultdict(lambda: [0, 0, 0, 0, 0, Decimal(0), False])
    for row in events:
        if row["step"] != "model_call":
            continue
        usage = row.get("usage") or {}
        if usage.get("sharedBatchCall"):
            continue
        model = row["model"]
        total = totals[row["provider"], model]
        total[0] += 1
        if "promptTokenCount" not in usage:
            total[4] += 1
            if row["status"] not in {"quota", "request"} and row.get("code") != 429:
                total[6] = True
            continue
        input_tokens = usage["promptTokenCount"]
        answer = usage.get("candidatesTokenCount", 0)
        thoughts = usage.get("thoughtsTokenCount", 0)
        total[1] += input_tokens
        total[2] += answer
        total[3] += thoughts
        audio = sum(x["tokenCount"] for x in usage.get("promptTokensDetails", []) if x["modality"] == "AUDIO")
        cached = usage.get("cachedContentTokenCount", 0)
        luna = model == "gpt-6-luna"
        if (model not in rates or (cached and not luna) or
                not usage.get("promptTokensDetails") and rates[model][0] != rates[model][1]):
            total[6] = True
            continue
        std, audio_rate, out = map(Decimal, rates[model])
        if luna and input_tokens > 272_000:
            std *= 2
            out *= Decimal("1.5")
        total[5] += ((input_tokens - audio - cached) * std + audio * audio_rate +
                     cached * std / 10 + (answer + thoughts) * out) / 1_000_000
    summary = [sum(values[i] for values in totals.values()) for i in range(6)]
    incomplete = any(values[6] for values in totals.values())
    lines = [
        "# Token usage and cost", "", f"Requests counted: {request_count}",
        f"Output CSV SHA-256: `{csv_sha256}`", "",
        "| Provider | Model | API calls | Input tokens | Answer tokens | Thinking tokens | Without usage | Estimated USD |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for (provider, model), (calls, inp, out, thoughts, missing, cost, partial) in sorted(totals.items()):
        estimate = f"{cost:.8f}" + (" (partial)" if partial else "")
        lines.append(f"| {provider} | {model} | {calls} | {inp} | {out} | {thoughts} | {missing} | {estimate} |")
    calls, inp, out, thoughts, missing, cost = summary
    lines.extend((f"| **Total** | | {calls} | {inp} | {out} | {thoughts} | {missing} | {cost:.8f}"
                  f"{' (partial)' if incomplete else ''} |", "", f"Total recorded tokens: {inp + out + thoughts}",
                  f"Average recorded tokens per request: {(inp + out + thoughts) / request_count:.2f}",
                  f"Estimated USD per request: {cost / request_count:.8f}" + (" (partial)" if incomplete else ""), "",
                  "Estimates use Standard list prices. Retries with a usage receipt are included. A shared API "
                  "request appears once in the totals. Provisional prices and missing usage can limit the estimate. "
                  "[Gemini Developer API pricing](https://ai.google.dev/gemini-api/docs/pricing/) · "
                  "[OpenAI API pricing](https://developers.openai.com/api/docs/pricing)", ""))
    return "\n".join(lines)
