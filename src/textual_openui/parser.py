"""Incremental parsing of raw OpenUI Lang assignment streams."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping


@dataclass(frozen=True)
class Expr:
    kind: str
    value: object = None
    args: tuple[Expr, ...] = ()


@dataclass(frozen=True)
class Program:
    statements: Mapping[str, Expr]
    errors: tuple[str, ...]
    streaming: bool

    def entry(self, root_component: str = "Stack") -> Expr | None:
        if "root" in self.statements:
            return self.statements["root"]
        return next(
            (expr for name, expr in self.statements.items()
             if not name.startswith("$") and expr.kind == "call" and expr.value == root_component),
            None,
        )


class ParseError(ValueError):
    pass


_IDENT = re.compile(r"[$@]?[A-Za-z_][A-Za-z_0-9]*")
_NUMBER = re.compile(r"\d+(?:\.\d+)?(?:[eE][+-]?\d+)?")
_PRECEDENCE = {
    "||": 1, "&&": 2, "==": 3, "!=": 3, "<": 4, ">": 4, "<=": 4, ">=": 4,
    "+": 5, "-": 5, "*": 6, "/": 6, "%": 6,
}
_LITERALS = {"null": None, "true": True, "false": False}
_CLOSERS = {"(": ")", "[": "]", "{": "}"}


def _tokens(source: str, partial: bool):
    i = 0
    while i < len(source):
        ch = source[i]
        if ch.isspace():
            i += 1
        elif source.startswith("//", i):
            end = source.find("\n", i)
            i = len(source) if end < 0 else end
        elif ch in "\"'":
            end = i + 1
            while end < len(source) and source[end] != ch:
                end += 2 if source[end] == "\\" else 1
            if end >= len(source) and not partial:
                raise ParseError("unterminated string")
            content = source[i + 1:end]
            if ch == "'":
                content = content.replace("\\'", "'").replace('"', '\\"')
            try:
                value = json.loads('"' + content + '"')
            except ValueError:
                if not partial or end < len(source):
                    raise ParseError("invalid string escape") from None
                # A chunk can end partway through a JSON escape.
                while content:
                    content = content[:content.rfind("\\")] if "\\" in content else ""
                    try:
                        value = json.loads('"' + content + '"')
                        break
                    except ValueError:
                        continue
                else:
                    value = ""
            yield ("literal", value)
            i = end + 1
        elif match := _IDENT.match(source, i):
            value = match[0]
            yield ("literal", _LITERALS[value]) if value in _LITERALS else ("name", value)
            i = match.end()
        elif match := _NUMBER.match(source, i):
            value = match[0]
            yield ("literal", float(value) if any(c in value for c in ".eE") else int(value))
            i = match.end()
        elif source[i:i + 2] in _PRECEDENCE:
            yield (source[i:i + 2], None)
            i += 2
        elif ch in "()[]{},.:?=+-*/%!<>":
            yield (ch, None)
            i += 1
        elif partial and i == len(source) - 1 and ch in "$@&|":
            break
        else:
            raise ParseError(f"unexpected character {ch!r}")
    yield ("end", None)


class _Reader:
    def __init__(self, source: str, partial: bool):
        self.tokens = iter(_tokens(source, partial))
        self.current = next(self.tokens)
        self.partial = partial

    @property
    def kind(self) -> str:
        return self.current[0]

    def take(self, kind: str):
        if self.kind != kind:
            raise ParseError(f"expected {kind}, got {self.kind}")
        value = self.current[1]
        if kind != "end":
            self.current = next(self.tokens)
        return value

    def accept(self, kind: str) -> bool:
        if self.kind == kind:
            self.take(kind)
            return True
        return False

    def close(self, kind: str) -> None:
        if not (self.partial and self.kind == "end"):
            self.take(kind)

    def statement(self) -> tuple[str, Expr]:
        name = self.take("name")
        if name.startswith("@"):
            raise ParseError("invalid assignment name")
        self.take("=")
        expr = self.expression()
        self.take("end")
        return name, expr

    def sequence(self, end: str, item) -> tuple[Expr, ...]:
        values = []
        while self.kind not in (end, "end"):
            values.append(item())
            if not self.accept(","):
                break
        self.close(end)
        return tuple(values)

    def pair(self) -> Expr:
        key = self.take(self.kind) if self.kind in ("name", "literal") else None
        if not isinstance(key, str):
            raise ParseError("expected an object key")
        if self.partial and self.kind == "end":
            return Expr("pair", key, (Expr("literal"),))
        self.take(":")
        return Expr("pair", key, (self.expression(),))

    def expression(self, minimum: int = 0) -> Expr:
        kind = self.kind
        if kind in ("-", "!"):
            self.take(kind)
            left = Expr("unary", kind, (self.expression(7),))
        elif kind == "literal":
            left = Expr("literal", self.take(kind))
        elif kind == "name":
            name = self.take(kind)
            if self.accept("("):
                left = Expr("call", name, self.sequence(")", self.expression))
            else:
                left = Expr("ref", name)
        elif self.accept("("):
            left = self.expression()
            self.close(")")
        elif self.accept("["):
            left = Expr("list", args=self.sequence("]", self.expression))
        elif self.accept("{"):
            left = Expr("object", args=self.sequence("}", self.pair))
        elif self.partial and kind == "end":
            return Expr("literal")
        else:
            raise ParseError(f"expected an expression, got {kind}")

        if minimum < 8:
            while self.kind in (".", "["):
                if self.accept("."):
                    if self.partial and self.kind == "end":
                        return Expr("literal")
                    left = Expr("member", self.take("name"), (left,))
                else:
                    self.take("[")
                    index = self.expression()
                    self.close("]")
                    left = Expr("index", args=(left, index))
        while (precedence := _PRECEDENCE.get(self.kind, -1)) >= minimum:
            op = self.kind
            self.take(op)
            left = Expr("binary", op, (left, self.expression(precedence + 1)))
        if minimum == 0 and self.accept("?"):
            yes = self.expression()
            if self.partial and self.kind == "end":
                return Expr("ternary", args=(left, yes, Expr("literal")))
            self.take(":")
            left = Expr("ternary", args=(left, yes, self.expression()))
        return left


class StreamParser:
    """Feed arbitrary text chunks and inspect immutable program snapshots."""

    def __init__(self):
        self._statements: dict[str, Expr] = {}
        self._errors: list[str] = []
        self._tail: list[str] = []
        self._stack: list[str] = []
        self._quote = ""
        self._escaped = False
        self._comment = False
        self._slash = False
        self._ternary = 0
        self._line = self._start = 1
        self._finished = False

    def _commit(self) -> None:
        source = "".join(self._tail).lstrip()
        self._tail.clear()
        if not source or source.startswith("//"):
            return
        try:
            name, expression = _Reader(source, False).statement()
            self._statements[name] = expression
        except (ParseError, RecursionError, ValueError) as error:
            self._errors.append(f"line {self._start}: {error}")

    def feed(self, chunk: str) -> Program:
        if self._finished:
            raise RuntimeError("stream already finished")
        for ch in chunk:
            self._tail.append(ch)
            if ch == "\n":
                self._line += 1
                self._comment = False
                self._slash = False
                if not self._quote and not self._stack and not self._ternary:
                    self._commit()
                    self._start = self._line
                    continue
            if self._comment:
                continue
            if self._quote:
                if self._escaped:
                    self._escaped = False
                elif ch == "\\":
                    self._escaped = True
                elif ch == self._quote:
                    self._quote = ""
                continue
            if ch == "/" and self._slash:
                self._comment = True
            self._slash = ch == "/"
            if ch in "\"'":
                self._quote = ch
            elif ch in _CLOSERS:
                self._stack.append(_CLOSERS[ch])
            elif self._stack and ch == self._stack[-1]:
                self._stack.pop()
            elif ch in ")]}" and self._stack:
                self._stack.clear()
            elif not self._stack and ch == "?":
                self._ternary += 1
            elif not self._stack and ch == ":" and self._ternary:
                self._ternary -= 1

        statements = self._statements.copy()
        try:
            name, expression = _Reader("".join(self._tail), True).statement()
            statements[name] = expression
        except (ParseError, RecursionError, ValueError):
            pass
        return Program(MappingProxyType(statements), tuple(self._errors), True)

    def finish(self) -> Program:
        if not self._finished:
            self._finished = True
            self._commit()
        return Program(MappingProxyType(self._statements.copy()), tuple(self._errors), False)


def parse(source: str) -> Program:
    parser = StreamParser()
    parser.feed(source)
    return parser.finish()
