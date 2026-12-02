"""Streaming compatibility reader for raw Concept AtomSpace relation weights.

This reader intentionally emits source-neutral raw records. Child issue #123
owns automated property/world extraction and storage-specific provider adapters.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Iterator, Sequence


_TOKEN = re.compile(
    r'''\s*(?:(\()|(\))|("(?:\\.|[^"\\])*")|('(?:\\.|[^'\\])*')|([^\s()]+))'''
)


def _expressions(lines: Iterable[str]) -> Iterator[str]:
    """Yield balanced top-level S-expressions without loading a large KB."""
    buffer: list[str] = []
    depth = 0
    quote: str | None = None
    escaped = False
    for line in lines:
        for char in line:
            if quote:
                if escaped:
                    escaped = False
                elif char == "\\":
                    escaped = True
                elif char == quote:
                    quote = None
            elif char == '"':
                quote = char
            elif char == "(":
                depth += 1
            elif char == ")":
                depth -= 1
                if depth < 0:
                    raise ValueError("Unbalanced closing parenthesis in AtomSpace input.")
        if buffer or line.lstrip().startswith("("):
            buffer.append(line)
        if buffer and depth == 0 and quote is None:
            yield "".join(buffer).strip()
            buffer.clear()
    if buffer or depth or quote:
        raise ValueError("Unterminated S-expression in AtomSpace input.")


def _parse(source: str):
    tokens: list[str] = []
    position = 0
    while position < len(source):
        match = _TOKEN.match(source, position)
        if not match:
            if source[position:].strip():
                raise ValueError(f"Invalid S-expression near {source[position:position + 30]!r}.")
            break
        position = match.end()
        token = next(part for part in match.groups() if part is not None)
        if token[:1] in ("'", '"') and token[-1:] == token[:1]:
            token = token[1:-1]
        tokens.append(token)

    def parse_at(index: int):
        if tokens[index] != "(":
            return tokens[index], index + 1
        result = []
        index += 1
        while index < len(tokens) and tokens[index] != ")":
            child, index = parse_at(index)
            result.append(child)
        if index >= len(tokens):
            raise ValueError("Unterminated list.")
        return result, index + 1

    if not tokens:
        return []
    result, end = parse_at(0)
    if end != len(tokens):
        raise ValueError("More than one expression supplied to parser.")
    return result


def _atom(value) -> str:
    if isinstance(value, list):
        return "_".join(_atom(item) for item in value)
    return str(value)


@dataclass(frozen=True)
class RawRelationEvidence:
    relation: str
    source: str
    target: str
    weight: float
    worlds: frozenset[str]
    evidence_id: str
    source_ref: str = ""


# Compatibility name used by the original prototype.
RelationEvidence = RawRelationEvidence


class ConceptAtomspaceReader:
    """Read raw ``(weight (relation source target) value)`` records incrementally."""

    def __init__(self, *, support_worlds: Iterable[str]):
        worlds = frozenset(str(item) for item in support_worlds)
        if not worlds:
            raise ValueError("At least one support world is required.")
        self.support_worlds = worlds

    def read_path(self, path: str | Path) -> Iterator[RawRelationEvidence]:
        source_path = Path(path)
        with source_path.open(encoding="utf-8") as source:
            yield from self.read_lines(source, source_ref=str(source_path))

    def read_paths(self, paths: Sequence[str | Path]) -> Iterator[RawRelationEvidence]:
        for path in paths:
            yield from self.read_path(path)

    def read_lines(
        self,
        lines: Iterable[str],
        *,
        source_ref: str = "",
        origin: str | None = None,
    ) -> Iterator[RawRelationEvidence]:
        """Read lines; ``origin`` remains a compatibility alias for ``source_ref``."""
        source_ref = source_ref or origin or "raw-concept-atomspace"
        occurrence: dict[tuple[str, str, str], int] = {}
        for expression in _expressions(lines):
            tree = _parse(expression)
            if not (
                isinstance(tree, list)
                and len(tree) == 3
                and tree[0] == "weight"
                and isinstance(tree[1], list)
                and len(tree[1]) == 3
            ):
                continue
            relation, source, target = (_atom(item) for item in tree[1])
            try:
                weight = float(tree[2])
            except (TypeError, ValueError):
                continue
            if weight < 0.0:
                continue
            key = (relation, source, target)
            occurrence[key] = occurrence.get(key, 0) + 1
            raw_id = f"{source_ref}|{relation}|{source}|{target}|{occurrence[key]}"
            yield RawRelationEvidence(
                relation=relation,
                source=source,
                target=target,
                weight=weight,
                worlds=self.support_worlds,
                evidence_id=hashlib.sha256(raw_id.encode()).hexdigest()[:16],
                source_ref=source_ref,
            )
