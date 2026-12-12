"""Read confirmed counts and calculate same-cohort metrics exactly."""

from dataclasses import dataclass
from fractions import Fraction

from requirements import EconomicTerms, Objective, number


def report_status(row, *fields):
    if row is None:
        return "unavailable"
    if "partial_window" in row.keys() and row["partial_window"]:
        return "partial_window"
    if row["settles_on"] is not None:
        return "pending"
    return "confirmed" if all(row[field] is not None for field in fields) else "unavailable"


def percentage(numerator, denominator) -> Fraction | None:
    if numerator is None or denominator is None or denominator <= 0 or numerator < 0 or numerator > denominator:
        return None
    return Fraction(100 * numerator, denominator)


def cost_per_outcome(spend: Fraction, count: int | None) -> Fraction | None:
    return spend / count if count else None


@dataclass(frozen=True)
class MetricReading:
    value: Fraction | None
    unit: str
    status: str

    def as_json(self, name):
        return {"name": name, "unit": self.unit, "value": number(self.value), "status": self.status}


def primary_metric(objective: Objective, spend: Fraction, outcome, terms: EconomicTerms) -> MetricReading:
    status = report_status(outcome, "count")
    count = outcome["count"] if status == "confirmed" else None
    unit = "count" if objective == Objective.MAX_OUTCOMES else "USD"
    value = None
    if count is not None:
        if objective == Objective.COST_PER_OUTCOME:
            value = cost_per_outcome(spend, count)
        elif objective == Objective.MAX_OUTCOMES:
            value = Fraction(count)
        elif objective == Objective.NET_VALUE:
            value = terms.net_contribution(count, spend)
    return MetricReading(value, unit, "unavailable" if status == "confirmed" and value is None else status)


def secondary_metric(report) -> MetricReading:
    status = report_status(report, "numerator", "denominator")
    rate = percentage(report["numerator"], report["denominator"]) if status == "confirmed" else None
    return MetricReading(rate, "percent", "unavailable" if status == "confirmed" and rate is None else status)
