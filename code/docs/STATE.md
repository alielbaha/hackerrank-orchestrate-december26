# Phase 4B.7 · Luna high-only hybrid, expansion held

**NO-GO for fresh blind evaluation, full scored execution, and final submission.** The high-only hybrid reached 15/43 authorizations, 5/20 exact allocations, 18/24 critical facts and 9/12 precise timings in its first cold run. It had zero false clearances, zero unsupported funding and zero numerical violations. The repeat hit HTTP 429 and yielded no usable authorizations. The previously false sizing-only clearance was withheld in the targeted and cold arms. [Phase 4B.7 report](phase4b7.md)

The production runtime uses the official Responses SDK with Luna high for reasoning and image verification, and Gemini for bounded native audio and video. All 143 regressions and 19 copied-runtime tests passed. The runner, evaluator, clean stage and usage reports remain usable. The benchmark receipts were sealed before scoring. The 35 reserved views, locked holdout and original dataset were preserved. The full scored run and final artifacts remain deferred.

## Phase 4B.6 · Production path verified locally, expansion held

**NO-GO for fresh blind evaluation, full scored execution, and final submission.** The cold live run on the 22 already authorized views reached 12/43 authorizations and 4/20 exact allocations. Corrected binding and independent semantic review on its sealed observations reached 19/43 and 8/20, with 19/24 decisive visual facts and 9/12 precise temporal localizations. The measured run had zero unsupported funded placements and zero hard constraint violations. One unfunded candidate received an incorrect creative clearance. [Phase 4B.6 report](phase4b6.md)

The production CLI, independent evaluator, trace and usage reporting, and runtime staging are implemented. A fresh environment and copied runtime produced and evaluated the synthetic release fixture. All 135 regressions passed. The 35 reserved views, locked holdout and original dataset were preserved. No full scored run or final submission artifacts were produced.

## Phase 4B.5 · Condition handoff verified, expansion held

**Continue targeted development. Keep all 35 reserved views sealed.** The frozen, replay and raw-fact oracle arms each matched 0/43 creative authorizations. The scoped-condition and eligibility oracles each matched 43/43 authorizations and all 20 fully adjudicable allocations. The bottleneck is converting scoped source observations into verified conditions. [Phase 4B.5 report](phase4b5.md)

The revised development replay matched 13/43 authorizations and funded seven exact plans out of 20, for $925. It held 13 complete cases and all three incomplete cases. The final run had zero unsupported funded placements and zero numerical violations. Targeted evidence raised visual recall to 18/24 and exact localization to 10/12. A permission-logic defect caused an intermediate false allocation and was corrected in the generic evaluator. Sealed evidence was rescored after correction. The 124-test suite and independent 500-request numerical audit passed, and the original ten pilot allocations reproduced. Keep the locked holdout blind and leave wider autonomous allocation on hold.

## Phase 4B.4 · Blind study complete, expansion held

**GO for targeted development. NO-GO for wider execution and autonomous allocations.** The sealed sample covered 22 unseen views from 19 original assets. The blind run validated 20/22 primary records and retrieved 15/24 decisive facts. The separately labeled replay validated 22/22 and retrieved 16/24. The blind solver held all 23 cases, including all 20 independently adjudicable cases. Exact candidate eligibility was 0/43. The withheld funds across adjudicable placements totaled $2,700. [Phase 4B.4 report](phase4b4.md)

The Seattle replay rediscovered the 7,100 ms source frame without the timestamp in the native input. The original locator retained it in 5/7 shift and jitter trials, and the updated two-bracket locator retained it in 7/7. The proof gate rejected mismatched source hashes, windows and conditions. All 108 regression tests passed, the original ten decisions reproduced, and the independent audit of 500 scored requests found zero numerical violations. The dataset and locked holdout were preserved. Thirty-five additional eligible views remain outside this evaluation.

## Phase 4B.3 · Native video with independent verification selected

Native Gemini video with bounded audio is the primary perception path. The selected architecture adds targeted original-resolution frames, local OCR, isolated soundtrack checks, and independent confirmation before the numerical solver can use a cue. The pilot covered six authorized video views from five assets. It preserved source PTS and bounded the Cursor clip at 3,000 ms. [Architecture and experimental results](phase4b3.md)

The controlled GitHub comparison recovered all three trigger labels at 8 FPS default. The 24 FPS default profile localized transitions more closely. High resolution did not consistently improve those findings. Native alone matched 8/10 independently reviewed allocations. Native plus targeted verification matched 10/10, with $864 funded and $471 unallocated. The explicitly audio-trimmed payloads validated for all six video views. Across the experiments, 28 attempts produced 24 validated records. All 101 regression tests and the independent numerical audit passed. Full-inventory use remains unvalidated.

## Phase 4B.2-LIVE · Ten-view recovery complete

**NO-GO for expansion.** The original Ramp response was discarded at validation, so its exact rejection cannot be reconstructed. The recovery aligned the API schema and prompt with the runtime's fractional box scale and added safe field-level diagnostics. The Ramp smoke passed and all ten selected views validated on `gemini-3.5-flash-lite`. The remaining views caught two reversed-coordinate errors, which passed after one retry each. Cumulative usage was 48,453 tokens across 13 generation attempts, at $0.04024197 estimated against the $0.50 ceiling. [Phase 4B.2 live report](phase4b2_live.md)

The ten decisions reproduced the manual-review result at $864 funded and $471 unallocated. The comparison of 74 hosted facts with 23 manual facts found timing overstatements, a false logo-lighting claim, and omissions around the Starbucks pickup highlight and GitHub output heading. All 96 regression tests and the numerical audit of 500 requests passed. The held-out answer artifacts stayed blind and submission artifact paths were absent.

## Phase 4B.2 · Gemini integration and visual pilot

The Gemini Developer API adapter, spending ledger, observation cache, and fixed ten-view pilot are implemented. Google lists Gemini 3.5 Flash-Lite at $0.30 per million input tokens and $2.50 per million output and thinking tokens on the Standard tier. SDK 3.9.0 passed an offline configuration smoke test. Live inference stopped at the missing `GEMINI_API_KEY` preflight. There were zero model calls and zero cost. The controlled live pilot remains pending credential access. [Phase 4B.2 report](phase4b2.md) · [Google pricing](https://ai.google.dev/gemini-api/docs/pricing/)

Direct review added 23 media facts from ten views, including an exact crop and two served windows from the same GitHub master. Seven cases now have supported allocations with verified media cues. Six of those allocations are new. `case_236` retains $105 for `ad_13` with the signed pickup cue established and the missing attachment on `ad_12` documented. `case_639` is a confirmed no-spend decision. `case_75` and `case_246` remain provisional. The crop evidence in `case_638` settles the render check while its historical cohort comparison is still open.

The ten scoped plans passed the independent allocation audit. Phase 4B.1 inventory verification still covers its original 168 cases and 75 prepared views. The dataset and locked holdout stayed intact. The pilot created no submission artifacts and ran no bulk inference.

## Phase 4B.1 · Inventory audit and media preparation

The audit reconciles all 168 open Phase 4A requests. Of these, 133 have review packets and 35 need only documentary evidence at this stage. The 156 packets contain 141 distinct questions and 87 revised evidence groups. See the [audit](../../development/phase4b1/evidence/audit.json) for each documentary case and the [inventory](../../development/phase4b1/evidence/inventory.json) for each review packet, source, scope and cutoff.

- The audit recovered the missing `case_236` clip link, current sign-off and four segment reports. The original report extends to 10,005 ms and the decoded video picture ends at 10,000 ms. The packet keeps both facts and the no-attachment alternative. The funding gate remains for review.
- The local pipeline prepared 75 media views from 67 assets, with 47 still views and 282 unique video frames. Twenty-two video views have observed historical intervals and six are original-only references. Seven requests need historical bounds and five have a reported segment tail beyond the decoded picture. The video files remain available for continuous playback and audio review.
- The funding-first queue has one catalog group and 52 views ready for bounded review across 46 original assets. Eight other funding views need scope reconciliation. Both prior still annotations were migrated into the versioned, case-independent cache. One is referenced by an active review packet.
- All 81 tests passed. The independent verifier checked the 168 cases and 75 prepared views. The JSON artifacts reproduced byte-for-byte across two runs. The kickoff files stayed unchanged and the locked holdout stayed blind. This phase made zero annotation model calls and generated no submission artifacts.

The [Phase 4B.1 handoff](phase4b1.md) gives the local commands, the inspection and batching order, the observation schema and the competition’s provenance and usage accounting requirements. Continue with funding-critical evidence review when authorized.

## Phase 4A · Deterministic semantic resolution

Run `python -B code/diagnose_4a.py` from the checkout root. It runs the 500 scored requests through the solver and CSV writer in memory, checks the serialized header and case coverage, and validates the ledger, citations and test arithmetic independently. The retained development outputs are the [diagnostic](../../development/phase4a/diagnostic.json) and [Phase 4B inventory](../../development/phase4a/inference_inventory.json). The locked holdout remains blind. Paid inference used zero calls.

| Recorded outcome | Phase 3B | Phase 4A | Change |
| --- | ---: | ---: | ---: |
| Numerically solved | 499 | 500 | +1 |
| Supported funding | 434 | 437 | +3 |
| Provisional funding | 64 | 60 | −4 |
| Legitimate no-spend | 2 | 3 | +1 |
| All tracked obligations resolved | 224 | 332 | +108 |
| Serialized constraint violations | 0 | 0 | 0 |
| Tests passed | 55 | 71 | +16 |

The full run completed with 500 verified serializations and zero execution failures. A verified requirement has affirmative evidence. A failed requirement has evidence against it, so its disposition is known. Unavailable requires a missing or pending source. Unresolved requires evidence interpretation or conflict resolution.

## Funding changes

- `case_431` binds the signed audience audit to the secondary floor. On the primary outcome, the cutoff-visible revision in `outcome-report_2405` gives the general guide 55 qualifying downloads. The finance guide has 75 in `outcome-report_2404`. At the audit cutoff, the general guide passes with 108/126 and the finance guide fails with 96/122. The finance guide’s 108/122 revision was published two days after the cutoff. The full $140 goes to the general guide. In `case_349`, the general guide has 126 qualifying downloads at that cutoff and fails the 80% floor at 93/120. The finance guide has 90 qualifying downloads and meets the floor at 104/130, so it gets $140.
- Eleven previously provisional cases now have supported allocations. Six dated economic requests have the same positive optimum under divisible spend, a single full block, and a full block with whole-outcome flooring. Divisibility itself remains unspecified. The solution holds whenever those interpretations select different placements or dollar amounts.
- The dated Cadbury rollout approval, two Hyderabad catalog-language clearances and LinkedIn’s explicit copy-only walkthrough requirement account for the other releases alongside `case_431`. A separate Seattle sign-off for a caption-only slot funds the variant whose catalog copy and CTA meet the note and whose media field is empty. The cutoff-visible CHAGEE artwork and cancellation rule in `case_513` leave zero supported spend, independently of the remaining render question.
- Seven cases now require a funding hold, including `case_103` and `case_75` (Ramp artwork), `case_303` (gallery frames), `case_614` (actual playback against the live sign-off), `case_625` (the exact Renault trim in the artwork) and `case_638`/ `case_639` (the storefront address and production crop). A known secondary failure or explicit format mismatch disqualifies a placement even when one of its visual conditions remains open.
- Of the 60 remaining provisional cases, 58 have open placement authorization, including two cases that also need a cohort review. The other two have known assignment contamination in a rollout-dependent comparison. Invalid assignments leave the corresponding lift unsupported and call for a new roster. They require new evidence to change the funding decision.

## Deterministic evidence coverage

| Recurring operation | Evidence used and remaining work |
| --- | --- |
| Effective authorization | Apply current published restrictions to each ad and scope. Catalog language, literal copy and CTA, attachment counts, verified still observations and signed rollout approval can settle specific gates. Visible artwork or footage cues require observations with source provenance. |
| Served video and render | Join original-timeline segment records by delivery and cutoff, keep observed intervals and gaps, reject cuts longer than the authorized slot, and preserve distinct signed crop and full-frame requirements. Segment activity records supply timing and engagement. Visible objects and readable copy require inspection. |
| Benchmark comparability | All 57 named references were assessed. Ten supply a comparable proxy benchmark and 47 fail the requested benchmark check. The solver checks the recorded cohort, channel, metric definition, denominator and complete window. Peer creative inspiration remains open where requested. |
| Assignment and independence | Of 96 historical reviews, 78 had settled compatible results, four had failed assignment checks, 11 had unavailable qualifying or secondary results, and three lacked enough evidence to compare linked cohorts. The solver retains unpooled delivery facts where an arm cannot be reconciled. The revised Nike treatment uses 113 retained orders and 57/545 returns and fails the limit. |
| Zero-trigger test | Ten measured zeros trigger a proposal. Ten pending cohorts require a published settlement before triggering a proposal. A settled positive count fails the trigger. |
| Test price, enrollment and delivery | Twenty priced designs were checked against the rollout balance. Ten pass and ten fail. Use both arms, setup charges, eligible capacity, ceiling division for delivery days and reporting lag. The latest signed timelines distinguish `case_138` and `case_426`. The Postman roster distinguishes `case_433` and `case_459`. |
| Supplementary calculations | Twelve requests now include matched funnel reconciliation and 78 include requested placement breakdowns. Thirty-four draft tests carry their explicit hypothesis and approval condition. Existing arithmetic for guardrail headroom, sensitivities, forecasts, caps and contribution remains available in the normal metric output. |

The independent prompt review scanned all 500 request texts for production clearance, quoted test terms, zero triggers, named extracts, funnel requests and historical-review cues. It surfaced four production reviews and 90 funnel or placement breakdowns that had no open Phase 3B marker. Six previously complete cases now record an open requirement. This coverage counts tracked obligations and is separate from an assessment of final creative quality.

## Phase 4B handoff

The inventory has 156 distinct packets across 133 requests, including 58 provisional requests. It references 68 distinct assets by content hash and 107 distinct copy and CTA values. The current upper-bound workload is 80 additional media observations across 47 image views and 35 video views, with two image views already covered by reviewed observations. Twenty-two video views have cutoff-visible interval evidence. The other 13 have an asset reference and need the served bounds where those bounds matter. Seven packets have no media. Grouped extraction may answer several packets with one observation. Packet and view counts are workload estimates.

- Recover documentary gaps first. Pending guardrails, missing served-window bindings and proof of subject-level deduplication require source evidence. The inventory records these separately from creative interpretation.
- Inspect unresolved funding packets first. Ask for the exact condition from the effective sign-off, using the intended crop or original-video intervals. Return the observed detail, its bounding region or original timestamp, an exact text quotation where legible, and separate outcomes for present, absent and indeterminate. Then reuse the observation for comparison and follow-up requests.
- Reuse the inventory’s observation key over SHA-256 of the original bytes, modality, normalized crop or merged original-timeline intervals, and the extractor version. Decode or sample once per key. Preserve snippet order, original offsets and source IDs. Include audio only for a requested audible condition. A new crop, interval, sampling policy or extractor revision receives a new key.
- Use a separate semantic cache key over the normalized question, the selected observation and verbatim copy keys, and a versioned response schema. Send the question, the applicable restriction, and only the evidence needed to answer it. Keep request IDs, cutoff and report provenance attached to each use. Recompute eligibility, test feasibility and allocation every time from the request’s dated records.
- Phase 4A uses narrow documentary matching. It leaves visually material conditions on hold where evidence falls short, including same-asset cuts, exact storefront addresses, CTA context and captions embedded in footage. The independent ledger and documentary checks cover the development outputs. Full creative evaluation and submission remain later phases.

## Phase 3B · Numerical decision engine

Run `python -B code/diagnose_3b.py` for the scored numerical diagnostic. It writes aggregate counts, recovered value sources, and the unresolved obligation intersections with case IDs to [development/phase3b/diagnostic.json](../../development/phase3b/diagnostic.json). It uses the Phase 3A diagnostic as the comparison baseline. Case allocations stay in memory. Phase 4 and the scored submission run remain pending.

## Phase 3 handover

- Use the `unresolved_category_intersections` and `funding_gaps` sections of the Phase 3B diagnostic to plan Phase 4. `case_431` still lacks verified numerical inputs. Keep the six dated, already-net requests with ambiguous block rules provisional until their booking terms establish divisibility.
- The two public case verdicts and the synthetic booking verdict are in [development/phase3b/public/verdicts.json](../../development/phase3b/public/verdicts.json). The locked holdout answers remain blind. The 55-test baseline is recorded below.
- The original Codex rollout is staged under `agent-trace/codex/` after the handover turn's final message and completion event are recorded. The ignored [staging receipt](../../development/phase3b/rollout-staging.json) reports the outcome and SHA-256. Keep the previously staged Phase 1 rollout alongside it.

## Rules and evidence

- The 34 requests that explicitly ask to use available room in approved markets have no single-placement cap. Distinct ads, funded placement keys and funded scopes now have independent limits. A question asking “which version” does not itself create a cardinality limit. The same creative may be funded in multiple approved markets.
- The 40 minimum-count requests cover 80 candidates. Sixty have a confirmed qualifying count meeting the minimum and 20 have pending results. Forty carry an ordinary approved ceiling. Those ceiling records contain no proven-option exemption. A conditional minimum is waived only with an applicable, cutoff-visible proven-placement record. The gate remains in effect when that evidence is missing.
- All 16 missing net-value inputs were recovered. Ten are signed reservations with gross contribution before incentives. Six name current ad-specific terms already net of offer credits. The latter six remain provisional because the request does not settle whether the remaining block may be split. The typed economics layer supports dated scope overrides and preserves conflicting or unpublished terms as unresolved. Media is deducted once unless the supplied unit value already includes media.
- Both fixed portfolios bind their projected counts to actual ad and scope IDs. At the account-wide ceiling, `case_293` takes the two standalones for 20 projected outcomes. The additional per-market ceiling in `case_442` disqualifies the Seattle standalone and selects the 17-outcome bundle. Historical rates and signed projected rates retain separate roles.
- The numerical audit identifies experiment price and settlement timing in `case_50`. The trace links the signed source and flags the calculation for Phase 4. An ordinary rollout can proceed independently when the test is a separate follow-up. Current signed render conditions with unverified clearance block the affected placement. The numerical engine does not interpret media or decide that the clearance was satisfied.

## Optimization and verification

- The allocator uses whole cents and verifies budget conservation, placement and group caps, and cardinalities on the serialized money fields. A positive operational capacity needs an applicable conversion, or a signed reservation that explicitly includes that capacity. Fixed portfolios also recheck combined and per-market secondary rates from serialized projected counts.
- Greedy ranking runs only for laminar spend limits, where caps are nested or disjoint. Interacting limits use an exact rational LP bound and integer-cent branch and bound. The release has small signed option sets, which are enumerated with incompatibilities and the no-spend option. The independent reference evaluator uses a separate vertex-based bound, and the adversarial tests compare small problems against exhaustive integer enumeration.
- Maximum-outcome plans maximize projected volume. Net-value plans maximize positive contribution after the applicable incentive and media costs. For divisible cost-per-outcome plans, the working convention is to fill feasible room and then maximize projected outcomes at that spend. An explicit cardinality choice without an instruction to fill available room compares the feasible choices by unit cost.
- Traces distinguish historical counts and rates from projected allocations. Typed calculations cover pooling, headroom, counterfactual budgets, sensitivity, forecasts, economic comparisons, funnel reconciliation and remaining capacity. Each result carries its evidence and resolution status. Open obligations are classified as funding, calculations or creative.

## Phase 3B scored diagnostic

| Objective | Parsed | Numerically solved | Supported funding | Provisional | Legitimate no-spend | No unresolved tracked obligations |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Cost per outcome | 418 | 417 | 365 | 52 | 1 | 171 |
| Maximum confirmed outcomes | 30 | 30 | 28 | 2 | 0 | 21 |
| Net value | 52 | 52 | 41 | 10 | 1 | 32 |
| **Total** | **500** | **499** | **434** | **64** | **2** | **224** |

All 500 serialized constraint checks passed with zero execution failures or violations. The solver found 462 positive numerical candidates before applying the final funding prerequisites. It recovered current value terms for all 52 net-value requests. It enumerated all 22 discrete cases. The scored release's remaining constraint families used the laminar method, with active-set enumeration in one case. The exact interacting-cap method was exercised by independent synthetic tests.

The diagnostic lists each unresolved category and its exact intersections with case IDs. The largest category counts are creative-factor selection (85), open funding prerequisites (64), peer comparability (57), creative placement or render review (41), unverified signed creative clearance (33), and experiment pricing or timing (26). The categories overlap. The Phase 3A comparison surfaced two experiment-price or timing requests without the matching older flag, including `case_50`. The “no unresolved tracked obligations” column reports what the current interpreters and evidence checks observed. It does not establish full semantic correctness.

All 55 tests passed, including the existing 41 and the additional numerical and eligibility regressions. The independent evaluator passed both public development cases and the synthetic fixture. The 500-request diagnostic reproduced its aggregate counts, intersections and case ID lists on a second run. The dataset and holdout request hash were preserved, the locked answers stayed blind, and the repository root has no submission `output.csv`.

## Phase 3A foundation follow-up · Evidence selection and eligibility

The foundation work is complete for the tested cases. The full rollout optimizer and submission run remain pending. Run the read-only diagnostic with `python -B code/diagnose.py`. It reads the 500 scored requests and the relevant published records, stops before allocation, and writes [diagnostic.json](../../development/phase2/diagnostic.json) with counts, root causes, and per-case Phase 4 flags.

## Evidence and eligibility changes

- Report selection filters event, stage, source, measurement definition, window and cutoff before resolving revisions. It keeps pending snapshots, measured zeros, partial windows and unavailable data distinct. `case_164` uses the signed count of 23 at cutoff. The operational count of 27 and the later signed revision are excluded. The one-day-plus-six-hours export remains partial even when its exact 30-hour coverage is selected.
- `case_642` binds the fixed-denominator handoff to the unique pending 100-checkout report in the selected scopes. The pending audit has a 0% best case, a 2% worst case, and room for two additional misroutes at the inclusive ceiling. An added adjudicated misroute raises the worst case to 3% and fails the gate. Identifying the rendered language from copy and creative remains a semantic task.
- Each delivery is retained by ID. Compatible deliveries are summed only with cutoff-visible evidence of independent assignment and deduplication. The evaluator separately groups evidence by delivery set, and checks the spend, counts, weighted rate and cohort provenance. `case_107` reconstructs two treatment deliveries into $582.48 spend, 168 qualifying outcomes and 80/936 returns. `case_219` remains blocked for comparison-dependent rollout because the refill invalidates the assignment basis.
- Assignment checks require affirmative evidence and reject negated randomization, unlinked refills and overlap. Creative claims distinguish verified catalog and reviewed image changes from what can be attributed causally. The evaluator checks both the observed changes and the claimed fixed conditions.
- Dated ad limits apply once per placement. Monetary scope and shared-group limits apply once to their respective spend. Positive capacity needs a cutoff-visible conversion before it can authorize spend. Zero capacity closes the placement. Exact inclusive ceilings and floors, minimum confirmed counts, and separate secondary and eligibility gates are checked independently. The first-attempt floor and zero live-mode gate remain separate in the two routing cases.

## Scored diagnostic

The final run took about 16 seconds and had zero execution failures. “Any” and “all” below refer to candidate placement records with both a numeric primary metric and exact or explicitly bounded secondary evidence. Clearing implemented gates is a screening result. The diagnostic does not establish which allocation is correct.

| Objective | Structurally parsed | Any metric pair | All metric pairs | At least one candidate clears implemented gates |
| --- | ---: | ---: | ---: | ---: |
| Cost per outcome | 418/418 | 417 | 372 | 416 |
| Maximum confirmed outcomes | 30/30 | 30 | 28 | 30 |
| Net value | 52/52 | 36 | 32 | 36 |
| **Total** | **500/500** | **483** | **432** | **482** |

All 500 cases retrieved a brief, approved scope records and at least one cutoff-visible candidate delivery. There were 1,117 distinct candidate deliveries and 1,111 placement metric records, including six pooled records. Of those records, 1,109 had a selected outcome report and all 1,111 had a selected secondary report. Confirmed outcome counts were available for 1,077 records, a numeric primary metric for 1,035, an exact secondary result for 1,099, and explicit secondary bounds for two. Eligibility was assessed on all 1,111 records, with 898 clearing the implemented gates. The diagnostic found 96 cases with visible comparison designs and 58 with designs passing the compatibility screen.

| Root cause | Affected cases | Observations |
| --- | ---: | ---: |
| Secondary limit failed | 67 | 68 |
| Comparison assignment unverified or contaminated | 38 | 38 |
| No spend capacity | 37 | 55 |
| Outcome pending | 31 | 32 |
| Minimum confirmed count unverified | 20 | 20 |
| Closed capacity | 17 | 17 |
| Net unit value unavailable | 16 | 32 |
| Comparison results unsettled or missing | 11 | 11 |
| Measured zero makes cost per outcome undefined | 10 | 10 |
| Secondary pending | 10 | 10 |
| Repeated delivery requires cohort review | 4 | 8 |
| Outcome unavailable | 1 | 2 |

The root categories overlap. The diagnostic found all 40 explicit minimum-count gates and both separate secondary gates. A zero-rate audit with a positive denominator can pass. An undefined cost for a measured zero qualifying count remains unavailable.

## Explicit Phase 4 handoff

The diagnostic flagged 272 requests using explicit text and evidence cues. These categories overlap and the cues do not measure the full semantic workload.

- **Creative and placement** · 85 creative-factor selections, 61 authorization or render-window checks, and 10 language or creative interpretation flags. Resolve which creative actually served, any dated approval conditions, semantic language matching, and the evidence for a proposed edit or isolated factor.
- **Comparisons** · 57 peer-comparability checks, 38 assignment or comparison-design reviews, and four multi-delivery independence or deduplication gaps. Resolve roster overlap, matching measurement windows and what the comparison actually isolates.
- **Follow-up experiments** · 24 pricing, timing or enrollment cues and 20 conditional zero-trigger or cohort-validation cues. Resolve signed arm costs and fees, unique enrollment, full delivery days, reporting lag, and evidence that activates follow-up.
- **Commercial terms** · 22 discrete booking or whole-outcome constraints, 16 signed or placement-specific value terms, and six ambiguous single-block requests. Resolve the actual dated terms, portfolio overlap and whether a block can be split. Positive capacity without a supported unit-to-spend conversion remains unresolved.

All 41 tests passed, including the 28 previous tests. The independent development evaluator passed the two original public cases and the synthetic economics fixture. The locked holdout answers were kept blind, and the diagnostic produced no scored predictions.

## Phase 2 · Typed request and evidence foundation

`main.solve` accepts a released request row or a typed `Requirements` object. An ordinary request can run without additional analyses. A caller can add pooled performance, alternate funnel measurements or matched comparisons, specify a creative factor, filter scope dimensions, require an explicit report definition and secondary window, and provide gross or already-net unit economics. Production requirements and allocation do not depend on the Phase 1 discovery tools, case IDs or brands. The CSV adapter recognizes explicit language cues and the typed API carries requirements that need more precise interpretation.

- Cost per outcome and maximum confirmed outcomes use confirmed outcome yield per dollar for divisible spend. Net value ranks the expected contribution after incentives and media per dollar. It keeps money open when the margin is zero, negative or unavailable. The latter two objectives serialize projected rollout outcomes, and net value also serializes projected contribution. These projections assume the historical qualifying outcome rate continues within each funded placement.
- Evidence selects published outcomes by event, stage and applicable definition, and secondary results by metric and applicable window. Conflicting definitions or windows remain unresolved without a selector. Limits must be both published and effective. Eligibility checks scope, current cap, metric availability, secondary limits and repeated-delivery ambiguity. Allocation applies a shared cap across variants within a scope.
- Matching and creative inspection use the same operations for catalog fields and reviewed still factors. The solver can analyze a comparison with unsettled arms, while a rollout that depends on a completed comparison requires settled evidence. Repeated or unmatched delivery cohorts still need review before pooling.
- The exclusive quote evaluator uses typed booking constraints and economic terms. The regular rollout keeps the budget open when a request requires discrete terms that have not been resolved to usable quotes. Overlapping portfolios, bespoke signed terms that the CSV adapter cannot resolve, positive capacity conversions, priced trials and general multimodal interpretation remain pending.

The independent Decimal evaluator checks all three original examples and the three standard objectives on a separate synthetic release. It verifies single matched comparisons against the catalog and available asset observations. All 28 tests passed, including no-spend, already-net values, scope and window filters, signed reconciliation, paraphrased pooling, the fixed-booking boundary, and a catalog caption comparison. Run the complete development suite from the checkout root.

```powershell
$env:PYTHONPATH = 'code'
python -B -m unittest discover -s code/tests -v
```

## Phase 2 initial development examples

The development runner uses the two selected public IDs and a synthetic booking. It uses Python 3.12 and the standard library. The dataset, locked holdout and Phase 1 discovery utilities were read-only. The public request SHA-256 matches the holdout manifest. Run these commands from the checkout root in PowerShell.

```powershell
python -B code/main.py --cases case_06 case_32
python -B code/evaluation/main.py --cases case_06 case_32
$env:PYTHONPATH = 'code'
python -B -m unittest discover -s code/tests -p test_phase2.py -v
```

The runner calls `solve(request)` for both public cases and writes an official-format CSV, `economics.json` and `trace.jsonl` to the ignored `development/phase2/` directory. The evaluator writes `verdicts.json` there. Traces record each request, brief, query and returned rows, selected report IDs, eligibility checks, still inspection and final output. The fixture adapter passes only economic inputs to the booking solver. The runtime made zero model calls and incurred zero model cost.

| Example | Actual result | Expected result |
| --- | --- | --- |
| Postman `case_06` | Renew `ad_27`. Allocate $74 in the US and $86 in Canada. $105 / 37 confirmed downloads = $2.84. The same spend / 81 forms = $1.30. Failures were 1/19 and 1/20 against a 7% ceiling. | Matches both worked allocations and the pooled download cost. Forms and per-market counts were checked against source reports. |
| Synthetic economics | A floors to 11 outcomes, $1.20 net at 4%. B floors to 13 outcomes, $4 net at 8%. Book B for $100. In the zero or negative net variant, keep all $100. | Matches the fixture and the independently calculated no-spend variant. The inclusive cap admits B at exactly 8%. |
| CHAGEE `case_32` | Fund `ad_102` for $40 in Los Angeles. At $36 each, the one-cup oolong control produced 18 fulfilled pickups at $2 each with 2/100 cancellations. Two-cup matcha produced 12 at $3 each with 3/100. The control had six more pickups, a 50% difference relative to matcha. Test one versus two cups using the same oolong still and keep the other creative and delivery settings fixed. | Matches the worked allocation, arm results and follow-up. The two source images also differ in layout and in-image text. The historical result applies to the stills as shown. |

All three independent verdicts and 20 tests passed. The evaluator reads the SQLite sources directly and recomputes using Decimal arithmetic, while the solver uses fractions. Seven mutations were rejected, covering shifted allocations, a future citation, a future trace row, a wrong denominator, pending presented as confirmed, incorrect flooring and invalid comparison arms. Regressions use selected Phase 1 records for replacement snapshots, explicit definition filters, expected settlement versus published zero, missing and undefined rates, dated closure and release, a partial observation window and disjoint assignment versus refill.

## Phase 2 boundaries

- The request parser recognizes the explicit pooled renewal and cup-count comparison wording exercised here. Broader request interpretation, bespoke report definitions in prose and full-rollout optimization are pending. The snapshot selector accepts an explicit definition filter, which the signed-reconciliation and partial-window regressions exercise.
- The Postman records are aggregate counts. Pooling uses the brief's campaign-wide first-per-person rule, distinct approved markets and matching outcome definitions. Person-level reconciliation data is unavailable.
- Historical still comparison requires a compatible, cutoff-visible two-arm design with one delivery per arm. The roster tests distinguish audited disjoint assignment from refill, but repeated deliveries and general multi-delivery pooling require additional work. Positive capacity blocks funding until its conversion to a spend constraint is established.
- Both source JPGs were visually inspected during development. The runtime verifies each file's hash and reads the corresponding manual annotation. General image and video interpretation remain pending. The CHAGEE follow-up is an unpriced, future proposal with $0 left in the current rollout budget. Priced experiment feasibility and the unresolved Phase 1 signed terms remain outside this run.

Phase 2 stopped after the public development run and synthetic fixture. The scored run and submission packaging remain pending.

## Phase 1 of 7 · Release inventory

Completed the read-only inventory. The four starter implementation and evaluation files were empty and were left in place. Run from checkout root with Python 3.12 and the standard library.

```powershell
python -B code/tools/inventory.py
python -B code/tools/inventory.py --cases
```

The second command emits one JSON classification per scored case. Booking and economics families are exclusive. Eligibility, calculation, creative, and comparison labels can overlap.

## Production decision boundaries

- `inventory.py` and `request_families.py` are descriptive development utilities. Keep their heuristic classifications outside authoritative production decision logic. Production request interpretation must independently establish requirements from the request and its applicable, cutoff-visible evidence.
- The creative-label audit measured case-level false positives among flagged cases under a direct-inspection standard. It did not establish recall.
- Six ambiguous single-block requests remain unresolved. See the case IDs in the follow-up audit.
- Outcome flooring and experiment-day ceiling are separate operations. Round down projected qualifying outcomes when the booking explicitly requires whole outcomes. Round up fractional delivery days when the signed experiment terms require whole days, then add the review lag.

## Verified on the release

- Scored CSV has 500 cases, 329 exact questions and 30 campaigns. Objectives are 418 cost per outcome, 52 net value and 30 maximum confirmed outcomes. These match the prior counts. The public CSV has 37 cases and 37 exact questions. Scored cutoffs span 2026-01-13 through 2026-12-20. The 30 briefs each have a distinct campaign ID.
- Requests join one-to-many to 1,194 client scopes by `case_id` (1–4 scopes per request across both CSVs), then by `scope_id` to deliveries. Three ineligible scopes have no delivery. Deliveries join many-to-one to 221 ads by `ad_id`. All 2,110 client deliveries match their request campaign. The 45 peer deliveries have no client case ID, so recover them through an explicit delivery reference or the ad's client campaign mapping, with `ad_source` checked. Briefs join by `campaign_id`.
- Every attached foreign key tested resolves. Reports and video segments join by `delivery_id`. There are 4,571 outcome rows, 2,193 secondary rows and 594 video segments. Limits join by `(scope_id, ad_id)`; 194 of 424 limit keys have multiple versions. Ten scope/ad keys have two deliveries. Apply current limits once per allocation key and retain delivery-level provenance.
- Comparisons have 98 distinct IDs, 196 arms and 210 arm-delivery links. Each comparison spans one case and has two arms; 14 arms have two deliveries. All 210 links were published by the relevant cutoff. At cutoff two arm deliveries lacked a non-null matching outcome and 11 lacked a non-null matching secondary numerator. See `ab-test_107` for disjoint preassigned cohorts and `ab-test_219` for an embedded refill that breaks comparability.
- All 240 media references resolve to the 88 supplied files (60 JPG and 28 MP4). Six ads list multiple newline-separated images and eight ads have blank media with copy present. Video segment ranges are offsets in the original MP4. Served windows, render restrictions and assignment audits can also appear in narrative evidence.
- The release has 478 requests without explicit indivisibility, 10 fixed single blocks, 10 full-budget net-value alternatives, and two overlapping fixed portfolios. Twenty explicitly floor projected outcomes. The 52 net-value requests split into 36 CSV unit-value, 10 signed pre-incentive terms, and six already-net ad-specific terms dated in the request. Secondary limits use 490 inclusive ceilings and ten inclusive floors. Other requests include 40 minimum-count gates, 20 zero-trigger follow-ups, 18 dated shared caps, 57 benchmark requests and 20 test-feasibility requests. Scored cases have 96 recorded tests. Test design often needs historical controls and genuine result maturity. Priced designs also need both arms, relevant fees, full delivery days, review lag, and available unique enrollment.

## Semantics to preserve and decisions still open

- `delivery_date` dates the observed cohort. `reported_on` is the visibility cutoff for reports and test designs. `settles_on` is the expected settlement, with a separate publication required for confirmation. `delivery_1010` was observed August 6, was pending in `outcome-report_2082` (published August 16, expected August 23), and had a measured zero in `outcome-report_2083` on August 24. `window_days` describes the secondary cohort's observation length. Some actual bounds are in prose, as with `outcome-report_1491`'s one day plus six hours.
- There are 167 repeated delivery/event keys and 76 repeated delivery/metric keys. Within a matching cohort and definition, later snapshots replace earlier values. For example `delivery_1000` was revised from 140 to 70. No structured increment flag exists. Check the source and definition before choosing the latest matching row. In `case_164`, `outcome-report_5212` is a newer operational export that shares the event and stage with a signed reconciliation but includes repeat and pending requests. Use the latest visible signed seven-day reconciliation. Pool distinct deliveries only with compatible definitions and assignment or deduplication evidence.
- The release has 62 null qualifying outcome counts, 20 measured qualifying zeros, 77 null secondary numerators and 95 measured zero numerators with positive denominators. For example `secondary-report_435` is 0/30, while `secondary-report_436` has a null numerator with a known denominator. Missing rows, pending records, and undefined ratios need distinct treatment. There are also lookalike funnel extracts with no qualifying outcome record.
- Ad limits require both publication and effectiveness checks. `ad-limit_429` closes a placement and `ad-limit_430` describes a later release. Prose may carry the operative terms, including the competing test slots in `ad-limit_698` and `ad-limit_701`. The release has a single positive numeric capacity paired with a dollar cap, `ad-limit_01` at 12 and $55. Before implementing, decide how to use capacity when the request does not give a conversion rule. Confirm whether the six dated “one more block” prompts require a single booking if an operating cap prevents spending the full budget. The prompts do not supply the explicit indivisibility rule used in the 22 fixed cases.
- Translation, served-window overlap, approval, partial audits and causality require more than SQL keys. Compare audience language against actual copy, and reconcile dated authorization before evaluating a placement. Scope IDs alone do not establish independence, as the refill example shows. A bounded partial audit such as `case_642` needs its explicit fixed denominator and worst-case switch rule.

## Development and holdout

- [holdout.json](holdout.json) locks 10 public requests in seven groups before inspecting the worked-output CSV. Only the two selected development answers were inspected.
- Ordinary allocation · public `case_06` (Postman). Separate US and Canada eligibility, cap and guardrail checks, plus a pooled cost per qualifying download from same-ad delivery counts.
- Discrete economics · [synthetic fixture](discrete-economics.fixture.json). The public economics questions do not specify the full-budget alternative and whole-outcome floor rule.
- Creative and A/B · public `case_32` (CHAGEE). Use both matched arms, separate full-creative lift from the cup-count claim, then isolate cup count in the follow-up.

The Codex rollout matched the checkout and active thread. Local JSONL export is available after the conversation closes. This session's completed export has yet to be staged. The inventory and case stream passed, including ID coverage, repeatability, fixture arithmetic and holdout separation. Next phase starts from the report-selection and dated eligibility rules above.

## Follow-up audit

- The 22 explicitly indivisible rollout cases are exhaustive in the scored release. Twenty were independently matched to current signed booking or finance records and explicitly floor projected outcomes. The other two, `case_293` and `case_442`, give fixed projected counts directly. Six “one more block” prompts (`case_36`, `case_44`, `case_158`, `case_296`, `case_532`, `case_569`) each have one eligible scope and two competing ads, with a scope cap equal to the request budget. They have no explicit prohibition on partial spend or independent quote for each ad. Keep them visible as ambiguous single-block wording.
- The 20 outcome floors are exhaustive for explicit rounding down of scaled qualifying outcomes. Six other cases use full delivery days in the signed test terms (`case_50`, `case_88`, `case_138`, `case_426`, `case_433`, `case_459`). Those calculations round up when required enrollment does not divide evenly by daily capacity.
- Manual review of all 87 distinct creative-tagged questions (108 cases) found 19 tagged cases that can be answered without inspecting an existing creative asset or the ad catalog copy. Eleven are about finance, audit bounds, or a future test specified in the terms (`case_88`, `case_122`, `case_138`, `case_282`, `case_293`, `case_442`, `case_446`, `case_459`, `case_518`, `case_642`, `case_643`). Eight rely on comparison records that supply the copy change (`case_107`, `case_161`, `case_219`, `case_355`, `case_412`, `case_449`, `case_541`, `case_596`). This measures false positives at the case level against a direct-inspection standard. Overlapping creative labels are discovery cues, so this count does not measure per-label error or recall.

## Cutoff audit

Read-only SQL attached the participant databases and joined limits and comparison deliveries to the request via the scope's `case_id`. Each row was evaluated against that request's own `as_of` date.

| Ad limit inventory | All versions | Published by cutoff | Published and effective by cutoff | Latest current row per scope/ad |
| --- | ---: | ---: | ---: | ---: |
| Scored | 782 | 666 | 598 | 414 |
| Public | 10 | 10 | 10 | 10 |
| **Total** | **792** | **676** | **608** | **424** |

All 424 scope/ad keys retain a current version, spanning 248 scored and seven public cases. Of the 184 excluded versions, 116 were unpublished and 68 were already published but took effect after cutoff. For example, `ad-limit_139` was published on `case_62`'s October 7 cutoff and takes effect October 11. The 608 date-effective versions include 184 superseded versions. Select the latest by `effective_on DESC, reported_on DESC` within each scope/ad. The 424 latest rows include 21 with zero spend or capacity, which are operative restrictions.

| Comparison inventory | Scored / public | Published by cutoff | Published and delivered by cutoff | Both matching metrics numeric for every delivery |
| --- | ---: | ---: | ---: | ---: |
| Comparison designs | 96 / 2 | 98 | 98 | 86 |
| Arm-delivery links | 206 / 4 | 210 | 210 | 197 |
| Multi-delivery arms | 14 / 0 | 14 | 14 | 13 |

Publication uses `reported_on <= as_of` for each arm-delivery link. Historical applicability additionally checks `delivery_date <= as_of`; designs have no separate effective date. Numeric coverage uses the latest visible outcome for the exact request event and the latest visible matching secondary report, requiring a non-null outcome count and a non-null secondary numerator with a positive denominator. The 13 links that fail this screen are all scored. Two lack a numeric outcome and 11 lack a usable secondary rate. All published designs can be retrieved, including those with incomplete results. The numeric screen alone does not establish comparability, valid pooling, or rollout approval.
