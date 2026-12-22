from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Set, Tuple

_SAFE_ID_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_FORBIDDEN_TOKENS = (";", "`", "system(", "source(", "library(", "require(", "$", "{", "}", "\n", "\r", "\\", "://", "<-", "=>")
_SMOOTH_BS_WHITELIST = {"tp", "cr", "cs", "ts", "cc", "bs", "ps", "re", "so", "sos", "gp"}
_TERM_KINDS = {"main", "interaction", "smooth", "tensor", "random_intercept", "offset"}


class ModelSpecError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def assert_no_injection(text: str, where: str = "field") -> None:
    if not isinstance(text, str):
        raise ModelSpecError("INVALID_SPEC_FIELD", "%s must be string" % where)
    low = text.lower()
    for tok in _FORBIDDEN_TOKENS:
        if tok.lower() in low:
            raise ModelSpecError("FORMULA_INJECTION_REJECTED", "forbidden token %r in %s" % (tok, where))


def make_safe_aliases(column_names: List[str]) -> Tuple[Dict[str, str], Dict[str, str]]:
    """Deterministically map arbitrary column names to unique R/Python-safe ASCII identifiers.

    Protects both formula injection and QIIME ANCOM-BC2's internal string-replace rename pass.
    """
    out: Dict[str, str] = {}
    rev: Dict[str, str] = {}
    used: Set[str] = set()
    for i, col in enumerate(column_names):
        if not isinstance(col, str) or not col:
            raise ModelSpecError("INVALID_COLUMN_NAME", "column names must be non-empty strings")
        base = col if _SAFE_ID_RE.match(col) else None
        if base is None or base in used:
            slug = re.sub(r"[^A-Za-z0-9]+", "_", col).strip("_")
            cand = "v_%s" % slug if slug and re.match(r"^[A-Za-z]", slug) else "v_%d" % (i + 1)
            if _SAFE_ID_RE.match(cand) is None:
                cand = "v_%d" % (i + 1)
            k = 1
            final = cand
            while final in used:
                k += 1
                final = "%s_%d" % (cand, k)
            base = final
        used.add(base)
        out[col] = base
        rev[base] = col
    return out, rev


def _col(name: Any, allowed: Set[str], aliases: Dict[str, str]) -> str:
    if not isinstance(name, str):
        raise ModelSpecError("INVALID_COLUMN_NAME", "column reference must be a string")
    assert_no_injection(name, "column name")
    if allowed is not None and name not in allowed:
        raise ModelSpecError("COLUMN_NOT_IN_WHITELIST", "column %r is not in metadata/input column whitelist" % name)
    return aliases.get(name, name)


def _compile_term(term: Dict[str, Any], allowed: Set[str], aliases: Dict[str, str], target: str) -> str:
    if not isinstance(term, dict):
        raise ModelSpecError("INVALID_TERM", "each term must be an object")
    kind = term.get("kind", "main")
    if kind not in _TERM_KINDS:
        raise ModelSpecError("UNKNOWN_TERM_KIND", "unknown term kind %r" % kind)
    cols = term.get("columns") or ([term["column"]] if "column" in term else [])
    if not isinstance(cols, list) or not cols:
        raise ModelSpecError("EMPTY_TERM_COLUMNS", "term of kind %s requires non-empty columns" % kind)
    cnames = [_col(c, allowed, aliases) for c in cols]

    if kind == "main":
        if len(cnames) != 1:
            raise ModelSpecError("INVALID_TERM_ARITY", "main term takes exactly one column")
        return cnames[0]
    if kind == "interaction":
        if len(cnames) < 2:
            raise ModelSpecError("INVALID_TERM_ARITY", "interaction term needs >=2 columns")
        sep = " * " if term.get("full_factorial", True) else " : "
        return sep.join(cnames)
    if kind == "offset":
        if len(cnames) != 1:
            raise ModelSpecError("INVALID_TERM_ARITY", "offset term takes one column")
        if target in ("mgcv", "glm", "ancombc2", "lme4"):
            return "offset(%s)" % cnames[0]
        return "offset_%s" % cnames[0]
    if kind == "random_intercept":
        if target == "ancombc2":
            raise ModelSpecError("RANDOM_INTERCEPT_SEPARATE_PARAM", "pass random intercept via random_effects_formula for ANCOM-BC2")
        if target not in ("lme4", "piecewiseSEM"):
            if target == "mgcv":
                return "s(%s, bs='re')" % cnames[0]
            raise ModelSpecError("UNSUPPORTED_RANDOM_EFFECT", "random_intercept not supported for target %s" % target)
        return "(1 | %s)" % cnames[0]
    if kind == "smooth":
        bs = term.get("bs", "tp")
        if bs not in _SMOOTH_BS_WHITELIST:
            raise ModelSpecError("UNSUPPORTED_BS", "bs %r not in whitelist %s" % (bs, sorted(_SMOOTH_BS_WHITELIST)))
        if target != "mgcv":
            raise ModelSpecError("SMOOTH_REQUIRES_MGCV", "smooth terms require target='mgcv'")
        k = term.get("k")
        args = [cnames[0]]
        if k is not None:
            if not isinstance(k, int) or k < 3:
                raise ModelSpecError("INVALID_SMOOTH_K", "smooth k must be integer >= 3")
            args.append("k=%d" % k)
        args.append('bs="%s"' % bs)
        if "by" in term and term["by"]:
            by_c = _col(term["by"], allowed, aliases)
            args.append("by=%s" % by_c)
        return "s(%s)" % ", ".join(args)
    if kind == "tensor":
        if target != "mgcv":
            raise ModelSpecError("TENSOR_REQUIRES_MGCV", "tensor smooth terms require target='mgcv'")
        fn = term.get("smooth_type", "te")
        if fn not in ("te", "ti"):
            raise ModelSpecError("INVALID_TENSOR_TYPE", "smooth_type must be 'te' or 'ti'")
        args = list(cnames)
        k = term.get("k")
        if k is not None:
            if not isinstance(k, int) or k < 3:
                raise ModelSpecError("INVALID_SMOOTH_K", "tensor k must be integer >= 3")
            args.append("k=%d" % k)
        bs = term.get("bs", "cr")
        if bs not in _SMOOTH_BS_WHITELIST:
            raise ModelSpecError("UNSUPPORTED_BS", "tensor bs %r not allowed" % bs)
        args.append('bs="%s"' % bs)
        return "%s(%s)" % (fn, ", ".join(args))
    raise ModelSpecError("UNKNOWN_TERM_KIND", "unhandled term kind %s" % kind)


def compile_r_formula(model_spec: Dict[str, Any], allowed_columns: List[str],
                      target: str = "glm", rhs_only: bool = False,
                      random_effects_terms: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    if not isinstance(model_spec, dict):
        raise ModelSpecError("INVALID_MODEL_SPEC", "model_spec must be object")
    allowed = set(allowed_columns)
    raw_cols = set(allowed_columns)
    # Gather columns referenced in spec to extend safe alias mapping without losing whitelist check
    referenced: List[str] = []
    for t in model_spec.get("terms", []):
        if isinstance(t, dict):
            if "column" in t:
                referenced.append(t["column"])
            for c in t.get("columns") or []:
                referenced.append(c)
            if t.get("by"):
                referenced.append(t["by"])
    outcome = model_spec.get("outcome")
    if outcome is not None:
        referenced.append(outcome)
        if allowed and outcome not in allowed:
            raise ModelSpecError("OUTCOME_NOT_IN_WHITELIST", "outcome %r not in whitelist" % outcome)
    for c in referenced:
        assert_no_injection(c, "spec column")

    all_cols_for_alias = list(dict.fromkeys(list(allowed_columns) + [c for c in referenced if c not in allowed]))
    aliases, rev_aliases = make_safe_aliases(all_cols_for_alias)

    parts: List[str] = []
    for t in model_spec.get("terms", []):
        if t.get("kind") == "offset" and target == "python_glm":
            parts.append(t["columns"][0] if "columns" in t else t["column"])
        else:
            parts.append(_compile_term(t, allowed, aliases, target))

    rhs = " + ".join(parts) if parts else "1"
    if "~" in rhs:
        raise ModelSpecError("FORMULA_INJECTION_REJECTED", "compiled RHS must never contain '~'")

    if target == "ancombc2":
        fixed_rhs = rhs
        re_terms = []
        for t in (random_effects_terms or []):
            re_terms.append(_compile_term(t, allowed, aliases, "lme4").replace("offset", "offset"))
        formula_full = None
        return {
            "fixed_effects_formula": fixed_rhs,
            "random_effects_formula": (" + ".join(re_terms) if re_terms else None),
            "rhs_only": True,
            "aliases": aliases,
            "reverse_aliases": rev_aliases,
        }

    full = "%s ~ %s" % (_col(outcome, allowed, aliases), rhs) if outcome else rhs
    return {
        "formula": None if rhs_only else full,
        "rhs": rhs,
        "aliases": aliases,
        "reverse_aliases": rev_aliases,
    }


def check_dag_has_directed_cycle(nodes: List[str], edges: List[Tuple[str, str]]) -> Optional[List[str]]:
    adj: Dict[str, List[str]] = {n: [] for n in nodes}
    for u, v in edges:
        if u not in adj or v not in adj:
            raise ModelSpecError("UNKNOWN_GRAPH_NODE", "edge references unknown node (%s -> %s)" % (u, v))
        adj[u].append(v)
    color = {n: 0 for n in nodes}  # 0 white, 1 gray, 2 black
    stack: List[str] = []

    def dfs(u: str) -> Optional[List[str]]:
        color[u] = 1
        stack.append(u)
        for w in adj[u]:
            if color[w] == 1:
                idx = stack.index(w)
                return stack[idx:] + [w]
            if color[w] == 0:
                found = dfs(w)
                if found is not None:
                    return found
        stack.pop()
        color[u] = 2
        return None

    for n in nodes:
        if color[n] == 0:
            cyc = dfs(n)
            if cyc is not None:
                return cyc
    return None
