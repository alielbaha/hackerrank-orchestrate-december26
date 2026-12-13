# Phase 4B.6 · Autonomous reasoning and submission readiness

## Scope and diagnosis

The 23-request development partition contains 43 adjudicated placement authorizations, 20 fully adjudicable allocations and 24 decisive visual checkpoints. Twelve video checkpoints have independent source-frame timings. The Phase 4B.5 condition oracle reached 43/43 authorizations and 20/20 allocations. Its autonomous result reached 13/43 and 7/20. Of its 30 authorization misses, 12 began with a provider failure, 10 with an unresolved witness binding, seven with another incomplete interpretation or verification, and one with a conflict. Those findings put transport recovery, interpretation and proof binding ahead of changes to the optimizer. [Phase 4B.5](phase4b5.md) · [Failure forensics](../../development/phase4b5/failure_forensics.json) · [Oracle experiments](../../development/phase4b5/oracle_experiments.json)

All live runs used the existing 22 authorized media views. The producer read cutoff-visible client records through `solve()`. It excluded the three out-of-partition placement pairs and checked that the adjudicated reference, Phase 4B.5 answer packets, worked sample output and locked holdout were unreadable. A separate scorer read the references after hashing and sealing each run. The 35 reserved views and original dataset were preserved.

## Implementation

- The production evidence provider compiles the source documents and actual candidate scope to typed conditions and audits that interpretation separately. Authority anchors bind to source text and current limit IDs. Permissions require proof of their prerequisites. Optional obligations, exceptions, alternatives and negation evaluate deterministically.
- The provider sends native video only within documented served windows. Local extraction preserves original PTS, selects coarse frames plus targeted neighbors, reads OCR and isolates synchronized audio when the rule needs it. It distinguishes copy, CTA, still, video, audio, package and record evidence. It keeps missing, contradictory, technical and disqualifying results separate through the funding gate.
- The transport uses Gemini's structured REST responses, retries with a role-specific fallback, adapts to rate-limit feedback and coalesces concurrent requests of the same type. It retains attempt and token receipts. The historical pilot's ceiling, ledger and caches are outside the production path. The numerical optimizer remains deterministic.
- The independent evaluator links the serialized CSV, trace and usage report by hash. It checks database retrieval, cutoff, cohort metrics, comparison records, test feasibility, approved placement proofs, scoped caps and budget balance. It also reconstructs small ordinary allocation problems independently. Its `REVIEW` verdict flags unresolved evidence, calculation or creative obligations. [Agent setup and entry points](../README.md)

## Controlled model probe

The four synthetic prompts covered a conditional permission, a changed duration limit, an ordered visual relation and a multimodal conjunction. Gemini 3.1 Flash-Lite passed 3/4 and Gemini 3.5 Flash-Lite passed 2/4. Gemini 3 Flash Preview, Gemini 3.8 Flash and Gemini 3.1 Pro Preview returned quota errors during the probe. Gemini 3 Flash Preview had completed an earlier live transport and evidence read. The runtime uses 3.1 Flash-Lite as the default compiler based on the synthetic comparison and retains Flash Preview as the preferred native reader with a Flash-Lite fallback. The probes measure narrow compiler behavior. They provide no comparative visual quality result for the quota-blocked models. [Probe receipts](../../development/phase4b6/model_probe.json)

## Before and after

| Metric | Phase 4B.5 autonomous | Phase 4B.6 cold live | Phase 4B.6 sealed readings with corrected binding and semantic review | Condition oracle | Target |
| --- | ---: | ---: | ---: | ---: | ---: |
| Exact authorizations | 13/43 | 12/43 | 19/43 | 43/43 | ≥39/43 |
| Exact allocations | 7/20 | 4/20 | 8/20 | 20/20 | ≥18/20 |
| Funding-critical visual facts | 18/24 | 19/24 | 19/24 | — | ≥22/24 |
| Precise temporal localizations | 10/12 | 9/12 | 9/12 | — | ≥11/12 |
| Unsupported funding on known or reserved placements | 0 | 0 | 0 | 0 | 0 |
| Hard constraint violations | 0 | 0 | 0 | 0 | 0 |
| Unsupported affirmative authorizations | 0 | 0 | 1 | 0 | 0 |

The cold run invoked production `solve()` with no prior evidence cache or manual observations. The final measured variant reapplied the corrected binder to this run's sealed machine observations and obtained independent Gemini semantic checks for package meaning and negated leaves. Its model calls inspected text receipts only. The final evidence prompt omits documentary anchors from factual inspection and normalizes unambiguously clip-relative locator suggestions. These prompt and locator changes were exercised locally. A full cold live run of the final implementation remains unmeasured. Phase 4B.5's visual scores include its historical replay union. Phase 4B.6's visual scores use evidence from its own live run. [Cold score](../../development/phase4b6/production-candidate/scored.json) · [Corrected score](../../development/phase4b6/certified/scored.json)

The final measured variant issued nine plans for $1,205. Eight were exact in the 20 complete cases. The ninth funded a verified selected placement in a case with an unseen competitor. Placement-level absolute deviation on the complete cases was $1,620, down from $1,775 in Phase 4B.5. The independent contract evaluator produced 23 REVIEW verdicts and zero FAIL verdicts. Every funded placement in this sample had an independently verified reference authorization. [Per-case contract audit](../../development/phase4b6/certified/contract-audit/evaluation.md) · [Development usage report](../../development/phase4b6/certified/contract-audit/usage_report.md)

## Residual failures

| First visible residual | Placements | Decision impact |
| --- | ---: | --- |
| Missing or insufficiently bound evidence | 13 | A required event, quote, package component, or authoritative destination record remained unproved. Multiple sequence reads reported one timestamp where the condition needed two. |
| Contradiction | 4 | The independent authority review or bound observations disagreed. |
| False rejection | 2 | A populated schedule and a first-session package were rejected by the compiled or interpreted requirements. |
| Provider or validation failure | 2 | A valid production decision packet could not be produced for the placement. |
| Unsupported condition | 2 | The compiler or evidence path could not represent or establish the required observable. |
| False clearance | 1 | A sizing and capacity message was accepted as a specific factory-build message. The historical secondary guardrail prevented funding. The semantic referee repeated the same conceptual conflation. |

Early iterations reached 2/43, 4/43 and 8/43 authorizations. Their traces isolated three defects. Observation models often treated a creative mismatch as an authority-audit failure. Provider quota errors disrupted evidence reads. Otherwise useful observations cited an image ID for catalog wording or reported clip-local time. Isolating the authority audit, pacing fallbacks and correcting uniquely attributable source citations moved the final measured authorization score to 19/43. The 24 residuals and the one false clearance keep the authorization path below the release threshold.

## Readiness verdicts

| Transition | Verdict | Basis |
| --- | --- | --- |
| Fresh blind evaluation | **NO-GO** | The corrected development replay reached 19/43 authorizations, with one false clearance and three unmet evidence or allocation targets in addition to the authorization target. |
| Full scored execution | **NO-GO** | Live quota availability and end-to-end creative coverage remain insufficient. The 500 scored requests were counted for input coverage and held out of execution. |
| Final submission | **NO-GO** | A qualified full run, its complete independent verdicts and its final artifacts are still pending. |

## Submission compliance

| Requirement | Implemented or verified in this phase | Status |
| --- | --- | --- |
| Default solve and CSV | `python3 code/main.py` defaults to the official request file and root output. The writer emits UTF-8 LF CSV with the published header and compact JSON arrays. Synthetic cold start and the scoped sample serialization passed. | Full scored coverage unrun |
| Independent evaluator | `python3 code/evaluation/main.py` reads the same run's CSV, trace and usage manifest. It emits one verdict per input case. Synthetic clean-room evaluator returned PASS. | Full scored verdicts pending |
| Evidence and funding | Dated source proof, exact budget balance, eligibility, candidate caps and secondary checks were exercised in the scoped sample and regression suite. | Scored creative coverage unverified |
| Scored traces and usage | The runner emits case-level JSONL, a CSV-linked manifest, and one token and estimated-cost report with per-model counts and request averages. | Full scored run artifacts pending |
| `code.zip` | Fresh stage copies only the runtime allowlist, prompts, dependencies and instructions. Add the matching scored reports and traces at `evaluation/`. | Runtime staging verified |
| `chat_transcript.zip` | The UTF-8 LF development log is at the checkout root. The submission guide specifies an outer ZIP containing exactly `log.txt` and `agent-trace.zip`. | Export and ZIP creation deferred until sessions close |
| Original materials | Dataset, holdout and reserved views remain in place. | Preserved |

## Reproduction

The regression suite contains 135 tests, including 11 Phase 4B.6 tests. The fixture uses unseen synthetic copy and media, exercises the actual writer and evaluator, and verifies a shifted video window with synchronized isolated audio. The failed permission leaves the synthetic $120 unallocated. The suite also checks contradictory readings, uncertain negations, a duration boundary, altered CSV lineage, and semantic confirmation that can withhold a clearance. A fresh environment installed the pinned Pillow dependency and ran the documented defaults from a copied runtime with a fixture transport. This verifies the local path independently of model availability.

```powershell
$env:PYTHONPATH = 'code'
$env:PHASE4B6_TEST_FFMPEG = 'C:/path/to/ffmpeg.exe'
python -B -m unittest discover -s code/tests
python -B code/tools/phase4b6_clean_room.py development/phase4b6/clean-copy --python .venv/Scripts/python.exe
python -B code/tools/phase4b6_score.py development/phase4b6/production-candidate --contract-audit
python -B code/tools/phase4b6_score.py development/phase4b6/certified --contract-audit
```
