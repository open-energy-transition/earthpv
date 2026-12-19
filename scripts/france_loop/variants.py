"""Training-corpus variants for the France loop: v28's corpus with France's labels fixed.

Every variant starts from v28's own corpus (combined_south_africa: v5's corpus + South Africa,
France = 17,059 training chips) and changes only what its `data` spec names:

    ign       "none" | "roof" | "all": mined blobs (prep.py mine; confident v28 detections no
              label touches) become ignore (-1, plus a 1-pixel ring) instead of background.
              "roof" only those on a VIDA footprint (the label audit found ~88% of France's
              unlabelled roof blobs to be PV); "all" every blob.
    hardneg   k > 1: chips holding off-roof blobs in the lower half of confidence (and not
              ignored or glint-confirmed) are drawn k times as often: likely false positives
              the model keeps making, kept as background.
    glint     True: blobs glint confirms under the strict rule become PV (ring ignored), and
              confirmed priority-1 leads become new chips cut from France's composites.
    fr_share  France's share of the samples drawn per epoch (None = its natural share).

The holdout: France val chips of the SELECTION half stay `val` (the trainer's monitor), the
sealed TEST half becomes `test` and every other country's val `val_other` (both unread).
Masks that change are written under the variant's directory; the source chips are untouched.
"""

from __future__ import annotations

import hashlib
import json
import logging

import numpy as np
import pandas as pd

from common import BASE_INDEX, GLINT_DIR, HOLD, MINE, REPO, VARIANTS, log

STRICT_MIN_CONSISTENT = 3
STRICT_MIN_HIT = 0.5


def key(data: dict) -> str:
    return hashlib.sha1(json.dumps(data, sort_keys=True).encode()).hexdigest()[:10]


def glint_confirmed() -> pd.DataFrame:
    """Targets glint confirms under the strict rule (README): >= 3 spikes agreeing on one pose
    within 3 deg, and spikes on at least half the clear scenes that pose predicts."""
    s = GLINT_DIR / "summary.csv"
    if not s.exists():
        return pd.DataFrame(columns=["pid", "src_id", "kind"])
    d = pd.read_csv(s)
    ok = (d.n_consistent >= STRICT_MIN_CONSISTENT) & (
        d.n_consistent / d.n_predicted.clip(lower=1) >= STRICT_MIN_HIT)
    return d[ok]


def glint_status() -> dict:
    s = GLINT_DIR / "summary.csv"
    if not s.exists():
        return {}
    d = pd.read_csv(s)
    c = glint_confirmed()
    out = {"read": len(d), "confirmed": len(c)}
    for kind, g in d.groupby("kind"):
        out[kind] = dict(read=len(g), validated=int(g.validated.sum()),
                         strict=int(c.kind.eq(kind).sum()))
    return out


def build(data: dict) -> tuple[str, dict]:
    import rasterio
    from scipy import ndimage

    k = key(data)
    out = VARIANTS / k
    if (out / "index.parquet").exists():
        return str(out / "index.parquet"), json.loads((out / "stats.json").read_text())
    (out / "masks").mkdir(parents=True, exist_ok=True)
    idx = pd.read_parquet(BASE_INDEX)
    sel = set(pd.read_parquet(HOLD / "sel" / "chips.parquet").chip_id)
    test = set(pd.read_parquet(HOLD / "test" / "chips.parquet").chip_id)
    fr_val = (idx.aoi == "france") & (idx.split == "val")
    assert set(idx[fr_val].chip_id) == sel | test
    idx.loc[fr_val & idx.chip_id.isin(test), "split"] = "test"
    idx.loc[(idx.aoi != "france") & (idx.split == "val"), "split"] = "val_other"
    stats = {"data": data}

    blobs = pd.read_parquet(MINE / "blobs.parquet")
    conf = glint_confirmed() if data.get("glint") else pd.DataFrame(columns=["src_id"])
    conf_ids = set(conf.src_id)
    blobs["sid"] = "blob:" + blobs.chip_id + ":" + blobs.k.astype(str)
    blobs["confirmed"] = blobs.sid.isin(conf_ids)
    ign = data.get("ign", "none")
    blobs["ignore"] = ~blobs.confirmed & (
        (ign == "all") | ((ign == "roof") & blobs.on_roof))
    off = blobs[~blobs.on_roof & ~blobs.ignore & ~blobs.confirmed]
    hn_chips = set(off[off.meanprob < off.meanprob.median()].chip_id) if len(off) else set()
    stats.update(blobs=len(blobs), ignored=int(blobs.ignore.sum()),
                 confirmed=int(blobs.confirmed.sum()), hardneg_chips=len(hn_chips))

    four = ndimage.generate_binary_structure(2, 1)
    edit = blobs[blobs.ignore | blobs.confirmed]
    fr_rows = idx.set_index("chip_id")
    new_mask = {}
    for cid, g in edit.groupby("chip_id"):
        src = fr_rows.loc[cid, "mask"]
        src = src if isinstance(src, str) else src.iloc[0]
        with rasterio.open(REPO / src if not src.startswith("/") else src) as s:
            m, prof = s.read(1), s.profile
        for r in g.itertuples():
            comp = np.zeros(m.size, bool)
            comp[r.px] = True
            comp = comp.reshape(m.shape)
            ring = ndimage.binary_dilation(comp, structure=four) & ~comp & (m == 0)
            m[comp & (m == 0)] = 1 if r.confirmed else -1
            m[ring] = -1
        p = out / "masks" / f"{cid}.tif"
        with rasterio.open(p, "w", **prof) as d:
            d.write(m, 1)
        new_mask[cid] = str(p)
    is_fr = idx.aoi == "france"
    idx.loc[is_fr & idx.chip_id.isin(new_mask), "mask"] = idx.loc[
        is_fr & idx.chip_id.isin(new_mask), "chip_id"].map(new_mask)
    stats["masks_changed"] = len(new_mask)

    if data.get("glint"):
        newc = _lead_chips(conf[conf.kind == "lead_p1"], out)
        stats["new_chips"] = len(newc)
        if len(newc):
            idx = pd.concat([idx, newc], ignore_index=True)

    tr = idx.split == "train"
    fr = tr & (idx.aoi == "france")
    share = data.get("fr_share") or float(fr.sum() / tr.sum())
    idx["weight"] = 0.0
    idx.loc[fr, "weight"] = share / fr.sum()
    idx.loc[tr & ~fr, "weight"] = (1 - share) / (tr & ~fr).sum()
    hk = float(data.get("hardneg", 1) or 1)
    if hk != 1:
        hn = fr & idx.chip_id.isin(hn_chips)
        idx.loc[hn, "weight"] *= hk
    stats.update(train=int(tr.sum()), france_train=int(fr.sum()), fr_share=round(share, 3),
                 val=int((idx.split == "val").sum()), test=int((idx.split == "test").sum()))
    idx.to_parquet(out / "index.parquet")
    (out / "stats.json").write_text(json.dumps(stats, indent=1))
    log.info("variant %s %s: %s", k, data, {x: stats[x] for x in stats if x != "data"})
    return str(out / "index.parquet"), stats


def _lead_chips(conf_leads: pd.DataFrame, out) -> pd.DataFrame:
    """A chip centred on each glint-confirmed lead, from France's own composites, its mask from
    France's OSM labels (as every France chip) plus the lead's outline as PV and a 20 m ring
    of ignore around it (the outline is the 10 m model's, not a traced one)."""
    import geopandas as gpd
    import rasterio

    from earthpv import chips as C
    from earthpv.local_source import CompositeIndex

    if conf_leads.empty:
        return pd.DataFrame()
    t = gpd.read_parquet(GLINT_DIR / "targets.parquet").set_index("pid")
    leads = t.loc[t.index.intersection(conf_leads.pid)]
    comp = CompositeIndex(REPO / "data/composites/france")
    labels = C._overpass_labels(C._newest_overpass_path("france", REPO / "data/labels"))
    (out / "new" / "images").mkdir(parents=True, exist_ok=True)
    (out / "new" / "masks").mkdir(parents=True, exist_ok=True)
    rows = []
    for pid, r in leads.iterrows():
        cid = C._chip_id(r.lon, r.lat)
        img_p, msk_p = out / "new/images" / f"{cid}.tif", out / "new/masks" / f"{cid}.tif"
        res = comp.read_window(C._chip_bbox(r.lon, r.lat))
        if res is None:
            continue
        arr, tr_, crs = res
        arr, ox, oy = C._crop(arr[:10], C.CHIP_SIZE)
        tr_ = tr_ * rasterio.Affine.translation(ox, oy)
        bb = C._bbox_poly(r.lon, r.lat)
        win = labels[labels.geometry.intersects(bb)]
        mask = C._burn_mask(win, tr_, crs, arr.shape[-2:])
        lead = gpd.GeoSeries([r.geometry], crs=4326).to_crs(crs)
        ring = lead.buffer(20).difference(lead)
        shape = arr.shape[-2:]
        rr = rasterio.features.rasterize([(ring.iloc[0], 1)], out_shape=shape, transform=tr_,
                                         all_touched=True, dtype="uint8").astype(bool)
        ll = rasterio.features.rasterize([(lead.iloc[0], 1)], out_shape=shape, transform=tr_,
                                         dtype="uint8").astype(bool)
        mask[rr & (mask == 0)] = -1
        mask[ll & (mask != 1)] = 1
        C._write_tif(img_p, arr, tr_, crs, "uint16")
        C._write_tif(msk_p, mask.astype("int16"), tr_, crs, "int16")
        rows.append(dict(chip_id=cid, lon=r.lon, lat=r.lat, kind="glint_lead", tile=None,
                         split="train", pv_pixels=int((mask == 1).sum()), image=str(img_p),
                         mask=str(msk_p), aoi="france"))
    log.info("glint: %d new chips at confirmed leads", len(rows))
    return pd.DataFrame(rows)


if __name__ == "__main__":
    import sys

    from common import setup_logging

    setup_logging()
    logging.getLogger("rasterio").setLevel(logging.WARNING)
    print(build(json.loads(sys.argv[1])))
