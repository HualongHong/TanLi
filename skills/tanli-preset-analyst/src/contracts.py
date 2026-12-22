from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from canonical import canonical_sha256

SKILL_ROOT = Path(__file__).resolve().parents[1]

_METADATA_KEYS = frozenset({"$schema", "$id", "title", "description", "default", "examples", "$comment"})
_SUPPORTED_KEYS = _METADATA_KEYS.union(frozenset({
    "type", "properties", "required", "additionalProperties", "enum", "const",
    "items", "minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum",
    "minLength", "maxLength", "pattern", "minItems", "maxItems", "uniqueItems",
    "oneOf", "anyOf", "allOf",
}))

_TYPE_CHECKS = {
    "object": lambda v: isinstance(v, dict),
    "array": lambda v: isinstance(v, list),
    "string": lambda v: isinstance(v, str),
    "boolean": lambda v: isinstance(v, bool),
    "null": lambda v: v is None,
    "number": lambda v: (isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)),
    "integer": lambda v: ((isinstance(v, int) and not isinstance(v, bool)) or (isinstance(v, float) and v.is_integer() and math.isfinite(v))),
}


class ContractError(ValueError):
    def __init__(self, code: str, message: str, details: Optional[Dict[str, Any]] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}


_ID_SHAPE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._\-]*$")


def _check_declared_id(kind: str, ident: Any) -> None:
    """preset/recipe id 直接拼入文件路径，必须拒绝路径分隔符与 '..' 片段，防止目录穿越读取。"""
    if not isinstance(ident, str) or not _ID_SHAPE_RE.fullmatch(ident) or ".." in ident:
        raise ContractError("INVALID_%s_ID" % kind.upper(), "非法 %s id：%r" % (kind, ident))


def skill_root() -> Path:
    return SKILL_ROOT


def check_supported_schema(schema: Dict[str, Any], path: str = "$") -> None:
    if not isinstance(schema, dict):
        raise ContractError("INVALID_SCHEMA", "schema node must be object at %s" % path)
    for k in schema:
        if k not in _SUPPORTED_KEYS:
            raise ContractError("UNSUPPORTED_SCHEMA_KEYWORD", "unsupported JSON Schema keyword %r at %s" % (k, path))
    if "properties" in schema:
        if not isinstance(schema["properties"], dict):
            raise ContractError("INVALID_SCHEMA", "properties must be object at %s" % path)
        for pk, ps in schema["properties"].items():
            check_supported_schema(ps, "%s.properties.%s" % (path, pk))
    for comb in ("oneOf", "anyOf", "allOf"):
        if comb in schema:
            if not isinstance(schema[comb], list) or not schema[comb]:
                raise ContractError("INVALID_SCHEMA", "%s must be non-empty list at %s" % (comb, path))
            for i, sub in enumerate(schema[comb]):
                check_supported_schema(sub, "%s.%s[%d]" % (path, comb, i))
    if "items" in schema:
        items = schema["items"]
        if isinstance(items, list):
            raise ContractError("UNSUPPORTED_SCHEMA_KEYWORD", "tuple-form items not supported at %s" % path)
        check_supported_schema(items, "%s.items" % path)
    ap = schema.get("additionalProperties", True)
    if isinstance(ap, dict):
        check_supported_schema(ap, "%s.additionalProperties" % path)
    elif not isinstance(ap, bool):
        raise ContractError("INVALID_SCHEMA", "additionalProperties must be bool or schema at %s" % path)


def validate(instance: Any, schema: Dict[str, Any], path: str = "$") -> List[str]:
    errors: List[str] = []
    if not isinstance(schema, dict):
        return ["%s: schema node is not an object" % path]

    for k in schema:
        if k not in _SUPPORTED_KEYS:
            return ["%s: unsupported schema keyword %r (refusing to skip silently)" % (path, k)]

    for comb in ("allOf",):
        if comb in schema:
            for i, sub in enumerate(schema[comb]):
                for e in validate(instance, sub, path):
                    errors.append("%s (via allOf[%d])" % (e, i))
    for comb in ("anyOf", "oneOf"):
        if comb in schema:
            matched = 0
            sub_errs = []
            for sub in schema[comb]:
                se = validate(instance, sub, path)
                if not se:
                    matched += 1
                else:
                    sub_errs.append(se)
            if comb == "anyOf" and matched == 0:
                errors.append("%s: no anyOf branch matched (%s)" % (path, sub_errs[:1]))
            if comb == "oneOf" and matched != 1:
                errors.append("%s: expected exactly one oneOf branch match, got %d" % (path, matched))

    if "type" in schema:
        t = schema["type"]
        tlist = t if isinstance(t, list) else [t]
        ok = False
        for tn in tlist:
            chk = _TYPE_CHECKS.get(tn)
            if chk is None:
                return ["%s: unknown type %r in schema" % (path, tn)]
            if chk(instance):
                ok = True
                break
        if not ok:
            errors.append("%s: expected type %s, got %s" % (path, t, type(instance).__name__))
            return errors

    if "const" in schema and instance != schema["const"]:
        errors.append("%s: value != const %r" % (path, schema["const"]))
    if "enum" in schema:
        if not isinstance(schema["enum"], list):
            return errors + ["%s: enum must be list" % path]
        if not any(instance == ev for ev in schema["enum"]):
            errors.append("%s: value %r not in enum" % (path, instance))

    if isinstance(instance, (int, float)) and not isinstance(instance, bool):
        if "minimum" in schema and instance < schema["minimum"]:
            errors.append("%s: %s < minimum %s" % (path, instance, schema["minimum"]))
        if "maximum" in schema and instance > schema["maximum"]:
            errors.append("%s: %s > maximum %s" % (path, instance, schema["maximum"]))
        if "exclusiveMinimum" in schema and instance <= schema["exclusiveMinimum"]:
            errors.append("%s: %s <= exclusiveMinimum %s" % (path, instance, schema["exclusiveMinimum"]))
        if "exclusiveMaximum" in schema and instance >= schema["exclusiveMaximum"]:
            errors.append("%s: %s >= exclusiveMaximum %s" % (path, instance, schema["exclusiveMaximum"]))

    if isinstance(instance, str):
        if "minLength" in schema and len(instance) < schema["minLength"]:
            errors.append("%s: string shorter than minLength %s" % (path, schema["minLength"]))
        if "maxLength" in schema and len(instance) > schema["maxLength"]:
            errors.append("%s: string longer than maxLength %s" % (path, schema["maxLength"]))
        if "pattern" in schema:
            try:
                if re.search(schema["pattern"], instance) is None:
                    errors.append("%s: string does not match pattern %s" % (path, schema["pattern"]))
            except re.error as exc:
                errors.append("%s: invalid pattern in schema: %s" % (path, exc))

    if isinstance(instance, list):
        if "minItems" in schema and len(instance) < schema["minItems"]:
            errors.append("%s: fewer than minItems %s" % (path, schema["minItems"]))
        if "maxItems" in schema and len(instance) > schema["maxItems"]:
            errors.append("%s: more than maxItems %s" % (path, schema["maxItems"]))
        if schema.get("uniqueItems"):
            seen = set()
            for item in instance:
                try:
                    key = json.dumps(item, sort_keys=True, ensure_ascii=False)
                except TypeError:
                    key = repr(item)
                if key in seen:
                    errors.append("%s: items are not unique" % path)
                    break
                seen.add(key)
        if "items" in schema:
            for i, item in enumerate(instance):
                errors.extend(validate(item, schema["items"], "%s[%d]" % (path, i)))

    if isinstance(instance, dict):
        for req in schema.get("required", []):
            if req not in instance:
                errors.append("%s: missing required property %r" % (path, req))
        props = schema.get("properties", {})
        ap = schema.get("additionalProperties", True)
        for k, v in instance.items():
            if k in props:
                errors.extend(validate(v, props[k], "%s.%s" % (path, k)))
            elif ap is False:
                errors.append("%s: additional property %r not allowed" % (path, k))
            elif isinstance(ap, dict):
                errors.extend(validate(v, ap, "%s.%s" % (path, k)))

    return errors


def assert_valid(instance: Any, schema: Dict[str, Any], schema_name: str = "schema") -> None:
    errs = validate(instance, schema)
    if errs:
        raise ContractError("SCHEMA_VALIDATION_FAILED", "%s failed validation: %s" % (schema_name, "; ".join(errs[:8])), {"errors": errs[:50]})


def load_schema(name: str) -> Dict[str, Any]:
    fname = name if name.endswith(".schema.json") else "%s.schema.json" % name
    p = SKILL_ROOT / "schemas" / fname
    obj = json.loads(p.read_text(encoding="utf-8"))
    check_supported_schema(obj)
    return obj


def all_schema_names() -> List[str]:
    return sorted(p.name[:-len(".schema.json")] for p in (SKILL_ROOT / "schemas").glob("*.schema.json"))


def load_catalog() -> Dict[str, Any]:
    p = SKILL_ROOT / "presets" / "catalog.json"
    return json.loads(p.read_text(encoding="utf-8"))


def load_manifest(preset_id: str) -> Dict[str, Any]:
    _check_declared_id("preset", preset_id)
    p = SKILL_ROOT / "presets" / ("%s.json" % preset_id)
    if not p.is_file():
        raise ContractError("PRESET_NOT_FOUND", "unknown preset id: %s" % preset_id, {"preset_id": preset_id})
    return json.loads(p.read_text(encoding="utf-8"))


def load_recipe(recipe_id: str) -> Dict[str, Any]:
    _check_declared_id("recipe", recipe_id)
    p = SKILL_ROOT / "presets" / "recipes" / ("%s.json" % recipe_id)
    if not p.is_file():
        raise ContractError("RECIPE_NOT_FOUND", "unknown recipe id: %s" % recipe_id)
    return json.loads(p.read_text(encoding="utf-8"))


def schema_sha256(name: str) -> str:
    return canonical_sha256(load_schema(name))
