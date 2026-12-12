"""Exact cent allocation and small quoted portfolio enumeration."""

from dataclasses import dataclass
from fractions import Fraction
from itertools import combinations
import json

from requirements import BookingConstraints, Objective, exact, number


Key = tuple[str, str]  # scope, ad


def capacity_cents(amount: Fraction) -> int:
    return (amount * 100).__floor__()


def quote_cents(amount: Fraction) -> int:
    cents = amount * 100
    if cents.denominator != 1 or cents < 0:
        raise ValueError("A signed spend amount must be a nonnegative whole number of cents")
    return int(cents)


@dataclass(frozen=True)
class SpendCap:
    members: frozenset[Key]
    cents: int
    source: str


@dataclass(frozen=True)
class BudgetModel:
    budget: int
    caps: tuple[SpendCap, ...]
    booking: BookingConstraints

    def violations(self, amounts: dict[Key, int]) -> tuple[str, ...]:
        keys = {key for key, amount in amounts.items() if amount}
        errors = []
        if any(type(amount) is not int or amount < 0 for amount in amounts.values()):
            errors.append("invalid monetary amount")
        if sum(amounts.values()) > self.budget:
            errors.append("budget exceeded")
        if amounts and self.booking.full_budget and sum(amounts.values()) != self.budget:
            errors.append("signed full-budget requirement not met")
        for constraint in self.caps:
            if sum(amounts.get(key, 0) for key in constraint.members) > constraint.cents:
                errors.append(f"cap exceeded ({constraint.source})")
        booking = self.booking
        limits = (("placements", len(keys), booking.placement_limit),
                  ("ads", len({ad for _, ad in keys}), booking.max_ads),
                  ("scopes", len({scope for scope, _ in keys}), booking.max_scopes))
        for name, size, maximum in limits:
            if maximum is not None and size > maximum:
                errors.append(f"too many funded {name}")
        return tuple(errors)

    def check_serialized(self, allocations, unallocated, expected):
        decoded = json.loads(json.dumps([allocations, unallocated], allow_nan=False),
                             parse_float=Fraction)
        entries, remainder = decoded
        amounts = {}
        for entry in entries:
            key = (entry["scope"]["scope_id"], entry["ad_variant_id"])
            amount = quote_cents(exact(entry["allocation_usd"]))
            if key in amounts or not amount:
                raise ValueError("Duplicate or zero allocation in serialized plan")
            amounts[key] = amount
        if amounts != expected or quote_cents(exact(remainder)) + sum(amounts.values()) != self.budget:
            raise ValueError("Serialized amounts differ from the exact plan")
        violations = self.violations(amounts)
        if violations:
            raise ValueError(", ".join(violations))


@dataclass(frozen=True)
class Rate:
    outcomes_per_usd: Fraction
    contribution_per_outcome: Fraction | None
    media_included: bool = False

    @property
    def net_per_usd(self):
        if self.contribution_per_outcome is None:
            return None
        return self.outcomes_per_usd * self.contribution_per_outcome - (0 if self.media_included else 1)


def allowed_support(keys, booking):
    return (
        (booking.placement_limit is None or len(keys) <= booking.placement_limit)
        and (booking.max_ads is None or len({ad for _, ad in keys}) <= booking.max_ads)
        and (booking.max_scopes is None or len({scope for scope, _ in keys}) <= booking.max_scopes)
    )


def feasible_supports(keys, booking):
    if allowed_support(keys, booking):
        yield keys
        return
    # Enumerate allowed active sets. Each relaxed subproblem can also use a subset.
    for size in range(min(len(keys), booking.placement_limit or len(keys)), 0, -1):
        for support in combinations(keys, size):
            if allowed_support(support, booking):
                yield support


def simplex(matrix, limits, weights):
    """Primal simplex with slack basis and Bland's rule, all in rationals."""
    n, m = len(weights), len(limits)
    rows = [
        [*map(Fraction, row), *(Fraction(i == j) for j in range(m)), Fraction(limit)]
        for i, (row, limit) in enumerate(zip(matrix, limits, strict=True))
    ]
    rows.append([-weight for weight in weights] + [Fraction()] * (m + 1))
    basis = list(range(n, n + m))
    while (enter := next((j for j, value in enumerate(rows[-1][:-1]) if value < 0), None)) is not None:
        options = [(row[-1] / row[enter], basis[i], i) for i, row in enumerate(rows[:-1]) if row[enter] > 0]
        if not options:
            raise ValueError("Unbounded placement model")
        _, _, leave = min(options)
        pivot = rows[leave]
        pivot = [value / pivot[enter] for value in pivot]
        rows[leave] = pivot
        basis[leave] = enter
        for i, row in enumerate(rows):
            if i != leave and (factor := row[enter]):
                rows[i] = [value - factor * coefficient for value, coefficient in zip(row, pivot, strict=True)]
    amounts = [Fraction()] * n
    for i, column in enumerate(basis):
        if column < n:
            amounts[column] = rows[i][-1]
    return amounts, rows[-1][-1]


def integer_optimum(sets, weights, budget):
    """Branch on fractional cents using an exact LP bound."""
    n = len(weights)
    zero = (0,) * n
    matrix = [[int(i in group) for i in range(n)] for group, _ in sets]
    stack = [(zero, (budget,) * n)]
    best, best_value = zero, Fraction()
    while stack:
        lower, upper = stack.pop()
        if any(x > y for x, y in zip(lower, upper, strict=True)):
            continue
        residual = [cap - sum(lower[i] for i in group) for group, cap in sets]
        if any(cap < 0 for cap in residual):
            continue
        extra = [[int(i == j) for j in range(n)] for i in range(n)]
        limits = [*residual, *(y - x for x, y in zip(lower, upper, strict=True))]
        values, bound = simplex(matrix + extra, limits, weights)
        bound += sum(weight * lo for weight, lo in zip(weights, lower, strict=True))
        if bound <= best_value:
            continue
        values = [value + lo for value, lo in zip(values, lower, strict=True)]
        branch = next((i for i, value in enumerate(values) if value.denominator != 1), None)
        if branch is None:
            best, best_value = tuple(map(int, values)), bound
            continue
        down = values[branch].__floor__()
        below = upper[:branch] + (down,) + upper[branch + 1:]
        above = lower[:branch] + (down + 1,) + lower[branch + 1:]
        stack.extend(((above, upper), (lower, below)))
    return best, best_value


def laminar(sets):
    groups = [group for group, _ in sets]
    return all(not (left & right) or left <= right or right <= left for left, right in combinations(groups, 2))


def optimize_divisible(model, rates, objective):
    """Use the laminar greedy rule or exact integer optimization for interacting caps."""
    rates = {key: rate for key, rate in rates.items() if rate.outcomes_per_usd > 0
             and (objective != Objective.NET_VALUE or (rate.net_per_usd is not None and rate.net_per_usd > 0))}
    # Cost plans preserve the existing supported-spend convention. At each spend
    # level, maximizing outcomes minimizes cost per outcome.
    rate_weights = {
        key: (rate.net_per_usd if objective == Objective.NET_VALUE else rate.outcomes_per_usd) / 100
        for key, rate in rates.items()
    }
    spend_weight = max(rate_weights.values(), default=Fraction()) * model.budget + 1 if objective == Objective.COST_PER_OUTCOME else 0
    weights = {key: weight + spend_weight for key, weight in rate_weights.items()}
    keys = tuple(sorted(weights, key=lambda key: (-weights[key], key)))
    best, best_rank, method = {}, (Fraction(), Fraction()), "laminar greedy"
    binding_cardinality = not allowed_support(keys, model.booking)
    for support in feasible_supports(keys, model.booking):
        if not support:
            continue
        positions = {key: i for i, key in enumerate(support)}
        sets = [(set(range(len(support))), model.budget)]
        sets.extend(({positions[key] for key in cap.members if key in positions}, cap.cents) for cap in model.caps)
        sets = [(group, cap) for group, cap in sets if group]
        vector = [weights[key] for key in support]
        if laminar(sets):
            left = [cap for _, cap in sets]
            amounts = []
            for i in range(len(support)):
                active = [j for j, (group, _) in enumerate(sets) if i in group]
                amount = min(left[j] for j in active)
                amounts.append(amount)
                for j in active:
                    left[j] -= amount
            value = sum(amount * weight for amount, weight in zip(amounts, vector, strict=True))
        else:
            amounts, value = integer_optimum(sets, vector, model.budget)
            method = "exact integer LP branch and bound"
        spent = sum(amounts)
        if (objective == Objective.COST_PER_OUTCOME and binding_cardinality
                and not model.booking.use_available_room and spent):
            # A choice of one capped booking or creative is judged on unit cost.
            # Within that choice, use the available capacity.
            yield_ = sum(amount * rate_weights[key] for key, amount in zip(support, amounts, strict=True))
            rank = (yield_ / spent, spent)
        else:
            rank = (value, spent)
        if rank > best_rank:
            best_rank = rank
            best = {key: amount for key, amount in zip(support, amounts, strict=True) if amount}
    if binding_cardinality:
        method += " with active-set enumeration"
    return best, method


@dataclass(frozen=True)
class QuotedLeg:
    key: Key
    cents: int
    outcomes: Fraction
    numerator: int | None = None
    denominator: int | None = None
    net: Fraction | None = None


@dataclass(frozen=True)
class Quote:
    name: str
    legs: tuple[QuotedLeg, ...]
    source: str


def optimize_quotes(model, quotes, objective, *, exclusive=False, conflicting=frozenset(), rollout=None,
                    market=None):
    if len({quote.name for quote in quotes}) != len(quotes) or any(not quote.legs for quote in quotes):
        raise ValueError("Invalid or duplicate signed booking option")
    best, best_rank = (), None
    examined = 0
    max_choices = min(1, len(quotes)) if exclusive else len(quotes)
    for size in range(1, max_choices + 1):
        for combination in combinations(quotes, size):
            examined += 1
            if any(frozenset((a.name, b.name)) in conflicting for a, b in combinations(combination, 2)):
                continue
            legs = [leg for quote in combination for leg in quote.legs]
            amounts = {}
            for leg in legs:
                amounts[leg.key] = amounts.get(leg.key, 0) + leg.cents
            spend = sum(amounts.values())
            if model.violations(amounts) or (model.booking.full_budget and spend != model.budget):
                continue
            if rollout and not risk_passes(legs, rollout):
                continue
            if market and any(not risk_passes([leg for leg in legs if leg.key[0] == scope], market)
                              for scope in {leg.key[0] for leg in legs}):
                continue
            outcomes = sum(leg.outcomes for leg in legs)
            if objective == Objective.NET_VALUE:
                if any(leg.net is None for leg in legs):
                    continue
                net = sum(leg.net for leg in legs)
                if net <= 0:
                    continue
                rank = (net,)
            elif outcomes > 0:
                rank = (outcomes,) if objective == Objective.MAX_OUTCOMES else (outcomes / spend,)
            else:
                continue
            if best_rank is None or rank > best_rank:
                best, best_rank = combination, rank
    return best, examined


def risk_passes(legs, guard):
    if not legs or any(leg.numerator is None or not leg.denominator or leg.numerator < 0
                       or leg.numerator > leg.denominator for leg in legs):
        return False
    rate = Fraction(sum(leg.numerator for leg in legs) * 100, sum(leg.denominator for leg in legs))
    return guard.check(rate) is True


def dollars(cents):
    return number(Fraction(cents, 100))
