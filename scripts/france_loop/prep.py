"""One-off preparation for the France loop (README.md).

    holdout   split France's holdout (Centre-Val de Loire, the val chips v5/v28 never trained
              on) into a SELECTION half (every loop decision) and a sealed TEST half (scored
              once, at the end), by longitude, balanced on installations. Slices fair_score's
              prep (masks, unlabelled-roof mask, installations' pixels): no network.
    mine      v28 over every France TRAINING chip: each confident blob (p >= 0.5, >= 4 px) that
              touches no label or ignore pixel, its outline, and its share on a VIDA footprint.
              These are unmapped PV or false positives; the variants decide what to do with them.
    glint-targets   the glint pull's target list: mined blobs >= 1,000 m2, then priority-1 leads
              >= 1,000 m2 outside the holdout region (new chips if confirmed).
"""

from __future__ import annotations

import argparse
import json
import logging

import numpy as np
import pandas as pd

from common import (FR_INDEX, FR_PREP, GLINT_DIR, HOLD, LEADS, MINE, V28, gpu, log,
                    setup_logging)

HOLDOUT_BOX = (0.5, 46.5, 3.1, 48.4)  # configs/terramind_pv_v5_france.yaml, the val region


def _val() -> pd.DataFrame:
    idx = pd.read_parquet(FR_INDEX)
    return idx[idx.split == "val"].reset_index(drop=True)


def cmd_holdout(a) -> None:
    val = _val()
    ids = json.loads((FR_PREP / "chip_ids.json").read_text())
    assert ids == val.chip_id.tolist(), "fair_score prep order != France val order"
    inst = pd.read_parquet(FR_PREP / "installations.parquet")
    inst["lon"] = val.lon.to_numpy()[inst.chip.to_numpy()]
    # longitude cut that splits the installations >= 400 m2 in half
    big = inst[inst.area_m2 >= 400]
    cut = float(np.median(big.lon))
    log.info("cut at lon %.4f: %d / %d installations >= 400 m2", cut,
             (big.lon < cut).sum(), (big.lon >= cut).sum())
    masks = np.load(FR_PREP / "masks.npy")
    r = np.load(FR_PREP / "roofs.npz")
    shp = tuple(r["shape"])
    roof = np.unpackbits(r["roof"], axis=-1, count=shp[-1]).astype(bool)
    for name, sel in (("sel", val.lon < cut), ("test", val.lon >= cut)):
        pos = np.flatnonzero(sel.to_numpy())
        remap = {int(o): n for n, o in enumerate(pos)}
        d = HOLD / name
        d.mkdir(parents=True, exist_ok=True)
        np.save(d / "masks.npy", masks[pos])
        np.save(d / "roof.npy", roof[pos])
        sub = inst[inst.chip.isin(remap)].copy()
        sub["chip"] = sub.chip.map(remap)
        sub.drop(columns="lon").to_parquet(d / "installations.parquet")
        val.iloc[pos].reset_index(drop=True).to_parquet(d / "chips.parquet")
        log.info("%s: %d chips, %d installations (%d >= 400 m2)", name, len(pos), len(sub),
                 (sub.area_m2 >= 400).sum())
    (HOLD / "split.json").write_text(json.dumps({"cut_lon": cut}))


def _chip_loader(paths: list[str], batch: int = 16):
    import rasterio
    import torch
    from torch.utils.data import DataLoader, Dataset

    class DS(Dataset):
        def __len__(self):
            return len(paths)

        def __getitem__(self, i):
            with rasterio.open(paths[i]) as s:
                return torch.from_numpy(s.read().astype("float32") / 10000.0)

    return DataLoader(DS(), batch_size=batch, num_workers=4)


def predict(ckpt, image_paths: list[str], tta: str = ""):
    """Yield float32 PV probability per chip, as fair_score/evaluate compute it."""
    import torch

    from earthpv.infer import load_model

    task, device, _ = load_model(ckpt, task_type="segmentation")
    for x in _chip_loader(image_paths):
        x = x.to(device)
        with torch.no_grad(), torch.autocast(device_type=device, enabled=device == "cuda"):
            if tta:
                from fair_score import _forward_tta

                p = torch.stack([_forward_tta(task, x[i:i + 1], tta).float()
                                 for i in range(len(x))])
            else:
                out = task(x)
                logits = out.output if hasattr(out, "output") else out
                p = torch.softmax(logits.float(), 1)[:, 1]
        yield from p.float().cpu().numpy()
    del task
    torch.cuda.empty_cache()


def cmd_mine(a) -> None:
    import geopandas as gpd
    import rasterio
    import rasterio.features
    from scipy import ndimage
    from shapely.geometry import shape as shp_shape
    from shapely.ops import unary_union

    idx = pd.read_parquet(FR_INDEX)
    tr = idx[idx.split == "train"].reset_index(drop=True)
    if a.limit:
        tr = tr.head(a.limit)
    MINE.mkdir(parents=True, exist_ok=True)
    rows, chip_rows = [], []
    four = ndimage.generate_binary_structure(2, 1)
    with gpu("mine v28 over France training chips"):
        for i, prob in enumerate(predict(V28, tr.image.tolist())):
            c = tr.iloc[i]
            with rasterio.open(c["mask"]) as s:
                mask, t, crs = s.read(1), s.transform, s.crs
            hit = prob >= 0.5
            lab, n = ndimage.label(hit, structure=four)
            touched = ndimage.binary_dilation(mask != 0, structure=four)
            nb = 0
            for k in range(1, n + 1):
                comp = lab == k
                npx = int(comp.sum())
                if npx < 4 or (comp & touched).any():
                    continue
                geoms = [shp_shape(g) for g, v in rasterio.features.shapes(
                    comp.astype("uint8"), mask=comp, transform=t, connectivity=4) if v == 1]
                rows.append(dict(chip_id=c.chip_id, k=k, n_px=npx, area_m2=npx * 100.0,
                                 maxprob=float(prob[comp].max()), meanprob=float(prob[comp].mean()),
                                 px=np.flatnonzero(comp).astype("int32"), crs=str(crs),
                                 geometry=unary_union(geoms)))
                nb += 1
            chip_rows.append(dict(chip_id=c.chip_id, label_px=int((mask == 1).sum()),
                                  pred_px=int(hit.sum()), blobs=nb))
            if i % 2000 == 0:
                log.info("mine: %d/%d chips, %d blobs", i, len(tr), len(rows))
    pd.DataFrame(chip_rows).to_parquet(MINE / "chips.parquet")
    b = pd.DataFrame(rows)
    # outlines to WGS84 per chip CRS
    parts = []
    for crs, g in b.groupby("crs"):
        parts.append(gpd.GeoDataFrame(g, geometry="geometry", crs=crs).to_crs(4326))
    b = gpd.GeoDataFrame(pd.concat(parts).sort_index(), geometry="geometry", crs=4326)
    b["lon"], b["lat"] = b.geometry.representative_point().x, b.geometry.representative_point().y
    b = _roof_share(b)
    b.drop(columns="crs").to_parquet(MINE / "blobs.parquet")
    log.info("mine: %d chips, %d unlabelled blobs (%d on a roof, %d >= 1,000 m2) -> %s",
             len(tr), len(b), int(b.on_roof.sum()), int((b.area_m2 >= 1000).sum()), MINE)


def _roof_share(b):
    import geopandas as gpd

    from earthpv.buildings import fetch_vida_near

    bld = fetch_vida_near(b.geometry, "FRA", buffer_m=0.0, progress=True)
    bl = gpd.GeoDataFrame(geometry=bld.geometry, crs=bld.crs or 4326).to_crs(2154)
    bb = b.to_crs(2154)
    share = np.zeros(len(bb))
    tree = bl.sindex
    for j, g in enumerate(bb.geometry):
        cand = bl.geometry.iloc[tree.query(g, predicate="intersects")]
        if len(cand):
            share[j] = cand.intersection(g).area.sum() / max(g.area, 1.0)
    b["roof_share"] = np.clip(share, 0, 1)
    b["on_roof"] = b.roof_share >= 0.3
    return b


def cmd_glint_targets(a) -> None:
    import geopandas as gpd

    b = gpd.read_parquet(MINE / "blobs.parquet")
    b = b[b.area_m2 >= 1000].copy()
    bt = gpd.GeoDataFrame({
        "src_id": [f"blob:{c}:{k}" for c, k in zip(b.chip_id, b.k)],
        "kind": np.where(b.on_roof, "blob_roof", "blob_off"),
        "placement": np.where(b.on_roof, "rooftop", "ground"),
        "area_m2": b.area_m2.round(1), "n_dissolved": 1,
        "lon": b.lon.round(6), "lat": b.lat.round(6)}, geometry=b.geometry.values, crs=4326)
    L = gpd.read_file(LEADS)
    x0, y0, x1, y1 = HOLDOUT_BOX
    pad = 0.08  # ~6-9 km: a new chip's 2.24 km window and jitter stay clear of the holdout
    out = ~((L.lon > x0 - pad) & (L.lon < x1 + pad) & (L.lat > y0 - pad) & (L.lat < y1 + pad))
    L = L[out & (L.priority == 1) & (L.area_m2 >= 1000)]
    # a lead overlapping a mined blob is already a target
    L = L[~L.geometry.intersects(bt.geometry.union_all())]
    lt = gpd.GeoDataFrame({
        "src_id": L.lead_id.values, "kind": "lead_p1",
        "placement": L.placement.map(lambda p: "ground" if p == "no_building" else p).values,
        "area_m2": L.area_m2.astype(float).values, "n_dissolved": 1,
        "lon": L.lon.round(6).values, "lat": L.lat.round(6).values},
        geometry=L.geometry.values, crs=4326)

    # Far more targets than three days of pulling (~2,000 a day): a capped random sample,
    # ordered by 1-degree group (the pull shares each scene read within a group) with the groups
    # in random order, so a partial pull is a fair sample of the country, not its west.
    rng = np.random.default_rng(20261125)
    bt = bt.iloc[rng.permutation(len(bt))[:a.max_blobs]]
    lt = lt.iloc[rng.permutation(len(lt))[:a.max_leads]]

    def geo(g):
        k = np.floor(g.lon).astype(int) * 10_000 + np.floor(g.lat).astype(int)
        order = {kk: r for r, kk in enumerate(rng.permutation(np.unique(k)))}
        return (g.assign(_k=k.map(order)).sort_values(["_k", "lat", "lon"])
                .drop(columns="_k"))

    t = geo(pd.concat([bt, lt], ignore_index=True))
    t = t.reset_index(drop=True)
    t.insert(0, "pid", [f"fl_{i:05d}" for i in range(len(t))])
    GLINT_DIR.mkdir(parents=True, exist_ok=True)
    gpd.GeoDataFrame(t, geometry="geometry", crs=4326).to_parquet(GLINT_DIR / "targets.parquet")
    log.info("glint targets: %d blobs (%s) + %d priority-1 leads -> %s", len(bt),
             bt.kind.value_counts().to_dict(), len(lt), GLINT_DIR / "targets.parquet")


def main() -> None:
    setup_logging()
    logging.getLogger("rasterio").setLevel(logging.WARNING)
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("holdout")
    m = sub.add_parser("mine")
    m.add_argument("--limit", type=int, default=0)
    g = sub.add_parser("glint-targets")
    g.add_argument("--max-blobs", type=int, default=3500)
    g.add_argument("--max-leads", type=int, default=2500)
    a = ap.parse_args()
    {"holdout": cmd_holdout, "mine": cmd_mine, "glint-targets": cmd_glint_targets}[a.cmd](a)


if __name__ == "__main__":
    main()
