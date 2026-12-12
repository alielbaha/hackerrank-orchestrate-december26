"""Evaluate cutoff-visible test terms separately from the rollout ledger."""

from calendar import month_name
from dataclasses import dataclass
from datetime import date, timedelta
from fractions import Fraction
import re

from economics import MONEY, money
from requirements import COUNT, Obligation, ObligationImpact, Resolution, count_word, number


MONTH = "|".join(month_name[1:])
DATE = rf"(?:\d{{4}}-\d{{2}}-\d{{2}}|(?:{MONTH}) \d{{1,2}})"
PRICE_CUE = re.compile(rf"\$({MONEY}) (?:of media |of spend )?(?:per|for each) arm")
TEST_PRICE = "experiment costs, timing or enrollment"


def parse_date(text, cutoff):
    if "-" in text:
        return date.fromisoformat(text)
    month, day = text.title().split()
    anchor = date.fromisoformat(cutoff)
    result = date(anchor.year, list(month_name).index(month), int(day))
    return result.replace(year=anchor.year + 1) if (anchor - result).days > 180 else result


@dataclass(frozen=True)
class Slot:
    name: str
    cost: Fraction
    fee: Fraction
    media_per_arm: Fraction | None = None
    required: int | None = None
    available: int | None = None
    daily: int | None = None
    start: date | None = None
    review_days: int | None = None

    def evaluate(self, budget, deadline):
        result = {"slot": self.name, "estimated_cost_usd": number(self.cost), "setup_fee_usd": number(self.fee),
                  "available_for_test_usd": number(budget), "fits_budget": self.cost <= budget}
        if self.media_per_arm is not None:
            result["media_per_arm_usd"] = number(self.media_per_arm)
        if self.required is not None:
            days = -(-self.required // self.daily)
            finish = self.start + timedelta(days=days + self.review_days)
            result.update(enrollment_per_arm=self.required, available_per_arm=self.available,
                          daily_enrollment_per_arm=self.daily, fits_enrollment=self.required <= self.available,
                          start_date=self.start.isoformat(), delivery_days=days, review_days=self.review_days,
                          estimated_result_date=finish.isoformat())
        if deadline:
            result.update(result_deadline=deadline.isoformat(),
                          fits_deadline=None if self.required is None else finish <= deadline)
        return result


def parse_slots(text, cutoff):
    """Recognize explicit two-arm charges and, when present, complete enrollment terms."""
    start = re.search(rf"\b(?:slot is|start|clearance[^.]*?begins) ({DATE})\b", text, re.I)
    lag = re.search(rf"\ballow ({COUNT}) (?:more )?days? after delivery\b", text)
    timing = (parse_date(start[1], cutoff), count_word(lag[1])) if start and lag else None
    if timing and timing[0] < date.fromisoformat(cutoff):
        return ()
    if "slots are mutually exclusive" in text:
        result = []
        for match in re.finditer(rf"\b([\w-]+) costs \$({MONEY}) total, needs (\d+) [^.]+", text):
            availability = re.search(r"\b(\d+) (?:available|approved unique users) per arm\b", match[0])
            daily = re.search(r"\b(\d+) per arm per day\b", match[0])
            if not (timing and availability and daily and int(daily[1]) > 0 and int(match[3]) > 0):
                return ()
            result.append(Slot(match[1], money(match[2]), Fraction(), required=int(match[3]),
                               available=int(availability[1]), daily=int(daily[1]),
                               start=timing[0], review_days=timing[1]))
        return tuple(result) if len(result) >= 2 and len({slot.name for slot in result}) == len(result) else ()
    price = PRICE_CUE.search(text)
    if not price:
        return ()
    setup = re.search(rf"\b(?:one-time )?\$({MONEY}) setup fee\b|\bsetup is \$({MONEY}) once\b", text)
    fee = money(setup[1] or setup[2]) if setup else Fraction()
    if not setup and re.search(r"\b(?:setup fee|setup charge|setup is)\b", text) and "no setup charge" not in text:
        return ()
    media = money(price[1])
    if timing:
        sample = re.search(r"\b(?:each arm must book|slot takes) (\d+) [^.]+", text)
        available = re.search(r"\b(\d+) available per arm\b", text)
        daily = re.search(r"\b(\d+) (?:assigned per arm per day|per arm each day)\b", text)
        if not (sample and available and daily and int(daily[1]) > 0 and int(sample[1]) > 0):
            return ()
        return (Slot("quoted test", media * 2 + fee, fee, media, int(sample[1]), int(available[1]), int(daily[1]),
                     timing[0], timing[1]),)
    if start or lag or "distinct eligible recipients" in text:
        return ()
    return (Slot("minimum priced test", media * 2 + fee, fee, media),)


def signed_test_records(items):
    return {item.limit["limit_id"]: item for item in items if item.limit and re.search(
        r"\b(?:experiment readout setup|slot takes \d+ unique eligible|both slots attach)\b",
        item.limit["reason"] or "", re.I
    )}


def test_feasibility(source, req, items, remaining, provisional):
    question = req.question.casefold()
    signed = signed_test_records(items)
    if not (signed or PRICE_CUE.search(question) or re.search(
        r"\b(?:signed (?:placement )?quote to price|price the .{0,40}experiment|signed test inventory|"
        r"approved slot quotes|signed timeline|use the current signed quote)\b", question
    )):
        return None, None
    end = re.search(rf"\b(?:by|result deadline (?:is )?|review is on|deadline of) (?:the )?({DATE})\b",
                    question, re.I)
    if not end:
        end = re.search(rf"\b(?:the )?({DATE}) (?:result deadline|readout)\b", question, re.I)
    deadline = parse_date(end[1], req.cutoff) if end else None
    raw = {key: item.limit["reason"].casefold() for key, item in signed.items()}
    if not raw:
        raw = {req.case_id: question}
    sources = tuple(sorted(raw))
    alternatives = {parse_slots(terms, req.cutoff) for terms in raw.values()}
    if len(alternatives) != 1 or not (slots := next(iter(alternatives))):
        return Obligation(TEST_PRICE, ObligationImpact.CALCULATION, sources=sources,
                          detail="Applicable terms are incomplete or conflict.", status=Resolution.UNAVAILABLE), None
    for key, terms in raw.items():
        if key != req.case_id:
            source.cite(key, terms)
    if provisional:
        available = None
    else:
        available = remaining
    outcomes = [slot.evaluate(available if available is not None else remaining, deadline) for slot in slots]
    for result in outcomes:
        if available is None:
            result.update(available_for_test_usd=None, fits_budget=None)
    feasible = [result for result in outcomes if result["fits_budget"] and result.get("fits_enrollment", True)
                and result.get("fits_deadline", True) is True]
    choice = max(feasible, key=lambda row: (row.get("enrollment_per_arm", 0), -row["estimated_cost_usd"]),
                 default=None)
    open_timing = bool(deadline and any(row["fits_deadline"] is None for row in outcomes))
    status = (Resolution.UNAVAILABLE if provisional or open_timing else
              Resolution.VERIFIED if choice else Resolution.FAILED)
    result = {"options": outcomes, "selected_slot": choice["slot"] if choice else None, "source_ids": list(sources)}
    source.record("experiment_feasibility", result=result, status=status)
    return Obligation(TEST_PRICE, ObligationImpact.CALCULATION, sources=sources,
                      detail="Both arms priced against the balance after rollout.", status=status), result


def experiment_design(req, experiment, items, allocations):
    quoted = signed_test_records(items)
    funded = {(row["scope"]["scope_id"], row["ad_variant_id"]) for row in allocations}
    baseline = next(iter(quoted.values()), None)
    if baseline is None:
        market = re.search(r"\btest slot in ([^.]+)", req.question, re.I)
        baseline = next((item for item in items if item.key in funded
                         and (not market or item.scope["region"].casefold() == market[1].casefold())), None)
    readout = experiment["options"]
    selected = next((option for option in readout if option["slot"] == experiment["selected_slot"]), readout[0])
    design = {
        "status": "proposed", "comparison_id": None, "case_id": req.case_id,
        "arms": [f"{baseline.key[1]} as delivered" if baseline else "Current approved creative",
                 "Same creative with the requested cue change"],
        "varied": ["requested creative cue"],
        "held_fixed": ["eligible audience", "placement", "offer", "destination", "CTA", "spend per arm",
                       "outcome and secondary review windows"],
        "assignment": "Assign eligible people randomly and concurrently to mutually exclusive arms.",
        "decision_rule": f"Use the edit only if both arms settle, it improves {req.objective.replace('_', ' ')} for "
                         f"{req.outcome.display_name}, and {req.guardrail.display_name} are "
                         f"{req.guardrail.operator} {number(req.guardrail.limit)}%.",
        **selected, "slot_options": readout, "selected_slot": experiment["selected_slot"],
    }
    cues = (
        r"\b(model[- ]check opening|first line aimed at platform engineering leads|opening-copy|"
        r"poster instructions earlier|earlier prompt to find a participating poster|"
        r"size cue earlier|larger product crop|concrete cost-ownership example|clearer booking cue|"
        r"leading with compatibility|workspace prompt|eligible dresser model check)\b",
        r"\b(qualify [^.]+ earlier)\b",
    )
    for pattern in cues:
        if cue := re.search(pattern, req.question, re.I):
            design["varied"] = [cue[1]]
            break
    if baseline:
        design["scope"] = {"scope_id": baseline.key[0]}
        if selected.get("slot") in ("standard", "accelerated"):
            design["held_fixed"].append("general PDF")
    if not experiment["selected_slot"]:
        design["decision_rule"] = "Defer while a required budget, enrollment or result-date condition is unmet. " + design[
            "decision_rule"]
    return design
