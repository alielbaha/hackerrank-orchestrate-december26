# Phase 4B.5 · Failure diagnosis and decision coverage

## Why the blind pipeline abstained

The blind worker wrote creative observations to an isolated cache. The decision worker ran documentary authorization with both older manual readers disabled. The decision path had no way to test a placement predicate against the extracted facts. The Phase 4B.4 replay recovered another decisive fact and both missing primary records. Re-running documentary authorization kept all 23 holds.

Independent raw facts supplied through the archived media-row reader also produced 0/43. That reader looks up manually assigned cue identifiers for a small set of condition phrases. It does not interpret the factual observation itself. Source-bound condition evaluations produced 43/43, and the numerical optimizer reached all 20 fully adjudicable allocations from qualifying rates, guardrails, caps and independently adjudicated authorizations.

The first decision-path discrepancy on all 43 comparisons was an unresolved creative authorization. On 23 comparisons, the blind extraction had anchor matches for all cited facts, which identifies the condition and binding layer as the next obstacle. Twelve lacked a complete match, four were attached to the two missing primary records, and four needed interpretation of already retrievable catalog facts. Anchor matches establish retrieval under the existing rubric. They can omit prohibitions, timing, spatial relations or the independent confirmation needed to authorize spend. [Complete traces for 23 requests and 43 comparisons](../../development/phase4b5/failure_forensics.json)

## Denominators

| Unit | Scoring basis |
|---|---|
| Requests | 23. Twenty contain all relevant candidate views and have a resolved funded reference. Three each have a competing view outside the selected partition. |
| Candidate placements | 46 ad and scope pairs. The 43 selected, independently adjudicated pairs contribute 22 verified and 21 failed authorizations. The three out-of-partition pairs remain unknown. |
| Media | 22 views from 19 assets. Thirteen stills and nine served video views. Six views share three original assets. The 35 additional views from 34 originals stay reserved. |
| Funding-critical visual recall | 24 independently adjudicated visual checkpoints, 12 still and 12 video. Two catalogue facts produce four placement comparisons and are outside the visual denominator. Unverified audio and ancillary facts are excluded. |
| Decisive primary claim precision | 27 decisive claims in A and 29 in B. Unverified and contradicted claims both count against precision. Supplemental evidence can increase recall without changing these primary claim denominators. |
| Timing | 12 decisive video facts have independent source-frame points. A/B require a matched episode of at most 500 ms within 50 ms of a reference point. F also accepts a directly matched original frame or exact OCR witness within 50 ms. A point corroborates presence at that PTS. It establishes onset only when the preceding state was checked. |
| Supported no-spend | No fully adjudicable no-spend case in the sample. The 500-request numerical audit separately contains three supported no-spend decisions. |

The earlier eligibility metric measures exact **creative authorization** status for a known candidate. A prediction must equal verified or failed. Unresolved, unavailable and absent predictions are mismatches when the reference is known. Reference-unknown placements are outside the 43. Actual funding also requires confirmed outcomes, the secondary limit, eligible scope, capacity and any other binding terms.

Exact allocation compares ad, scope and dollars on complete cases and requires a resolved plan. Funded-case recovery means funding at least one reference placement. False positives and negatives count extra and missing funded placements and affected complete cases. Dollar deviation sums absolute placement-level differences, so offsets cannot cancel. The incomplete cases receive separate safety checks on known placements.

## Controlled oracle experiments

A reuses the sealed decisions. B repeats the Phase 4B.4 replay's documentary decision path. C transcodes independent source facts to the archived observation schema and supplies them through the raw reviewed-media reader. It preserves source view or frame identity and verbatim text without authoring the expected cue IDs. Catalog facts remain available through their normal reader. D supplies existing scoped proofs with independent normalized condition outcomes. E supplies independent creative authorizations to the existing optimizer. The placement rates, limits and caps come from the dated records. Reference allocation amounts enter only the scorer.

| Configuration | Exact authorization | Funded cases recovered | Exact allocations | Absolute deviation | FP cases | FN cases | No-spend | Holds | Violations |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| A · Frozen blind | 0/43 | 0/20 | 0/20 | $2,700 | 0/20 | 20/20 | 0/0 | 23/23 | 0 |
| B · Phase 4B.4 replay | 0/43 | 0/20 | 0/20 | $2,700 | 0/20 | 20/20 | 0/0 | 23/23 | 0 |
| C · Raw source fact oracle | 0/43 | 0/20 | 0/20 | $2,700 | 0/20 | 20/20 | 0/0 | 23/23 | 0 |
| D · Condition oracle | 43/43 | 20/20 | 20/20 | $0 | 0/20 | 0/20 | 0/0 | 1/23 (4.3%) | 0 |
| E · Eligibility oracle | 43/43 | 20/20 | 20/20 | $0 | 0/20 | 0/20 | 0/0 | 1/23 (4.3%) | 0 |
| F · Revised development replay | 13/43 (30.2%) | 7/20 (35.0%) | 7/20 (35.0%) | $1,775 | 0/20 | 13/20 (65.0%) | 0/0 | 16/23 (69.6%) | 0 |

A–C have 3/3 holds on incomplete cases and 20/20 unnecessary holds on complete cases. With D or E, one incomplete case still holds because the selected candidate is disqualified and the competing source is unreviewed. The other two can fund the known approved placement. Global optimality in the incomplete cases remains unverified. D and E recover the same amounts by construction of a reference that also uses the baseline solver. The independent audit verifies constraints and records, and oracle agreement locates the bottleneck.

The C adapter supplied 20 raw media records with 49 schema-valid factual entries, counting the separate original frame witnesses. D supplied 43 normalized proofs. F supported $925 on the seven exact plans. Among the 43 scored authorizations, it correctly accepted seven and correctly rejected six. Thirty remained open and zero definitive statuses disagreed with the reference. Three of three incomplete cases appropriately remained provisional. Thirteen of 20 complete cases were unnecessarily held. The seven issued plans stayed within all tested constraints, with no extra funded placement. [Final case and allocation trace](../../development/phase4b5/autonomous_comparison.json)

The A–E experiments finished before implementation changes. They used the hashed archived solver and verified the sealed study inputs. Reference data stayed in a separate scoring process. The autonomous worker reads a scoped candidate input and the 22 selected sources. An explicit read probe denied the adjudicated reference. The separate scorer verifies the replay seal before joining packets to reference outcomes. [Oracle inputs, metrics and plan artifacts](../../development/phase4b5/oracle_experiments.json)

## Architectural coverage

| Condition family | Occurrences | Legacy decisive | Missing legacy capability |
|---|---:|---:|---|
| Visual SKU attributes and exclusion | 4 | 0 | Bind a visible variant and component contrast, and test a prohibited alternative. |
| Catalog guide message | 4 | 0 | Interpret the signed or requested message against catalog copy. |
| Product identification or composition | 4 | 0 | Identify the visible product and requested presentation. |
| App message and visual | 4 | 0 | Bind individual caption and artwork predicates to the same delivery. |
| Positioning and first-session context | 5 | 0 | Distinguish headline or invitation from a demonstrated sequence. |
| Artwork text, pose or caption | 4 | 0 | Join legible words, object pose and the linked catalog message. |
| Visual presenter framing | 2 | 0 | Generalize the one recognized opening condition to exact served framing. |
| Timed sequence or opening | 4 | 0 | Check an opening or ordered states using original PTS. |
| UI state, checkout or screen label | 8 | 0 | Distinguish UI states, exact labels, alternative footage, and documentary destination. |
| Offer text, qualifiers or exclusions | 4 | 0 | Verify co-occurring legible fields or a prohibited offer across a served interval. |
| **Total** | **43** | **0** | |

The numerical engine already generalizes across eligible scopes, dated limits, booking constraints, capacity, budgets, primary and secondary metrics. The legacy media gate uses exact phrases and curated cue IDs such as the Seattle pickup control, the purple gift board, GitHub dialog and result labels, and the Panchvati address check. The earlier pilot also supplied creative IDs and frame ordinals, including the 7,100 ms Seattle frame. The placement detector could recognize a requirement while the media gate had no method for resolving it. [Legacy media gate](../reviewed_media.py) · [Authorization and cutoff handling](../semantic.py) · [Numerical optimizer](../optimization.py)

## Revised condition and evidence path

- Compile current authority into source-anchored predicates. An atomic condition retains its stable ID, scope and cutoff, exact source excerpt, modality, subject, expected value or relation, and temporal and spatial constraints. Validation requires a source anchor for each leaf and coverage of every substantive sentence.
- Combine conditions with deterministic AND, OR, NOT, conditional and exception semantics. Uncertainty survives negation. Established failed guards make their dependent branches inapplicable. Directly opposed mandatory instructions and contradictory reviewers have a separate conflict status.
- Validate source modality, current limit text, delivery IDs, source bytes, served intervals and segment IDs at the handoff. Exact catalog quotations can recover a mislabeled witness when the declared modality and unique source text establish the binding. Numeric predicates compare exact rational values in compatible units. OCR uncertainty and missing visual evidence remain open.
- Ask factual questions from the compiled conditions. Start from authorized native video and synchronized audio. Independently inspect dense frame sheets and source-resolution frames around plausible events. Collect exact-timestamp local OCR and isolated soundtrack evidence. The verification pass checks source faithfulness and witnesses before the solver can fund.
- Feed verified and contradicted conditions through existing placement eligibility. Unresolved competitors remain excluded while an independently cleared placement can proceed under the request's constraints.

The replay covers full stills and exact served video. It does not validate a new crop geometry or prove an undocumented destination. Broader multilingual semantics, locale-dependent numbers, universal visual absence and onset detection still need stronger verification. The source selector recognizes explicit creative directives and signed-note patterns. Unseen instruction formats remain an interpretation risk. [Condition representation](../conditions.py) · [Bound evidence gate](../condition_gate.py) · [Reference-free replay](../replay_4b5.py)

## Comparative evidence and remaining errors

| Measurement | A · blind | B · replay | C · raw oracle | D/E · injected after perception | F · revised replay |
|---|---:|---:|---:|---:|---:|
| Funding-critical visual recall | 15/24 (62.5%) | 16/24 (66.7%) | 24/24 by construction | N/A | 18/24 (75.0%) |
| Audited decisive or targeted precision | 24/27 (88.9%) | 26/29 (89.7%) | Source-adjudicated input | N/A | 20/28 (71.4%) |
| Precise temporal locations | 3/12 (25.0%) | 3/12 (25.0%) | Source frame points supplied | N/A | 10/12 (83.3%) |
| Decision-ready condition handoffs | 0/43 | 0/43 | 0/43 | 43/43 normalized or eligible | 13/43 (30.2%) |

F's precision audit counts 28 positive targeted visual statements after sealing the replay. The 20 fully supported statements are accompanied by seven with unverified details and one contradicted quotation. The contradicted quotation repeated the written placement rule as if it appeared on a still. The final binder did not use that quotation as artwork text. Fifteen of the 28 match the narrow Phase 4B.4 literal anchor rubric. Manual adjudication also considers accurate paraphrases and checks precise extra claims. A and B use primary fact denominators rather than F's material-specific verification statements. F's new extraction and local OCR found 16 checkpoints on their own. Their union with the Phase 4B.4 replay found 18. [Claim review](../../development/phase4b5/revised_claim_precision.json)

The Seattle 7/7 perturbation test perturbed a locator candidate that had already been retrieved. It therefore measured resilience of one known event to timestamp jitter. Across the blind sample, the extractor often supplied broad intervals, omitted screen labels or selected one plausible event from several. The new local pass decoded 327 exact source frames across the nine selected video views, covering their authorized spans at roughly 125 ms spacing and retaining endpoints. Dense frame verification and independently matched OCR added seven timing hits. Two visually material checkpoints still lack a precise corroboration. [Per-video timing witnesses](../../development/phase4b5/local_timing) · [Checkpoint evaluation](../../development/phase4b5/autonomous_comparison.json)

On the one authorized soundtrack, the local Whisper small.en reading gave nine normalized words. Both the sealed native Gemini and the isolated Gemini transcript matched all nine words and included one extra “uh.” The cross-system edit rate was 1/9 (11.1%). The source has independent signal and transcription evidence, with no human gold transcript for adjudicating the filler. The audio was not needed to authorize the visual presenter-framing placement. [Independent local transcript](../../development/phase4b5/speech/v20/transcription.json)

F bound 27/43 two-pass candidate packets (62.8%) and recovered decisive evidence on 32 of their 48 atomic evaluations (66.7%). Thirteen candidates resolved correctly. The remaining 30 mismatches comprise 12 provider failures during interpretation, one missing or unusable independent verification packet, three source interpretations that did not pass validation, three unsupported or incomplete in-scope interpretations, ten unresolved evidence or witness bindings, and one conflict. This accounting uses the first outcome visible to the decision path. A missing packet can also conceal a downstream error.

| Condition family | Candidate packets | Exact authorizations | Bound atomic evaluations |
|---|---:|---:|---:|
| Visual SKU attributes and exclusion | 4/4 | 3/4 | 8/8 |
| Catalog guide message | 1/4 | 1/4 | 1/1 |
| Product identification or composition | 4/4 | 4/4 | 4/4 |
| App message and visual | 2/4 | 0/4 | 2/4 |
| Positioning and first-session context | 5/5 | 0/5 | 4/6 |
| Artwork text, pose or caption | 2/4 | 1/4 | 4/5 |
| Visual presenter framing | 0/2 | 0/2 | 0/0 |
| Timed sequence or opening | 3/4 | 2/4 | 5/6 |
| UI state, checkout or screen label | 4/8 | 2/8 | 4/10 |
| Offer text, qualifiers or exclusions | 2/4 | 0/4 | 0/4 |
| **Total** | **27/43** | **13/43** | **32/48** |

The intermediate F replay surfaced an erroneous $120 allocation. The compiler used an optional conditional for “inventory is available if,” allowing the case to pass after the media contradicted the prerequisite. The deterministic repair makes the source's permission guard mandatory while preserving optional conditional requirements elsewhere. Two package-level rejections also exposed incomplete modality handling. A single image's wording could neither refute the complete shipped explainer nor disprove a thematic pairing with a verified caption. Both remain unresolved after correction. The comparison retains the pre-correction allocations and false-positive and false-negative counts. [Intermediate result before the permission repair](../../development/phase4b5/replay_iteration2/comparison_before_permission_fix.json)

## Readiness

Keep the 35 reserved views sealed and continue targeted development. F recovers seven legitimate decisions using the existing numerical engine. Final numerical violations and observed unsupported funding are both zero among seven issued plans, with 13 fully adjudicable requests still held. The sample falls short of the earlier 80% recall, 90% exact authorization and allocation, and 70% actionable coverage thresholds. The actionable rate is 7/23 (30.4%). Provider reliability, source interpretation of combined media requirements, and independent verification of visual negatives remain the main dependencies for a genuinely fresh blind evaluation.

## Regression and numerical audit

All 124 regression tests passed, including 16 new Phase 4B.5 tests. The 500-request independent audit checked serialized row shapes, ID coverage, source references, metrics, budgets and booking constraints. It found zero violations both before and after admitting the sealed F packets. Supported plans moved from 437 to 444, provisional plans from 60 to 53, and supported no-spend stayed at three. Media inventory collection was disabled. The separate Phase 4B.3 reproduction matched all ten original allocations, with $864 funded. The original dataset is unchanged. No locked holdout, reserved source views, or submission artifacts were used. [Documentary audit](../../development/phase4b5/numerical_audit.json) · [Numerical audit with F](../../development/phase4b5/numerical_audit_with_replay.json) · [Regression cases](../tests/test_phase4b5.py)

```powershell
$env:PYTHONPATH = 'code'
python -B -m unittest discover -s code/tests
python -B code/compare_video_4b3.py
python -B code/evaluate_4b5.py
python -B code/replay_4b5.py prepare
python -B code/replay_4b5.py replay
python -B code/local_timing_4b5.py
python -B code/compare_4b5.py --numerical-audit
```
