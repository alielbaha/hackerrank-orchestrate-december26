"""Bind published reservation and portfolio terms to actual eligible placements."""

from collections import defaultdict
from fractions import Fraction
import json
import re

from decision import spend_model
from economics import MONEY, money
from optimization import Quote, QuotedLeg, dollars, optimize_quotes, quote_cents, risk_passes
from requirements import BookingMode, Guardrail, LimitOperator, Objective, exact, number


def portfolio_terms(question, items, req):
    text = question.lower()
    if not re.search(r"\b(?:signed|fixed)\b[^.]{0,65}\b(?:booking|portfolio)\b", text):
        return None
    if not re.search(r"\b(?:combined|account-wide|rollout)\b[^.]{0,45}\b(?:rate|counts|approval)\b", text):
        return None
    section = re.findall(r"([^.!?:]+):\s*(spend \$.+?)\.(?=\s|$)", text)
    if not section:
        return None
    leg_pattern = (
        rf"(?:spend )?\$({MONEY}) on (?:(ad_\d+) in (.+?)|(.+?) (ad_\d+)) for (\d+)(?: qualifying \w+)?"
        r"(?: from (\d+) \w+ with (\d+) expected \w+)?"
    )
    options = []
    for name, details in section:
        legs = []
        for spend, ad, region, region_first, ad_last, count, denominator, numerator in re.findall(leg_pattern, details):
            ad = ad or ad_last
            exact_region = (region or region_first).strip()
            matches = [item for item in items if item.key[1] == ad and item.scope["region"].casefold() == exact_region]
            if len(matches) != 1:
                return None
            legs.append((matches[0], money(spend), int(count), int(numerator) if numerator else None,
                         int(denominator) if denominator else None))
        if not legs or details.count("$") != len(legs):
            return None
        options.append((name.strip(), legs))
    listed = re.search(r"\boffers (\d+|one|two|three|four) fixed booking options\b", text)
    if listed:
        declared = int(listed[1]) if listed[1].isdigit() else ("one", "two", "three", "four").index(listed[1]) + 1
        if declared != len(options):
            return None

    quotes = []
    market_numbers = re.search(r"\bthe ([\w-]+) projects ([^.]+)\.", text)
    alternative_caps = {}
    for name, legs in options:
        records = {}
        if market_numbers and market_numbers[1] in name:
            records = {region.strip(): (int(n), int(d)) for n, d, region in re.findall(
                r"\b(\d+)(?: \w+)? from (\d+) (.+?) installs\b", market_numbers[2]
            )}
        signed = []
        for item, spend, count, n, d in legs:
            if n is None and d is None:
                n, d = records.get(item.scope["region"].casefold(), (None, None))
            if n is None or d is None or d <= 0 or not 0 <= n <= d:
                return None
            # A signed projected rate replaces the historical rate only for this portfolio.
            historical_only = {"no cost per confirmed outcome", "primary metric unavailable",
                               "secondary limit failed", "secondary limit unverified"}
            blockers = set(item.eligibility.blockers) - historical_only
            alternative_caps[item.key] = Fraction() if blockers else item.eligibility.cap
            signed.append(QuotedLeg(item.key, quote_cents(spend), Fraction(count), n, d))
        quotes.append(Quote(name, tuple(signed), req.case_id))

    overlap = set()
    for i, first in enumerate(quotes):
        for second in quotes[i + 1:]:
            if {leg.key for leg in first.legs} & {leg.key for leg in second.legs}:
                if not re.search(r"\boverlaps?\b", text):
                    return None
                overlap.add(frozenset((first.name, second.name)))
    market_match = re.search(rf"\b({MONEY})% [\w -]+?cap in (?:every|each) funded (?:market|scope)\b", text)
    market = Guardrail(req.guardrail.metric, LimitOperator.CEILING, money(market_match[1])) if market_match else None
    return quotes, frozenset(overlap), market, alternative_caps


def allocate_quotes(source, items, req, *, comparison_resolved=True):
    options = []
    unresolved = []
    model = spend_model(items, req.budget, req.booking)
    conflict, rollout, market = frozenset(), None, None
    if req.booking.mode == BookingMode.FIXED_OPTIONS:
        parsed = portfolio_terms(req.question, items, req)
        if parsed is None:
            unresolved.append("signed portfolios could not be bound to eligible placements and projected risk")
        else:
            options, conflict, market, caps = parsed
            quoted_keys = {leg.key for quote in options for leg in quote.legs}
            model = spend_model([item for item in items if item.key in quoted_keys], req.budget, req.booking,
                                standalone_caps=caps)
            rollout = req.guardrail
    elif req.booking.mode == BookingMode.EXCLUSIVE_QUOTE:
        for item in items:
            terms = item.economic_terms
            blockers = item.eligibility.blockers
            detail = {"scope_id": item.key[0], "ad_id": item.key[1], "delivery_ids": list(item.delivery_ids),
                      "source_id": terms.source if terms else None, "blockers": list(blockers)}
            if item.passes is False and item.secondary and item.rate is not None:
                source.record("booking_candidate", result="guardrail failed", **detail)
                continue
            if terms is None or terms.quote is None:
                unresolved.append(f"signed quote unavailable for {item.key[1]} in {item.key[0]}")
                continue
            if blockers or item.count is None or item.spend <= 0 or item.rate is None:
                if item.count is None or item.rate is None or any("unresolved" in blocker or "ambiguous" in blocker
                                                                    for blocker in blockers):
                    unresolved.append(f"booking eligibility unresolved for {item.key[1]} in {item.key[0]}")
                source.record("booking_candidate", result="ineligible", **detail)
                continue
            outcomes = terms.quote * item.count / item.spend
            if req.booking.whole_outcomes:
                outcomes = Fraction(outcomes.__floor__())
            net = terms.unit.net_contribution(outcomes, terms.quote)
            if req.objective == Objective.NET_VALUE and net is None:
                unresolved.append(f"signed contribution basis unavailable for {item.key[1]} in {item.key[0]}")
                continue
            name = "/".join(item.key)
            leg = QuotedLeg(item.key, quote_cents(terms.quote), outcomes, net=net)
            options.append(Quote(name, (leg,), terms.source))
            source.record("booking_candidate", result="quoted", amount_usd=number(terms.quote),
                          projected_qualifying_outcomes=number(outcomes), projected_net_value_usd=number(net),
                          **detail)
    else:
        unresolved.append("whole-outcome terms require an explicit signed booking")
    if not comparison_resolved:
        unresolved.append("rollout comparison prerequisite unresolved")

    chosen, examined = optimize_quotes(model, options, req.objective, exclusive=(req.booking.mode == BookingMode.EXCLUSIVE_QUOTE),
                                       conflicting=conflict, rollout=rollout, market=market)
    legs = defaultdict(list)
    for quote in chosen:
        for leg in quote.legs:
            legs[leg.key].append(leg)
    amounts = {key: sum(leg.cents for leg in lines) for key, lines in legs.items()}
    allocations = []
    for (scope, ad), lines in legs.items():
        row = {"ad_variant_id": ad, "scope": {"scope_id": scope}, "allocation_usd": dollars(amounts[(scope, ad)]),
               "projected_qualifying_outcomes": number(sum(leg.outcomes for leg in lines))}
        if req.objective == Objective.NET_VALUE:
            row["projected_net_value_usd"] = number(sum(leg.net for leg in lines))
        if rollout:
            row["projected_secondary_numerator"] = sum(leg.numerator for leg in lines)
            row["projected_secondary_denominator"] = sum(leg.denominator for leg in lines)
        allocations.append(row)
    remaining = Fraction(model.budget - sum(amounts.values()), 100)
    model.check_serialized(allocations, number(remaining), amounts)
    if chosen and rollout:
        decoded = json.loads(json.dumps(allocations, allow_nan=False), parse_float=Fraction)
        projected_legs = [
            QuotedLeg((row["scope"]["scope_id"], row["ad_variant_id"]), quote_cents(Fraction(row["allocation_usd"])),
                      Fraction(row["projected_qualifying_outcomes"]), row["projected_secondary_numerator"],
                      row["projected_secondary_denominator"]) for row in decoded
        ]
        for leg in projected_legs:
            expected = legs[leg.key]
            if (leg.outcomes, leg.numerator, leg.denominator) != (
                sum(original.outcomes for original in expected), sum(original.numerator for original in expected),
                sum(original.denominator for original in expected)
            ):
                raise ValueError("Serialized projected portfolio counts changed")
        if not risk_passes(projected_legs, rollout):
            raise ValueError("Serialized portfolio uses an infeasible projected secondary rate")
        if market and any(not risk_passes([leg for leg in projected_legs if leg.key[0] == scope], market)
                          for scope in {leg.key[0] for leg in projected_legs}):
            raise ValueError("Serialized portfolio uses an infeasible projected market rate")
    source.record("optimization", method="exact quote enumeration", eligible_rate_count=len(options),
                  amount_count=len(amounts), constraints_verified=True, objective=req.objective,
                  examined=examined, chosen_options=[quote.name for quote in chosen], unresolved=unresolved)
    return allocations, remaining, unresolved
def block_sensitivity(source, items, req, divisible_plan):
    """Find a funding choice that is optimal with or without splitting a stated block."""
    phrase = re.search(r"\bone more \$([\d,]+(?:\.\d{1,2})?) block\b", req.question, re.I)
    amount = exact(phrase[1].replace(",", "")) if phrase else None
    if req.objective != Objective.NET_VALUE or amount != req.budget or not req.budget:
        return False
    model = spend_model(items, req.budget, req.booking)
    options = []
    for item in items:
        if (item.eligibility.blockers or not item.count or item.spend <= 0
                or not item.economic_terms or item.economic_terms.quote is not None):
            continue
        if any(cap.cents < model.budget and item.key in cap.members for cap in model.caps):
            continue
        expected = req.budget * item.count / item.spend
        unit = item.economic_terms.unit
        if unit.media_included:
            return False
        options.append((item.key, unit.net_contribution(expected, req.budget),
                        unit.net_contribution(expected.__floor__(), req.budget)))
    positive_plan = len(divisible_plan) == 1 and exact(divisible_plan[0]["allocation_usd"]) == req.budget
    if positive_plan:
        row, = divisible_plan
        key = row["scope"]["scope_id"], row["ad_variant_id"]
        choice = next((candidate for candidate in options if candidate[0] == key), None)
        stable = bool(choice and all(choice[i] > 0 and all(
            choice[i] > other[i] for other in options if other[0] != key
        ) for i in (1, 2)))
    else:
        stable = not divisible_plan and not any(
            contribution > 0 for option in options for contribution in option[1:]
        )
    source.record("booking_sensitivity", stable=stable, assumption="Projected whole outcomes tested as a separate scenario.",
                  options=[{"scope_id": key[0], "ad_variant_id": key[1], "block_usd": number(req.budget),
                            "net_usd": number(scaled), "net_with_whole_outcomes_usd": number(rounded)}
                           for key, scaled, rounded in options])
    return stable
