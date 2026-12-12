"""Descriptive request classification for the release inventory."""

import re


def classify(request, available):
    question = request["question"].strip().lower()
    objective = request["objective"]

    if "cannot be prorated" in question:
        booking = "fixed portfolio with overlap"
    elif "no partial blocks" in question:
        booking = "one fixed quoted block"
    elif "full-budget alternatives" in question:
        booking = "one full-budget alternative"
    else:
        booking = "divisible rollout default"
    rounding = "floor projected outcomes" if re.search(r"\bround(?:ing)? (?:the projected count )?down\b", question) else "no explicit rounding"

    economics = {
        "cost_per_outcome": "observed spend per qualifying outcome",
        "max_confirmed_outcomes": "maximize qualifying count under caps",
        "net_value": "CSV unit value less media",
    }[objective]
    if request["incentive_cost_usd"]:
        economics = "signed gross contribution less unit incentive and media"
    elif "signed contribution terms published" in question:
        economics = "dated signed contribution already net of credits, less media"
    elif booking == "fixed portfolio with overlap":
        economics = "fixed quotes and supplied outcome and risk projections"
    elif booking == "one fixed quoted block":
        economics = "fixed quotes with outcomes scaled from matching delivery"

    eligibility = ["request scope dimensions, budget, exact event and inclusive secondary gate"]
    if available["limits"]:
        eligibility.append("dated ad limits")
    if "shared cap covers" in question:
        eligibility.append("dated shared cap")
    sample_gate = re.search(r"require at least (\d+) confirmed outcomes", question)
    if sample_gate:
        eligibility.append(f"minimum {sample_gate[1]} confirmed outcomes for unproven options")
    if "both safety checks" in question or "live-mode audit" in question:
        eligibility.append("separate live-mode zero gate")
    if "12% uninstall cap in every funded market" in question:
        eligibility.append("additional per-market ceiling")
    if booking == "fixed portfolio with overlap":
        eligibility.append("combined projected risk and overlap constraints")
    if "worst-case rate" in question:
        eligibility.append("worst-case fixed-cohort gate")
    if "latest published snapshot" in question:
        eligibility.append("most recent audit even when pending")
    if "latest signed seven-day reconciliation" in question:
        eligibility.append("signed reconciliation takes precedence over operational export")

    calculations = ["cohort rates and budget reconciliation"]
    if objective == "net_value":
        calculations.append("compute net contribution")
    if objective == "max_confirmed_outcomes":
        calculations.append("compare qualifying outcome totals")
    if rounding == "floor projected outcomes":
        calculations.append("scale from matched spend and count before flooring")
    if booking == "fixed portfolio with overlap":
        calculations.append("evaluate feasible combinations and pooled projected rate")
    if "worst-case rate" in question:
        calculations.append("bound pending misroutes and calculate tolerance")
    if "signed contribution terms published" in question:
        calculations.append("compare dated ad-specific terms and media cost")
    if "settled count of zero" in question:
        calculations.append("distinguish confirmed zero from pending")
    if re.search(r"contribution per dollar|most efficient qualified delivery|where would the next spend|breakdown", question):
        calculations.append("contrast group or placement rates")
    if re.search(r"why .{0,100} final result disagree|performance deck|dashboard", question):
        calculations.append("reconcile proxy and qualifying counts")

    creative = []
    if re.search(
        r"placement approval requires|production (?:rule|clearance|sign-off|note)|"
        r"(?:signed|current|latest|active|approved) (?:[\w-]+ ){0,2}"
        r"(?:handoff|placement note|placement approval|creative and destination|inventory note|inventory requirement|sign-off|render)|"
        r"signed conditions|stock (?:note|refresh).*creative|actual (?:art|shoe still)|inventory-approved product card",
        question,
    ):
        creative.append("placement-specific creative clearance")
        eligibility.append("signed creative and placement restrictions")
    if re.search(r"translation|english and spanish arms|approved language", question):
        creative.append("copy and audience language")
    if re.search(r"video|footage|playback|opening|delivered cut|actual clips|shorter version|edits came|timestamp", question):
        creative.append("served cut, segment, or opening cue")
    if re.search(r"image|\bstills?\b(?! makes? sense)|artwork|thumbnail|crop|gallery|product card|picture|actual art", question):
        creative.append("asset or artwork details")
    if "new still-image ad" in question:
        creative.append("new creative brief")
    if question.startswith("can we use ") or "peer creative" in question or "ford" in question:
        creative.append("peer creative as inspiration")
    if re.search(r"copy|caption|headline|wording|button|message", question):
        creative.append("copy, offer, or CTA")

    comparisons = []
    if available["comparisons"]:
        comparisons.append("recorded arms")
        calculations.append("reconcile arm-level primary and secondary counts")
    if available["multi_delivery_arms"]:
        comparisons.append("multi-delivery arm and pooling audit")
    peer = question.startswith(("a past campaign report", "can we use ")) or "peer creative" in question
    if peer:
        comparisons.append("benchmark comparability")
        calculations.append("check comparable population, definition and window")
    conditional = "settled count of zero" in question
    proposed = re.search(
        r"propos(?:e|ed)|\btest\b(?![- ](?:mode|drive|failure|result))|follow-up|\brerun\b|where could we repeat|creative question|would you test",
        question,
    )
    feasibility = re.search(
        r"\b(?:test slot|slots? quotes|test inventory|per arm|signed quote|video experiment|by that review|"
        r"placement quote to price the test)\b",
        question,
    )
    if conditional:
        comparisons.append("test only after observed zero")
    elif proposed or feasibility:
        comparisons.append("test design or applicability review")
    if feasibility:
        comparisons.append("test feasibility")
        calculations.append("test cost and applicable sample or timing checks")

    family = next((label for prefix, label in (
        ("where would the next spend", "delivery dimensions"),
        ("can we commit the last", "minimum sample gate"),
        ("a past campaign report", "historical benchmark"),
        ("which creative earns", "primary metric and guardrail"),
        ("the latest performance deck", "scope-level allocation versus aggregate leader"),
        ("which additional spend", "effective operating capacity"),
        ("the client asks whether to revise", "zero-gated creative follow-up"),
        ("the client asks why", "funnel versus qualifying outcome"),
        ("the account team credits", "creative attribution"),
        ("which existing ad can we fund", "creative placement approval"),
        ("can we use ", "peer creative and benchmark"),
        ("review the a/b report", "experiment applicability"),
        ("the client has ", "shared cap and draft test"),
        ("how should we split", "rollout and unapproved test"),
    ) if question.startswith(prefix)), None)
    family = family or (
        booking if booking != "divisible rollout default" else
        "dated ad-specific economics" if "signed contribution terms published" in question else
        "test feasibility" if "test feasibility" in comparisons else
        "audit and guardrail" if request["secondary_operator"] == ">=" or "worst-case rate" in question else
        "signed reconciliation" if "latest signed seven-day reconciliation" in question else
        "creative and recorded experiment" if available["comparisons"] else
        "creative and production conditions" if creative else
        "allocation and operating evidence"
    )
    return {
        "family": family,
        "booking": booking,
        "rounding": rounding,
        "economics": economics,
        "eligibility": eligibility,
        "calculations": calculations,
        "creative": creative,
        "comparisons": comparisons,
    }
