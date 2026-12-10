"""Evaluate OpenUI data and retain expressions needed for local interactions."""

from __future__ import annotations

import math
import operator
from dataclasses import dataclass, field
from typing import Mapping

from .parser import Expr, Program


@dataclass(frozen=True)
class Pending:
    name: str


@dataclass(frozen=True)
class Action:
    name: str
    args: tuple[Expr, ...]
    scope: Mapping = field(default_factory=dict)


@dataclass(frozen=True)
class Node:
    name: str
    args: tuple = ()
    bindings: tuple[str | None, ...] = ()

    def get(self, index: int, default=None):
        value = self.args[index] if index < len(self.args) else None
        return default if value is None else value

    def binding(self, index: int) -> str | None:
        return self.bindings[index] if index < len(self.bindings) else None


def items(value) -> tuple:
    return value if isinstance(value, tuple) else ()


def text(value) -> str:
    if value is None or isinstance(value, Pending):
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def truthy(value) -> bool:
    return not isinstance(value, Pending) and (isinstance(value, (tuple, dict)) or bool(value))


def number(value):
    if isinstance(value, (int, float)):
        return value
    try:
        return float(text(value))
    except ValueError:
        return 0


def member(value, key):
    if isinstance(value, dict):
        return value.get(key)
    if isinstance(value, tuple):
        return len(value) if key == "length" else tuple(member(row, key) for row in value)
    return None


_COMPARISON = {
    "<": operator.lt, ">": operator.gt, "<=": operator.le, ">=": operator.ge,
    "==": operator.eq, "!=": operator.ne,
}


def binary(op, a, b):
    if op == "+" and (isinstance(a, str) or isinstance(b, str)):
        return text(a) + text(b)
    if op in ("==", "!="):
        comparable = (isinstance(a, str) and isinstance(b, (int, float))
                      or isinstance(b, str) and isinstance(a, (int, float)))
        if comparable:
            try:
                return _COMPARISON[op](float(a), float(b))
            except ValueError:
                return op == "!="
        return _COMPARISON[op](a, b)
    a, b = number(a), number(b)
    if op in _COMPARISON:
        return _COMPARISON[op](a, b)
    if op in ("/", "%") and not b:
        return 0
    return {"+": operator.add, "-": operator.sub, "*": operator.mul,
            "/": operator.truediv, "%": math.fmod}[op](a, b)


_BUILTINS = frozenset((
    "@Count", "@Sum", "@Avg", "@Min", "@Max", "@First", "@Last", "@Filter",
    "@Sort", "@Round", "@Abs", "@Floor", "@Ceil", "@Each",
))


@dataclass
class Runtime:
    program: Program
    state: Mapping = field(default_factory=dict)

    def defaults(self) -> dict:
        result: dict = {}
        for name, expr in self.program.statements.items():
            if name.startswith("$") and not (expr.kind == "call" and expr.value == "Query"):
                result[name] = Runtime(self.program, result).evaluate(expr)
        return result

    def entry(self, root_component="Stack") -> Node | None:
        value = self.evaluate(self.program.entry(root_component))
        return value if isinstance(value, Node) else None

    def evaluate(self, expr: Expr | None, scope=None):
        try:
            return self._eval(expr, scope or {}, frozenset())
        except (ArithmeticError, ValueError, RecursionError):
            return None

    def _eval(self, expr, scope, seen):
        if expr is None:
            return None
        kind, value, args = expr.kind, expr.value, expr.args

        def resolve(child):
            return self._eval(child, scope, seen)

        if kind == "literal":
            return value
        if kind == "ref":
            if value in scope:
                return scope[value]
            if value in self.state:
                return self.state[value]
            if value in seen:
                return Pending(value)
            if value.startswith("$"):
                return None
            target = self.program.statements.get(value)
            return Pending(value) if target is None else self._eval(target, scope, seen | {value})
        if kind == "member":
            return member(resolve(args[0]), value)
        if kind == "index":
            target, key = map(resolve, args)
            if isinstance(target, dict) and isinstance(key, (str, int)):
                return target.get(str(key))
            if isinstance(target, (tuple, str)) and type(key) is int and 0 <= key < len(target):
                return target[key]
            return None
        if kind == "list":
            return tuple(map(resolve, args))
        if kind == "object":
            return {pair.value: resolve(pair.args[0]) for pair in args}
        if kind == "ternary":
            return resolve(args[1] if truthy(resolve(args[0])) else args[2])
        if kind == "unary":
            a = resolve(args[0])
            return not truthy(a) if value == "!" else -number(a)
        if kind == "binary":
            left = resolve(args[0])
            if value == "&&":
                return resolve(args[1]) if truthy(left) else left
            if value == "||":
                return left if truthy(left) else resolve(args[1])
            return binary(value, left, resolve(args[1]))
        if kind == "call":
            if value == "@Each" and len(args) == 3:
                iterable, name = resolve(args[0]), resolve(args[1])
                if not isinstance(name, str):
                    return ()
                return tuple(self._eval(args[2], {**scope, name: item}, seen) for item in items(iterable))
            if value.startswith("@") and value not in _BUILTINS:
                return Action(value, args, dict(scope))
            if value == "Action":
                return Action(value, args, dict(scope))
            values = tuple(map(resolve, args))
            if value in _BUILTINS:
                return _builtin(value, values)
            if value == "Query":
                return values[2] if len(values) > 2 else None
            if value == "Mutation":
                return None
            bindings = tuple(arg.value if arg.kind == "ref" and arg.value.startswith("$") else None
                             for arg in args)
            return Node(value, values, bindings)
        return None


def _builtin(name, args):
    arg = args[0] if args else None
    seq = items(arg)
    if name == "@Count":
        return len(seq)
    if name == "@First":
        return seq[0] if seq else None
    if name == "@Last":
        return seq[-1] if seq else None
    if name == "@Each":
        return ()
    if name == "@Sort":
        key = args[1] if len(args) > 1 else ""
        reverse = len(args) > 2 and args[2] == "desc"

        def order(row):
            value = member(row, key) if isinstance(key, str) else None
            return (0, value) if isinstance(value, (int, float)) else (1, text(value))

        return tuple(sorted(seq, key=order, reverse=reverse))
    if name == "@Filter" and len(args) >= 4:
        _, key, op, value = args[:4]
        if not isinstance(key, str) or not isinstance(op, str):
            return ()

        def matches(row):
            candidate = member(row, key)
            if op == "contains":
                return text(value) in text(candidate)
            return op in _COMPARISON and binary(op, candidate, value)

        return tuple(filter(matches, seq))
    nums = tuple(number(item) for item in seq)
    if name == "@Sum":
        return sum(nums)
    if name == "@Avg":
        return sum(nums) / len(nums) if nums else 0
    if name == "@Min":
        return min(nums, default=0)
    if name == "@Max":
        return max(nums, default=0)
    if name == "@Round":
        digits = int(number(args[1])) if len(args) > 1 else 0
        return round(number(arg), min(100, max(-100, digits)))
    if name in ("@Abs", "@Floor", "@Ceil"):
        return {"@Abs": abs, "@Floor": math.floor, "@Ceil": math.ceil}[name](number(arg))
    return None
