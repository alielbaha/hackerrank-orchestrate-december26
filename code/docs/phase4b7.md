# Phase 4B.7 · GPT-6 Luna and Gemini

## Runtime

The default production path uses GPT-6 Luna through the official OpenAI Responses SDK. It uses strict response schemas, disabled response storage, and **high reasoning effort for every Luna call**, including compiler repair, targeted recovery, creative recommendations and the independent semantic evaluator. The transport rejects other effort levels. Gemini retains native video and synchronized audio. OpenAI receives catalog evidence, original-scale stills and frame images, and bounded machine observations or transcript quotations. [Runtime setup](../README.md) · [Luna API model](https://developers.openai.com/api/docs/models/gpt-6-luna) · [Responses API](https://developers.openai.com/api/reference/resources/responses/methods/create)

The model stages interpret the authority, plan evidence retrieval, inspect observable facts, and check whether those facts establish the requested conditions. The independent authority audit sees source excerpts and the proposed condition program. The independent semantic evaluator can re-read the evidence without receiving the solver's authorization verdict. An isolated retrospective check may preserve a contradiction as unresolved. Two source-bound frame checks can overturn a native reading that claimed an event was absent across the served window. Final placement eligibility, spend limits, secondary guardrails and allocation remain deterministic.

The first smoke and benchmark iterations preceded the user's high-only instruction. The later smoke exercised authenticated strict text and original-resolution image responses at high. The later benchmark uses separate receipts and verifies the effort on every OpenAI receipt before scoring. The mixed-effort retry runs were interrupted. [High-only smoke](../../development/phase4b7/luna-smoke-high.json)

## Scope and evidence isolation

All Phase 4B.7 runs use the 23 requests, 43 adjudicated candidates and 22 authorized views from Phase 4B.5. The cached arms ingest sealed Gemini machine observations only. The targeted arm checks source bytes and permissible frame windows. Cold workers derive observations through the production `solve()` path. A separate scorer sees the adjudicated references only after the producing worker seals its output. The producer read probes denied the oracle, holdout and worked output. The 35 reserved views, locked holdout, kickoff dataset, and root submission artifact paths were preserved.

## Comparative results

| Arm | Run type | Authorizations | Exact allocations | Critical facts | Precise timestamps | False clearances |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| A · Gemini, Phase 4B.6 | Cold live | 12/43 | 4/20 | 19/24 | 9/12 | 0 |
| A · Gemini, Phase 4B.6 corrected | Sealed replay | 19/43 | 8/20 | 19/24 | 9/12 | 1 |
| B · Luna over Gemini observations | Frozen replay | 13/43 | 3/20 | 14/24 | 6/12 | 0 |
| C · Luna plus targeted images | Resumed frozen replay | 9/43 | 4/20 | 17/24 | 7/12 | 0 |
| D · Autonomous hybrid | Cold live | **15/43** | **5/20** | **18/24** | **9/12** | **0** |
| D repeat · Autonomous hybrid | Cold live, rate-limited | 0/43 | 0/20 | 0/24 | 0/12 | 0 |
| E · Verified-condition oracle | Oracle | 43/43 | 20/20 | — | — | — |
| Acceptance target | | ≥39/43 | ≥18/20 | ≥22/24 | ≥11/12 | 0 |

Targeted imagery increased recall by three facts and one exact allocation over the frozen-observation arm, while exact authorizations fell by four. The cold hybrid recovered six authorizations, one allocation, one fact and two precise timings over that targeted arm. Against the prior Gemini cold result, its gains were three authorizations and one exact allocation. It recovered one fewer visual fact and matched precise timing. The prior corrected replay retained higher decision accuracy. The new cold run issued five exact funded plans for $635. All scored high-only arms had zero unsupported funding and zero numerical violations. The scoped deterministic evaluator issued 23 REVIEW and zero FAIL verdicts for the successful cold run. [Comparison and call breakdown](../../development/phase4b7/high-only/final-comparison.json) · [Cold run contract audit](../../development/phase4b7/high-only/D/contract-audit/evaluation.md) · [Cold run usage](../../development/phase4b7/high-only/D/contract-audit/usage_report.md)

The targeted arm preserved the first 22 receipts and used the matching batched-OCR rerun for the one pending case, `case_612`. That retry encountered HTTP 429 and yielded a provisional hold. The cold repeat also lacked any usable authorizations after rate limiting. A subsequent authenticated high-only availability probe returned HTTP 429 with no retry or reset headers. The repeat measures provider availability. It cannot establish a second estimate of hybrid accuracy. [Targeted recovery manifest](../../development/phase4b7/high-only/C-resumed/freeze.json) · [High-only availability probe](../../development/phase4b7/availability-high.json)

## Failure analysis

The early Luna compiler frequently promoted follow-up questions to unsupported funding constraints, converted a requested message into a literal visual depiction, and spent its generation budget trying to classify accounting details. The compiler and auditor now focus on explicit funding prerequisites and distinguish creative positioning, evidence requests and future tests. Exact-source catalog binding recognizes the API's dotted and short witness labels. It recovers a uniquely matching verbatim quote when an observation names the wrong evidence field.

The Phase 4B.6 false clearance involved a sizing and capacity guide being accepted as a factory-build and infrastructure guide. In both the targeted and cold arms the hybrid verified the factory-build candidate and held the sizing-only candidate as unresolved. A separate Luna high-only check on the frozen evidence explicitly rejected support for the sizing-only candidate. The production gate applies a separate check to the purpose of the caption and attached asset and treats insufficiently supported coverage as a hold. [High-only targeted semantic check](../../development/phase4b7/semantic-probe-high.json)

| First visible cause in the high-only cold run | Authorizations |
| --- | ---: |
| Missing or insufficiently bound evidence | 14 |
| Provider or validation failure | 8 |
| Conflicting interpretation or observations | 3 |
| False rejection | 3 |

The per-placement ledger lists all 28 cold-run misses, identifies the unresolved predicates and failed calls, and follows every Phase 4B.6 miss into both cold attempts. Remaining issues include proving two distinct ordered events, identifying a package-level message without inventing an on-screen requirement, and documenting an actual destination instead of repeating the desired routing rule. These limit the demonstrated coverage independently of the API interruption. [Failure attribution](../../development/phase4b7/high-only/final-failure-attribution.md)

**Readiness is NO-GO for fresh blind evaluation, full scored execution, and final submission.** The observed cold performance falls below all four accuracy floors. A qualified second live measurement is blocked by provider availability. Both official production entry points remain reproducible with the synthetic fixture.

## Reproducibility

```powershell
python -m pip install -r code/requirements.txt
python -B -m unittest discover -s code/tests
python -B code/tools/phase4b7_smoke.py development/phase4b7/luna-smoke-high.json
python -B code/tools/phase4b7_benchmark.py development/phase4b7/high-only --ffmpeg C:/path/to/ffmpeg.exe --repeat-cold
python -B code/tools/phase4b7_report.py development/phase4b7/high-only
```

Supply `PYTHONPATH=code` for the regression suite and `PHASE4B6_TEST_FFMPEG` for the local audio and video fixture. Historical regression tests that exercise the retired Gemini SDK integration need the historical dotenv dependency. All 143 regressions passed. The copied-runtime check exercised both CLI entry points and 19 synthetic tests. The live independent semantic evaluator also returned PASS on the synthetic fixture. Batched Windows OCR yielded the same readings as individual calls on the verification images. The production archive uses the allowlisted runtime, official SDK pin, and existing CSV, trace, evaluation and usage paths. The high-only phase creates development artifacts under `development/phase4b7/`. [Independent semantic receipt](../../development/phase4b7/evaluator-live/evaluation/semantic_audit.jsonl)
