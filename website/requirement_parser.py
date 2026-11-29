"""Parse DTU's free-text prerequisite fields into AND-of-OR course requirements.

The result is a list of clauses. Every clause must be satisfied (AND), and each clause is a tuple of
course numbers where any one of them satisfies it (OR). Rule-based, no external dependencies.
"""
import re
from dataclasses import dataclass, field

COURSE_NUMBER = r"\d{5}"

_NEGATION = r"not|ikke|without|uden|instead\s+of|i\s+stedet\s+for|replaces?|erstatter"
_QUANT_ONE = r"at\s+least\s+one\s+of|one\s+of|any\s+of|either|mindst\s+en\s+af|en\s+af|enten"
_QUANT_ALL = r"all\s+of|both|begge|alle"

_TOKEN_RE = re.compile(
    rf"""
    (?P<NUM>(?<!\d){COURSE_NUMBER}(?!\d))
  | (?P<LP>\()
  | (?P<RP>\))
  | (?P<OR>/|\b(?:or|eller|alternatively)\b)
  | (?P<AND>,|;|&|\b(?:and|og)\b)
  | (?P<DOT>\.)
  | (?P<NEG>\b(?:{_NEGATION})\b)
  | (?P<QONE>\b(?:{_QUANT_ONE})\b)
  | (?P<QALL>\b(?:{_QUANT_ALL})\b)
  | (?P<WORD>[^\W\d_]+)
  | (?P<OTHER>\S)
    """,
    re.IGNORECASE | re.VERBOSE,
)


@dataclass
class ParseResult:
    clauses: list = field(default_factory=list)  # list[tuple[str, ...]]
    ambiguous: bool = False  # True when the text needed a guess (prose between numbers, nested AND inside OR)
    skipped: list = field(default_factory=list)  # numbers ignored because of a negation cue


def parse_requirements(text) -> ParseResult:
    """Return the AND-of-OR clauses found in a prerequisite text."""
    if not isinstance(text, str) or not text.strip():
        return ParseResult()
    text = text.replace("\u00ad", "")
    result = ParseResult()
    items = _to_items(text, result)
    tree = _Parser(items).parse()
    clauses = _to_clauses(tree, result) if tree is not None else []
    result.clauses = _dedupe(clauses)
    return result


def _to_items(text, result):
    """Turn the text into a flat list of ('NUM', n) / ('LP',) / ('RP',) / ('AND',) / ('OR',) items.

    A connector is only emitted when an operand follows it, so trailing connectors disappear."""
    items = []
    pending = None  # connector waiting for the next operand
    gap_has_word = False  # prose between two operands
    mode = None  # 'OR' or 'AND' forced by a quantifier such as "one of" / "all of"
    mode_depth = 0
    depth = 0
    negate_next = False

    def last_is_operand():
        return bool(items) and items[-1][0] in ("NUM", "RP")

    def emit_operand(item):
        nonlocal pending, gap_has_word
        if last_is_operand() and item[0] in ("NUM", "LP"):
            connector = pending or "AND"
            if pending is None and gap_has_word:
                result.ambiguous = True
            if mode:
                connector = mode
            items.append((connector,))
        pending = None
        gap_has_word = False
        items.append(item)

    for m in _TOKEN_RE.finditer(text):
        kind = m.lastgroup
        value = m.group()
        if kind == "NUM":
            if negate_next:
                negate_next = False
                result.skipped.append(value)
                continue
            emit_operand(("NUM", value))
        elif kind == "LP":
            depth += 1
            emit_operand(("LP",))
        elif kind == "RP":
            if depth == 0:
                continue
            depth -= 1
            if mode and depth < mode_depth:
                mode = None
            pending = None
            gap_has_word = False
            items.append(("RP",))
        elif kind in ("OR", "AND"):
            pending = "OR" if (pending == "OR" or kind == "OR") else "AND"
        elif kind == "DOT":
            end = m.end()
            if end >= len(text) or text[end].isspace():
                mode = None  # end of sentence
                if pending is None and last_is_operand():
                    pending = "AND"
            else:
                pending = "OR"  # DTU writes alternatives as 41501.41650
        elif kind == "NEG":
            negate_next = True
        elif kind == "QONE":
            mode, mode_depth = "OR", depth
        elif kind == "QALL":
            mode, mode_depth = "AND", depth
        elif kind == "WORD":
            gap_has_word = True

    while depth > 0:
        items.append(("RP",))
        depth -= 1
    return items


class _Parser:
    """Recursive descent: atom := NUM | '(' expr ')', OR binds tighter than AND."""

    def __init__(self, items):
        self.items = items
        self.pos = 0

    def _peek(self):
        return self.items[self.pos][0] if self.pos < len(self.items) else None

    def parse(self):
        return self._and()

    def _and(self):
        parts = []
        first = self._or()
        if first is not None:
            parts.append(first)
        while self._peek() == "AND":
            self.pos += 1
            nxt = self._or()
            if nxt is not None:
                parts.append(nxt)
        return self._wrap("and", parts)

    def _or(self):
        parts = []
        first = self._atom()
        if first is not None:
            parts.append(first)
        while self._peek() == "OR":
            self.pos += 1
            nxt = self._atom()
            if nxt is not None:
                parts.append(nxt)
        return self._wrap("or", parts)

    def _atom(self):
        kind = self._peek()
        if kind == "NUM":
            value = self.items[self.pos][1]
            self.pos += 1
            return ("num", value)
        if kind == "LP":
            self.pos += 1
            inner = self._and()
            if self._peek() == "RP":
                self.pos += 1
            return inner
        return None

    @staticmethod
    def _wrap(kind, parts):
        if not parts:
            return None
        if len(parts) == 1:
            return parts[0]
        return (kind, parts)


def _numbers(node):
    if node[0] == "num":
        return [node[1]]
    return [n for child in node[1] for n in _numbers(child)]


def _to_clauses(node, result):
    kind = node[0]
    if kind == "num":
        return [(node[1],)]
    if kind == "and":
        return [c for child in node[1] for c in _to_clauses(child, result)]
    # OR: alternatives. An AND nested inside an OR cannot be a flat clause, so merge it into the group.
    if any(_has_and(child) for child in node[1]):
        result.ambiguous = True
    return [tuple(_unique(_numbers(node)))]


def _has_and(node):
    if node[0] == "and":
        return True
    if node[0] == "num":
        return False
    return any(_has_and(child) for child in node[1])


def _unique(seq):
    return list(dict.fromkeys(seq))


def _dedupe(clauses):
    seen = set()
    out = []
    for clause in clauses:
        key = frozenset(clause)
        if key not in seen:
            seen.add(key)
            out.append(clause)
    return out
