"""Roof-ignore: keep a country's unmapped rooftop PV from being trained as background.

Where OSM maps few of a country's rooftop arrays, its training chips teach every unmapped one
as background, and a localized model repeats them up to 8 times (the label audit of
2026-10-30: about 10 unmapped rooftop arrays per mapped one in Vietnam, about 0.1 in France).
This finds the confident detections of the released model (v28) on a country's training chips
that no label touches, keeps those lying on a building footprint (VIDA), and can burn them as
ignore (-1, with a one-pixel ring), so the loss neither rewards nor punishes them. The France
loop's `ign: roof` arm did the same (scripts/france_loop/variants.py) and did nothing there,
where the labels are nearly complete.

    mine    v28 over the train chips of the AOI's chip sets (its own, and its hard negatives
            when they exist): blobs p >= 0.5, >= 4 px, touching no label or ignore pixel, and
            the share of each on a VIDA footprint (on_roof: >= 0.3). Needs the GPU; the
            caller holds data/.gpu.lock. -> data/<aoi>_training/roof/blobs.parquet
    audit   the label audit's measure: roof-blob pixels per labelled PV pixel in the same
            chips (FLAG_SHARE and above flags the country), plus a Sentinel-2-only page and
            contact sheets of SAMPLE random roof blobs. -> audit.json, review/
    apply   writes data/chips/<set>_roofign/ (an index whose train rows point at masks with
            the roof blobs as ignore; val, buffer and image paths untouched) for each set.
    tally   counts the review page's export and says what the rule makes of it.
    train-config  the country's training config with the size-weighted Tversky loss.

Measured when this was written (v28 blobs, 2026-11-28 recipe test): roof-blob pixels per
labelled PV pixel in the training chips, Slovenia 0.61, Greece 0.025, Hungary 0.013.

The switch itself is per country, `roof_ignore` in configs/country_training.yaml, read by
scripts/run_country_compute.sh: on, the chain merges the `_roofign` sets and trains with the
size-weighted Tversky loss. The rule for turning it on is in that file.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(REPO / "scripts"))

V28 = REPO / "data/models/v28_resnet50_south_africa/last.ckpt"
PROB = 0.5
MIN_PX = 4
ROOF_SHARE = 0.3       # a blob counts as on a roof with this share of it on a footprint
FLAG_SHARE = 0.20      # roof-blob pixels per labelled PV pixel that flag a country
SAMPLE, SEED = 30, 20261203
SIZE_POWER = 0.5       # v29's size-weighted Tversky (earthpv.losses.SizeWeightedTversky)


def training_dir(aoi: str) -> Path:
    return REPO / "data" / f"{aoi}_training"


def iso3(aoi: str) -> str:
    from earthpv.config import Settings

    return Settings.load().aois[aoi]["division"]["iso3"]


def predict_chips(ckpt, image_paths: list[str], batch: int = 16):
    """float32 PV probability per chip, as fair_score/evaluate compute it."""
    import rasterio
    import torch
    from torch.utils.data import DataLoader, Dataset

    from earthpv.infer import load_model

    class DS(Dataset):
        def __len__(self):
            return len(image_paths)

        def __getitem__(self, i):
            p = image_paths[i]
            with rasterio.open(p if str(p).startswith("/") else REPO / p) as s:
                return torch.from_numpy(s.read().astype("float32") / 10000.0)

    task, device, _ = load_model(Path(ckpt), task_type="segmentation")
    for x in DataLoader(DS(), batch_size=batch, num_workers=4):
        x = x.to(device)
        with torch.no_grad(), torch.autocast(device_type=device, enabled=device == "cuda"):
            out = task(x)
            logits = out.output if hasattr(out, "output") else out
            p = torch.softmax(logits.float(), 1)[:, 1]
        yield from p.float().cpu().numpy()
    del task
    torch.cuda.empty_cache()


def _sets(aoi: str, given: list[str] | None) -> list[str]:
    if given:
        return given
    out = [aoi]
    if (REPO / "data" / "chips" / f"{aoi}_hard_neg" / "index.parquet").exists():
        out.append(f"{aoi}_hard_neg")
    return out


def _abs(p: str) -> Path:
    return Path(p) if str(p).startswith("/") else REPO / p


def cmd_mine(a) -> int:
    import geopandas as gpd
    import rasterio
    import rasterio.features
    from scipy import ndimage
    from shapely.geometry import shape as shp_shape
    from shapely.ops import unary_union

    from earthpv.buildings import fetch_vida_near

    out = training_dir(a.aoi) / "roof" / "blobs.parquet"
    if out.exists() and not a.force:
        print(f"{out} exists")
        return 0
    four = ndimage.generate_binary_structure(2, 1)
    rows, stats = [], {}
    for cs in _sets(a.aoi, a.chips):
        idx = pd.read_parquet(REPO / "data" / "chips" / cs / "index.parquet")
        tr = idx[idx.split == "train"].reset_index(drop=True)
        lab_px = 0
        for i, prob in enumerate(predict_chips(a.checkpoint, tr.image.tolist())):
            c = tr.iloc[i]
            with rasterio.open(_abs(c["mask"])) as s:
                mask, t, crs = s.read(1), s.transform, s.crs
            lab_px += int((mask == 1).sum())
            lab, n = ndimage.label(prob >= PROB, structure=four)
            if not n:
                continue
            touched = ndimage.binary_dilation(mask != 0, structure=four)
            for k in range(1, n + 1):
                comp = lab == k
                if comp.sum() < MIN_PX or (comp & touched).any():
                    continue
                geoms = [shp_shape(g) for g, v in rasterio.features.shapes(
                    comp.astype("uint8"), mask=comp, transform=t, connectivity=4) if v == 1]
                rows.append(dict(chip_set=cs, chip_id=c.chip_id, k=k, n_px=int(comp.sum()),
                                 meanprob=float(prob[comp].mean()),
                                 px=np.flatnonzero(comp).astype("int32").tolist(),
                                 crs=str(crs), geometry=unary_union(geoms)))
        stats[cs] = {"train_chips": len(tr), "labelled_px": lab_px}
        print(f"{cs}: {len(tr)} train chips, {lab_px:,} labelled PV px", flush=True)
    out.parent.mkdir(parents=True, exist_ok=True)
    (out.parent / "mine_stats.json").write_text(json.dumps(
        {"checkpoint": str(a.checkpoint), "prob": PROB, "min_px": MIN_PX, "sets": stats}, indent=1))
    if not rows:
        pd.DataFrame(columns=["chip_set", "chip_id", "k", "n_px", "meanprob", "px", "roof_share",
                              "on_roof"]).to_parquet(out)
        print("no unlabelled blobs")
        return 0
    b = pd.DataFrame(rows)
    parts = [gpd.GeoDataFrame(g, geometry="geometry", crs=crs).to_crs(4326)
             for crs, g in b.groupby("crs")]
    b = gpd.GeoDataFrame(pd.concat(parts).sort_index(), geometry="geometry", crs=4326)
    bld = fetch_vida_near(b.geometry, iso3(a.aoi), buffer_m=0.0, progress=False)
    utm = b.estimate_utm_crs()
    bl = gpd.GeoDataFrame(geometry=bld.geometry, crs=bld.crs or 4326).to_crs(utm)
    bb = b.to_crs(utm)
    share = np.zeros(len(bb))
    for j, g in enumerate(bb.geometry):
        cand = bl.geometry.iloc[bl.sindex.query(g, predicate="intersects")]
        if len(cand):
            share[j] = cand.intersection(g).area.sum() / max(g.area, 1.0)
    b["roof_share"] = np.clip(share, 0, 1)
    b["on_roof"] = b.roof_share >= ROOF_SHARE
    b.drop(columns=["crs"]).to_parquet(out)
    print(f"{len(b)} unlabelled blobs, {int(b.on_roof.sum())} on a roof -> {out}")
    return 0


ROOF_GUIDE = r"""      <p><b>Judge on these three Sentinel-2 panels alone.</b> They are free Copernicus data,
        the imagery the model read. A verdict taken from Google, Bing, Esri or Mapbox imagery
        cannot be used: their terms do not allow it.</p>
      <p>Each outline is a confident detection of the released model on a building in this
        country's training chips, where OpenStreetMap maps no solar. Trained as it is, every
        one is taught as background. The question is whether most of them are panels.</p>
      <ul>
        <li><b>PV</b>: an even dark blue-grey patch with straight edges on the roof, darker
          than the roof around it, dark purple in the false colour.</li>
        <li><b>Not PV</b>: plainly something else at 10 m: a greenhouse, a tank, a yard,
          water or a field beside the building.</li>
        <li><b>Unsure</b>: 10 m pixels cannot settle it, as on most roofs (a dark metal or tar
          roof and a roof full of panels look alike). This is the usual answer here.</li>
        <li><b>Bright roof</b>: not PV, a white or light metal roof.</li>
      </ul>
      <p>Keys: <kbd>1</kbd> PV, <kbd>2</kbd> Not PV, <kbd>3</kbd> unsure, <kbd>4</kbd> bright
        roof, <kbd>&larr;</kbd> <kbd>&rarr;</kbd> step, <kbd>n</kbd> note. Export, then run
        <code>pixi run python scripts/roof_ignore.py tally --aoi __AOI__ --verdicts &lt;the
        export&gt;</code>.</p>"""


def cmd_audit(a) -> int:
    import geopandas as gpd

    from s2_object_review import draw

    d = training_dir(a.aoi) / "roof"
    b = gpd.read_parquet(d / "blobs.parquet")
    ms = json.loads((d / "mine_stats.json").read_text())
    own = ms["sets"].get(a.aoi, {})
    lab_px = own.get("labelled_px", 0)
    mine_own = b[b.chip_set == a.aoi] if len(b) else b
    roof = mine_own[mine_own.on_roof] if len(mine_own) else mine_own
    roof_px = int(roof.n_px.sum()) if len(roof) else 0
    share = roof_px / lab_px if lab_px else None
    n_chips = own.get("train_chips", 0)
    res = {"aoi": a.aoi, "checkpoint": ms["checkpoint"], "train_chips": n_chips,
           "labelled_px": lab_px, "unlabelled_blobs": int(len(mine_own)),
           "roof_blobs": int(len(roof)), "roof_blob_px": roof_px,
           "roof_px_per_labelled_px": round(share, 4) if share is not None else None,
           "roof_blobs_per_100_chips": round(100 * len(roof) / n_chips, 1) if n_chips else None,
           "flag_share": FLAG_SHARE,
           "flagged": bool(share is not None and share >= FLAG_SHARE)}
    if len(roof):
        rng = np.random.default_rng(SEED)
        pick = roof.iloc[np.sort(rng.choice(len(roof), size=min(SAMPLE, len(roof)),
                                            replace=False))].copy()
        pick["code"] = [f"r{i:02d}" for i in range(1, len(pick) + 1)]
        pick["label"] = [f"{n * 100:,} m² · p {p:.2f} · {s:.0%} on a footprint"
                         for n, p, s in zip(pick.n_px, pick.meanprob, pick.roof_share)]
        pick[["code", "chip_set", "chip_id", "k", "n_px", "meanprob", "roof_share",
              "geometry"]].to_parquet(d / "review_sample.parquet")
        page = draw(a.aoi, pick, d / "review", f"Unmapped roof detections: {a.aoi}",
                    ROOF_GUIDE.replace("__AOI__", a.aoi), store=f"roof_audit_{a.aoi}_{SEED}",
                    export_name=f"roof_audit_{a.aoi}.csv")
        res["review_page"] = str(page) if page else None
    (d / "audit.json").write_text(json.dumps(res, indent=1))
    print(json.dumps(res, indent=1))
    if res["flagged"]:
        print(f"FLAG: {a.aoi}'s training chips hold {share:.2f} unlabelled roof-blob pixels per "
              f"labelled PV pixel (>= {FLAG_SHARE}): look at the review page, then decide "
              "roof_ignore in configs/country_training.yaml")
    return 0


def cmd_apply(a) -> int:
    import rasterio
    from scipy import ndimage

    d = training_dir(a.aoi) / "roof"
    b = pd.read_parquet(d / "blobs.parquet", columns=["chip_set", "chip_id", "px", "on_roof"])
    b = b[b.on_roof] if len(b) else b
    four = ndimage.generate_binary_structure(2, 1)
    summary = {}
    for cs in _sets(a.aoi, a.chips):
        src = REPO / "data" / "chips" / cs / "index.parquet"
        out = REPO / "data" / "chips" / f"{cs}_roofign"
        (out / "masks").mkdir(parents=True, exist_ok=True)
        idx = pd.read_parquet(src)
        mine = b[b.chip_set == cs]
        rows = idx.set_index("chip_id")
        changed, px_ign = {}, 0
        for cid, g in mine.groupby("chip_id"):
            r = rows.loc[cid]
            r = r.iloc[0] if isinstance(r, pd.DataFrame) else r
            if r["split"] != "train":
                continue
            with rasterio.open(_abs(r["mask"])) as s:
                m, prof = s.read(1), s.profile
            before = int((m == -1).sum())
            for px in g.px:
                comp = np.zeros(m.size, bool)
                comp[np.asarray(px, dtype=np.int64)] = True
                comp = comp.reshape(m.shape)
                ring = ndimage.binary_dilation(comp, structure=four) & ~comp
                m[(comp | ring) & (m == 0)] = -1
            px_ign += int((m == -1).sum()) - before
            p = out / "masks" / f"{cid}.tif"
            with rasterio.open(p, "w", **prof) as dst:
                dst.write(m, 1)
            changed[cid] = str(p.relative_to(REPO))
        sel = idx.chip_id.isin(changed) & (idx.split == "train")
        idx.loc[sel, "mask"] = idx.loc[sel, "chip_id"].map(changed)
        idx.to_parquet(out / "index.parquet")
        summary[cs] = {"masks_changed": len(changed), "pixels_to_ignore": px_ign,
                       "train_rows": int((idx.split == "train").sum())}
        print(f"{cs}: {len(changed)} train masks, {px_ign:,} px now ignore -> {out}")
    (d / "apply.json").write_text(json.dumps(summary, indent=1))
    return 0


def cmd_tally(a) -> int:
    from s2_object_review import tally

    t = tally(a.verdicts)
    audit = training_dir(a.aoi) / "roof" / "audit.json"
    au = json.loads(audit.read_text()) if audit.exists() else {}
    # The rule (configs/country_training.yaml): flagged by the audit, and the Sentinel-2 look
    # finds fewer than a third of the sample plainly not PV. 10 m pixels rarely settle a roof,
    # so the look can only veto (greenhouses, tanks, bright roofs), not confirm.
    veto = t["not_pv"] >= t["total"] / 3
    s2 = t.get("sentinel2_only", False)
    t["rule"] = ("roof_ignore ON" if au.get("flagged") and not veto and s2
                 else "roof_ignore stays OFF")
    t["why"] = ("not flagged by the audit" if not au.get("flagged") else
                "a third or more of the sample is plainly not PV" if veto else
                "the export is not of a Sentinel-2-only page" if not s2 else
                "flagged, and the Sentinel-2 look vetoes nothing")
    print(json.dumps(t, indent=1))
    return 0


def cmd_train_config(a) -> int:
    """The country's training config with the size-weighted Tversky loss (size_power 0.5,
    v29's), used only with roof_ignore (configs/country_training.yaml)."""
    import yaml

    cfg = yaml.safe_load(a.config.read_text())
    cfg["task"]["loss"] = "size_weighted_tversky"
    cfg["task"].setdefault("tversky_args", {})["size_power"] = SIZE_POWER
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(f"# {a.config} with the size-weighted Tversky loss (scripts/roof_ignore.py "
                     "train-config; roof_ignore is on for this country)\n"
                     + yaml.safe_dump(cfg, sort_keys=False))
    print(a.out)
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    tc = sub.add_parser("train-config")
    tc.add_argument("--config", type=Path, required=True)
    tc.add_argument("--out", type=Path, required=True)
    for name in ("mine", "audit", "apply", "tally"):
        p = sub.add_parser(name)
        p.add_argument("--aoi", required=True)
        if name in ("mine", "apply"):
            p.add_argument("--chips", nargs="+", help="chip sets under data/chips (default: "
                           "the AOI's own and <aoi>_hard_neg when it exists)")
        if name == "mine":
            p.add_argument("--checkpoint", type=Path, default=V28)
            p.add_argument("--force", action="store_true")
        if name == "tally":
            p.add_argument("--verdicts", type=Path, required=True)
    a = ap.parse_args()
    return {"mine": cmd_mine, "audit": cmd_audit, "apply": cmd_apply, "tally": cmd_tally,
            "train-config": cmd_train_config}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
