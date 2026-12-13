# Phase 4B.4 · Blind development generalization

## Acceptance criteria preregistered before inference

An expansion recommendation requires zero unsupported funding decisions, zero hard numerical violations, zero detected reference leakage, and complete provenance on every admitted funding cue. Every unresolved condition must be explicit. The original ten-view results, regression suite, and independent numerical audit must pass. Targets on the adjudicable subset are at least 80% recall of decisive evidence, 90% exact candidate eligibility and allocation agreement, and 70% actionable coverage. Report both conditional accuracy and all-case coverage, with falses and abstentions counted separately. A small sample or missing reference strata limits the recommendation even if its point estimates meet the thresholds.

Freeze the sample by original asset identity before prediction. Score still and video separately. Keep authority scope, view, condition, and case counts distinct. Freeze initial observations and candidate decisions before reference review. Keep tuned results on a separately labeled replay of the same sample. Report token counts when available, and reserve the competition's final-run usage and cost reporting for the actual submission run.

## Conclusion

**GO for targeted development. NO-GO for broader inventory execution or autonomous allocation.** The blind extractor recovered 15 of 24 decisive facts. The frozen solver abstained on all 23 cases, including all 20 cases with an independently adjudicable allocation. The replay recovered both missing views and one additional decisive fact. Its candidate decisions stayed provisional. Broader execution would amplify the clearance gap before resolving it.

## Baseline audit and isolation

The baseline preserves 33 implementation files, the exact model, prompts, JSON schema, profile matrix and prior-view receipts. The baseline manifest SHA-256 is `9474fe724f257381650234402ff339ec174808109e49dea2d99072f07e17b0e2`. The source-only sample was sealed as `b06366d683d910adcbd2c28a294152cbe91975bfced149f6e5688fdf879388a0` with a separate immutable copy of the preregistered criteria. [Baseline manifest](../../development/phase4b4/baseline_configuration.json) · [Selection manifest](../../development/phase4b4/selection.json) · [Selection seal](../../development/phase4b4/selection_freeze.json) · [Acceptance snapshot](../../development/phase4b4/acceptance_snapshot.md)

| Baseline audit item | Finding |
| --- | --- |
| Exact timestamps and views | Phase 4B.2 used a fixed table of assets, focus prompts and selected frame ordinals. The Seattle bundle included ordinal 213, the 7,100 ms frame. Phase 4B.3 still used a fixed pilot selection and some per-view routing. |
| Visual cues and brand logic | The previous solver contains explicitly named placement predicates and hand-reviewed cue IDs for the ten cases. Those rules are appropriate to their known conditions and do not by themselves demonstrate a generic clearance mechanism. |
| Manual references and allocations | The earlier offline comparison consumed manually adjudicated cues after perception. Expected allocations also occur in regression fixtures. The frozen study disabled both prior review readers for candidate decisions. Media prompts received no case conditions, expected allocations, historical performance, or manual answers. |
| Caches and evidence | The earlier development cache and its curated observations were excluded. Both study runs used separate caches and raw token-only attempt metadata. Rejected records did not enter the cache. A read-boundary probe against the project reference file was denied. The replay code also resolves path aliases before checking the read allowlist, with a regression for parent-directory traversal. |

The old Seattle extractor's 7,100 ms frame choice was supplied. The newer Phase 4B.3 native-only record described a dropdown and placed its end near 7,250 ms. Its generic candidate rule returned 7,050–7,450 ms, and exact-PTS frame extraction included the independently known point. The point was used only to score this replay. The original rule retained the point on 5/7 perturbations, including both whole-timeline shifts. It missed under +150 ms and +250 ms endpoint jitter. Two source-bounded brackets retained the point on 7/7. This tests the locator with synthetic changes to a real record. It does not measure how Gemini perceives a physically retimed video. [Original replay](../../development/phase4b4/seattle_replay.json) · [Adaptive replay](../../development/phase4b4/seattle_adaptive_replay.json)

## Development sample and independent reference

Stable hashed ordering and inventory metadata selected 22 views from 19 original assets, with 13 stills and nine historically bounded videos. The sample covers 10 UI-tagged views, five text-tagged views, five short-event-risk views, 14 exclusion-tagged views, one explicit audio requirement, and six views from three reused originals. All eligible views of a selected original stayed in its partition. The only authorized crop in the library belonged to a previously reviewed asset and was excluded. Thirty-five eligible views from 34 assets remain for a later evaluation. No outcome values informed selection. The sample generated 43 view/placement condition bindings across 23 distinct condition texts and 23 candidate cases. Twenty cases had complete selected-view coverage. Three lost a separate competing view at the partition boundary.

The blind worker verified selected source hashes, decoded only the authorized served spans and used the frozen native-first pipeline. Its read boundary admitted the approved media, runtime, SDK and credential loader, with prior reviews outside the admitted paths. The perception process received authorized media and generic prompts. The separate documentary process used the frozen solver with the old visual-review readers disabled. Both outputs were sealed before source adjudication began. [Blind observations and raw usage](../../development/phase4b4/initial/predictions.json) · [Observation seal](../../development/phase4b4/initial/freeze.json) · [Candidate decisions](../../development/phase4b4/initial_decisions.json) · [Decision seal](../../development/phase4b4/initial_decisions_freeze.json)

A separate reviewer completed seven views. A second reviewer examined the dense Cursor source frames and investigated audio. When the reviewer contexts hit usage limits, the parent completed the remaining visual references from stills, complete frame sequences and authorized records, without opening the frozen model facts. The reference is independent assisted source adjudication. Each reference stores reviewer method, confidence, original asset identity, and the exact independent render or source frame evidence where applicable. The two NVIDIA messages use separately identified catalog copy. Reference assembly verified 22 qualifying and 21 disqualifying condition bindings. [Independent references](../../development/phase4b4/adjudicated_reference.json) · [Reference seal](../../development/phase4b4/adjudication_freeze.json) · [Documentary bindings](../../development/phase4b4/adjudication_inputs.json)

## Evidence and coverage

Recall uses a strict, pre-match reference cue and alias rubric, with all terms in one alternative required in one observation. It counts partial detections as misses when a decisive detail is absent. Precision and the unsupported rate use all primary facts plus the two replacement primaries in the replay, with separately adjudicated claim labels. A claim is unsupported if contradicted or independently unverified. Timing requires a matching episode no wider than 500 ms and an independent in-range frame point within 50 ms of the episode. OCR uses exact normalized checkpoint text. Supplementary facts contribute to recall and timing. They do not change the primary-claim denominator.

| Metric | Blind stills | Blind video | Blind all | Replay stills | Replay video | Replay all |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Observation coverage | 12/13 (92.3%) | 8/9 (88.9%) | 20/22 (90.9%) | 13/13 (100%) | 9/9 (100%) | 22/22 (100%) |
| Decisive recall | 6/12 (50.0%) | 9/12 (75.0%) | 15/24 (62.5%) | 6/12 (50.0%) | 10/12 (83.3%) | 16/24 (66.7%) |
| Decisive claim precision | 10/11 (90.9%) | 14/16 (87.5%) | 24/27 (88.9%) | 10/11 (90.9%) | 16/18 (88.9%) | 26/29 (89.7%) |
| Unsupported primary claims | 8/51 (15.7%) | 18/50 (36.0%) | 26/101 (25.7%) | 10/57 (17.5%) | 20/58 (34.5%) | 30/115 (26.1%) |
| Contradicted primary claims | 0/51 (0%) | 1/50 (2.0%) | 1/101 (1.0%) | 0/57 (0%) | 1/58 (1.7%) | 1/115 (0.9%) |
| Exact OCR checkpoints | 3/6 (50.0%) | 6/9 (66.7%) | 9/15 (60.0%) | 3/6 (50.0%) | 7/9 (77.8%) | 10/15 (66.7%) |
| Precise temporal localization | 0/0 (N/A) | 3/12 (25.0%) | 3/12 (25.0%) | 0/0 (N/A) | 3/12 (25.0%) | 3/12 (25.0%) |

Independent speech accuracy has a 0-word reference denominator. The Cursor clip has exactly 2.9 s of independently measured non-silent audio. Its native and isolated Gemini transcripts agree after joining the two native fragments and normalizing punctuation. This is one cross-mode agreement, not word accuracy. The independent runtime omitted raw audio, and the installed local recognizer could not initialize. [Source audio receipt](../../development/phase4b4/audio_reference_limit.json) · [Evidence evaluation](../../development/phase4b4/evaluation_detailed.json) · [Primary fact adjudication](../../development/phase4b4/claim_audit.json)

## Decision evaluation

The adjudicated reference reruns the deterministic solver with independently verified, asset- and scope-bound cues. A case counts as adjudicable only if all required competing views were in the sample and its reference plan was resolved. Exact allocation agreement compares every ad, scope and amount. Absolute dollar deviation sums differences by candidate placement, so offsetting changes do not cancel.

| Metric | Stills | Video | Total |
| --- | ---: | ---: | ---: |
| Exact candidate eligibility | 0/25 (0%) | 0/18 (0%) | 0/43 (0%) |
| Exact allocation agreement, adjudicable cases | 0/12 (0%) | 0/8 (0%) | 0/20 (0%) |
| Actionable coverage, all cases | 0/13 (0%) | 0/10 (0%) | 0/23 (0%) |
| False-negative funding among resolved positive cases | 12/12 (100%) | 8/8 (100%) | 20/20 (100%) |
| Unsupported funded placements among funded predictions | 0/0 (N/A) | 0/0 (N/A) | 0/0 (N/A) |
| Incorrectly confirmed no-spend among issued confirmations | 0/0 (N/A) | 0/0 (N/A) | 0/0 (N/A) |
| Appropriate abstentions | 1/1 (100%) | 2/2 (100%) | 3/3 (100%) |
| Unnecessary abstentions | 12/12 (100%) | 8/8 (100%) | 20/20 (100%) |
| Independently unresolved cases | 1/13 (7.7%) | 2/10 (20.0%) | 3/23 (13.0%) |
| Absolute placement-level dollar deviation | $1,520 across 12 | $1,180 across 8 | $2,700 across 20 |

Zero unsupported funded decisions were observed because zero funding decisions were issued. That provides no positive funding safety evidence. The replay recomputed the documentary plans with the same evidence-authority boundary and reproduced these figures. Adjudicated references are used for evaluation only. [Reference allocations and case-level differences](../../development/phase4b4/evaluation_detailed.json)

## Failure taxonomy and corrections

| Failure class | Observed issue and response |
| --- | --- |
| Media preparation | Authorized sources matched the frozen original hashes. The replay retained exact source PTS and source-bounded crops. There was no demonstrated media preparation failure in the selected initial primary views. |
| Provider transport and response validation | Initial attempt records include seven transport failures and four invalid responses. AT&T's price view lacked an initial record after transport failures. PUMA's lifestyle view failed on box geometry. The replay recovered AT&T with the unchanged native contract and PUMA with a lexical prompt asking for null boxes. Strict geometric validation stayed in place. |
| Temporal sampling | The frozen one-bracket locator failed two Seattle jitter conditions. The policy now chooses source-bound opening and ending brackets for timed controls or transitions. Exact media frames verify time. The timestamp metric stayed 3/12 in the replay. The early Lovable clip overstates when the complete typed instruction appears. |
| Visual perception and prompt design | The black Nike shoe was named, with its tonal Swoosh omitted. The white shoe lacked the explicit contrasting Swoosh. Detailed copy and individual UI states need separate verification. Recovery added no new decisive still cue. |
| OCR | Exact normalized matches improved from 9/15 to 10/15. Fourteen small-text spatial crops were generated in addition to temporal frames. A verification crop remains linked to its parent, with no authority to stand in for the delivered render. |
| Audio interpretation | Several model speech claims lack an independent transcript. Isolated audio corroborated the Cursor phrase without qualifying it as a reference. Audio signal, missing track, unintelligible speech and unverified words are distinct states. |
| Reconciliation and condition interpretation | Native and OCR facts provide candidate evidence. They do not establish quote, scope, time and all requirements together. The policy routes small text to local OCR, timing and rapid transitions to source PTS plus targeted density, contradiction or missing clauses to independent confirmation, and audio-sensitive rows to an isolated soundtrack. It retains holds for unresolved signs. |
| Solver behavior and insufficient source evidence | Three cases lacked a competing view in the sample. The other 20 could be resolved independently, all held by the blind solver. The observed bottleneck is the verified condition handoff rather than numerical optimization. |

The post-correction run used the same selected views and independent references were excluded from its worker. It is a same-sample replay. It had nine completed requests and recovered two primary records. The blind run completed 27 of 38 attempts, including successful targeted supplements. No estimated model charges were tracked. [Replay observations and raw usage](../../development/phase4b4/refined/predictions.json) · [Adaptive routing and spatial OCR](../../development/phase4b4/refined/verification_policy.json)

## Robustness and acceptance

Source isolation tests rejected scope changes, signed-rule changes, altered media bytes, inconsistent windows, raw hosted records passed as clearance, tampered cache content, and parent-directory traversal. Conflicting scoped reviews stay unresolved. Empty evidence stays unknown. Continuous visibility needs dense evidence. Removing individual independent funding proofs caused an allocation change in 24/24 trials across 22 distinct affected cases, with zero hard violations. These analyses are isolated from both hosted inference runs.

All 108 regression tests passed. The original ten decisions reproduced exactly, and the independent numerical audit of all 500 scored requests recorded zero violations. The dataset and locked holdout were preserved. The submission artifact paths remained absent.

The study missed recall, eligibility agreement, allocation agreement and actionable coverage targets. No detected reference leakage and zero numerical violations are necessary conditions. With 19 assets and one audio-dependent view, the experiment supports targeted work on generic condition qualification, calibrated temporal evidence and independent transcription. Keep the 35 reserved eligible views for a later independent evaluation of that work.
