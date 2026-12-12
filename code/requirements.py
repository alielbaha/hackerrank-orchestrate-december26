"""Typed decision requirements and the adapter for released request rows."""

from dataclasses import dataclass
from enum import StrEnum
from fractions import Fraction
import re


def exact(value) -> Fraction:
    return Fraction(str(value))


def number(value: Fraction | None) -> int | float | None:
    if value is None:
        return None
    return int(value) if value.denominator == 1 else float(round(value, 10))


class Objective(StrEnum):
    COST_PER_OUTCOME = "cost_per_outcome"
    MAX_OUTCOMES = "max_confirmed_outcomes"
    NET_VALUE = "net_value"


class ReportStage(StrEnum):
    OUTCOME = "outcome"
    FUNNEL = "funnel"


class ReportSource(StrEnum):
    SIGNED = "signed"
    OPERATIONAL = "operational"
    MEASUREMENT = "measurement"


def report_source(definition: str) -> ReportSource:
    text = definition.casefold()
    if re.search(r"\b(?:operational (?:dashboard|export)|dashboard export|provisional export)\b", text):
        return ReportSource.OPERATIONAL
    if re.search(r"\bsigned\b", text) and not re.search(r"\b(?:not|never) signed\b|\bunsigned\b", text):
        return ReportSource.SIGNED
    return ReportSource.MEASUREMENT


def count_word(text: str) -> int:
    words = ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten")
    return int(text) if text.isdecimal() else words.index(text)


COUNT = r"(?:\d+|zero|one|two|three|four|five|six|seven|eight|nine|ten)"


def explicitly_partial(definition: str) -> bool:
    return bool(re.search(r"\b(?:partial (?:audit|window|coverage)|only the first \w+ hours|partially adjudicated)\b",
                          definition.casefold()))


def declared_window_hours(definition: str) -> int | None:
    text = definition.casefold()
    partial = re.search(rf"\b({COUNT}) (?:complete|full) days? and (?:only )?the first ({COUNT}) hours?\b", text)
    if partial:
        return 24 * count_word(partial[1]) + count_word(partial[2])
    window = re.search(rf"\b({COUNT})[- ](day|hour)s?\b", text)
    if window is None:
        return None
    return count_word(window[1]) * (24 if window[2] == "day" else 1)


class LimitOperator(StrEnum):
    CEILING = "<="
    FLOOR = ">="


class BookingMode(StrEnum):
    DIVISIBLE = "divisible"
    SINGLE_PLACEMENT = "single_placement"
    EXCLUSIVE_QUOTE = "exclusive_quote"
    FIXED_OPTIONS = "fixed_options"


class ValueBasis(StrEnum):
    GROSS = "gross"
    NET_OF_INCENTIVE = "net_of_incentive"


class ScopeDimension(StrEnum):
    COUNTRY = "country"
    REGION = "region"
    AUDIENCE = "audience"
    PLATFORM = "platform"
    CHANNEL = "channel"
    DEVICE = "device"
    OS = "os"
    LANGUAGE = "language"
    AGE_BAND = "age_band"


class CreativeFactor(StrEnum):
    CUP_COUNT = "cup_count"
    FEATURED_FLAVOR = "featured_flavor"
    IN_IMAGE_COPY = "in_image_copy"
    IMAGE_LAYOUT = "image_layout"
    CAPTION = "caption"
    CTA_LABEL = "cta_label"

    @property
    def label(self):
        return "CTA label" if self is CreativeFactor.CTA_LABEL else self.value.replace("_", " ")


@dataclass(frozen=True)
class ReportDefinition:
    event: str | None
    stage: ReportStage = ReportStage.OUTCOME
    event_pattern: str | None = None
    definition_includes: tuple[str, ...] = ()
    definition_excludes: tuple[str, ...] = ()
    label: str | None = None
    source: ReportSource | None = None
    window_hours: int | None = None

    def matches(self, row) -> bool:
        definition = (row["measurement_definition"] or "").casefold()
        return (
            row["stage"] == self.stage
            and (self.event is None or row["event"] == self.event)
            and (self.event_pattern is None or re.fullmatch(self.event_pattern, row["event"]) is not None)
            and all(term.casefold() in definition for term in self.definition_includes)
            and all(term.casefold() not in definition for term in self.definition_excludes)
            and (self.source is None or report_source(definition) == self.source)
            and (self.window_hours is None or declared_window_hours(definition) == self.window_hours)
        )

    @property
    def display_name(self) -> str:
        return self.label or (self.event or self.stage).replace("_", " ")


@dataclass(frozen=True)
class Guardrail:
    metric: str
    operator: LimitOperator
    limit: Fraction
    window_days: int | None = None

    def check(self, rate: Fraction | None) -> bool | None:
        if rate is None:
            return None
        if self.operator == LimitOperator.CEILING:
            return rate <= self.limit
        if self.operator == LimitOperator.FLOOR:
            return rate >= self.limit
        raise ValueError(f"Unsupported secondary operator {self.operator}")

    @property
    def display_name(self):
        name = self.metric.removesuffix("_rate")
        return name.replace("_", " ") + ("s" if name.endswith(("_cancellation", "_failure")) else "")


@dataclass(frozen=True)
class EconomicTerms:
    unit_value_usd: Fraction | None
    incentive_per_outcome_usd: Fraction | None = None
    basis: ValueBasis = ValueBasis.GROSS
    media_included: bool = False

    @property
    def contribution_per_outcome(self) -> Fraction | None:
        if self.unit_value_usd is None or self.basis == ValueBasis.NET_OF_INCENTIVE:
            return self.unit_value_usd
        return self.unit_value_usd - (self.incentive_per_outcome_usd or Fraction())

    def net_contribution(self, count, media_spend) -> Fraction | None:
        value = self.contribution_per_outcome
        if value is None:
            return None
        return count * value - (0 if self.media_included else media_spend)


@dataclass(frozen=True)
class DatedEconomicTerms:
    ad_id: str
    terms: EconomicTerms
    reported_on: str
    effective_on: str
    source_id: str
    scope_id: str | None = None


@dataclass(frozen=True)
class BookingConstraints:
    mode: BookingMode = BookingMode.DIVISIBLE
    full_budget: bool = False
    whole_outcomes: bool = False
    max_ads: int | None = None
    max_placements: int | None = None
    max_scopes: int | None = None
    use_available_room: bool = False

    @property
    def placement_limit(self):
        if self.mode == BookingMode.SINGLE_PLACEMENT:
            return min(1, self.max_placements) if self.max_placements is not None else 1
        return self.max_placements

    @property
    def requires_discrete_terms(self):
        return self.mode in (BookingMode.EXCLUSIVE_QUOTE, BookingMode.FIXED_OPTIONS) or self.full_budget or self.whole_outcomes


@dataclass(frozen=True)
class ScopeMatch:
    dimension: ScopeDimension
    values: tuple[str, ...]


@dataclass(frozen=True)
class ScopeRequirements:
    matches: tuple[ScopeMatch, ...] = ()
    named_dimension: ScopeDimension | None = None

    def accepts(self, scope, question: str) -> bool:
        for match in self.matches:
            if (scope[match.dimension] or "").casefold() not in {value.casefold() for value in match.values}:
                return False
        if self.named_dimension is None:
            return True
        name = scope[self.named_dimension]
        if name and re.search(rf"\b{re.escape(name.casefold())}\b", question.casefold()):
            return True
        if self.named_dimension == ScopeDimension.REGION and name and scope["country"]:
            country = r"\.?".join(re.escape(char) for char in scope["country"])
            return bool(re.search(rf"\b{country}\b", question))
        return False


@dataclass(frozen=True)
class FunnelContrast:
    report: ReportDefinition
    total_key: str
    cost_key: str
    unit_label: str


@dataclass(frozen=True)
class PooledPerformance:
    distinct_by: ScopeDimension
    funnel: FunnelContrast | None = None
    restrict_rollout: bool = True


@dataclass(frozen=True)
class MatchedComparison:
    factor: CreativeFactor | None = None
    restrict_rollout: bool = False
    comparison_id: str | None = None
    alternative_value: str | int | None = None


Analysis = PooledPerformance | MatchedComparison


@dataclass(frozen=True)
class PartialAudit:
    denominator: int
    adjudicated: int
    events: int
    max_events_per_unresolved: int
    require_worst_case: bool
    ad_id: str | None = None
    copy_language: str | None = None

    def __post_init__(self):
        if not (0 <= self.events <= self.adjudicated <= self.denominator and self.denominator > 0
                and self.max_events_per_unresolved >= 0):
            raise ValueError("Invalid fixed-cohort audit counts")

    @property
    def maximum_events(self) -> int:
        return self.events + (self.denominator - self.adjudicated) * self.max_events_per_unresolved


@dataclass(frozen=True)
class SharedSpendLimit:
    ad_ids: tuple[str, ...]
    amount: Fraction
    reported_on: str
    effective_on: str
    source_id: str
    scope_ids: tuple[str, ...] = ()

    def applies(self, scope_id, ad_id):
        return ad_id in self.ad_ids and (not self.scope_ids or scope_id in self.scope_ids)


@dataclass(frozen=True)
class CapacityConversion:
    scope_id: str
    ad_id: str
    units_per_usd: Fraction
    reported_on: str
    source_id: str


@dataclass(frozen=True)
class EligibilityGate:
    name: str
    passed: bool | None
    source_id: str
    reported_on: str
    ad_id: str | None = None
    scope_id: str | None = None

    def applies(self, scope_id, ad_id):
        return self.ad_id in (None, ad_id) and self.scope_id in (None, scope_id)


@dataclass(frozen=True)
class CohortCertificate:
    """Cutoff-visible evidence that distinct deliveries may be summed."""

    delivery_ids: tuple[str, ...]
    source_id: str
    reported_on: str
    independent: bool
    deduplicated: bool


@dataclass(frozen=True)
class ProvenPlacement:
    scope_id: str
    ad_id: str
    reported_on: str
    source_id: str


class ObligationImpact(StrEnum):
    FUNDING = "funding"
    CALCULATION = "calculation"
    CREATIVE = "creative"


class Resolution(StrEnum):
    VERIFIED = "verified"
    FAILED = "failed"
    UNAVAILABLE = "unavailable"
    UNRESOLVED = "unresolved"


@dataclass(frozen=True)
class Obligation:
    name: str
    impact: ObligationImpact
    resolved: bool = False
    sources: tuple[str, ...] = ()
    detail: str = ""
    status: Resolution | None = None

    def __post_init__(self):
        if self.status is None:
            object.__setattr__(self, "status", Resolution.VERIFIED if self.resolved else Resolution.UNRESOLVED)
        else:
            object.__setattr__(self, "resolved", self.status in (Resolution.VERIFIED, Resolution.FAILED))


def signed_primary_report(question, success_event, secondary_metric):
    """Bind named source qualifications to the measurement they describe."""
    for match in re.finditer(r"\bsigned (?:[\w-]+ ){0,3}(?:reconciliation|audit)\b", question):
        name = match[0]
        clause = re.split(r"[.!?;]", question[:match.start()])[-1]
        tail = re.split(r"[.!?;]", question[match.end():])[0]
        words = set(re.findall(r"[a-z]+", name)) - {"signed", "audit", "reconciliation", "day", "days"}
        primary_words = set(success_event.split("_"))
        secondary_words = set(secondary_metric.split("_"))
        if words & (secondary_words - primary_words) or re.search(
            r"\b(?:secondary|floor|ceiling|guardrail|rate|audience)\b", name
        ):
            continue
        if (name.endswith("reconciliation") or words & (primary_words - secondary_words)
                or re.search(r"\b(?:primary|qualifying (?:count|outcomes?)|outcome count)\b", clause + " " + tail)):
            return name
    return None


class NumericKind(StrEnum):
    HEADROOM = "threshold_headroom"
    COUNTERFACTUAL = "counterfactual"
    SENSITIVITY = "sensitivity"
    FORECAST = "forecast"
    ECONOMICS = "economic_comparison"
    FUNNEL = "funnel_reconciliation"
    CAPACITY = "remaining_capacity"


@dataclass(frozen=True)
class NumericOperation:
    kind: NumericKind
    counterfactual_budget: Fraction | None = None
    outcome_delta: int = 1
    funnel: ReportDefinition | None = None


def requested_numbers(question, objective, pooled, discrete):
    operations = []
    if re.search(r"\b(?:headroom|tolerate|distance from the (?:cap|floor|ceiling))\b", question):
        operations.append(NumericOperation(NumericKind.HEADROOM))
    if re.search(r"\b(?:counterfactual|what if|would change|switch if)\b", question):
        alternative = re.search(r"\b(?:(?:counterfactual|alternative) budget (?:were |of )?|"
                                r"if (?:the )?budget (?:was|were|is) |if (?:only )?we had )\$([\d,]+(?:\.\d+)?)", question)
        budget = exact(alternative[1].replace(",", "")) if alternative else None
        operations.append(NumericOperation(NumericKind.COUNTERFACTUAL, counterfactual_budget=budget))
    if re.search(r"\b(?:sensitivity|one[- ](?:event|outcome)|one (?:more|fewer|additional) "
                 r"(?:outcome|event|failure|return|misroute|cancellation))\b", question):
        operations.append(NumericOperation(NumericKind.SENSITIVITY))
    if discrete or objective != Objective.COST_PER_OUTCOME or re.search(r"\b(?:project\w*|forecast|expected outcomes)\b", question):
        operations.append(NumericOperation(NumericKind.FORECAST))
    if objective == Objective.NET_VALUE:
        operations.append(NumericOperation(NumericKind.ECONOMICS))
    if not pooled and re.search(r"\bform[- ]submissions?\b", question):
        operations.append(NumericOperation(NumericKind.FUNNEL, funnel=ReportDefinition(
            None, ReportStage.FUNNEL, r".*form.*submi.*", label="form submissions"
        )))
    if re.search(r"\b(?:remaining capacity|available room|spend headroom|current (?:limit|capacity))\b", question):
        operations.append(NumericOperation(NumericKind.CAPACITY))
    return tuple(operations)


def fixed_audit(question):
    """Compile explicit arithmetic terms. Bind to the delivery separately."""
    cohort = re.search(rf"\bfixed ({COUNT})[- ](?:\w+[- ])?cohort\b", question)
    completed = re.search(rf"\b({COUNT}) (?:\w+ )?have been adjudicated\b", question)
    events = re.search(rf"\b({COUNT}) \w+ among the ({COUNT}) adjudicated\b", question)
    per_item = re.search(rf"\beach unresolved \w+ can add at most ({COUNT})\b", question)
    fixed = re.search(rf"\bdenominator (?:stays|remains) ({COUNT})\b", question)
    if not all((cohort, completed, events, per_item, fixed)):
        return None
    total = count_word(cohort[1])
    adjudicated = count_word(completed[1])
    remainder = re.search(rf"\b({COUNT}) (?:\w+ )?(?:are|remain) unresolved\b", question)
    if (total != count_word(fixed[1]) or adjudicated != count_word(events[2])
            or (remainder and total - adjudicated != count_word(remainder[1]))):
        return None
    target = re.search(r"\baudit for the (spanish|english|telugu) delivery\b", question)
    language = {"spanish": "es", "english": "en", "telugu": "te"}[target[1]] if target else None
    return PartialAudit(total, adjudicated, count_word(events[1]), count_word(per_item[1]),
                        bool(re.search(r"\bworst[- ]case rate\b", question)), copy_language=language)


def dated_shared_limits(question, source_id):
    group = re.search(r"\bshared cap (?:covers|applies to) ((?:ad_\d+(?:,? (?:and )?)?)+) together\b", question)
    if not group:
        return ()
    ads = tuple(sorted(set(re.findall(r"\bad_\d+\b", group[1]))))
    return tuple(
        SharedSpendLimit(ads, exact(amount.replace(",", "")), day, day, source_id)
        for day, amount in re.findall(
            r"\bshared cap published and effective on (\d{4}-\d{2}-\d{2}) (?:was|is) \$([\d,]+(?:\.\d+)?)",
            question,
        )
    )


def unresolved_semantics(question, objective, economics, *, shared, audit, factor):
    cues = {
        "placement authorization or render window": r"\b(?:render|served window|approval|approved placement|eligibility audit)\b",
        "peer comparability": r"\b(?:peer|competitor|benchmark)\b",
        "language and creative interpretation": r"\b(?:translation|language|english|spanish|marathi|subtitle|footage|voiceover|opening scene|creative brief)\b",
        "experiment costs, timing or enrollment": r"\b(?:setup fee|readout|enrollment|test allowance|test budget|result deadline|slot quotes|test slot|test inventory|signed quote|per arm|test (?:cost|price)|price the test|arms can report)\b",
        "ambiguous single block": r"\bone more \$[\d,.]+ (?:block|booking)\b",
        "zero-trigger action or cohort validation": r"\b(?:zero confirmed|if (?:the|either) .*?zero|deduplication audit)\b",
    }
    flags = [label for label, pattern in cues.items() if re.search(pattern, question)]
    if not factor and re.search(r"\b(?:creative edit|draft creative question|opening-copy|specific creative element)\b", question):
        flags.append("creative factor selection")
    if objective == Objective.NET_VALUE and economics.unit_value_usd is None:
        flags.append("signed or placement-specific economic terms")
    if "shared cap" in question and not shared:
        flags.append("shared spend limit unresolved")
    if re.search(r"\b(?:unresolved checkout|worst[- ]case rate|partially adjudicated)\b", question) and not audit:
        flags.append("partial audit terms unresolved")
    return tuple(flags)


def optional_amount(row, field):
    return exact(row[field]) if row.get(field) not in (None, "") else None


@dataclass(frozen=True)
class Requirements:
    case_id: str
    campaign_id: str
    question: str
    cutoff: str
    deadline: str
    budget: Fraction
    objective: Objective
    outcome: ReportDefinition
    guardrail: Guardrail
    scopes: ScopeRequirements = ScopeRequirements()
    booking: BookingConstraints = BookingConstraints()
    economics: EconomicTerms = EconomicTerms(None)
    economic_overrides: tuple[DatedEconomicTerms, ...] = ()
    analyses: tuple[Analysis, ...] = ()
    numeric_operations: tuple[NumericOperation, ...] = ()
    minimum_confirmed: int | None = None
    minimum_unproven_only: bool = False
    proven_placements: tuple[ProvenPlacement, ...] = ()
    partial_audit: PartialAudit | None = None
    shared_limits: tuple[SharedSpendLimit, ...] = ()
    capacity_conversions: tuple[CapacityConversion, ...] = ()
    eligibility_gates: tuple[EligibilityGate, ...] = ()
    additional_guardrails: tuple[Guardrail, ...] = ()
    cohort_certificates: tuple[CohortCertificate, ...] = ()
    phase4_requirements: tuple[str, ...] = ()

    @classmethod
    def from_request(cls, row):
        question = " ".join(row["question"].casefold().split())
        analyses: list[Analysis] = []
        scopes = ScopeRequirements()
        booking = BookingConstraints()

        # Convert express instructions into operations. Structured callers can supply
        # the same operations directly along with report definitions and scope constraints.
        clauses = re.split(r"(?<=[.!?]) ", question)
        pooled = any(
            re.search(r"\b(?:cost[- ]per[- ]\w+|unit cost)\b", clause)
            and re.search(r"\b(?:across|markets|regions|countries)\b", clause)
            and re.search(r"\b(?:pool\w*|combin\w*|aggregat\w*|renew\w*)\b"
                          r"|\b(?:same|one|single) (?:cost|ad|variant|figure|metric)\b", clause)
            for clause in clauses
        )
        if pooled:
            funnel = None
            if re.search(r"\bform[- ]submissions?\b", question):
                funnel = FunnelContrast(
                    ReportDefinition(None, ReportStage.FUNNEL, r".*form.*submi.*", label="form submissions"),
                    "form_submissions", "cost_per_form", "form",
                )
            analyses.append(PooledPerformance(ScopeDimension.COUNTRY, funnel))
            scopes = ScopeRequirements(named_dimension=ScopeDimension.REGION)

        factor_terms = (
            (CreativeFactor.CUP_COUNT, r"\b(?:(?:single|one|two)[- ]cup|cup[- ]count|number of cups)\b"),
            (CreativeFactor.FEATURED_FLAVOR, r"\b(?:featured )?flavou?r\b"),
            (CreativeFactor.IN_IMAGE_COPY, r"\b(?:in[- ]image|on[- ]image) (?:copy|text)\b"),
            (CreativeFactor.IMAGE_LAYOUT, r"\bimage layout\b"),
            (CreativeFactor.CAPTION, r"\bcaption\b"),
            (CreativeFactor.CTA_LABEL, r"\b(?:cta|call to action)(?: label)?\b"),
        )
        factors = [factor for factor, pattern in factor_terms if re.search(pattern, question)]
        isolate = re.search(r"\b(?:isolate|test only|vary only|hold (?:all )?else fixed)\b", question)
        factor = factors[0] if len(factors) == 1 and isolate else None
        completed = re.search(r"\b(?:finished|completed|recorded|historical) "
                              r"(?:(?:matched|two-arm|creative|randomized|a/b) ){0,2}(?:test|comparison|experiment)\b",
                              question)
        comparison_review = bool(re.search(r"\bexperiment delivery\b|\breported [\w -]{0,40}\blift\b", question))
        each_market = bool(re.search(r"\b(?:available room|headroom|spend)\b[^.]{0,40}\b(?:each|every) approved market\b",
                                     question))
        one_ad = bool(re.search(r"\b(?:needs?|use|fund|choose|pick|select|buy|approve|run|restrict to) "
                                r"(?:(?:only|just|at most) )?(?:one|a single) (?:still|ad|variant|version|creative)\b",
                                question))
        def cardinality(nouns):
            match = re.search(rf"\b(?:only|just|at most|no more than) ({COUNT}) (?:eligible |approved )?(?:{nouns})s?\b",
                              question)
            return count_word(match[1]) if match else None

        maximum_ads = cardinality("ad|variant|version|creative")
        maximum_placements = cardinality("placement")
        maximum_scopes = cardinality("market|region|scope")
        if factor or completed or comparison_review:
            needs_evidence = (one_ad or maximum_placements == 1 or comparison_review
                              or bool(re.search(r"\bwhich (?:still|ad|variant|version) to (?:use|run|fund)\b", question)))
            analyses.append(MatchedComparison(factor, restrict_rollout=needs_evidence and not each_market))

        full_budget = bool(re.search(r"\bfull[- ]budget\b", question))
        whole_outcomes = bool(re.search(r"\b(?:floor (?:the )?(?:scaled |projected )?(?:outcomes?|counts?)"
                                        r"|round[^.]{0,35}down|whole outcomes?)\b", question))
        if re.search(r"\b(?:exclusive|mutually exclusive) (?:booking|reservation|block)s?\b"
                     r"|\b(?:at most|only) one (?:(?:full[- ]budget|complete|entire) )?(?:booking|reservation|block)\b"
                     r"|\bfull[- ]budget (?:booking|reservation|block|alternatives?)\b", question):
            booking = BookingConstraints(BookingMode.EXCLUSIVE_QUOTE, full_budget, whole_outcomes)
        elif re.search(r"\b(?:fixed|indivisible) (?:booking|reservation|block)s?\b"
                       r"|\bno partial (?:booking|reservation|block)s?\b"
                       r"|\b(?:cannot|can't|must not) be (?:prorated|split)\b", question):
            booking = BookingConstraints(BookingMode.FIXED_OPTIONS, full_budget, whole_outcomes)
        elif whole_outcomes:
            booking = BookingConstraints(booking.mode, whole_outcomes=True)
        booking = BookingConstraints(booking.mode, booking.full_budget, booking.whole_outcomes,
                                     1 if one_ad else maximum_ads, maximum_placements, maximum_scopes, each_market)

        outcome_label = "fulfilled pickups" if re.search(r"\bfulfilled pickups?\b", question) else None
        signed_report = signed_primary_report(question, row["success_event"], row["secondary_metric"])
        definition_includes = (signed_report,) if signed_report else ()
        minimum = re.search(rf"\brequire at least ({COUNT}) confirmed (?:outcomes?|results?)\b", question)
        objective = Objective(row["objective"])
        economics = EconomicTerms(optional_amount(row, "outcome_value_usd"), optional_amount(row, "incentive_cost_usd"))
        shared = dated_shared_limits(question, row["case_id"])
        audit = fixed_audit(question)
        extra = ()
        if re.search(r"\bzero live[- ]mode misroutes\b", question):
            extra = (Guardrail("live_mode_misrouting_rate", LimitOperator.CEILING, Fraction()),)
        return cls(
            case_id=row["case_id"], campaign_id=row["campaign_id"], question=row["question"],
            cutoff=row["as_of"], deadline=row["decision_deadline"], budget=exact(row["budget_usd"]),
            objective=objective,
            outcome=ReportDefinition(row["success_event"], definition_includes=definition_includes, label=outcome_label,
                                     source=ReportSource.SIGNED if signed_report else None,
                                     window_hours=declared_window_hours(signed_report) if signed_report else None),
            guardrail=Guardrail(row["secondary_metric"], LimitOperator(row["secondary_operator"]),
                                exact(row["secondary_limit_pct"])),
            scopes=scopes, booking=booking,
            economics=economics, analyses=tuple(analyses), minimum_confirmed=count_word(minimum[1]) if minimum else None,
            numeric_operations=requested_numbers(question, objective, pooled, booking.requires_discrete_terms),
            minimum_unproven_only=bool(minimum and re.search(r"\bunproven (?:option|placement|variant|ad)s?\b",
                                                              question)),
            partial_audit=audit, shared_limits=shared,
            additional_guardrails=extra,
            phase4_requirements=unresolved_semantics(question, objective, economics, shared=shared, audit=audit,
                                                     factor=factor),
        )
