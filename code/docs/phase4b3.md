# Phase 4B.3 · Native video evidence

Use **native video with synchronized audio, followed by targeted source-frame and OCR verification** for subsequent development. The combined method matches all ten independently reviewed allocations in this pilot. Full-window inference alone matches eight. Keep the existing independent confirmation gate on funding evidence. The experiment covers six eligible views from five masters and no held-out answers.

## Phase 4B.2 request audit

The six successful video attempts in the shared ledger bind the SHA-256 of each transmitted MP4 and its supplementary PNGs to the authorized view. Those MP4s match the retained byte hashes and each contains one audio stream. The live SDK path built an inline `video/mp4` part and set `VideoMetadata(fps=4)`. There was no media-resolution field. The records establish the request fields and prepared bytes. They contain no capture of the provider's internal sampled frames, downstream media resolution, or audio-token split. Audio observations in some hosted records show that the pipeline did more than inspect PNGs. [Phase 4B.2 live report](phase4b2_live.md) · [Phase 4B.2 attempt ledger](../../development/phase4b2/pilot_usage.json) · [Gemini video metadata](https://aistudio.google.com/api-reference/generate-content)

| Local check | Result |
| --- | --- |
| Video geometry | 360 × 360 or 360 × 640 for both phases and their corresponding originals. |
| Video fidelity | H.264 re-encode at source dimensions. Decoded source-to-clip PSNR was 48.22–49.99 dB across the six views. Pixel identity was not preserved. |
| Frame assignment | 965 encoded frames across the six views, with no measured relative PTS drift for corresponding original frames in either phase. |
| Audio synchronization | Waveform comparison at 0.5 ms resolution found zero lag in the five non-silent comparisons, with correlations of 0.99885–0.99972. The animated Cadbury soundtrack gave no correlation signal. The decoder emitted up to 20 ms of AAC tail samples beyond the corresponding video target. This is a decode-length measurement, not a verified speech or motion extension. |
| Served bounds | The Starbucks report ends 5 ms past decoded picture. The Cadbury booth report ends 19 ms past decoded picture and the animation report ends 5 ms past it. Those tails have no picture payload. Phase 4B.2's Cursor clip presented its final frame 3.003 ms past the 3,000 ms boundary. Phase 4B.3 clips that presentation at 3,000 ms and keeps all 72 in-range frame starts. |
| Response contract | Phase 4B.2 capped responses at 1,536 output tokens and twelve facts. It combined native video with selected PNGs and offered no explicit scene-progression or separate audio pass. Whole-window timing claims and omitted UI detail passed structural validation. |

[Codec and timeline measurements](../../development/phase4b3/codec_audit.json) · [Audio synchronization measurements](../../development/phase4b3/audio_sync_audit.json) · [Bounded input receipts and original frame PTS](../../development/phase4b3/bounded_inputs.json)

## Implementation and evidence custody

The native path verifies the asset hash and cutoff-visible view identity, then encodes one MP4 per contiguous eligible window. It keeps the video dimensions, explicitly trims the source waveform before AAC encoding, caps final-frame presentation at the authorized edge, and checks the decoded PTS sequence against the original PTS. When a targeted start falls between frame starts, the clip starts at the next in-range frame. The receipt keeps the requested interval, actual coverage, clip hash, and exact source PTS separately. A reported period without picture stays outside transport. No source video is sent merely with a server-side trim instruction. The explicit audio filter changes the payload hashes relative to the original comparison matrix, so the two sets have separate receipts.

Gemini receives the bounded MP4 and a generic prompt for directly observed scenes, visible words, transitions, UI states, speech and other sound events. The adapter maps approximate clip-relative milliseconds back to the original timeline and rejects out-of-bounds observations. The event verifier decodes original-resolution PNGs, attaches their exact PTS, and runs independent Windows OCR. It uses visual inspection for state changes OCR cannot express. The audio-only arm decodes the same bounded soundtrack without picture, distinguishes absent streams and digital silence locally, and keeps unintelligible speech separate from unverified transcripts. The hosted cache and independently confirmed funding cues use separate evidence paths.

The inference runner never reads the manual answer file or the adjudication. The deterministic solver receives only independently reviewed cues. It checks exact asset, scope, signed conditions, served window and cutoff before using those cues. Optimization, caps, guardrails, forecasts and spend stay in the solver. [Native media preparation](../native_video.py) · [Experiment runner](../pilot_4b3.py) · [Independent adjudication](phase4b3_adjudication.json)

## Sampling and resolution comparison

Seven configurations used the **same 2,700–6,200 ms GitHub setup clip**, identical prompt and schema, same model and one candidate per request. The requested FPS and resolution were the only configuration factors. This is a single-clip controlled comparison. The values below are provider-reported VIDEO input tokens, which substantiate a processing difference. Actual selected frame indices remain unavailable. The SDK round-tripped all four FPS values and high resolution before live execution. [Gemini video understanding](https://aistudio.google.com/docs/video-understanding) · [Per-attempt measurements](../../development/phase4b3/usage.json)

| FPS / resolution | VIDEO tokens | Evidence outcome |
| --- | ---: | --- |
| 4 / default | 984 | Opening dialog recognized. Trigger, Time of day, and Day of week were omitted. `Chayoung Draft` misread `Changelog Draft`. Initial transport error recovered on one repeat. |
| 8 / default | 1,880 | All three trigger labels and their selected values were recovered. The modal interval extended into its closing frames. |
| 12 / default | 2,776 | Opening click and Create action were recovered. The three trigger labels were omitted. |
| 24 / default | 5,464 | Distinguished opening from closing and gave the most specific progression. The three trigger labels were omitted. |
| 4 / high | 3,672 | Recovered title and Create. No trigger labels. Initial response lacked required uncertainty on one fact and was rejected. |
| 12 / high | 10,840 | Recovered opening and Create text. No trigger labels. |
| 24 / high | 21,592 | Recovered a combined click/type/Create sequence. No trigger labels or sharply bounded transition timing. |

Use 8 FPS default for a first pass on comparable UI text and use 24 FPS for brief interactions when the original frame rate supports it. Retain the 4 FPS result on slower scenes where it captured the decisive evidence. High resolution is a targeted option. This small matrix gave no evidence for making it universal. It changes Gemini's per-frame processing budget without adding physical pixels to the source. [Matrix records](../../development/phase4b3/matrix.json) · [One-repeat recovery records](../../development/phase4b3/recover.json)

## Targeted timing and audio

- **GitHub setup.** The 24 FPS candidate bracket for opening was 2,950–3,033 ms. The 24 FPS high-resolution follow-up put the dialog at about 3,050 ms. The screen is transitioning at the exact 3,000 ms frame and the modal fields are visible at 3,033.3 ms. The later 4,466.7 ms source frame confirms the three trigger labels. The target covered 2,800–3,191.992 ms of the proposed 2,791–3,192 ms window.
- **Starbucks.** A native dropdown interval drove a 7,050–7,450 ms investigation. The transmitted crop covered 7,066.7–7,450 ms. Higher sampling retained `11:10-11:15` but did not establish the selection state. The original 7,100 ms frame shows it highlighted. Uniform frame sampling and OCR skipped or missed that state. The artwork depicts a choice and supplies no external app functionality check.
- **GitHub result.** The full native clip found the draft heading. The high-resolution 24 FPS follow-up still omitted the `Highlights` text. It is legible at exact source PTS 10,900 ms in the independent frame arm. The setup and output windows stay distinct although they share a master.
- **Cursor speech.** Native and audio-only calls recognized English speech and the same substantive phrase. The native transcript includes an extra “uh”. Both preserve the repeated “that” and “and”. Isolated input was billed as 75 AUDIO tokens. This is cross-modality transcript agreement with one filler difference, without a ground-truth word error rate. Independent review of all 72 authorized picture starts confirms the laptop throughout the clip.
- **Music, promotion, and silence.** Both Starbucks passes identify instrumental music. The visual OCR independently recognizes a music caption, which is separate evidence. The qualified Cadbury booth clip and the isolated soundtrack returned the same spoken CTA, “Send a free gift secretly to someone special.” The audio-only pass added impact and rustling sounds. Audio is corroboration within this experiment and does not replace the visual booth and board requirement. All six inputs had tracks. Five carried a nonzero waveform and the animated Cadbury clip had digital silence. No missing-audio input occurred in these views.

[Target crops and original frame receipts](../../development/phase4b3/targeted_frames.json) · [Hosted target observations](../../development/phase4b3/targeted.json)

## Independent comparison and solver agreement

The comparison audits nine pre-existing funding cues and three UI-state requirements. Support requires the same decisive detail in the correct view, with frame verification where the approach includes it. Precision below applies to the funding checkpoints that the method actually supported. It excludes unrelated model claims. Timing and unsupported details are counted as separate failure categories. Under this small, positively scoped rubric, no method asserted a contrary decisive outcome. The totals must not be interpreted as general-purpose precision estimates. The solver uses the same still-image evidence in every arm.

| Approach | Funding checkpoint precision / recall | UI states | Allocation agreement | Funded |
| --- | --- | ---: | ---: | ---: |
| A · Phase 4B.2 native plus preselected PNGs | 5/5 / 5/9 | 1/3 | 7/10 | $513 |
| B · Native alone, 8 FPS default for the setup view | 7/7 / 7/9 | 1/3 | 8/10 | $629 |
| C · Independent uniform frames, OCR and visual inspection | 7/7 / 7/9 | 2/3 | 9/10 | $759 |
| D · Native plus targeted source-frame verification | 9/9 / 9/9 | 3/3 | 10/10 | $864 |
| E · D plus isolated audio and OCR | 9/9 / 9/9 | 3/3 | 10/10 | $864 |

The native-only arm still omitted the Starbucks selected state and GitHub `Highlights`. It also overextended the Cadbury animated headline to 0 ms and transcribed its footer as 2020 with an incorrect URL prefix. The old pipe reported an illuminated laptop mark and overstated modal duration. OCR alone produced small-text and character errors, including incorrect digits in the GitHub output frame. Neither isolated audio nor richer motion inference changed a funding amount. They supplied corroboration and exposed uncertainty.

The adjudicated comparison reran the actual numerical solver with the subset of independently reviewed cues confirmed by each method. A missed `case_236`, `case_614`, and `case_627`. B missed `case_236` and `case_627`. C missed `case_236`. D and E both reproduced $864 funded and $471 unallocated. All five arms passed the independent numerical checks. The 500-request regression audit used the regular solver and kept the held-out answer artifacts blind. [Adjudication used only after inference](phase4b3_adjudication.json) · [Allocation comparison](../../development/phase4b3/decision_comparison.json)

## Verification and operating scope

The main comparison and follow-ups used 21 generation attempts, with 17 validated records, two validation rejections and two transport errors. One controlled repeat recovered each failed cell. The qualification reran the six explicitly audio-trimmed native clips and one isolated Cadbury soundtrack. All seven validated on the first attempt. The GitHub result then captured `Highlights`, while the Seattle full view omitted both pickup option labels. This variability reinforces the independent verification gate. Rejected responses stayed outside the observation cache. Across all 28 attempts, reported tokens totaled 88,291 input and 20,321 output, with a median latency of 11,023 ms. Estimated Phase 4B.3 API charges were $0.07682729. The cumulative ledger charge was $0.17258646, including conservative reservations for two transport errors and Phase 4B.2 charges. No configuration was selected on cost. [Qualified inputs](../../development/phase4b3/qualified_inputs.json) · [Qualified records](../../development/phase4b3/qualify.json) · [Soundtrack audit](../../development/phase4b3/qualified_soundtracks.json) · [Usage and ledger details](../../development/phase4b3/usage.json)

All 101 regression tests passed. The regular solver passed the independent numerical audit of all 500 scored requests with zero violations. The dataset and the held-out answers were preserved. No submission artifacts were generated.

The evidence spans mobile pickup, live action, animation, adjacent windows from one desktop demo and a talking-head opening. The sampling and resolution ranking comes from one clip and remains workload-dependent. Further development should use E with independent checks for precise text, selected UI states, and continuous visibility. The pilot does not establish unattended funding accuracy or justify querying the full inventory.

For reproduction, use `code/pilot_4b3.py` with the verified Phase 4B.1 evidence inventory and the same FFmpeg build. The `matrix`, `frame-only`, `targeted`, `recover`, `qualify`, and `soundtrack` stages preserve separate measurements in `development/phase4b3/`. Hosted stages require `--live`, the pinned Gemini dependencies, and the existing project credential configuration. `python -B code/compare_video_4b3.py` reproduces the offline allocation comparison from the adjudication without provider access.
