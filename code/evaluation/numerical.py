"""Small independent reference checks. No solver or model implementation imports."""

from fractions import Fraction
from itertools import combinations, product


def money_cents(value):
    return Fraction(str(value)) * 100


def feasible(vector, limits):
    return all(sum(vector[index] for index in indices) <= bound for indices, bound in limits)


def enumeration_oracle(maximums, limits, weights):
    """Exhaustive integer oracle for deliberately small cent-denominated examples."""
    scored = {}
    for vector in product(*(range(upper + 1) for upper in maximums)):
        if feasible(vector, limits):
            scored[vector] = sum(cents * weight for cents, weight in zip(vector, weights, strict=True))
    best = max(scored.values())
    return best, {vector for vector, value in scored.items() if value == best}


def solve_intersection(equations, n):
    rows = [list(map(Fraction, row)) for row in equations]
    for column in range(n):
        pivot = next((i for i in range(column, n) if rows[i][column]), None)
        if pivot is None:
            return None
        rows[pivot], rows[column] = rows[column], rows[pivot]
        coefficient = rows[column][column]
        rows[column] = [value / coefficient for value in rows[column]]
        for i in range(n):
            if i != column and (coefficient := rows[i][column]):
                rows[i] = [value - coefficient * base for value, base in zip(rows[i], rows[column], strict=True)]
    return tuple(row[-1] for row in rows)


def vertex_bound(limits, lower, upper, weights):
    n = len(weights)
    equations = [[*(int(i in indices) for i in range(n)), value] for indices, value in limits]
    equations += [[*(int(j == i) for j in range(n)), boundary]
                  for i in range(n) for boundary in {lower[i], upper[i]}]
    top = None
    for selected in combinations(equations, n):
        vector = solve_intersection(selected, n)
        if vector is None or any(not lower[i] <= x <= upper[i] for i, x in enumerate(vector)) or not feasible(vector, limits):
            continue
        score = sum(x * weight for x, weight in zip(vector, weights, strict=True))
        if top is None or score > top[0]:
            top = score, vector
    return top


def independent_exact(limits, maximums, weights):
    """Check integer cents using enumerated intersections as bounds."""
    best_score, best = Fraction(), (0,) * len(weights)
    bounds = [(best, tuple(maximums))]
    while bounds:
        lower, upper = bounds.pop()
        bound = vertex_bound(limits, lower, upper, weights)
        if bound is None or bound[0] <= best_score:
            continue
        score, candidate = bound
        if all(x.denominator == 1 for x in candidate):
            best_score, best = score, tuple(map(int, candidate))
            continue
        i = next(i for i, value in enumerate(candidate) if value.denominator != 1)
        down = int(candidate[i])
        if down >= lower[i]:
            bounds.append((lower, upper[:i] + (down,) + upper[i + 1:]))
        if down + 1 <= upper[i]:
            bounds.append((lower[:i] + (down + 1,) + lower[i + 1:], upper))
    return best


def standard_allocation_score(allowed, facts, budget, shared_ads, shared_cap, objective, *,
                              max_ads=None, max_placements=None, max_scopes=None, use_available_room=False):
    keys = tuple(sorted(allowed))
    maximums = {key: int(money_cents(facts[key]["cap"])) for key in keys}
    cap = int(money_cents(budget))
    efficiency = {key: Fraction(facts[key]["return_per_dollar"]) / 100 for key in keys}

    def cardinality(support):
        return (
            (max_placements is None or len(support) <= max_placements)
            and (max_ads is None or len({ad for _, ad in support}) <= max_ads)
            and (max_scopes is None or len({scope for scope, _ in support}) <= max_scopes)
        )

    binding = not cardinality(keys)

    def rank(amounts):
        total_cents = sum(amounts.values())
        yield_ = sum(Fraction(cents) * efficiency[key] for key, cents in amounts.items())
        if objective == "cost_per_outcome":
            if binding and not use_available_room:
                return (yield_ / total_cents if total_cents else Fraction(), total_cents)
            return (total_cents, yield_)
        return (yield_,)

    def constraints(support):
        limits = [(tuple(range(len(support))), cap)]
        for scope in {key[0] for key in support}:
            first = next(key for key in support if key[0] == scope)
            amount = facts[first]["delivery"]["scope_cap"]
            if amount is not None:
                limits.append((tuple(i for i, key in enumerate(support) if key[0] == scope), int(money_cents(amount))))
        if shared_cap is not None:
            limits.append((tuple(i for i, key in enumerate(support) if key[1] in shared_ads), int(money_cents(shared_cap))))
        return limits

    if binding:
        supports = (group for count in range(1, len(keys) + 1) for group in combinations(keys, count) if cardinality(group))
    else:
        supports = (keys,) if keys else ()
    best, score = {}, rank({})
    for support in supports:
        rates = [efficiency[key] for key in support]
        weights = [value + max(rates) * cap + 1 for value in rates] if objective == "cost_per_outcome" else rates
        trial = independent_exact(constraints(support), tuple(maximums[key] for key in support), weights)
        amounts = {key: x for key, x in zip(support, trial, strict=True) if x}
        if rank(amounts) > score:
            best, score = amounts, rank(amounts)

    def accepts(amounts):
        if set(amounts) - set(keys) or any(x <= 0 or x.denominator != 1 or x > maximums[key] for key, x in amounts.items()):
            return False
        if not cardinality(amounts.keys()):
            return False
        support = tuple(amounts)
        return feasible(tuple(amounts.values()), constraints(support)) and rank(amounts) == score

    return best, accepts
