from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Optional

import jsonschema
from jsonschema.validators import validator_for

_CACHE: Dict[str, Dict[str, Any]] = {}


def find_schemas_dir(runner_config: Optional[Dict[str, Any]] = None) -> Path:
    own_root = Path(__file__).resolve().parents[2]
    cand_own = own_root / "schemas"
    if cand_own.is_dir() and (cand_own / "run-result-v1.schema.json").is_file():
        return cand_own
    if runner_config and runner_config.get("schemas_dir"):
        p = Path(runner_config["schemas_dir"])
        if p.is_dir():
            return p
    if runner_config and runner_config.get("skill_root"):
        p = Path(runner_config["skill_root"]) / "schemas"
        if p.is_dir():
            return p
    if runner_config and runner_config.get("repo_root"):
        p = Path(runner_config["repo_root"]) / "skills" / "tanli-preset-analyst" / "schemas"
        if p.is_dir():
            return p
    raise FileNotFoundError("could not locate skill schemas directory")


def load_schema(name: str, runner_config: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    key = f"{name}::{find_schemas_dir(runner_config)}"
    if key not in _CACHE:
        fname = name if name.endswith(".schema.json") else f"{name}.schema.json"
        _CACHE[key] = json.loads((find_schemas_dir(runner_config) / fname).read_text(encoding="utf-8"))
    return _CACHE[key]


def validate_schema(instance: Any, name: str, runner_config: Optional[Dict[str, Any]] = None) -> None:
    sch = load_schema(name, runner_config)
    cls = validator_for(sch)
    cls.check_schema(sch)
    validator = cls(sch)
    errs = sorted(validator.iter_errors(instance), key=lambda e: list(e.path))
    if errs:
        msgs = [f"{'/'.join(str(x) for x in e.path)}: {e.message}" for e in errs[:8]]
        raise ValueError(f"{name} JSON Schema validation failed: {'; '.join(msgs)}")


def validate_manifests_dir(manifests_dir: Path, schemas_dir: Path) -> int:
    sch = json.loads((schemas_dir / "preset-manifest-v1.schema.json").read_text(encoding="utf-8"))
    v = jsonschema.Draft202012Validator(sch)
    count = 0
    for p in sorted(manifests_dir.glob("*.json")):
        if p.name == "catalog.json":
            continue
        v.validate(json.loads(p.read_text(encoding="utf-8")))
        count += 1
    return count
