"""Validate model interpretations and evaluate typed conditions deterministically."""

from dataclasses import dataclass
from enum import StrEnum
from fractions import Fraction
import operator
import re
import unicodedata

from conditions import Evaluation, Status, combine, contains_text, numeric_value


class Medium(StrEnum):
    COPY = "copy"
    CTA = "cta"
    RECORD = "record"
    IMAGE = "image"
    VIDEO = "video"
    AUDIO = "audio"
    PACKAGE = "package"


class Test(StrEnum):
    SEMANTIC = "semantic"
    LITERAL = "literal"
    LANGUAGE = "language"
    ATTACHMENTS = "attachments"
    DURATION = "duration"
    OPENING = "opening"
    BEFORE = "before"
    COINCIDENT = "coincident"
    THROUGHOUT = "throughout"
    UNSUPPORTED = "unsupported"


@dataclass(frozen=True)
class Condition:
    id: str
    source: str
    anchor: str
    medium: Medium
    test: Test
    subject: str
    expected: str
    op: str
    amount: str
    unit: str


def obj(**fields):
    return {"type": "object", "properties": fields, "required": list(fields), "additionalProperties": False}


def array(items):
    return {"type": "array", "items": items}


def choice(values):
    return {"type": "string", "enum": list(values)}


STR, BOOL, NUM, INT = ({"type": kind} for kind in ("string", "boolean", "number", "integer"))
MATH = {"=": operator.eq, "<=": operator.le, ">=": operator.ge, "<": operator.lt, ">": operator.gt}
UNIT_NAMES = {"sec": "seconds", "second": "seconds", "milliseconds": "ms", "millisecond": "ms",
              "asset": "count", "assets": "count", "attachment": "count", "attachments": "count"}
MODES = ("requirement", "permission", "context", "unsupported")
OPS = {"all": None, "any": None, "not": 1, "if": 2, "unless": 2}
PROGRAM = obj(
    authorities=array(obj(source=STR, anchor=STR, mode=choice(MODES), root=STR, explanation=STR)),
    conditions=array(obj(id=STR, source=STR, anchor=STR, medium=choice(Medium), test=choice(Test),
                         subject=STR, expected=STR, op=choice(["", *MATH]), amount=STR, unit=STR)),
    nodes=array(obj(id=STR, op=choice(OPS), children=array(STR))),
    render=obj(source=STR, anchor=STR, top_percent=STR),
)
READINGS = obj(faithful=BOOL, concern=STR, observations=array(obj(
    id=STR, verdict=choice(("present", "contrary", "absent", "unknown")), detail=STR, quote=STR,
    witnesses=array(STR), points_ms=array(NUM))), suggestions=array(NUM))
AUDIT = obj(faithful=BOOL, concern=STR)
CERTIFICATES = obj(checks=array(obj(id=STR, supported=BOOL, reason=STR)))
TARGETS = obj(points_ms=array(NUM))
RECOMMENDATIONS = obj(recommendations=array(obj(fact_id=STR, action=choice(("keep", "test")),
                                                element=STR, direction=STR)))


def fields(value, expected):
    if not isinstance(value, dict) or value.keys() != set(expected):
        raise ValueError("Unexpected fields in structured response")


def exact_excerpt(excerpt, source):
    if excerpt in source:
        return excerpt
    # Repair Unicode and whitespace serialization only, then retain the original source spelling.
    def spelling(text):
        return unicodedata.normalize("NFKC", text).translate(str.maketrans("‘’“”–—", "''\"\"--"))
    # NFKC can change character counts. Match whitespace/punctuation against the original text instead.
    parts = re.split(r"(\s+|['‘’\"“”\-–—])", excerpt.strip())
    variants = {"'": "['‘’]", '"': '["“”]', "-": "[-–—]"}
    pattern = "".join(r"\s+" if part.isspace() else variants.get(spelling(part), re.escape(part)) for part in parts)
    matches = list(re.finditer(pattern, source))
    return matches[0].group() if len(matches) == 1 else ""


def validate_program(raw, sources):
    fields(raw, PROGRAM["required"])
    for name in ("authorities", "conditions", "nodes"):
        if not isinstance(raw[name], list) or len(raw[name]) > 40:
            raise ValueError("Invalid program size")

    def anchor(entry):
        if not isinstance(entry["anchor"], str) or not entry["anchor"].strip():
            raise ValueError("A rule anchor is missing from its authoritative source")
        if entry["source"] in sources and (exact := exact_excerpt(entry["anchor"], sources[entry["source"]])):
            entry["anchor"] = exact
            return
        matches = [(name, exact) for name, body in sources.items() if (exact := exact_excerpt(entry["anchor"], body))]
        if len(matches) != 1:
            raise ValueError("A rule anchor is missing from its authoritative source")
        entry["source"], entry["anchor"] = matches[0]

    leaves, expressions, operators, size = {}, {}, {}, {}
    for entry in raw["conditions"]:
        fields(entry, PROGRAM["properties"]["conditions"]["items"]["required"])
        anchor(entry)
        if (not all(isinstance(value, str) for value in entry.values()) or not entry["id"]
                or entry["id"] in expressions or not entry["subject"].strip() or not entry["expected"].strip()):
            raise ValueError("Invalid or duplicate condition")
        test, medium = Test(entry["test"]), Medium(entry["medium"])
        entry["unit"] = UNIT_NAMES.get(entry["unit"].strip().lower(), entry["unit"].strip().lower())
        entry["amount"] = entry["amount"].strip()
        leaf = Condition(**{**entry, "medium": medium, "test": test})
        if test is Test.LITERAL and not contains_text(leaf.anchor, leaf.expected):
            raise ValueError("A literal requirement needs its exact words in the authority")
        if test in {Test.ATTACHMENTS, Test.DURATION}:
            unit = "count" if test is Test.ATTACHMENTS else "time"
            try:
                dimension, _ = numeric_value(leaf.amount, leaf.unit)
            except (ValueError, KeyError):
                raise ValueError("Numeric requirement has an invalid unit or amount") from None
            # A numeric conversion is performed by code. The interpreter keeps the source value.
            if medium is not Medium.RECORD or leaf.op not in MATH or dimension != unit:
                raise ValueError("Numeric rule needs a compatible record and comparator")
        leaves[leaf.id] = leaf
        expressions[leaf.id] = leaf.id
        operators[leaf.id] = set()
        size[leaf.id] = 1
    pending, children_by_id = {}, {}
    for entry in raw["nodes"]:
        fields(entry, ("id", "op", "children"))
        name, op, children = entry["id"], entry["op"], entry["children"]
        if (not isinstance(name, str) or not name or name in expressions or name in pending or op not in OPS
                or not isinstance(children, list) or not children
                or not all(isinstance(child, str) for child in children)
                or (OPS[op] is not None and OPS[op] != len(children))):
            raise ValueError("Logic needs unique nodes with valid arity")
        pending[name] = (op, children)
    while pending:
        ready = [name for name, (_, children) in pending.items() if all(child in expressions for child in children)]
        if not ready:
            raise ValueError("Logic references an undefined node or contains a cycle")
        for name in ready:
            op, children = pending.pop(name)
            size[name] = 1 + sum(size[child] for child in children)
            if size[name] > 512:
                raise ValueError("Expanded condition expression is too large")
            expressions[name] = {op: [expressions[child] for child in children]}
            operators[name] = {op}.union(*(operators[child] for child in children))
            children_by_id[name] = children
    roots, seen, standalone = [], set(), []
    for entry in raw["authorities"]:
        fields(entry, ("source", "anchor", "mode", "root", "explanation"))
        anchor(entry)
        seen.add(entry["source"])
        name, mode = entry["root"], entry["mode"]
        if mode not in MODES or not isinstance(entry["explanation"], str) or not entry["explanation"].strip():
            raise ValueError("Invalid authority disposition")
        if mode in {"context", "unsupported"}:
            if name:
                raise ValueError("Only executable requirements can reference a rule")
            if mode == "unsupported":
                standalone.append(Evaluation(Status.UNSUPPORTED_CONDITION, entry["explanation"], (entry["source"],)))
            continue
        if name not in expressions:
            raise ValueError("A binding requirement needs an executable root")
        if mode == "permission" and operators[name] & {"if", "unless"}:
            raise ValueError("Permission gates require positive proof of their prerequisites")
        roots.append(name)
    for name in sources.keys() - seen:
        raw["authorities"].append({"source": name, "anchor": sources[name], "mode": "context", "root": "",
                                   "explanation": "Compiler returned no operative clause from this source. Audit required."})
    used, stack = set(), list(roots)
    while stack:
        node = stack.pop()
        if node not in used:
            used.add(node)
            stack.extend(children_by_id.get(node, ()))
    if used != set(expressions):
        raise ValueError("At least one interpreted condition was dropped")
    render = raw["render"]
    fields(render, ("source", "anchor", "top_percent"))
    crop = None
    if render["top_percent"].rstrip("%") == "100":
        render.update(source="", anchor="", top_percent="")
    if render["top_percent"]:
        anchor(render)
        render["top_percent"] = render["top_percent"].rstrip("%")
        percent = Fraction(render["top_percent"])
        if not (0 < percent <= 100 and f"{render['top_percent']}%" in render["anchor"]):
            raise ValueError("A crop needs an exact percentage from the authority")
        crop = percent / 100
    else:
        render.update(source="", anchor="")
    return leaves, [expressions[name] for name in roots], standalone, crop


def evaluate(roots, leaves, standalone):
    """Apply operative rules. An inactive clause cannot itself establish permission."""
    outcomes = [combine(root, leaves) for root in roots] + list(standalone)
    if not outcomes:
        return Evaluation(Status.NOT_APPLICABLE, "No creative funding conditions apply.")
    if all(item.status is Status.NOT_APPLICABLE for item in outcomes):
        return Evaluation(Status.UNKNOWN, "Contingent clauses are inactive and establish no affirmative clearance.",
                          tuple(dict.fromkeys(ref for item in outcomes for ref in item.refs)))
    indexed = {str(index): outcome for index, outcome in enumerate(outcomes)}
    return combine({"all": list(indexed)}, indexed)


def record_test(leaf, paths, windows, refs):
    if leaf.test is Test.ATTACHMENTS:
        actual = Fraction(len(paths))
    elif leaf.test is Test.DURATION:
        if not windows:
            return Evaluation(Status.UNKNOWN, "Playback duration is missing.", refs)
        actual = sum(b - a for a, b in windows)
    else:
        return Evaluation(Status.UNKNOWN, "No authoritative record establishes this condition.", refs)
    _, expected = numeric_value(leaf.amount, leaf.unit)
    passed = MATH[leaf.op](actual, expected)
    return Evaluation(Status.SATISFIED if passed else Status.CONTRADICTED,
                      f"{leaf.subject}: observed {actual}, required {leaf.op} {expected}.", refs)
