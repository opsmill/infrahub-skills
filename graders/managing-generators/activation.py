"""Simulate SDK saves from syntax only. Never import or execute the answer."""

import ast
import json
import sys
from dataclasses import dataclass


@dataclass
class Rule:
    id: str
    active: bool = False


@dataclass
class Match:
    trigger: str


class StubClient:
    def __init__(self, loaded):
        self.saved = set(loaded)
        self.active = set()
        self.early = set()

    def save(self, obj):
        if isinstance(obj, Match):
            self.saved.add(obj.trigger)
        elif isinstance(obj, Rule):
            if obj.active:
                self.active.add(obj.id)
                if obj.id not in self.saved:
                    self.early.add(obj.id)
            else:
                self.active.discard(obj.id)


def simulate(source, loaded, kinds):
    tree = ast.parse(source)
    # A reconciliation script must also work on a fresh instance where
    # the YAML match load failed. Only activation-only scripts start seeded.
    creates = any(isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                  and n.func.attr == "create" for n in ast.walk(tree))
    client = StubClient([] if creates else loaded)
    env = {"client": client}
    remaining = 10000

    def value(node):
        match node:
            case ast.Name(id=name):
                return env.get(name)
            case ast.Attribute(value=base, attr="id"):
                rule = value(base)
                return rule.id if isinstance(rule, Rule) else None
            case ast.Await(value=call):
                return value(call)
            case ast.IfExp(test=test, body=yes, orelse=no):
                return value(yes if value(test) else no)
            case ast.Call(func=ast.Attribute(value=base, attr=method), keywords=kwargs):
                receiver = value(base)
                if method == "save":
                    client.save(receiver)
                elif method == "append" and isinstance(receiver, list) and len(node.args) == 1:
                    item = value(node.args[0])
                    if isinstance(item, Rule):
                        receiver.append(item)
                elif receiver is client:
                    args = {kw.arg: value(kw.value) for kw in kwargs if kw.arg}
                    kind = args.get("kind")
                    if method == "get" and kind == "CoreNodeTriggerRule" and isinstance(args.get("name__value"), str):
                        return Rule(args.get("name__value"))
                    if method == "filters":
                        return []
                    if method == "create" and kind in kinds and isinstance(args.get("trigger"), str):
                        return Match(args.get("trigger"))
                return None
            case ast.UnaryOp(op=ast.Not(), operand=operand):
                return not value(operand)
            case _:
                try:
                    return ast.literal_eval(node)
                except (TypeError, ValueError):
                    return None

    def walk(body):
        nonlocal remaining
        for stmt in body:
            remaining -= 1
            if remaining < 0:
                raise ValueError("statement limit")
            match stmt:
                case ast.For(target=target, iter=source, body=steps):
                    rows = value(source)
                    if not isinstance(rows, (tuple, list)):
                        continue
                    for row in rows:
                        if isinstance(target, ast.Name):
                            env[target.id] = row
                        elif isinstance(target, (ast.List, ast.Tuple)):
                            for field, part in zip(target.elts, row, strict=True):
                                if isinstance(field, ast.Name):
                                    env[field.id] = part
                        walk(steps)
                case ast.If(test=test, body=yes, orelse=no):
                    result = value(test)
                    if result is None:
                        raise ValueError("unknown condition")
                    walk(yes if result else no)
                case ast.Assign(targets=[ast.Name(id=name)], value=expr):
                    env[name] = value(expr)
                case ast.Assign(targets=[ast.Attribute(
                    value=ast.Attribute(value=base, attr="active"), attr="value"
                )], value=expr):
                    rule = value(base)
                    if isinstance(rule, Rule):
                        rule.active = value(expr) is True
                case ast.Expr(value=expr):
                    value(expr)
                case ast.Return() | ast.Raise() | ast.Break() | ast.Continue() | ast.While():
                    raise ValueError("unsupported control flow")

    walk(tree.body)
    globals_env = env.copy()
    for func in tree.body:
        if isinstance(func, ast.AsyncFunctionDef):
            env = globals_env.copy()
            walk(func.body)
    return list(client.active - client.early), list(client.early)


if __name__ == "__main__":
    print(json.dumps(simulate(*json.load(sys.stdin))))
