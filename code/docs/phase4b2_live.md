# Phase 4B.2-LIVE · December 13, 2026

**NO-GO for expansion.** The corrected Ramp smoke passed, and all ten selected views produced validated Gemini records. The comparison found unsupported timing and visual claims, transcription uncertainty, and funding-relevant omissions. The ten allocations remained grounded in the independent manual review.

Google publicly lists `gemini-3.5-flash-lite` with image, video, audio, and structured output support. Its Standard rates are $0.30 per million input tokens, $2.50 per million output tokens including thinking, and $0.03 per million cached input tokens. The pinned `google-genai` 3.9.0 SDK imported in the elevated execution context. [Google model card](https://aistudio.google.com/docs/models/gemini-3.5-flash-lite) · [Google Standard pricing](https://aistudio.google.com/docs/pricing#gemini-3.5-flash-lite)

## Project credential loading

The live transport resolves `.env` relative to the repository root derived from its module path. It calls the pinned `python-dotenv` loader with `override=False` and `interpolate=False` before validating credentials. Existing process variables take precedence. The presence check returned `True`. Git confirmed that `.env` is ignored and untracked. Regression tests exercised a temporary project from a different working directory, process-variable precedence, and missing credentials using dummy inputs.

## Forensic diagnosis and correction

The original failing attempt (`acf68a65…`) retained `invalid_response`, the input and configuration hashes, model revision, token counts, and latency. The attempt row, usage report, and empty observation cache contained no rejected payload, underlying exception, field path, or finish reason. The original code collapsed non-`STOP` finishes, JSON decoding errors, adapter checks, and record checks into the same error. Its 1,251 output tokens were below the configured 1,536 limit, but the missing finish reason prevents a definitive truncation diagnosis. **The exact exception, field, and received value from that first response cannot be recovered.**

The offline comparison reproduced a **schema compatibility and prompt design defect**. The API schema accepted four numbers at `$.facts[0].box` with any magnitude, while runtime required fractional coordinates between 0 and 1 with positive width and height. The old prompt said “normalized” without specifying the scale. Google's image guide uses 0–1000 for bounding boxes. For example, synthetic `[125, 100, 750, 500]` passed the old API schema but raised `ObservationFieldError` with `A box must be normalized to the supplied view` under the runtime contract. A second contract gap allowed `null` for `literal_text` and `uncertainty` in the API schema while runtime conditionally required them. These are demonstrated failure paths. Attribution of the discarded response to a specific path is unverified. [Google image guide](https://aistudio.google.com/docs/image-understanding#object-detection) · [Google structured output constraints](https://aistudio.google.com/docs/structured-output)

The corrected API schema bounds box items to [0, 1]. The prompt states the coordinate order, scale, option to omit a box by returning `null`, and the existing transcription and uncertainty conditions. The SDK fixture verified the configured bounds, `response.text`, and the `STOP` enum offline. The adapter now records the allowlisted finish reason and, on rejection, a safe exception classification with a field path and expected/received diagnostics. It stores JSON error positions without recording the body. The validator still rejects out-of-range boxes, missing required evidence, and invalid timestamps, and the ledger only caches completed attempts. A synthetic invalid box, missing transcription, and `MAX_TOKENS` response all remained outside the validated cache.

## Live execution and usage

The selected smoke view is the full Ramp spend-visibility artwork for `case_103` (`1b936c567dd0…`). Its original response failed in 4,708 ms with 1,338 input and 1,251 output tokens at $0.0035289. The single recovery generation completed with `STOP` in 3,788 ms with 1,386 input and 1,348 output tokens at $0.0037858. It returned the exact trace-dimension subheading with fractional boxes. The record was inspected against the artwork and manual facts before completing the remaining nine views. The full invocation reused that smoke record through the cache. The $0.50 cumulative ledger covered all attempts.

The initial network-enabled launch stopped on a read-permission error before any provider call. Hash-verified staging of the 12 selected still and frame inputs let the network-enabled process run the pilot against the same ledger. The original evidence inventory remained intact.

| Measurement | Recorded result |
| --- | ---: |
| Prepared and validated views | 10 of 10 |
| Model version from lookup | `3.5-flash-lite-07-2026` |
| Recovery generations / valid records / rejections | 12 / 10 / 2 |
| Cumulative generations / rejected responses | 13 / 3 |
| Recovery input / output / total tokens | 35,001 / 10,863 / 45,864 |
| Cumulative input / output / total tokens | 36,339 / 12,114 / 48,453 |
| Cached input, included in the input total | 3,499 reported on one attempt |
| Thinking tokens | Unreported |
| Recovery generation latency, median / range | 6,724 ms / 3,577–44,082 ms |
| Recovery estimated cost | $0.03671307 |
| Cumulative estimated cost and ledger charge | $0.04024197 |
| Remaining ledger capacity | $0.45975803 |

The recovery caught two **provider output errors** despite `STOP` and in-range coordinates. The Amul full still had `ObservationFieldError` at `$.facts[0].box` with `[1, 1, 0.8625, 0.5125]`, which reverses both dimensions. Starbucks had the same exception at `$.facts[6].box` with `[0.73, 0.392, 0.271, 0.411]`, which reverses the horizontal dimension. Both received a single permitted retry and validated. Neither failed response entered either validated cache. These errors establish a coordinate-order failure on those attempts. The first Ramp error remains unclassified. [Selected inputs](../../development/phase4b2/selection.json) · [Per-attempt usage and validation diagnostics](../../development/phase4b2/pilot_usage.json)

For the existing estimate of 47 stills and 22 historically bounded video views, extrapolating by modality from the ten validated responses gives about **143,670 input tokens, 61,473 output tokens, and $0.193**. Including the two observed recovery retries gives about **184,516 input tokens, 70,265 output tokens, and $0.228**. The estimates use observed average cost per prepared view, including the observed cached-token discount. Longer clips, cache variation, and response rejection rates can change the result. These are projections, with no calls to the wider inventory.

## Independent observations and discrepancies

The 74 hosted facts were compared by view with the 23 independent manual facts, checking the wording, observation scope, timing and content wherever there was a counterpart. Manual facts provide no reference boxes, so box accuracy is unscored. Supplemental audio, fine print, and unsupported factual additions do not enter the allocation evidence. [Manual observation records](phase4b2_review.json) · [Original inspection and source records](phase4b2.md#inspected-views)

| Prepared view | Agreement | Disagreement or evidence gap |
| --- | --- | --- |
| Ramp spend visibility, full image | Exact trace-dimension subheading and dashboard title at full-image scope. | The Cursor card and output-token count are omitted. The artwork confirms that both are present. |
| Ramp cost ownership, full image | Exact ownership subheading and `Claude Opus 4.6` chart label. The chart uses a model grouping. | A team, project or key-level chart breakdown remains unsupported. |
| Amul, top 76% crop | The exact crop excludes the footer address. Store branding and flavour copy are present. | The composition record omits the orange chairs behind the glass. The address absence applies inside the crop. |
| Amul, full image | The branding, parlour text, city and postcode agree. | The model flattens the two address lines into one and changes the formatting. The administrative location still supports the full-artwork exclusion. |
| Starbucks, 0–10,000 ms | The order-ahead overlay at 3,200 ms, ASAP at 5,033.3 ms and `11:10-11:15` at 7,100 ms match the manual frames. | The model lists `11:10-11:15` without establishing its highlighted selection state. Music is reported as audio, while the independent fact at 3,200 ms is the on-screen caption. |
| Cadbury booth, 0–6,040 ms | `Postal Service` and `Send a free gift secretly` are both captured at 3,040 ms. | The model transcribes both cues without describing the physical relation of the held board to the booth sign. This distinction remains manual evidence. |
| Cadbury animation, 0–10,000 ms | Purple artwork and a shushing Santa are consistent with the clip. The gift line matches at 5,040 ms. | The claim that the headline is visible from 0 ms is false at the opening frame. The hosted fine print gives 2025, while the low-resolution frame appears to read 2026. The year is unconfirmed for decision use. |
| GitHub setup, 2,700–6,200 ms | The modal text and Trigger, Time of day, and Day of week labels match the 4,466.7 ms setup frame. | The model assigns the labels to the whole interval. The modal fields are absent at 2,700 ms and closing by 6,166.7 ms. The bounded view contains the setup, but the claimed full-duration display is false. |
| GitHub result, 8,700–11,600 ms | The draft heading is captured at 10,733.3 ms. | The funding-relevant `Highlights` heading is omitted despite being legible in the supplied frame. The output window is kept distinct from the setup window. |
| Cursor opening, 0–3,000 ms | A presenter behind the open laptop is recognized. | The model omits the dark top, covers the laptop only through 2,800 ms, and calls the dark Apple mark illuminated. The inspected frames show no illumination. The audio transcription has no manual counterpart. |

The known source discrepancies are reported segment tails beyond decoded picture. The Starbucks tail is 5 ms, the Cadbury booth tail is 19 ms, and the Cadbury animation tail is 5 ms. The selection retains the reported bounds and the bounded inputs separately.

## Recomputed allocations

The ten recomputed decisions reproduced the prior Phase 4B.2 decision file byte for byte. Total supported spend is **$864**, with **$471 unallocated**. Against the pre-review baseline, the manual evidence funds six additional placements for **$759**. This phase introduced zero allocation changes. [Decision comparison and authorization sources](../../development/phase4b2/decisions.json)

| Case | Funded from reviewed evidence | Change vs. pre-review | Unallocated |
| --- | --- | ---: | ---: |
| `case_75` | Held pending a qualifying ownership breakdown | $0 | $130 |
| `case_103` | `ad_55` · $108 | +$108 | $22 |
| `case_236` | `ad_13` · $105, with pickup cue verified | $0 | $25 |
| `case_246` | Held pending review of the other candidate | $0 | $125 |
| `case_268` | `ad_202` · $130 | +$130 | $0 |
| `case_379` | `ad_207` · $125 | +$125 | $0 |
| `case_614` | `ad_21` · $116 | +$116 | $19 |
| `case_627` | `ad_203` · $130 | +$130 | $0 |
| `case_638` | `ad_71` · $150, with the historical cohort comparison still open | +$150 | $0 |
| `case_639` | No spend under the full-artwork lock | $0 | $150 |

## Verification and expansion decision

All 96 regression tests passed. The independent numerical audit passed the ten pilot plans and all 500 scored requests through the current solver in memory, with zero violations. The ten-decision artifact reproduced byte for byte. The locked holdout was left out of the investigation and submission artifact paths were absent.

Keep expansion on hold. Structural validation can catch invalid boxes and out-of-bounds timestamps. The remaining risks are timestamps that overstate when a fact is visible, incomplete retrieval of decision-critical details, and overly precise low-resolution transcriptions. Those errors can pass the schema, and this pilot still depends on independent manual confirmation for funding decisions.
