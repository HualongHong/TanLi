from __future__ import annotations

import math
from typing import Any, Dict


class DslError(ValueError):
    pass


_ALLOWED_OPS = {
    "var", "const", "and", "or", "not", "eq", "neq", "lt", "le", "gt", "ge",
    "add", "sub", "mul", "div", "in", "contains", "is_null", "is_finite", "count", "len",
}


def eval_dsl(node: Any, context: Dict[str, Any]) -> Any:
    if not isinstance(node, dict):
        return node
    if "var" in node:
        key = node["var"]
        if key not in context:
            return None
        return context[key]
    if "const" in node:
        return node["const"]
    op = node.get("op")
    if op not in _ALLOWED_OPS:
        raise DslError("unsupported DSL operator: %r" % (op,))
    args = node.get("args", [])
    if op == "and":
        vals = [eval_dsl(a, context) for a in args]
        return all(bool(v) for v in vals)
    if op == "or":
        return any(bool(eval_dsl(a, context)) for a in args)
    if op == "not":
        if len(args) != 1:
            raise DslError("not takes 1 arg")
        v = eval_dsl(args[0], context)
        return False if v is None else (not bool(v))
    if op == "is_null":
        return eval_dsl(args[0], context) is None
    if op == "is_finite":
        v = eval_dsl(args[0], context)
        return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
    if op in ("len", "count"):
        v = eval_dsl(args[0], context)
        return len(v) if isinstance(v, (list, dict, str)) else 0

    vals = [eval_dsl(a, context) for a in args]
    if op == "in":
        if len(vals) != 2 or vals[1] is None or vals[0] is None:
            return False
        return vals[0] in vals[1]
    if op == "contains":
        if len(vals) != 2 or vals[0] is None or vals[1] is None:
            return False
        try:
            return vals[1] in vals[0]
        except TypeError:
            return False

    if op in ("eq", "neq"):
        if any(v is None for v in vals):
            return False if op == "eq" else (vals[0] is not None or vals[1] is not None)
        return (vals[0] == vals[1]) if op == "eq" else (vals[0] != vals[1])
    if op in ("lt", "le", "gt", "ge"):
        if len(vals) != 2 or any(v is None or isinstance(v, bool) for v in vals):
            return False
        if not all(isinstance(v, (int, float)) and math.isfinite(v) for v in vals):
            return False
        a, b = vals[0], vals[1]
        if op == "lt":
            return a < b
        if op == "le":
            return a <= b
        if op == "gt":
            return a > b
        return a >= b
    if op in ("add", "sub", "mul", "div"):
        if any(v is None or isinstance(v, bool) or not isinstance(v, (int, float)) for v in vals):
            return None
        if not all(math.isfinite(v) for v in vals):
            return None
        if op == "add":
            r = vals[0] + vals[1]
        elif op == "sub":
            r = vals[0] - vals[1]
        elif op == "mul":
            r = vals[0] * vals[1]
        else:
            if vals[1] == 0:
                return None
            r = vals[0] / vals[1]
        return r if math.isfinite(r) else None
    raise DslError("unreachable op %s" % op)
