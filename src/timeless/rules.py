"""Tags, the tag hierarchy and boolean rules over tags.

Events carry tags.  Tags may themselves be tagged ("nested"): if tag
"dune" is tagged "work" then every event tagged "dune" is also, in
effect, tagged "work".  The hierarchy may be any acyclic graph.

A rule is a boolean expression over tags, for example

    work and (dune or bnl) and not private
    personal | family & !secret
    proj-*                       (glob: any tag starting with "proj-")
    true / false                 (match everything / nothing)

Operators: not (!), and (&), or (|), with that precedence, and
parentheses.  Besides the event's own tags, rules see pseudo tags:

    from:NAME       where the event came from ("cli" or an endpoint name)
    is:all-day      all-day events
    is:repeating    repeating events
    is:info         events you don't attend (see timeless.attend)
"""

import re
from dataclasses import dataclass
from fnmatch import fnmatchcase

from . import attend
from .model import Event

TAG_RE = re.compile(r"^[\w][\w:./@+*?-]*$")
_TOKEN_RE = re.compile(r"\s*(?:(?P<op>[()!&|])|(?P<word>[\w:./@+*?-]+))")


def check_tag(tag: str) -> str:
    if not TAG_RE.match(tag) or tag.lower() in ("and", "or", "not", "true", "false") \
            or any(c in tag for c in "*?"):
        raise ValueError(f"bad tag name: {tag!r}")
    return tag


# ---- the hierarchy


def closure(tags: set[str], parents: dict[str, set[str]]) -> set[str]:
    """Tags plus all their ancestors."""
    out, todo = set(), list(tags)
    while todo:
        tag = todo.pop()
        if tag not in out:
            out.add(tag)
            todo += parents.get(tag, ())
    return out


def would_cycle(child: str, parent: str, parents: dict[str, set[str]]) -> bool:
    return child in closure({parent}, parents)


def effective_tags(event: Event, parents: dict[str, set[str]]) -> set[str]:
    """All tags a rule sees for event."""
    tags = closure(set(event.tags), parents)
    tags.add(f"from:{event.origin or 'cli'}")
    if event.all_day:
        tags.add("is:all-day")
    if event.rrule:
        tags.add("is:repeating")
    if not attend.of_event(event).attending:
        tags.add("is:info")
    return tags


# ---- rules


@dataclass(frozen=True)
class Rule:
    """A parsed rule.  Call match(tags) with a set of effective tags."""

    text: str
    tree: tuple

    def match(self, tags: set[str]) -> bool:
        return _eval(self.tree, tags)

    def __str__(self):
        return self.text


def parse(text: str) -> Rule:
    tokens = _tokenize(text)
    pos, tree = _parse_or(tokens, 0)
    if pos != len(tokens):
        raise ValueError(f"unexpected {tokens[pos]!r} in rule {text!r}")
    return Rule(text, tree)


def _tokenize(text: str) -> list[str]:
    tokens, pos = [], 0
    text = text.strip()
    while pos < len(text):
        m = _TOKEN_RE.match(text, pos)
        if not m or m.end() == pos:
            raise ValueError(f"can not parse rule {text!r} at {text[pos:]!r}")
        tok = m["op"] or m["word"]
        tokens.append({"and": "&", "or": "|", "not": "!"}.get(tok.lower(), tok))
        pos = m.end()
        while pos < len(text) and text[pos].isspace():
            pos += 1
    if not tokens:
        raise ValueError("empty rule")
    return tokens


def _parse_or(toks, pos):
    pos, left = _parse_and(toks, pos)
    while pos < len(toks) and toks[pos] == "|":
        pos, right = _parse_and(toks, pos + 1)
        left = ("or", left, right)
    return pos, left


def _parse_and(toks, pos):
    pos, left = _parse_not(toks, pos)
    while pos < len(toks) and toks[pos] == "&":
        pos, right = _parse_not(toks, pos + 1)
        left = ("and", left, right)
    return pos, left


def _parse_not(toks, pos):
    if pos < len(toks) and toks[pos] == "!":
        pos, inner = _parse_not(toks, pos + 1)
        return pos, ("not", inner)
    return _parse_atom(toks, pos)


def _parse_atom(toks, pos):
    if pos >= len(toks):
        raise ValueError("rule ends unexpectedly")
    tok = toks[pos]
    if tok == "(":
        pos, inner = _parse_or(toks, pos + 1)
        if pos >= len(toks) or toks[pos] != ")":
            raise ValueError("unbalanced parenthesis in rule")
        return pos + 1, inner
    if tok in ")&|":
        raise ValueError(f"unexpected {tok!r} in rule")
    if tok.lower() in ("true", "false"):
        return pos + 1, ("const", tok.lower() == "true")
    return pos + 1, ("tag", tok)


def _eval(tree, tags: set[str]) -> bool:
    kind = tree[0]
    if kind == "tag":
        pat = tree[1]
        if any(c in pat for c in "*?"):
            return any(fnmatchcase(t, pat) for t in tags)
        return pat in tags
    if kind == "const":
        return tree[1]
    if kind == "not":
        return not _eval(tree[1], tags)
    if kind == "and":
        return _eval(tree[1], tags) and _eval(tree[2], tags)
    return _eval(tree[1], tags) or _eval(tree[2], tags)


def matcher(rule: str | Rule | None, parents: dict[str, set[str]]):
    """A predicate event -> bool for a rule (None matches everything)."""
    if rule is None:
        return lambda event: True
    if isinstance(rule, str):
        rule = parse(rule)
    return lambda event: rule.match(effective_tags(event, parents))


def tree(counts: dict[str, int], parents: dict[str, set[str]]) -> list[str]:
    """Indented lines showing each tag under its parents."""
    children: dict[str, list[str]] = {}
    for child, ps in parents.items():
        for p in ps:
            children.setdefault(p, []).append(child)
    lines = []

    def walk(tag, depth):
        lines.append(f"{'  ' * depth}{tag} ({counts.get(tag, 0)})")
        for child in sorted(children.get(tag, [])):
            walk(child, depth + 1)

    for top in sorted(t for t in counts if not parents.get(t)):
        walk(top, 0)
    return lines
