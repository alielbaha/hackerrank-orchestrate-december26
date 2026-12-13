"""Source-grounded creative conditions and conservative evidence evaluation."""

from dataclasses import dataclass
from enum import StrEnum
from fractions import Fraction
import re
import unicodedata

from observation_cache import key


class Status(StrEnum):
    SATISFIED = "SATISFIED"
    CONTRADICTED = "CONTRADICTED"
    UNKNOWN = "UNKNOWN"
    CONFLICTING = "CONFLICTING"
    NOT_APPLICABLE = "NOT_APPLICABLE"
    UNSUPPORTED_CONDITION = "UNSUPPORTED_CONDITION"


@dataclass(frozen=True)
class Evaluation:
    status: Status
    reason: str
    refs: tuple[str, ...] = ()


def text_tokens(value):
    # Keep currency, punctuation inside numbers, and letters with combining marks.
    value = unicodedata.normalize("NFKC", value).casefold()
    marks = "".join(sorted({char for char in value if unicodedata.category(char).startswith("M")}))
    return " ".join(re.findall(rf"[$€£]?\d+(?:[.,]\d+)*%?|[^\W\d_][\w{re.escape(marks)}]*", value))


def contains_text(text, expected):
    target = text_tokens(expected)
    return bool(target and f" {target} " in f" {text_tokens(text)} ")


def numeric_value(value, unit):
    """Exact conversions for observed interval and currency units."""
    raw = str(value)
    if not re.fullmatch(r"[+-]?(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?", raw):
        raise ValueError("A number must have unambiguous grouping and decimal separators")
    magnitude = Fraction(raw.replace(",", ""))
    units = {"ms": ("time", 1), "s": ("time", 1000), "seconds": ("time", 1000),
             "usd": ("usd", 1), "%": ("percent", 1), "count": ("count", 1)}
    dimension, multiplier = units[unit.casefold()]
    return dimension, magnitude * multiplier


MODALITIES = frozenset({"copy", "cta", "image", "video", "audio", "record"})
PREDICATES = frozenset({"description", "literal_text", "quantity", "language", "spatial", "opening",
                       "before", "throughout", "format", "unsupported"})
OPERATORS = {"all": None, "any": None, "not": 1, "if": 2, "unless": 2}
PERMISSION = re.compile(r"\b(?:available|cleared|approved|eligible|permitted) (?:only )?if\b", re.I)


def validate_program(raw, sentences, *, source_id, scope):
    """Verify exact source anchors, coverage, scope and executable expression shape."""
    if set(raw) != {"leaves", "expression"} or not sentences or not isinstance(raw["leaves"], list):
        raise ValueError("A condition program needs source-grounded leaves and an expression")
    leaves = {}
    for leaf in raw["leaves"]:
        fields = {"id", "sentence", "anchor", "modality", "predicate", "subject", "expected",
                  "temporal", "spatial"}
        if not isinstance(leaf, dict) or set(leaf) != fields:
            raise ValueError("One or more required condition fields are missing")
        lid, index = leaf["id"], leaf["sentence"]
        if isinstance(index, str) and re.fullmatch(r"[0-9]{1,4}", index):
            index = int(index)
        if (not isinstance(lid, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_]{0,24}", lid) or lid in leaves
                or type(index) is not int or not 0 <= index < len(sentences)
                or not all(isinstance(leaf[f], str) for f in fields - {"sentence"})
                or not leaf["anchor"].strip() or leaf["anchor"] not in sentences[index]
                or not leaf["subject"].strip() or not leaf["expected"].strip()
                or leaf["modality"] not in MODALITIES or leaf["predicate"] not in PREDICATES):
            raise ValueError("Invalid condition fields or source anchor")
        leaves[lid] = {**leaf, "sentence": index, "condition_key": key([source_id, scope, index, leaf["anchor"],
                                                    leaf["modality"], leaf["predicate"], leaf["expected"]])}
    if {leaf["sentence"] for leaf in leaves.values()} != set(range(len(sentences))):
        raise ValueError("An authoritative instruction was omitted")

    used = set()

    def check(node, depth=0):
        if depth > 12:
            raise ValueError("Condition expression exceeds maximum nesting")
        if isinstance(node, str) and node in leaves:
            used.add(node)
            return node
        if not isinstance(node, dict) or len(node) != 1:
            raise ValueError("Unrecognized condition expression")
        op, children = next(iter(node.items()))
        if op == "not" and isinstance(children, str):
            children = [children]
        if (op not in OPERATORS or not isinstance(children, list) or not children
                or (OPERATORS[op] is not None and len(children) != OPERATORS[op])):
            raise ValueError("Wrong logical operand count")
        return {op: [check(child, depth+1) for child in children]}

    expression = check(raw["expression"])
    if used != set(leaves):
        raise ValueError("The expression drops at least one condition")
    return {"source_id": source_id, "scope": scope, "sentences": sentences,
            "leaves": leaves, "expression": expression}


def combine(expr, leaves):
    """Evaluate only applicable branches, retaining the reasons and cited witnesses."""
    if isinstance(expr, str):
        return leaves[expr]
    op, branches = next(iter(expr.items()))
    if op == "not":
        child = combine(branches[0], leaves)
        status = {Status.SATISFIED: Status.CONTRADICTED, Status.CONTRADICTED: Status.SATISFIED}
        return Evaluation(status.get(child.status, child.status), child.reason, child.refs)
    if op in {"if", "unless"}:
        guard = combine(branches[0], leaves)
        target = Status.SATISFIED if op == "if" else Status.CONTRADICTED
        if guard.status == target:
            requirement = combine(branches[1], leaves)
            return Evaluation(requirement.status, requirement.reason,
                              tuple(dict.fromkeys((*guard.refs, *requirement.refs))))
        if guard.status in {Status.SATISFIED, Status.CONTRADICTED, Status.NOT_APPLICABLE}:
            return Evaluation(Status.NOT_APPLICABLE, "The source-defined guard does not apply.", guard.refs)
        return guard
    children = [combine(branch, leaves) for branch in branches]
    applicable = [child for child in children if child.status != Status.NOT_APPLICABLE]
    if not applicable:
        return Evaluation(Status.NOT_APPLICABLE, "No branch applies to this placement.")
    decisive = Status.CONTRADICTED if op == "all" else Status.SATISFIED
    uniform = Status.SATISFIED if op == "all" else Status.CONTRADICTED
    selected = [child for child in applicable if child.status == decisive]
    if selected:
        status = decisive
    elif all(child.status == uniform for child in applicable):
        status, selected = uniform, applicable
    else:
        status = next(candidate for candidate in (Status.CONFLICTING, Status.UNSUPPORTED_CONDITION, Status.UNKNOWN)
                      if any(child.status == candidate for child in applicable))
        selected = [child for child in applicable if child.status == status]
    return Evaluation(status, " ".join(dict.fromkeys(child.reason for child in selected)),
                      tuple(dict.fromkeys(ref for child in selected for ref in child.refs)))


def enforce_permission_guards(program):
    """A grant conditioned on evidence makes that evidence a prerequisite."""
    sentences = program["sentences"]
    gates = {i: m.end() for i, sentence in enumerate(sentences) if (m := PERMISSION.search(sentence))}
    if not gates:
        return program
    leaves = program["leaves"]

    def leaf_ids(node):
        if isinstance(node, str):
            return (node,)
        return tuple(lid for children in node.values() for child in children for lid in leaf_ids(child))

    def rewrite(node):
        if isinstance(node, str):
            return node
        op, children = next(iter(node.items()))
        if op == "if":
            guard, effect = children
            guard_leaves = [leaves[lid] for lid in leaf_ids(guard)]
            effect_leaves = [leaves[lid] for lid in leaf_ids(effect)]
            for i, boundary in gates.items():
                if (all(leaf["sentence"] == i and leaf["anchor"] in sentences[i][boundary:] for leaf in guard_leaves)
                        and all(leaf["sentence"] == i and leaf["anchor"] in sentences[i][:boundary]
                                for leaf in effect_leaves)):
                    return rewrite(guard)
        return {op: [rewrite(child) for child in children]}

    expression = rewrite(program["expression"])

    def required(node):
        if isinstance(node, str):
            leaf = leaves[node]
            index = leaf["sentence"]
            return {index} if index in gates and leaf["anchor"] in sentences[index][gates[index]:] else set()
        op, children = next(iter(node.items()))
        if op == "all":
            return set().union(*(required(child) for child in children))
        if op == "any":
            return set.intersection(*(required(child) for child in children))
        return set()

    if not gates.keys() <= required(expression):
        raise ValueError("The compiled permission omitted a mandatory source guard")
    active = set(leaf_ids(expression))
    return {**program, "expression": expression, "leaves": {lid: value for lid, value in leaves.items()
                                                             if lid in active},
            "mandatory_permission_sentence_indices": sorted(gates)}


def question(leaf):
    return (f"What can be directly observed about {leaf['subject']} in the assigned {leaf['modality']}? "
            f"Report evidence bearing on {leaf['expected']}; include conflicting details and uncertainty."
            + (f" Check original-timeline relation: {leaf['temporal']}." if leaf["temporal"] else "")
            + (f" Check visible arrangement: {leaf['spatial']}." if leaf["spatial"] else ""))


def conflicting_requirements(program):
    """Recognize directly opposed mandatory predicates without deciding source precedence."""
    asserted = {}

    def collect(node, positive=True):
        if isinstance(node, str):
            leaf = program["leaves"][node]
            signature = tuple(text_tokens(leaf[field]) for field in (
                "subject", "expected", "modality", "predicate", "temporal", "spatial"
            ))
            asserted.setdefault(signature, set()).add(positive)
            return
        op, children = next(iter(node.items()))
        if op == "all" and positive:
            for child in children:
                collect(child)
        elif op == "not":
            collect(children[0], not positive)

    collect(program["expression"])
    return any(len(values) > 1 for values in asserted.values())


def reconcile(first, second):
    """Require two independent, source-linked observations for a decisive model judgment."""
    if first.status == Status.UNSUPPORTED_CONDITION or second.status == Status.UNSUPPORTED_CONDITION:
        return Evaluation(Status.UNSUPPORTED_CONDITION, first.reason + " " + second.reason)
    decisive = {Status.SATISFIED, Status.CONTRADICTED}
    if first.status in decisive and second.status in decisive:
        refs = tuple(dict.fromkeys((*first.refs, *second.refs)))
        if first.status != second.status:
            return Evaluation(Status.CONFLICTING, first.reason + " " + second.reason, refs)
        if first.refs and second.refs:
            return Evaluation(first.status, " ".join(dict.fromkeys((first.reason, second.reason))), refs)
    return Evaluation(Status.UNKNOWN, first.reason + " " + second.reason,
                      tuple(dict.fromkeys((*first.refs, *second.refs))))
