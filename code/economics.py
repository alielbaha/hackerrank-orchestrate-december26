"""Evaluation of mutually exclusive, individually quoted bookings."""

from dataclasses import dataclass
from fractions import Fraction
import re

from metrics import percentage
from requirements import BookingConstraints, BookingMode, DatedEconomicTerms, EconomicTerms, Guardrail, ValueBasis, exact, number


MONEY = r"[\d,]+(?:\.\d{1,2})?"


def money(text):
    return exact(text.replace(",", ""))


def includes_media(text):
    return bool(re.search(r"\b(?:already (?:net of|includes?|reflects?)|unit (?:value|contribution) is net of) "
                          r"(?:all )?media(?: spend| costs?)\b", text))


@dataclass(frozen=True)
class ResolvedTerms:
    unit: EconomicTerms
    source: str
    scope: str | None = None
    quote: Fraction | None = None
    capacity_included: bool = False


def account_value_terms(requirements):
    """Extract named, dated unit terms with an explicit incentive basis."""
    question = requirements.question.lower()
    dated = re.search(
        r"\b(?:signed )?contribution terms published(?: on (\d{4}-\d{2}-\d{2}))?"
        r" and effective on (\d{4}-\d{2}-\d{2}) (?:are|were) ([^.]+(?:\.\d+[^.]*)*)",
        question,
    )
    if not dated:
        return ()
    gross = bool(re.search(r"\bbefore (?:the )?(?:per[- ]\w+ )?incentive", question))
    net = bool(re.search(r"\balready (?:reflect|include|account for)\b[^.]*\b(?:credits|incentives)\b", question))
    if gross == net or (gross and requirements.economics.incentive_per_outcome_usd is None):
        return ()
    entries = re.findall(rf"\$({MONEY})(?: per qualifying \w+)? for (ad_\d+)\b", dated[3])
    return tuple(DatedEconomicTerms(
        ad, EconomicTerms(money(value), requirements.economics.incentive_per_outcome_usd,
                          ValueBasis.NET_OF_INCENTIVE if net else ValueBasis.GROSS, includes_media(question)),
        dated[1] or dated[2], dated[2], requirements.case_id,
    ) for value, ad in entries)


def current_terms(requirements, scope_id, ad_id, limit, account=None):
    """Join only applicable signed terms. An ambiguous override never inherits a default."""
    reason = limit["reason"].lower() if limit and limit["reason"] else ""
    signed_price = re.search(rf"\bsigned (?:account finance terms for this full \$({MONEY}) booking"
                             rf"|indivisible booking[^:]*:\s*\$({MONEY}) total)\b", reason)
    if signed_price:
        price = money(signed_price[1] or signed_price[2])
        contribution = re.search(rf"\bcontribution is \$({MONEY}) per qualifying \w+\b", reason)
        signed_before = bool(re.search(r"\bbefore (?:the )?(?:per[- ]\w+ )?incentives?\b", reason))
        signed_net = bool(re.search(r"\b(?:already net of incentives?|after (?:the )?(?:per[- ]\w+ )?incentives?)\b", reason))
        unit = EconomicTerms(None)
        if contribution and signed_before != signed_net and (
            signed_net or requirements.economics.incentive_per_outcome_usd is not None
        ):
            unit = EconomicTerms(money(contribution[1]), requirements.economics.incentive_per_outcome_usd,
                                 ValueBasis.NET_OF_INCENTIVE if signed_net else ValueBasis.GROSS, includes_media(reason))
        return ResolvedTerms(unit, limit["limit_id"], scope_id, price, "capacity is already included" in reason)

    imported = account_value_terms(requirements) if account is None else account
    supplied = [entry for entry in (*imported, *requirements.economic_overrides)
                if entry.scope_id in (None, scope_id) and entry.ad_id == ad_id]
    live = [entry for entry in supplied if max(entry.reported_on, entry.effective_on) <= requirements.cutoff]
    if live:
        version = max((x.scope_id is not None, x.effective_on, x.reported_on) for x in live)
        latest = [x for x in live if (x.scope_id is not None, x.effective_on, x.reported_on) == version]
        if len({entry.terms for entry in latest}) == 1:
            chosen = min(latest, key=lambda entry: entry.source_id)
            return ResolvedTerms(chosen.terms, chosen.source_id, chosen.scope_id)
        return None
    if supplied or (requirements.economics.unit_value_usd is None):
        return None
    return ResolvedTerms(requirements.economics, requirements.case_id)


@dataclass(frozen=True)
class BookingQuote:
    id: str
    amount: Fraction
    historical_spend: Fraction
    historical_outcomes: int
    secondary_numerator: int | None
    secondary_denominator: int | None
    terms: EconomicTerms


def booking(budget: Fraction, constraints: BookingConstraints, guardrail: Guardrail,
            options: tuple[BookingQuote, ...], record):
    if constraints.mode != BookingMode.EXCLUSIVE_QUOTE:
        raise ValueError("Quoted alternatives require an exclusive booking constraint")
    forecasts = []
    pick = None
    best_net = Fraction()
    for option in options:
        if option.historical_spend <= 0 or option.amount <= 0 or option.historical_outcomes < 0:
            raise ValueError(f"Invalid booking inputs for {option.id}")
        projected = option.amount * option.historical_outcomes / option.historical_spend
        if constraints.whole_outcomes:
            projected = Fraction(projected.numerator // projected.denominator)
        net = option.terms.net_contribution(projected, option.amount)
        rate = percentage(option.secondary_numerator, option.secondary_denominator)
        passes = guardrail.check(rate)
        fits = option.amount == budget if constraints.full_budget else option.amount <= budget
        eligible = fits and passes is True and net is not None
        key = "projected_whole_outcomes" if constraints.whole_outcomes else "projected_outcomes"
        forecast = {
            "id": option.id, "quote_usd": number(option.amount), key: number(projected),
            "net_value_usd": number(net), "secondary_pct": number(rate), "meets_limit": passes, "eligible": eligible,
        }
        forecasts.append(forecast)
        record("booking_option", inputs={
            "id": option.id, "quote_usd": number(option.amount), "historical_spend_usd": number(option.historical_spend),
            "historical_outcomes": option.historical_outcomes, "secondary_numerator": option.secondary_numerator,
            "secondary_denominator": option.secondary_denominator, "unit_value_usd": number(option.terms.unit_value_usd),
            "incentive_per_outcome_usd": number(option.terms.incentive_per_outcome_usd), "basis": option.terms.basis,
        }, forecast=forecast)
        if eligible and net > 0 and (net > best_net or (net == best_net and option.id < pick.id)):
            pick, best_net = option, net
    result = {"booking": pick.id if pick else None, "unallocated_usd": number(budget - pick.amount if pick else budget),
              "options": forecasts}
    record("booking_decision", **result)
    return result
