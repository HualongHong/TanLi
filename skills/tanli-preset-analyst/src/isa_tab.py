from __future__ import annotations

import csv
from collections import deque
from pathlib import Path
from typing import Any, Dict, List, Tuple

NODE_KINDS = (
    "Labeled Extract", "Hybridization Assay", "Source", "Sample", "Extract", "Assay", "Scan", "Pool",
)
ATTR_PREFIXES = ("Characteristics[", "Factor Value[", "Parameter Value[", "Comment[")


def _node_kind(header: str) -> str:
    for k in NODE_KINDS:
        if header == "%s Name" % k:
            return k
    return ""


def parse_isa_table_file(path: str) -> Dict[str, Any]:
    p = Path(path)
    with p.open("r", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.reader(f, delimiter="\t"))
    if not rows:
        raise ValueError("empty ISA table file: %s" % path)
    header = rows[0]
    groups: List[Dict[str, Any]] = []
    for idx, h in enumerate(header):
        k = _node_kind(h)
        if k:
            groups.append({"index": idx, "kind": k, "attrs": []})
        else:
            if groups and (any(h.startswith(ap) for ap in ATTR_PREFIXES) or h == "Unit"):
                groups[-1]["attrs"].append((idx, h))
            else:
                # Unrecognized non-attribute column between nodes: treat as comment attribute of preceding node if possible
                if groups:
                    groups[-1]["attrs"].append((idx, h))

    nodes: Dict[str, Dict[str, Any]] = {}
    edges: List[Tuple[str, str]] = []
    anomalies: List[Dict[str, Any]] = []
    for ridx, row in enumerate(rows[1:], start=2):
        seq: List[str] = []
        for g in groups:
            i = g["index"]
            val = row[i].strip() if i < len(row) else ""
            kind = g["kind"]
            if not val:
                anomalies.append({"row": ridx, "code": "EMPTY_NODE_NAME", "kind": kind})
                continue
            key = "%s:%s" % (kind, val)
            seq.append(key)
            if key not in nodes:
                nodes[key] = {"key": key, "kind": kind, "name": val, "characteristics": {}, "factors": {}, "parameters": {}, "comments": {}}
            nd = nodes[key]
            for ai, ah in g["attrs"]:
                aval = row[ai].strip() if ai < len(row) else ""
                if not aval:
                    continue
                if ah.startswith("Characteristics["):
                    field = "characteristics"
                elif ah.startswith("Factor Value["):
                    field = "factors"
                elif ah.startswith("Parameter Value["):
                    field = "parameters"
                else:
                    field = "comments"
                term_name = ah[ah.find("[") + 1:ah.rfind("]")] if "[" in ah and "]" in ah else ah
                prev = nd[field].get(term_name)
                if prev is not None and prev != aval:
                    anomalies.append({"row": ridx, "code": "ATTRIBUTE_VALUE_CONFLICT", "node": key, "field": term_name})
                nd[field][term_name] = aval
        for a, b in zip(seq, seq[1:]):
            if a != b:
                edges.append((a, b))

    uniq_edges = sorted(set(edges))
    return {
        "file": str(p),
        "columns": header,
        "n_rows": len(rows) - 1,
        "n_nodes": len(nodes),
        "nodes": sorted(nodes.values(), key=lambda n: n["key"]),
        "edges": [{"from": a, "to": b} for a, b in uniq_edges],
        "anomalies": anomalies,
    }


def parse_isa_tab_dir(dir_path: str) -> Dict[str, Any]:
    d = Path(dir_path)
    if not d.is_dir():
        raise FileNotFoundError("ISA directory not found: %s" % dir_path)
    s_files = sorted(d.glob("s_*.txt"))
    a_files = sorted(d.glob("a_*.txt"))
    if not s_files and not a_files:
        raise ValueError("no ISA s_*.txt or a_*.txt tables found in %s" % dir_path)

    parsed_s = [parse_isa_table_file(str(p)) for p in s_files]
    parsed_a = [parse_isa_table_file(str(p)) for p in a_files]
    node_map: Dict[str, Dict[str, Any]] = {}
    edge_set = set()
    adj: Dict[str, List[str]] = {}
    rev_adj: Dict[str, List[str]] = {}

    for tbl in parsed_s + parsed_a:
        for n in tbl["nodes"]:
            if n["key"] not in node_map:
                node_map[n["key"]] = n
        for e in tbl["edges"]:
            a, b = e["from"], e["to"]
            edge_set.add((a, b))

    for a, b in sorted(edge_set):
        adj.setdefault(a, []).append(b)
        rev_adj.setdefault(b, []).append(a)

    def reach(start: str, graph: Dict[str, List[str]], target_kind: str) -> List[str]:
        seen = {start}
        q = deque([start])
        found = set()
        while q:
            cur = q.popleft()
            for nxt in graph.get(cur, []):
                if nxt in seen:
                    continue
                seen.add(nxt)
                nd = node_map.get(nxt)
                if nd and nd["kind"] == target_kind:
                    found.add(nd["name"])
                q.append(nxt)
        return sorted(found)

    assay_names = sorted({n["name"] for n in node_map.values() if n["kind"] == "Assay"})
    sample_names = sorted({n["name"] for n in node_map.values() if n["kind"] == "Sample"})

    sample_to_assays: Dict[str, List[str]] = {}
    for s in sample_names:
        skey = "Sample:%s" % s
        ass = reach(skey, adj, "Assay")
        sample_to_assays[s] = ass
    assay_to_samples: Dict[str, List[str]] = {}
    for a in assay_names:
        akey = "Assay:%s" % a
        sams = reach(akey, rev_adj, "Sample")
        assay_to_samples[a] = sams

    warnings = []
    for a, sams in assay_to_samples.items():
        if not sams:
            warnings.append("ISOLATED_ASSAY_WITHOUT_REACHABLE_SAMPLE:%s" % a)
    for s, ass in sample_to_assays.items():
        if not ass:
            warnings.append("SAMPLE_WITHOUT_DOWNSTREAM_ASSAY:%s" % s)

    return {
        "directory": str(d),
        "s_files": [str(p) for p in s_files],
        "a_files": [str(p) for p in a_files],
        "n_nodes": len(node_map),
        "n_edges": len(edge_set),
        "nodes": [node_map[k] for k in sorted(node_map)],
        "edges": [{"from": a, "to": b} for a, b in sorted(edge_set)],
        "sample_to_assays": sample_to_assays,
        "assay_to_samples": assay_to_samples,
        "connection_method": "isa_node_name_graph_reachability_not_row_merge",
        "warnings": warnings,
        "table_anomalies": [an for t in parsed_s + parsed_a for an in t["anomalies"]],
    }
