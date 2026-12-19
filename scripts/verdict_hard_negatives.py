#!/usr/bin/env python
"""Review verdicts as training negatives: does a retrain on the outlines people judged not
solar cut the model's false alarms without costing recall? (2026-11-19, an experiment.)

scripts/flywheel_status.py calls a placement "false alarms" when the share of the model's new
outlines from 1 ha that people judged solar is clearly below one half. Mapping cannot fix that,
since OpenStreetMap records no "not solar"; the verdicts can, as negative chips (all
background except any OpenStreetMap solar inside, as every chip is labelled). Egypt's
precursor used OSM pools and wastewater basins (v20, open question 19): it cut pool leads and
tied on the holdout, so it was not shipped. This uses people's own verdicts instead.

**`chips`** splits the not-solar verdicts (`not_pv`, `bright_roof`; both review pages, read
through `release_leads.review_table` from the run behind the published atlas) in space: whole
blocks of `--block-deg` (0.5 degree) go to the test half with probability `--test-share`, and
so does every outline in the country's holdout tiles (`val_tiles`). Then:

* `data/chips/<aoi>_verdict_neg/`: training chips at the train half, decluttered to one per
  `--declutter-deg` cell (the largest outline), `split = train`; a train chip whose 2.24 km
  window reaches a test outline or any outline judged solar is dropped, since the latter is
  unmapped and would be burned as background. Plus one chip per test outline, `split = val`,
  so `compare_backbones.py <aoi>_verdict_neg@<aoi>` scores their false-positive pixels.
* `data/chips/<aoi>_verdict_pv/`: one chip per outline judged solar, all `val`: the outlines a
  retrain must keep finding.
* `eval_outlines.parquet` in each: chip_id -> the verdict outline (model geometry, EPSG:4326).

Chip folders are created under `--store` (bulk storage) and symlinked into data/chips/.

**`score`** runs each checkpoint over both scoring sets and counts, per verdict outline, the
pixels at or above a threshold inside the outline. An outline is **detected** when at least
`MIN_PIXELS` (4, i.e. 400 m2, the segmentation floor) are. Every outline was drawn by the
model behind the atlas, so any other model misses some of them by chance alone: compare the
negatives model with a CONTROL retrained on the same corpus without them, not with the
published model, which is reported for reference only.

Decision (fixed before the runs; `score` prints it):
  1. Recall: on every holdout `compare_backbones.py` scores, the negatives model's recall of
     installations >= 400 m2 at the control's pixel precision is not significantly lower
     (exact McNemar, p < 0.05 with the control ahead fails).
  2. False alarms: on the held-out not-solar outlines, at matched precision, it detects
     significantly fewer than the control (exact McNemar p < 0.05) and at least
     `MIN_FA_CUT` (a quarter) fewer, an effect beyond one retrain's own noise.
  3. Keep: it detects at least `MIN_KEEP` (95%) as many judged-solar outlines as the control.
All three: verdict negatives join the retrain of countries flywheel_status.py calls "false
alarms". Otherwise they do not.

    pixi run python scripts/verdict_hard_negatives.py chips --aoi texas \\
        --store /run/media/tobi/moreaidata/earthpv/chips
    .pixi/envs/ml/bin/python scripts/verdict_hard_negatives.py score --aoi texas \\
        --compare results/backbone_compare/texas_v47_verdictneg/summary.json \\
        --ckpt v47c=<control> --ckpt v47=<negatives> --ckpt v39=<published>

Writes results/verdict_negatives/<aoi>/ (split.csv, outlines.csv, decision.json).
"""

from __future__ import annotations

import argparse
import json
import sys
from math import comb
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

MIN_PIXELS = 4
MIN_FA_CUT = 0.25
MIN_KEEP = 0.95
ALPHA = 0.05
# compare_backbones.py's grid (passed to it by run_texas_verdict_negatives.sh), so a matched
# threshold is always one scored here.
THRESHOLDS = (0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 0.95, 0.97)
NOT_PV = ("not_pv", "bright_roof")


def out_dir(aoi: str) -> Path:
    d = ROOT / "results" / "verdict_negatives" / aoi
    d.mkdir(parents=True, exist_ok=True)
    return d


def verdict_outlines(aoi: str) -> gpd.GeoDataFrame:
    """Every judged outline of the run behind the atlas: verdict, page, placement, area."""
    from oversize_review import run_source
    from release_leads import review_table

    cands = gpd.read_parquet(ROOT / run_source(aoi)["pred"] / "candidates.parquet")
    rev = review_table(aoi, cands)
    cands = cands.join(rev)
    judged = cands[cands["review_verdict"].isin(("pv", *NOT_PV))].copy()
    judged["candidate_index"] = judged.index
    rep = judged.geometry.representative_point()
    judged["lon"], judged["lat"] = rep.x, rep.y
    keep = ["candidate_index", "review_verdict", "review_page", "placement", "area_m2",
            "lon", "lat", "geometry"]
    return judged[[c for c in keep if c in judged.columns]].reset_index(drop=True)


def _chip_boxes(df: pd.DataFrame) -> gpd.GeoSeries:
    from earthpv.chips import _bbox_poly
    return gpd.GeoSeries([_bbox_poly(x, y) for x, y in zip(df["lon"], df["lat"])],
                         index=df.index, crs="EPSG:4326")


def _link(store: Path, name: str) -> Path:
    """data/chips/<name> -> <store>/<name>; returns the data/chips path."""
    target = store / name
    target.mkdir(parents=True, exist_ok=True)
    link = ROOT / "data" / "chips" / name
    if not link.exists():
        link.symlink_to(target)
    return link


def _cut(aoi: str, centers: pd.DataFrame, name: str, store: Path) -> pd.DataFrame:
    """Cut chips at `centers` (lon, lat, split) into data/chips/<name> via
    chips.build_hard_negative_chips, then set each chip's split from `centers`."""
    import shutil
    import tempfile

    from earthpv.chips import _chip_id, build_hard_negative_chips

    dest = _link(store, name)
    with tempfile.TemporaryDirectory(dir=store) as tmp:
        cpath = Path(tmp) / "centers.parquet"
        centers[["lon", "lat"]].to_parquet(cpath)
        # build_hard_negative_chips writes to <out_dir>/<aoi>_hard_neg; cut there, then move.
        built = build_hard_negative_chips(aoi=aoi, centers_path=cpath,
                                          labels_dir=ROOT / "data" / "labels", out_dir=Path(tmp))
        idx = pd.read_parquet(built)
        for sub in ("images", "masks"):
            (dest / sub).mkdir(exist_ok=True)
            for f in (built.parent / sub).glob("*.tif"):
                shutil.move(str(f), dest / sub / f.name)
    idx["image"] = [str(dest / "images" / Path(p).name) for p in idx["image"]]
    idx["mask"] = [str(dest / "masks" / Path(p).name) for p in idx["mask"]]
    want = centers.assign(chip_id=[_chip_id(x, y) for x, y in zip(centers.lon, centers.lat)])
    split = want.drop_duplicates("chip_id").set_index("chip_id")["split"]
    idx["split"] = idx["chip_id"].map(split).fillna("val")
    idx["kind"] = "hard_negative" if name.endswith("_neg") else "verdict_pv"
    idx.to_parquet(dest / "index.parquet")
    return idx


def cmd_chips(a) -> int:
    from earthpv.chips import _tile_of
    from earthpv.config import Settings
    from earthpv.labels import resolve_aoi
    from earthpv.local_source import CompositeIndex

    v = verdict_outlines(a.aoi)
    neg = v[v["review_verdict"].isin(NOT_PV)].copy()
    pv = v[v["review_verdict"].eq("pv")].copy()

    # The split: whole blocks to test, and the country's holdout tiles always.
    rng = np.random.default_rng(a.seed)
    block = (np.floor(neg["lon"] / a.block_deg).astype(int).astype(str) + "_"
             + np.floor(neg["lat"] / a.block_deg).astype(int).astype(str))
    blocks = sorted(set(block))
    to_test = {b for b, u in zip(blocks, rng.random(len(blocks))) if u < a.test_share}
    _, cfg = resolve_aoi(a.aoi, Settings.load())
    val_tiles = set(cfg.get("val_tiles", []))
    composed = ROOT / "data" / "composites" / a.aoi
    comp = CompositeIndex(composed)
    neg["tile"] = [_tile_of(x, y, comp) for x, y in zip(neg["lon"], neg["lat"])]
    neg["holdout"] = neg["tile"].isin(val_tiles)
    neg["half"] = np.where(block.isin(to_test) | neg["holdout"], "test", "train")

    # Train chips: one per declutter cell, and none whose window reaches a test outline or any
    # outline judged solar.
    train = neg[neg["half"].eq("train")].sort_values("area_m2", ascending=False)
    cell = (np.floor(train["lon"] / a.declutter_deg).astype(int).astype(str) + "_"
            + np.floor(train["lat"] / a.declutter_deg).astype(int).astype(str))
    train = train[~cell.duplicated()]
    keep_out = pd.concat([neg[neg["half"].eq("test")].geometry, pv.geometry])
    sidx = gpd.GeoSeries(keep_out.to_numpy(), crs="EPSG:4326").sindex
    boxes = _chip_boxes(train)
    clash = np.array([len(sidx.query(b, predicate="intersects")) > 0 for b in boxes])
    n_clash = int(clash.sum())
    train = train[~clash]
    test = neg[neg["half"].eq("test")]

    centers = pd.concat([train.assign(split="train"), test.assign(split="val")])
    neg["train_chip"] = neg.index.isin(train.index)
    neg.drop(columns="geometry").to_csv(out_dir(a.aoi) / "split.csv", index=False)
    print(f"{a.aoi}: {len(neg):,} judged not solar ({int(neg['holdout'].sum())} in the holdout "
          f"tiles), {len(pv):,} judged solar; {len(blocks)} blocks of {a.block_deg} deg, "
          f"{len(to_test)} to test. Train: {len(train):,} chips after declutter "
          f"({n_clash} dropped for reaching a test or solar outline); test: {len(test):,} "
          "outlines, one chip each")

    store = Path(a.store)
    idx = _cut(a.aoi, centers, f"{a.aoi}_verdict_neg", store)
    _eval_outlines(test, idx, ROOT / "data" / "chips" / f"{a.aoi}_verdict_neg")
    idx_pv = _cut(a.aoi, pv.assign(split="val"), f"{a.aoi}_verdict_pv", store)
    _eval_outlines(pv, idx_pv, ROOT / "data" / "chips" / f"{a.aoi}_verdict_pv")
    for name, i in ((f"{a.aoi}_verdict_neg", idx), (f"{a.aoi}_verdict_pv", idx_pv)):
        print(f"  data/chips/{name}: {i.groupby('split').size().to_dict()} "
              f"({int((i.pv_pixels > 0).sum())} chips hold mapped solar)")
    return 0


def _eval_outlines(outlines: gpd.GeoDataFrame, idx: pd.DataFrame, chip_dir: Path) -> None:
    from earthpv.chips import _chip_id

    o = outlines.copy()
    o["chip_id"] = [_chip_id(x, y) for x, y in zip(o.lon, o.lat)]
    o = o[o["chip_id"].isin(idx.loc[idx.split == "val", "chip_id"])]
    gpd.GeoDataFrame(o, geometry="geometry", crs="EPSG:4326").to_parquet(
        chip_dir / "eval_outlines.parquet")


# ------------------------------------------------------------------------------- scoring
def _mcnemar(b: int, c: int) -> float:
    """Exact two-sided McNemar p for discordant counts b and c."""
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    return min(1.0, 2 * sum(comb(n, i) for i in range(k + 1)) / 2 ** n)


def _outline_pixels(ckpt: str, chip_dir: Path) -> pd.DataFrame:
    """Per eval outline: pixels at or above each threshold inside it, for one checkpoint."""
    import rasterio
    import torch
    from rasterio.features import rasterize

    from earthpv.infer import load_model

    idx = pd.read_parquet(chip_dir / "index.parquet").set_index("chip_id")
    outlines = gpd.read_parquet(chip_dir / "eval_outlines.parquet")
    task, device, _ = load_model(ckpt)
    rows = []
    for _, o in outlines.iterrows():
        if o["chip_id"] not in idx.index:
            continue
        with rasterio.open(idx.loc[o["chip_id"], "image"]) as src:
            arr = src.read().astype("float32")
            transform, crs, shape = src.transform, src.crs, (src.height, src.width)
        x = torch.from_numpy(arr / 10000.0)[None].to(device)
        with torch.no_grad(), torch.autocast(device_type=device, enabled=device == "cuda"):
            out = task(x)
            logits = out.output if hasattr(out, "output") else out
            prob = torch.softmax(logits, 1)[0, 1].float().cpu().numpy()
        geom = gpd.GeoSeries([o.geometry], crs="EPSG:4326").to_crs(crs).iloc[0]
        inside = rasterize([(geom, 1)], out_shape=shape, transform=transform, fill=0,
                           all_touched=False).astype(bool)
        p = prob[inside]
        rows.append({"chip_id": o["chip_id"], "candidate_index": o["candidate_index"],
                     "verdict": o["review_verdict"], "page": o["review_page"],
                     "placement": o.get("placement"), "area_m2": o["area_m2"],
                     "outline_px": int(inside.sum()),
                     **{f"px_{t:g}": int((p >= t).sum()) for t in THRESHOLDS}})
    return pd.DataFrame(rows)


def _thr(op: dict, name: str, fallback: float) -> float:
    """The checkpoint's matched-precision threshold from compare_backbones' summary, snapped
    down to the scored grid."""
    t = (op.get(name) or {}).get("thr", fallback)
    return max([g for g in THRESHOLDS if g <= t + 1e-9] or [THRESHOLDS[0]])


def cmd_score(a) -> int:
    ckpts = dict(c.split("=", 1) for c in a.ckpt)
    control, treated = list(ckpts)[:2]
    summary = json.loads(Path(a.compare).read_text()) if a.compare else {}
    ops = summary.get("operating_points", {})
    thr = {n: _thr(ops, n, 0.3) for n in ckpts}

    rows = []
    for name, path in ckpts.items():
        for chip_set in (f"{a.aoi}_verdict_neg", f"{a.aoi}_verdict_pv"):
            df = _outline_pixels(path, ROOT / "data" / "chips" / chip_set)
            rows.append(df.assign(model=name))
            print(f"  scored {name} on {chip_set}: {len(df)} outlines")
    s = pd.concat(rows, ignore_index=True)
    s.to_csv(out_dir(a.aoi) / "outlines.csv", index=False)

    def detected(model: str, verdict_pv: bool, t: float) -> pd.Series:
        m = s[(s.model == model) & (s.verdict.eq("pv") == verdict_pv)]
        return m.set_index("candidate_index")[f"px_{t:g}"] >= MIN_PIXELS

    report = {"thresholds": thr, "min_pixels": MIN_PIXELS}
    print(f"\nDetected = at least {MIN_PIXELS} pixels inside the verdict outline at the model's "
          f"matched-precision threshold ({', '.join(f'{n} {t:g}' for n, t in thr.items())}).")
    for label, is_pv in (("held-out judged NOT solar", False), ("judged solar", True)):
        print(f"\n{label}:")
        for n in ckpts:
            d = detected(n, is_pv, thr[n])
            d03 = detected(n, is_pv, 0.3)
            print(f"  {n:6s} {int(d.sum()):5d} of {len(d):5d} ({d.mean():.1%}); at 0.3: "
                  f"{int(d03.sum())} ({d03.mean():.1%})")
            report[f"{n}_{'pv' if is_pv else 'not_pv'}"] = {"detected": int(d.sum()), "n": len(d)}

    # The decision, control vs treated at matched precision.
    fa_c, fa_t = detected(control, False, thr[control]), detected(treated, False, thr[treated])
    fa_c, fa_t = fa_c.align(fa_t, join="inner")
    b, c = int((fa_c & ~fa_t).sum()), int((~fa_c & fa_t).sum())
    p_fa = _mcnemar(b, c)
    cut = 1 - fa_t.sum() / max(fa_c.sum(), 1)
    ok_fa = p_fa < ALPHA and b > c and cut >= MIN_FA_CUT
    pv_c, pv_t = detected(control, True, thr[control]), detected(treated, True, thr[treated])
    keep = pv_t.sum() / max(pv_c.sum(), 1)
    ok_keep = keep >= MIN_KEEP
    recall_rows, ok_recall = [], True
    for aoi, d in (summary.get("aois") or {}).items():
        if "verdict" in aoi:
            continue
        r = ((d.get("paired") or {}).get(f"{treated}_vs_{control}_at_matched_precision") or {}).get("ge400")
        if not r:
            continue
        worse = r["p_mcnemar"] < ALPHA and r["only_base"] > r["only_new"]
        ok_recall &= not worse
        recall_rows.append(f"{aoi} {r['recall_new']:.3f} vs {r['recall_base']:.3f} "
                           f"(p={r['p_mcnemar']:.3g}){' WORSE' if worse else ''}")
    if not recall_rows:
        ok_recall = None
    verdict = bool(ok_fa and ok_keep and ok_recall)
    report.update({
        "false_alarms": {"control": int(fa_c.sum()), "treated": int(fa_t.sum()), "n": len(fa_c),
                         "only_control": b, "only_treated": c, "p_mcnemar": p_fa,
                         "cut": round(float(cut), 3), "pass": ok_fa},
        "keep": {"control": int(pv_c.sum()), "treated": int(pv_t.sum()), "ratio": round(float(keep), 3),
                 "pass": ok_keep},
        "recall": {"rows": recall_rows, "pass": ok_recall},
        "adopt": verdict,
    })
    (out_dir(a.aoi) / "decision.json").write_text(json.dumps(report, indent=2) + "\n")
    print(f"\n1. recall at matched precision ({treated} vs {control}, >= 400 m2): "
          + ("; ".join(recall_rows) if recall_rows else "no compare summary given")
          + f" -> {'pass' if ok_recall else 'FAIL' if ok_recall is False else 'not checked'}")
    print(f"2. held-out false alarms: {int(fa_t.sum())} vs {int(fa_c.sum())} of {len(fa_c)} "
          f"({cut:+.0%} cut; only {control} {b}, only {treated} {c}, p={p_fa:.3g}) -> "
          f"{'pass' if ok_fa else 'FAIL'}")
    print(f"3. judged-solar outlines kept: {int(pv_t.sum())} vs {int(pv_c.sum())} "
          f"({keep:.1%}) -> {'pass' if ok_keep else 'FAIL'}")
    print(f"\nAdopt verdict negatives: {'YES' if verdict else 'NO'} "
          f"-> {(out_dir(a.aoi) / 'decision.json').relative_to(ROOT)}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("chips")
    c.add_argument("--aoi", required=True)
    c.add_argument("--store", required=True, help="bulk storage for the chip folders")
    c.add_argument("--block-deg", type=float, default=0.5)
    c.add_argument("--test-share", type=float, default=0.5)
    c.add_argument("--declutter-deg", type=float, default=0.01)
    c.add_argument("--seed", type=int, default=20261119)
    s = sub.add_parser("score")
    s.add_argument("--aoi", required=True)
    s.add_argument("--ckpt", action="append", required=True,
                   help="name=path; the first is the control, the second the negatives model")
    s.add_argument("--compare", help="compare_backbones.py summary.json (thresholds, recall)")
    a = ap.parse_args()
    import os
    os.chdir(ROOT)
    return cmd_chips(a) if a.cmd == "chips" else cmd_score(a)


if __name__ == "__main__":
    sys.exit(main())
