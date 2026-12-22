from __future__ import annotations

from pathlib import Path
from typing import Any, Dict

from canonical import canonical_sha256, utc_now_iso, with_self_hash
from contracts import assert_valid, load_schema
from fingerprint import inspect_qza_zip
from http_transport import redact_url


def build_provenance_bundle(plan: Dict[str, Any], run_result: Dict[str, Any]) -> Dict[str, Any]:
    prov_prefix = {
        "tanli": "https://tanli.local/ns/",
        "prov": "http://www.w3.org/ns/prov#",
        "xsd": "http://www.w3.org/2001/XMLSchema#",
    }
    entities: Dict[str, Dict[str, Any]] = {}
    activities: Dict[str, Dict[str, Any]] = {}
    agents: Dict[str, Dict[str, Any]] = {
        "tanli:preset_analyst_agent": {"prov:type": "tanli:SkillAgent", "prov:label": "tanli-preset-analyst / preset-runner"},
    }

    inputs_by_port: Dict[str, str] = {}
    for port, h in sorted((plan.get("input_hashes") or {}).items()):
        eid = "tanli:input-%s" % port.replace(":", "_").replace("/", "_")
        entities[eid] = {"prov:type": "tanli:DatasetSnapshot", "tanli:inputPort": port, "tanli:sha256": h}
        inputs_by_port[port] = eid

    act_id = "tanli:activity-%s" % run_result["run_id"]
    activities[act_id] = {
        "prov:type": "tanli:PresetRun",
        "tanli:presetId": run_result["preset_id"],
        "tanli:planId": plan["plan_id"],
        "tanli:planSha256": plan["plan_sha256"],
        "tanli:startedAtTime": run_result.get("started_at"),
        "tanli:endedAtTime": run_result.get("finished_at"),
        "tanli:status": run_result.get("status"),
    }

    used: Dict[str, Dict[str, Any]] = {}
    for i, (port, ent_id) in enumerate(sorted(inputs_by_port.items())):
        uid = "tanli:use-%d" % i
        used[uid] = {"prov:activity": act_id, "prov:entity": ent_id}

    was_generated: Dict[str, Dict[str, Any]] = {}
    was_derived: Dict[str, Dict[str, Any]] = {}
    was_attr: Dict[str, Dict[str, Any]] = {}

    out_dir = Path(run_result.get("_result_dir", "."))
    entities_by_qza_uuid: Dict[str, str] = {}
    for i, o in enumerate(run_result.get("outputs", [])):
        oid = "tanli:output-%d" % i
        entities[oid] = {
            "prov:type": "tanli:RunOutputFile",
            "tanli:name": o.get("name"),
            "tanli:sha256": o.get("sha256"),
        }
        if o.get("provenance_dropped_export"):
            entities[oid]["tanli:provenanceDroppedExport"] = True
        was_generated["tanli:wgb-%d" % i] = {"prov:entity": oid, "prov:activity": act_id}
        was_attr["tanli:attr-%d" % i] = {"prov:entity": oid, "prov:agent": "tanli:preset_analyst_agent"}
        # Link derived-from all plan inputs (and specific QZA parent uuid if recorded)
        derived_parents = [eid for eid in inputs_by_port.values()]
        if o.get("parent_qza_uuid"):
            parent_ent = entities_by_qza_uuid.get(o["parent_qza_uuid"])
            if parent_ent:
                derived_parents = [parent_ent]
        for j, peid in enumerate(derived_parents):
            was_derived["tanli:wdf-%d-%d" % (i, j)] = {"prov:generatedEntity": oid, "prov:usedEntity": peid}

    qza_notes = []
    for j, qa in enumerate(run_result.get("qiime_artifacts", []) or []):
        p = qa.get("path") or qa.get("qza_path")
        uuid_val = qa.get("uuid") or qa.get("qza_uuid") or ("qiime-artifact-%d" % j)
        eid = "qiime:%s" % str(uuid_val).replace("-", "")[:32]
        ent_info = {
            "prov:type": qa.get("semantic_type") or qa.get("type") or "qiime2:Artifact",
            "tanli:qiimeUuid": uuid_val,
            "tanli:sha256": qa.get("sha256"),
        }
        entities[eid] = ent_info
        entities_by_qza_uuid[str(uuid_val)] = eid
        action_chain = qa.get("actions") or []
        if not action_chain and p and Path(str(p)).is_file() and str(p).endswith((".qza", ".qzv")):
            try:
                qinfo = inspect_qza_zip(str(p))
                action_chain = qinfo.get("actions", [])[:30]
                ent_info["tanli:semanticType"] = qinfo.get("type")
                ent_info["tanli:format"] = qinfo.get("format")
            except Exception as exc:
                action_chain = [{"inspect_error": str(exc)[:120]}]
        qza_notes.append({"uuid": uuid_val, "path_name": Path(str(p)).name if p else None,
                          "actions": action_chain[:30], "is_qzv": qa.get("is_qzv", str(p or "").endswith(".qzv"))})
        was_generated.setdefault("tanli:wgb-qza-%d" % j, {"prov:entity": eid, "prov:activity": act_id})

    bundle = {
        "schema_version": "prov-json-shaped/v1",
        "prefix": prov_prefix,
        "entity": entities,
        "activity": activities,
        "agent": agents,
        "used": used,
        "wasGeneratedBy": was_generated,
        "wasDerivedFrom": was_derived,
        "wasAttributedTo": was_attr,
        "qiime_dag_notes": qza_notes,
    }
    bundle = with_self_hash(bundle, "prov_bundle_sha256")
    assert_valid(bundle, load_schema("provenance-bundle-v1"), "provenance-bundle-v1")
    return bundle
