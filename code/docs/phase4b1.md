# Phase 4B.1 media review handoff

The [audit](../../development/phase4b1/evidence/audit.json) and [inventory](../../development/phase4b1/evidence/inventory.json) are the development entry points. The audit records the disposition of every case outside the previous inference inventory. The inventory joins shared evidence groups to individual requests, cutoff dates, scoped candidates, comparison arms, source records and unresolved obligations. It keeps the Phase 4A funding decisions as the baseline for later re-evaluation.

## Coverage and priority

The original 156 packets represented 141 different questions and 88 different combinations of media and copy. The original summary had used the packet count for unique questions. The audit confirms that 133 of the 168 open cases have review packets. The other 35 have documentary requirements with case IDs and explanations in `documentary_only_by_case`.

| Documentary requirement | Cases |
| --- | ---: |
| Published minimum qualifying count or a proven-placement exemption | 20 |
| Published result for the zero-trigger cohort | 10 |
| Historical settlement or assignment evidence | 3 |
| Replacement for a comparison with contaminated assignment | 2 |

One case in the historical group also has an explicit cohort-independence requirement. Twenty-five Phase 4A cases carried a media or playback-bounds indicator. Eighteen are now routed to catalog and assignment evidence for documented copy changes. Seven still need a historical window for an active media question.

The revised inventory contains 87 shared evidence combinations across the 156 packets. It prepares 75 views from 67 original assets, including 47 still views and 282 deduplicated frames for 28 video views. Twenty-two video views have reported intervals and six are original-asset references. Nineteen video views call for continuous motion or audio review, with four specifically flagged for audio. The cache libraries retain both reviewed still annotations, and one is linked to the active queue.

- For `case_236`, the current video condition applies to both catalog candidates. The manifest includes the video attached to `ad_13`, effective `ad-limit_626`, and the four cutoff-visible segment reports tied to `delivery_2097`. It also records that `ad_12` has an empty attachment field and carries the sibling requirement in `ad-limit_629`. The reports span original offsets 0–10,005 ms and the decoded picture ends at 10,000 ms. The last 5 ms stay visible as a discrepancy in the audit. The video candidate’s applicable funding gate must be assessed after content review.
- The two Gong cha requests have client historical references for the benchmark question. Their inspiration packets use the named Gong cha creative from the peer catalog. The Renault brief includes both its own supplied creatives and the named Ford Pro UK references. Peer media can support a creative observation even when no comparable peer result is published.
- Catalog comparison packets preserve exact copy and CTA values where the documented edit concerns copy and the arm media and observed windows are identical. Text-only placement candidates retain their empty attachment field and exact wording. Work that needs an eligible, deduplicated cohort or a settled report stays in the documentary queue.

Use `recommended_inspection_batches` in the audit to plan the next review.

1. Resolve funding-critical catalog groups against literal copy, CTA, format and the effective signed conditions. Check documentary gates for each candidate before reviewing its media.
2. Review funding stills by original hash. Compare the full still and each distinct authorized crop. Galleries retain the attached card order for the request. Capture specific visible details, exact text and product cues. Existing annotations are reusable factual observations with limited scope.
3. Review funding video with linked intervals in the original player, using the prepared frames as indexes. For movement, interaction, transitions and mute or audio requirements, replay the relevant source intervals continuously. Review alternate spans from the same master in one playback session where practical. A reported segment tail outside the decoded picture stays an explicit discrepancy.
4. Resolve missing historical bounds using delivery or sign-off evidence. Original-only media stays available for future creative ideas. A comparison or placement claim that depends on what served stays open until the exact applicability is established.
5. Batch the remaining creative and peer work by evidence group. Reuse verified observations first, apply deterministic catalog checks second, and reserve semantic assistance for questions that still require language, visual interpretation, or a concrete test proposal.

Start with one funding catalog bundle and 52 funding media views ready for bounded review. Those 52 views cover 46 original assets. Grouping them by asset gives a practical minimum of 46 original-asset openings for this first pass while retaining each separate crop or interval. The queue includes 33 still views and 19 video views. Eight further funding views need scope reconciliation. Fifteen media views and 39 catalog bundles are available for follow-up. A final count of inspections depends on how many candidate gates become decisive during review.

## Local reproduction and observation cache

From the checkout root on Windows, point `--ffmpeg` to an available local FFmpeg executable. The run used Python 3.12, Pillow 12.1.1 and CapCut’s bundled FFmpeg 21.7.0 build. The manifest records the executable SHA-256 and extraction settings.

```powershell
python -B code/audit_4b1.py --ffmpeg 'C:/Users/Pro/AppData/Local/CapCut/Apps/9.5.0.4050/ffmpeg.exe'
python -B code/verify_4b1.py
```

Pillow creates EXIF-oriented lossless review PNGs and exact pixel crops. FFmpeg decodes the first video stream and records integer presentation timestamps with the original time base and first presented frame as the offset origin. The sampler uses endpoints and quartiles, samples the first second when in range, and preserves positions adjacent to each available report boundary. FFmpeg verifies extracted PTS on a second decode. Prepared frames share files by original asset and frame ordinal. The full linked video stays available for continuous review. Its audio-stream metadata is captured without transcribing audio.

Local PNG preview was smoke-tested using a previously annotated still. An Ollama runtime and a complete `deepseek-ocr:latest` model artifact were present. The sandbox denied Ollama’s attempt to start its service and write application logs. OCR execution remains unverified. No local or hosted model was invoked to produce annotations in this phase.

The [observation schema](creative_observation.schema.json) and [runtime validator](../observation_cache.py) accept timestamped still, frame, continuous audiovisual or catalog observations. Facts support visible details and text, product identity, composition, scenes, transitions, motion, speech, language, CTA and audio. An observer supplies provenance, exact text where legible, and a review limitation for negative or indeterminate findings. A sampled frame may support a single point observation. Motion, speech and claims across time require a reviewed continuous interval. Validation checks crop identity, temporal bounds and prepared input hashes.

The view key covers original asset SHA-256, oriented pixel crop or disjoint reported offsets, and extraction settings. The cache key covers schema version, context-free facts, input provenance and observer revision. The two existing human annotations keep their original asset hashes and legacy annotation hashes. Evidence groups can share these observations while preserving the separate applicability of each date, delivery and requirement. Reapply each current restriction and recompute allocation after the later review.

## Controlled model-assisted review

Manual review and deterministic catalog checks can complete many packets with zero model calls. If model assistance becomes necessary, send the smallest view or continuous interval, the relevant catalog text, and a concrete factual question. Preserve original timing and crop metadata. Keep funding, unit economics and historical performance outside the observation request. For example, ask which screen or address is visible and where, then apply the signed rule in the solver. Separate uncertainty about the asset from uncertainty about whether it served.

The pre-triage model queue has 47 media bundles and 40 catalog or documentary bundles. At four compatible media bundles per call and eight text bundles per call, the entire queue would occupy roughly 12 media batches and five text batches. This is a planning example. Continuous video can need smaller batches, while verified observations and deterministic checks reduce the queue. A manual review path requires zero model calls.

The competition requires source references for creative claims, original-video offsets and window bounds when playback matters, a scored-case evaluation and a model usage report corresponding to the final full dataset run. Record each future call with provider, model and revision, prompt and configuration hashes, input artifact hashes, cache status, input and output tokens, billable token categories where provided, and cost assumptions. Aggregate actual final-run calls by model and overall, including totals and averages across the scored requests. Keep cache reuse and any prior annotation-generation runs visible in the provenance and cost reporting. Preserve prompts, dependency versions and the one-command reproduction path. Keep local development renders and transient caches out of any future submission archive. [Competition contract](../../problem_statement.md) · [Submission guide](../../SUBMISSION.md)
