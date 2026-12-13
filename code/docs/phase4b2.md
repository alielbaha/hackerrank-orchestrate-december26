# Phase 4B.2 · Gemini integration and visual pilot

Ten funding-priority views were independently reviewed using the supplied artwork and decoded frames. Six new allocations were supported, one prior allocation acquired an explicit media clearance, and a full-frame address mismatch settled one no-spend decision. The credential preflight blocked live Gemini inference. The usage ledger records **0 generation attempts, 0 model lookups, 0 provider-reported tokens and $0.00 estimated spend**. Project-level availability, latency, response quality and audio interpretation remain unverified.

## Provider and accounting

Google lists `gemini-3.5-flash-lite` for image, video and audio input with structured responses. On the Developer API Standard tier, Google quotes $0.30 per million input tokens, $2.50 per million output tokens including thinking, and $0.03 per million cached input tokens. The prices were checked December 13, 2026, Europe/Paris. The adapter uses the official SDK pinned at `google-genai==3.9.0`. An offline SDK smoke test exercised the structured response configuration, inline MP4 with a 4 FPS video sampling request, and disabled SDK retries. [Model card](https://ai.google.dev/gemini-api/docs/models/gemini-3.5-flash-lite) · [Pricing](https://ai.google.dev/gemini-api/docs/pricing/) · [Video documentation](https://ai.google.dev/gemini-api/docs/generate-content/video-understanding) · [Structured output documentation](https://ai.google.dev/gemini-api/docs/structured-output)

The adapter reads `GEMINI_API_KEY` from the process environment and checks model availability before dispatch. It sends one view at a time, with exact PNG crops or a native audio/video clip limited to each verified original-timeline interval. Prepared frame PTS and hashes stay attached. The response schema limits each observation to factual fields. Runtime checks reject unexpected properties, bad input references, missing required transcriptions, and timestamps outside the actual input or spanning a gap. The SQLite ledger reserves estimated spend before each attempt, holds the reservation when costs are unknown, and stops further dispatch on an estimate overrun. The ledger runs across pilot invocations sharing the same output directory. The request cache covers view, transmitted media hashes, model, prompt and configuration. The pilot admits at most two attempts per view per invocation, and the configured ceiling cannot exceed $0.50.

Usage retains raw provider categories and model revision when available, per-attempt latency, retry index and cache status. Cached input is a subset of the prompt. Thinking is included once at the output rate. Ledger charges can exceed reported estimates when responses lack complete metadata. Pilot telemetry lives under `development/phase4b2/` and is separate from the submission usage report.

## Inspected views

| Prepared view | Observed detail | Funding linkage |
| --- | --- | --- |
| Ramp AI spend visibility, full image | “Trace changes by provider and model.” The white dashboard includes a Cursor card and output-token count. | `case_103`, `ad-limit_644` |
| Ramp cost ownership, full image | “See spend by team, project or key where available.” The single chart bar is labeled “Claude Opus 4.6.” | `case_75`, `ad-limit_638` |
| Amul storefront, full image | The footer identifies Waluj Mahanagar, Sambhajinagar, Maharashtra 431136. | `case_639`, locked full artwork |
| Same Amul artwork, top 76% crop | The 480 × 456 pixel crop ends above the address footer. It retains the shop and English flavor headline. | `case_638`, signed crop and current Panchvati captions |
| Starbucks scheduled pickup, 0–10,000 ms decoded | “Order ahead in the app” at 3,200 ms. The pickup menu shows “ASAP in 3-6 mins” at 5,033.3 ms and highlights “11:10-11:15” at 7,100 ms. | `case_236`, `ad-limit_626`, `delivery_2097`, `video-segment_449`–`451` and `475` |
| Cadbury live booth, 0–6,040 ms decoded | At 3,040 ms the presenter holds “Send a free gift secretly” beneath the physical Postal Service sign. | `case_614`, `ad-limit_680`, `delivery_2363` |
| Cadbury animated Santa, 0–10,000 ms decoded | Purple card with a shushing cartoon Santa and English gift copy across the decoded window. | `case_614`, `ad-limit_683`, `delivery_2364` |
| GitHub master, 2,700–6,200 ms | “New automation” dialog with Trigger, Time of day and Day of week at 4,466.7 ms. | `case_268`, `ad-limit_831`; `case_627`, `ad-limit_837` |
| Same GitHub master, 8,700–11,600 ms | The generated “Release notes draft” shows its “Highlights” section at 10,733.3 ms. | `case_268`, `ad-limit_832`; `case_627`, `ad-limit_838` |
| Cursor demo opening, 0–3,000 ms | A presenter in a dark top sits behind an open laptop. The laptop stays in frame through the observed opening. | `case_246`, `ad-limit_856`; `case_379`, `ad-limit_862` |

The reported Starbucks tail extends 5 ms beyond decoded picture. The live and animated Cadbury report tails extend 19 ms and 5 ms past decoded picture, respectively. The ledger and source references retain reported and inspected intervals separately. The Starbucks menu depicts the selection while the supplied records leave external app functionality and destination behavior unverified. The decision retains the existing caption, CTA and destination. Audio streams were retained in the six MP4s. The local verification used visual frames and native-clip decoding, with audio transcription pending live inference.

## Allocation impact

| Case | Funded after local review | Left unallocated | Result |
| --- | --- | ---: | --- |
| `case_103` | `ad_55` $108 | $22 | Artwork and CTA meet the current Ramp follow-up condition. |
| `case_236` | `ad_13` $105 | $25 | Same amount as baseline. The depicted pickup choice confirms the video condition. `ad_12` has an empty catalog attachment. |
| `case_268` | `ad_202` $130 | $0 | Setup window qualifies. The later window lacks the setup dialog. |
| `case_379` | `ad_207` $125 | $0 | The laptop opening qualifies for the work-session slot. `ad_206` remains unreviewed. |
| `case_614` | `ad_21` $116 | $19 | The live booth shows both required physical cues. The animated card fails the current sign-off. |
| `case_627` | `ad_203` $130 | $0 | The generated draft window qualifies for output verification. |
| `case_638` | `ad_71` $150 | $0 | The crop satisfies the render rule. The other arm's cohort reconciliation and the historical comparison remain open. |
| `case_639` | — | $150 | The full artwork shows a different city. No spend is supported under the production lock. |
| `case_246` | — | $125 | The reviewed laptop cut fails this dialogue slot. The other candidate still needs clip review. |
| `case_75` | — | $130 | The ownership wording is visible. A qualifying team, project or key-level breakdown is still unverified. |

The solver binds the reusable, independently reviewed facts to original media hashes, the exact render or cutoff-visible delivery windows, and the current signed condition. The existing deterministic checks apply to performance, scoped eligibility, booking terms, guardrails and spend. The ten local plans passed the independent numerical audit. The 4A and 4B.1 regressions still exercise their historical baseline, and the 4B.2 tests exercise the updated solver path.

## Projected usage and reproduction

The planning estimate uses a 1,500-token still input, 2,000 fixed input tokens per video view, 1,100 input tokens per decoded video second, and 900 combined output and thinking tokens per view. One first attempt for each pilot view projects 56,984 input tokens, 9,000 combined output and thinking tokens, and about **$0.040**. One first attempt for each of the 47 still and 22 historically bounded video views in the full inventory projects 229,164 input tokens, 62,100 combined output and thinking tokens, and about **$0.224**. That estimate allows no local cache hits or retries and excludes six reference-only video views without served intervals. These are planning estimates rather than provider measurements. The local pre-dispatch reservation uses a higher estimate.

The [manual observation records](phase4b2_review.json), [selection manifest](../../development/phase4b2/selection.json), [decision comparison](../../development/phase4b2/decisions.json), and [pilot usage](../../development/phase4b2/pilot_usage.json) cover the scoped pilot. From the repository root on Windows, use the following command with the pinned SDK installed and a supported FFmpeg on hand. `--live` requires the key in the Codex process environment. Omitting it prepares and evaluates exactly the same ten views locally.

```powershell
python -B code/pilot_4b2.py --ffmpeg 'C:/Users/Pro/AppData/Local/CapCut/Apps/9.5.0.4050/ffmpeg.exe' --live
```
