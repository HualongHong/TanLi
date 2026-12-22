"""Executed inside official QIIME 2 conda Python (never inside runner venv)."""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path


def clean_val(x):
    try:
        import pandas as pd
        if pd.isna(x):
            return None
    except Exception:
        pass
    if isinstance(x, bool):
        return x
    if isinstance(x, (int,)):
        return int(x)
    if isinstance(x, float):
        return x if math.isfinite(x) else None
    try:
        import numpy as np
        if isinstance(x, np.integer):
            return int(x)
        if isinstance(x, np.floating):
            f = float(x)
            return f if math.isfinite(f) else None
        if isinstance(x, np.bool_):
            return bool(x)
    except Exception:
        pass
    return str(x)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--mode", required=True)
    p.add_argument("--out-json", required=True)
    p.add_argument("--input", action="append", default=[])
    p.add_argument("--tsv-out")
    p.add_argument("--biom-out")
    p.add_argument("--manifest-json")
    p.add_argument("--extra", action="append", default=[])
    args = p.parse_args()

    import numpy as np
    import pandas as pd
    import qiime2
    import biom

    out = {}
    if args.mode == "tsv_to_biom_hdf5":
        # args.input[0] is TSV count table path; feature IDs in col 0 (header #OTU ID or first col)
        tsv_p = args.input[0]
        lines = [l for l in Path(tsv_p).read_text(encoding="utf-8").splitlines() if l.strip()]
        hdr_idx = 0
        for i, l in enumerate(lines[:5]):
            if l.startswith("#OTU ID") or l.startswith("#Feature ID"):
                hdr_idx = i
                break
        header = lines[hdr_idx].split("\t")
        feat_ids = []
        sample_ids = header[1:]
        cols_vals = []
        for l in lines[hdr_idx + 1:]:
            if l.startswith("#"):
                continue
            parts = l.split("\t")
            feat_ids.append(parts[0])
            cols_vals.append([float(x) for x in parts[1:]])
        arr = np.array(cols_vals, dtype=np.int64)  # features x samples
        tbl = biom.Table(arr, np.array(feat_ids, dtype=object), np.array(sample_ids, dtype=object))
        import h5py
        with h5py.File(args.biom_out, "w") as hf:
            tbl.to_hdf5(hf, "tanli-preset-analyst TSV import")
        out = {"feature_count": len(feat_ids), "sample_count": len(sample_ids), "biom_out": args.biom_out}

    elif args.mode == "read_feature_table":
        art = qiime2.Artifact.load(args.input[0])
        tbl = art.view(biom.Table)
        df = tbl.to_dataframe(dense=True)  # rows = features, cols = samples
        out = {
            "uuid": str(art.uuid),
            "type": str(art.type),
            "format": art.format.__class__.__name__,
            "feature_ids": [str(x) for x in df.index.tolist()],
            "sample_ids": [str(x) for x in df.columns.tolist()],
            "values": [[clean_val(v) for v in row] for row in df.values.tolist()],
            "shape_features_x_samples": [int(df.shape[0]), int(df.shape[1])],
        }

    elif args.mode == "read_alpha_vector":
        art = qiime2.Artifact.load(args.input[0])
        s = art.view(pd.Series)
        out = {
            "uuid": str(art.uuid),
            "type": str(art.type),
            "ids": [str(x) for x in s.index.tolist()],
            "values": [clean_val(v) for v in s.values.tolist()],
        }

    elif args.mode == "read_distance_matrix":
        from skbio.stats.distance import DistanceMatrix
        art = qiime2.Artifact.load(args.input[0])
        dm = art.view(DistanceMatrix)
        out = {
            "uuid": str(art.uuid),
            "type": str(art.type),
            "ids": [str(x) for x in list(dm.ids)],
            "values": [[clean_val(v) for v in row] for row in dm.data.tolist()],
        }

    elif args.mode == "read_metadata_df":
        art = qiime2.Artifact.load(args.input[0])
        df = art.view(pd.DataFrame)
        out = {
            "uuid": str(art.uuid),
            "type": str(art.type),
            "columns": [str(c) for c in df.columns.tolist()],
            "index_name": str(df.index.name or "sample-id"),
            "records": [{str(k): clean_val(v) for k, v in row.items()} for row in df.reset_index().to_dict(orient="records")],
            "index_values": [str(x) for x in df.index.tolist()],
        }

    elif args.mode == "read_taxonomy":
        art = qiime2.Artifact.load(args.input[0])
        try:
            df = art.view(pd.DataFrame)
            if isinstance(df.index, pd.Index) and df.index.name is None and len(df.columns) >= 1:
                recs = []
                for idx, row in df.iterrows():
                    r = {"feature_id": str(idx)}
                    for k, v in row.items():
                        r[str(k)] = clean_val(v)
                    recs.append(r)
                cols = ["feature_id"] + [str(c) for c in df.columns.tolist()]
            else:
                df2 = df.reset_index()
                id_col = str(df2.columns[0])
                tax_col = str(df2.columns[1]) if len(df2.columns) >= 2 else id_col
                recs = []
                for r in df2.to_dict(orient="records"):
                    rr = {str(k): clean_val(v) for k, v in r.items()}
                    rr["feature_id"] = str(r.get(id_col))
                    rr["taxon"] = clean_val(r.get(tax_col))
                    recs.append(rr)
                cols = ["feature_id", "taxon"] + [str(c) for c in df2.columns.tolist() if str(c) not in ("feature_id", "taxon")]
        except Exception:
            m = art.view(qiime2.Metadata).to_dataframe()
            recs = []
            cols = ["feature_id"] + [str(c) for c in m.columns.tolist()]
            for idx, row in m.iterrows():
                r = {"feature_id": str(idx)}
                for k, v in row.items():
                    r[str(k)] = clean_val(v)
                recs.append(r)
        out = {"uuid": str(art.uuid), "type": str(art.type), "columns": cols, "records": recs}

    elif args.mode == "read_ancombc2_slices":
        from q2_composition._format import ANCOMBC2SliceMapping
        art = qiime2.Artifact.load(args.input[0])
        slices = art.view(ANCOMBC2SliceMapping)
        sd = {}
        for k, df in slices.items():
            if not isinstance(df, pd.DataFrame):
                continue
            cols = [str(c) for c in df.columns.tolist()]
            taxa = [str(x) for x in df["taxon"].tolist()] if "taxon" in df.columns else [str(x) for x in df.index.tolist()]
            col_attrs = {}
            vals = {}
            for c in df.columns:
                extra = {}
                try:
                    scol = df[c]
                    ex = scol.attrs.get("extra") if hasattr(scol, "attrs") else None
                    if ex:
                        extra = dict(ex)
                except Exception:
                    pass
                col_attrs[str(c)] = extra
                vals[str(c)] = [clean_val(v) for v in df[c].tolist()]
            sd[str(k)] = {"taxa": taxa, "columns": cols, "col_attrs": col_attrs, "values": vals}
        intercepts = getattr(slices, "intercepts", [])
        try:
            intercepts_list = sorted(list(intercepts)) if not isinstance(intercepts, list) else list(intercepts)
        except Exception:
            intercepts_list = []
        out = {
            "uuid": str(art.uuid),
            "type": str(art.type),
            "slices": sd,
            "slice_names_present": sorted(sd.keys()),
            "has_diff_robust": "diff_robust" in sd,
            "intercepts": intercepts_list,
        }

    elif args.mode == "read_pcoa":
        from skbio.stats.ordination import OrdinationResults
        art = qiime2.Artifact.load(args.input[0])
        ors = art.view(OrdinationResults)
        s = ors.samples
        out = {
            "uuid": str(art.uuid),
            "ids": [str(x) for x in s.index.tolist()],
            "columns": [str(c) for c in s.columns.tolist()],
            "values": [[clean_val(v) for v in row] for row in s.values.tolist()],
            "proportion_explained": [clean_val(v) for v in list(ors.proportion_explained)[:len(s.columns)]],
        }

    elif args.mode == "read_generic_feature_table_or_df":
        art = qiime2.Artifact.load(args.input[0])
        obj = None
        try:
            df = art.view(pd.DataFrame)
            if isinstance(df, pd.Series):
                df = df.to_frame(name="value")
        except Exception:
            try:
                tbl = art.view(biom.Table)
                df = tbl.to_dataframe(dense=True)
            except Exception:
                m = art.view(qiime2.Metadata).to_dataframe()
                df = m
        df2 = df.reset_index()
        cols = [str(c) for c in df2.columns.tolist()]
        recs = [{str(k): clean_val(v) for k, v in row.items()} for row in df2.to_dict(orient="records")]
        out = {"uuid": str(art.uuid), "type": str(art.type), "columns": cols, "records": recs}

    elif args.mode == "read_diversity_bundle":
        manifest = json.loads(Path(args.manifest_json).read_text(encoding="utf-8"))
        from skbio.stats.distance import DistanceMatrix
        from skbio.stats.ordination import OrdinationResults
        out = {"items": {}}
        for item in manifest:
            key = item["key"]
            kind = item["kind"]
            art = qiime2.Artifact.load(item["path"])
            if kind == "table":
                tbl = art.view(biom.Table)
                df = tbl.to_dataframe(dense=True)
                out["items"][key] = {
                    "kind": "table", "uuid": str(art.uuid), "type": str(art.type),
                    "feature_ids": [str(x) for x in df.index.tolist()],
                    "sample_ids": [str(x) for x in df.columns.tolist()],
                    "values": [[clean_val(v) for v in row] for row in df.values.tolist()],
                }
            elif kind == "alpha":
                s = art.view(pd.Series)
                out["items"][key] = {
                    "kind": "alpha", "uuid": str(art.uuid), "type": str(art.type),
                    "ids": [str(x) for x in s.index.tolist()],
                    "values": [clean_val(v) for v in s.values.tolist()],
                }
            elif kind == "dm":
                dm = art.view(DistanceMatrix)
                out["items"][key] = {
                    "kind": "dm", "uuid": str(art.uuid), "type": str(art.type),
                    "ids": [str(x) for x in list(dm.ids)],
                    "values": [[clean_val(v) for v in row] for row in dm.data.tolist()],
                }
            elif kind == "pcoa":
                ors = art.view(OrdinationResults)
                s = ors.samples
                out["items"][key] = {
                    "kind": "pcoa", "uuid": str(art.uuid), "type": str(art.type),
                    "ids": [str(x) for x in s.index.tolist()],
                    "columns": [str(c) for c in s.columns.tolist()],
                    "values": [[clean_val(v) for v in row] for row in s.values.tolist()],
                    "proportion_explained": [clean_val(v) for v in list(ors.proportion_explained)[:len(s.columns)]],
                }
            else:
                raise RuntimeError(f"unknown bundle item kind: {kind}")

    else:
        raise SystemExit(f"unknown helper mode: {args.mode}")

    Path(args.out_json).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out_json).write_text(json.dumps(out, ensure_ascii=False, allow_nan=False), encoding="utf-8")


if __name__ == "__main__":
    main()
