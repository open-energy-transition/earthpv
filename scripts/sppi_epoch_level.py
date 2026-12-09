#!/usr/bin/env python
"""Does SPPI read panels or the kind of roof that adopts them? And can a pre-boom epoch set
a level with it? (the "past epoch as negative set" route, docs/experiments.md 2026-10-20)

The route closed because roofclf's score in an old epoch predicts today's PV almost as well
as today's score does (it reads adopter-type roofs), so the adjusted count
pi = (f - FPR) / (TPR - FPR), with FPR read off the same roofs before the boom, went
negative. SPPI is a fixed physical index, so it may not carry that propensity, and
differencing each roof against its own past cancels the place-to-place scale (18x across
calibration areas) that rules SPPI out as a standalone instrument.

The pre-boom epoch here is not `composite_1` (its 122 city cells hold 2025 imagery): it is
the 2016-19 scenes `scripts/pv_onset_series.py` fetched for each calibration area
(`data/pv_onset/pakistan/{quad,small}/<area>/per_building.npz`, area-weighted footprint
means per clear scene, offset removed per processing baseline). "Now" is the year before
each area's label date from the same fetch, so both epochs share one radiometric pipeline
and the truth is as of the window it is compared with.

Step 1: per area, AUC of SPPI now, SPPI 2016-19, and their difference for the roofs
carrying PV today (`has_pv`), within roof-size bands too, with 2016-19 brightness as a
propensity control and roofclf's out-of-fold score for reference.

Step 2: each area's PV area priced leave-one-area-out by
- ``roof_area``: one constant per m2 of roof (the null)
- ``roofclf``: probability-weighted roof area (`p_oof`) at one constant
- ``sppi_now``: roof area of roofs at or above an SPPI cut now, at one constant
- ``sppi_diff``: roof area of roofs whose SPPI rose by at least d, at one constant
- ``adjusted``: the adjusted count per roof-size class, FPR from the area's own 2016-19
  roofs, TPR and mean PV area per PV roof borrowed from the other areas (no price at all)
Every cut is chosen on the other areas. Reported for roofs below 400 m2 and for all roofs.

    python scripts/sppi_epoch_level.py
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

ONSET = Path("data/pv_onset/pakistan")
TABLE = Path("data/roofclf/buildings.geoparquet")
EARLY = ("2016-01-01", "2019-12-31")
RECENT_DAYS = 365
MIN_COV = 0.8
SMALL = {
    "islamabad": (["islamabad_east", "islamabad_north", "islamabad_northeast", "islamabad_south",
                   "islamabad_west"], "2025-08-28"),
    "lahore": (["lahore"], "2025-10-08"),
}
SIZE_EDGES = [0, 50, 100, 150, 250, 400, np.inf]
CUT_GRID = np.round(np.arange(-0.10, 0.061, 0.005), 3)
DIFF_GRID = np.round(np.arange(0.0, 0.101, 0.005), 3)
ESTIMATORS = ["roof_area", "roofclf", "sppi_now", "sppi_diff", "adjusted"]


def _sppi(X: np.ndarray, bands: list[str]) -> np.ndarray:
    from earthpv.sppi import compute_sppi
    i = {b: k for k, b in enumerate(bands)}
    return compute_sppi(X[..., i["B02"]], X[..., i["B03"]], X[..., i["B08"]], X[..., i["B11"]],
                        X[..., i["B12"]])


def _epoch_frame(npz: Path, label_end: str, b: pd.DataFrame) -> pd.DataFrame:
    z = np.load(npz, allow_pickle=True)
    X, cov = z["X"], z["cov"]
    bands = [str(x) for x in z["bands"]] if "bands" in z.files else \
        ["B02", "B03", "B04", "B08", "B8A", "B11", "B12"]
    if X.shape[1] != len(b):
        raise ValueError(f"{npz}: {X.shape[1]} buildings against {len(b)} in the table")
    dates = pd.to_datetime(z["dates"])
    X = np.where(cov[..., None] >= MIN_COV, X, np.nan)
    sp = _sppi(X, bands)                                   # (scene, building)
    end = pd.Timestamp(label_end)
    rec = np.asarray((dates > end - pd.Timedelta(days=RECENT_DAYS)) & (dates <= end))
    early = np.asarray((dates >= EARLY[0]) & (dates <= EARLY[1]))
    ib = {bd: k for k, bd in enumerate(bands)}
    bright = np.nanmean(X[..., [ib["B08"], ib["B8A"], ib["B11"], ib["B12"]]], axis=-1)
    with np.errstate(all="ignore"):
        out = pd.DataFrame({
            "sppi_now": np.nanmedian(sp[rec], axis=0), "sppi_early": np.nanmedian(sp[early], axis=0),
            "bright_now": np.nanmedian(bright[rec], axis=0),
            "bright_early": np.nanmedian(bright[early], axis=0),
            "n_now": np.isfinite(sp[rec]).sum(0), "n_early": np.isfinite(sp[early]).sum(0),
        }, index=b.index)
    out["sppi_diff"] = out["sppi_now"] - out["sppi_early"]
    return out


def load() -> pd.DataFrame:
    import warnings
    warnings.filterwarnings("ignore", category=RuntimeWarning)
    t = gpd.read_parquet(TABLE).drop(columns="geometry")
    parts = []
    for d in sorted((ONSET / "quad").iterdir()):
        npz = d / "per_building.npz"
        if not npz.exists():
            continue
        w = json.loads((d / "window.json").read_text())
        b = t[t["quadrat"].eq(d.name)]
        parts.append(b.join(_epoch_frame(npz, w["label_end"], b)))
    for region, (quads, label_end) in SMALL.items():
        npz = ONSET / "small" / region / "per_building.npz"
        b = t[t["quadrat"].isin(quads)]
        parts.append(b.join(_epoch_frame(npz, label_end, b)))
    df = pd.concat(parts)
    return df[(df["n_now"] >= 2) & (df["n_early"] >= 2)].copy()


def _auc(y: np.ndarray, s: np.ndarray) -> float:
    from scipy.stats import rankdata
    ok = np.isfinite(s)
    y, s = y[ok], s[ok]
    n1, n0 = y.sum(), (~y).sum()
    if n1 < 5 or n0 < 5:
        return np.nan
    r = rankdata(s)
    return float((r[y].sum() - n1 * (n1 + 1) / 2) / (n1 * n0))


def _auc_within(y, s, area, nb=5) -> float:
    edges = np.quantile(area, np.linspace(0, 1, nb + 1))
    tot, w = 0.0, 0
    for lo, hi in zip(edges[:-1], edges[1:]):
        m = (area >= lo) & (area <= hi)
        a = _auc(y[m], s[m])
        if a == a:
            tot += a * m.sum()
            w += m.sum()
    return tot / w if w else np.nan


def step_auc(df: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for q, g in df.groupby("quadrat"):
        y = g["has_pv"].to_numpy(bool)
        if y.sum() < 10 or (~y).sum() < 10:
            continue
        area = g["roof_area_m2"].to_numpy(float)
        row = {"quadrat": q, "n": len(g), "n_pv": int(y.sum())}
        for c in ("sppi_now", "sppi_early", "sppi_diff", "bright_early", "p_oof"):
            s = g[c].to_numpy(float)
            row[f"auc_{c}"] = _auc(y, s)
            row[f"aucws_{c}"] = _auc_within(y, s, area)
        rows.append(row)
    return pd.DataFrame(rows)


def _cls(area: np.ndarray) -> np.ndarray:
    return np.clip(np.searchsorted(SIZE_EDGES, area, side="right") - 1, 0, len(SIZE_EDGES) - 2)


def _priced(raw: pd.Series, true: pd.Series, q: str, others: list[str]) -> float:
    """One sum-unbiased constant from `others`, applied to area q."""
    k = true[others].sum() / raw[others].sum()
    return float(raw[q] * k)


class _Counts:
    """Per area x roof-size class x cut counts, so the adjusted count for any area with any
    set of donor areas is array arithmetic. FPR comes from the area's own 2016-19 roofs; TPR
    and mean PV area per PV roof from the donors."""

    def __init__(self, d: pd.DataFrame, qs: list[str]):
        nk, nc = len(SIZE_EDGES) - 1, len(CUT_GRID)
        self.N = np.zeros((len(qs), nk))
        self.F = np.zeros((len(qs), nk, nc))
        self.E = np.zeros((len(qs), nk, nc))
        self.P = np.zeros((len(qs), nk))
        self.TP = np.zeros((len(qs), nk, nc))
        self.A = np.zeros((len(qs), nk))
        for i, q in enumerate(qs):
            g = d[d["quadrat"] == q]
            k = _cls(g["roof_area_m2"].to_numpy())
            now = g["sppi_now"].to_numpy()[:, None] >= CUT_GRID[None, :]
            early = g["sppi_early"].to_numpy()[:, None] >= CUT_GRID[None, :]
            pv = g["has_pv"].to_numpy(bool)
            area = g["pv_area_true_m2"].to_numpy(float)
            for kk in range(nk):
                m = k == kk
                self.N[i, kk] = m.sum()
                self.F[i, kk] = now[m].sum(0)
                self.E[i, kk] = early[m].sum(0)
                self.P[i, kk] = (m & pv).sum()
                self.TP[i, kk] = now[m & pv].sum(0)
                self.A[i, kk] = area[m & pv].sum()

    def estimate(self, i: int, donors: np.ndarray, c: int) -> float:
        P = self.P[donors].sum(0)
        ok = (P >= 5) & (self.N[i] > 0)
        tpr = np.where(ok, self.TP[donors, :, c].sum(0) / np.maximum(P, 1), 0.0)
        mean_a = np.where(ok, self.A[donors].sum(0) / np.maximum(P, 1), 0.0)
        n = np.maximum(self.N[i], 1)
        f, fpr = self.F[i, :, c] / n, self.E[i, :, c] / n
        ok &= (tpr - fpr) > 0.02
        pi = np.clip(np.where(ok, (f - fpr) / np.where(ok, tpr - fpr, 1.0), 0.0), 0.0, 1.0)
        return float((pi * self.N[i] * mean_a).sum())


def _best_cut(grid: dict, true: pd.Series, others: list[str]) -> float | None:
    """The cut whose leave-one-out pricing over `others` has the smallest median error."""
    best, bc = np.inf, None
    for c, r in grid.items():
        if (r[others] <= 0).any():
            continue
        errs = [abs(np.log2(_priced(r, true, x, [z for z in others if z != x]) / true[x]))
                for x in others if true[x] > 0]
        e = float(np.median(errs))
        if e < best:
            best, bc = e, c
    return bc


def step_level(df: pd.DataFrame, scope: str) -> pd.DataFrame:
    d = df if scope == "all" else df[df["roof_area_m2"] < 400]
    qs = sorted(d["quadrat"].unique())
    true = d.groupby("quadrat")["pv_area_true_m2"].sum().reindex(qs)
    qs = [q for q in qs if true[q] > 0]
    d = d[d["quadrat"].isin(qs)]
    true = true.reindex(qs)
    area = d["roof_area_m2"]
    raw = {
        "roof_area": d.groupby("quadrat")["roof_area_m2"].sum().reindex(qs),
        "roofclf": (d["p_oof"] * area).groupby(d["quadrat"]).sum().reindex(qs),
    }
    now_raw = {c: (area * (d["sppi_now"] >= c)).groupby(d["quadrat"]).sum().reindex(qs, fill_value=0)
               for c in CUT_GRID}
    diff_raw = {c: (area * (d["sppi_diff"] >= c)).groupby(d["quadrat"]).sum().reindex(qs, fill_value=0)
                for c in DIFF_GRID}
    cnt = _Counts(d, qs)
    rows = []
    for i, q in enumerate(qs):
        o = [x for x in qs if x != q]
        row = {"quadrat": q, "true_m2": float(true[q]), "n": int((d["quadrat"] == q).sum())}
        for name, r in raw.items():
            row[name] = _priced(r, true, q, o)
        for name, grid in (("sppi_now", now_raw), ("sppi_diff", diff_raw)):
            bc = _best_cut(grid, true, o)
            row[name] = _priced(grid[bc], true, q, o) if bc is not None else np.nan
            row[f"{name}_cut"] = bc
        best, bc = np.inf, 0
        for c in range(len(CUT_GRID)):                      # cut chosen on the other areas
            errs = []
            for x in o:
                j = qs.index(x)
                donors = np.array([qs.index(z) for z in qs if z not in (q, x)])
                ex = cnt.estimate(j, donors, c)
                errs.append(abs(np.log2(ex / true[x])) if ex > 0 else 5.0)
            e = float(np.median(errs))
            if e < best:
                best, bc = e, c
        row["adjusted"] = cnt.estimate(i, np.array([qs.index(z) for z in o]), bc)
        row["adjusted_cut"] = float(CUT_GRID[bc])
        rows.append(row)
    return pd.DataFrame(rows)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", type=Path, default=Path("results/sppi_tests"))
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    df = load()
    # Alignment check: SPPI now from the fetched scenes against SPPI of the table's composite_0
    # means (same roofs, other imagery). A misaligned building order reads near zero.
    from scipy.stats import spearmanr

    from earthpv.sppi import compute_sppi
    sp0 = compute_sppi(df.b02_mean, df.b03_mean, df.b08_mean, df.b11_mean, df.b12_mean)
    r_align = float(spearmanr(sp0, df["sppi_now"], nan_policy="omit").statistic)
    print(f"{len(df)} roofs in {df['quadrat'].nunique()} areas; "
          f"Spearman(SPPI now, SPPI of composite_0) = {r_align:.3f}")
    auc = step_auc(df)
    pd.set_option("display.width", 240)
    print(auc.round(3).to_string(index=False))
    med = auc.drop(columns=["quadrat", "n", "n_pv"]).median().round(3)
    print("median over areas:\n" + med.to_string())
    res = {"n_roofs": int(len(df)), "n_areas": int(df["quadrat"].nunique()),
           "spearman_alignment": round(r_align, 3), "auc_per_area": auc.round(4).to_dict("records"),
           "auc_median": med.to_dict(), "level": {}}
    for scope in ("sub400", "all"):
        lv = step_level(df, scope)
        for e in ESTIMATORS:
            lv[f"err_{e}"] = np.log2(lv[e].clip(lower=1e-6) / lv["true_m2"])
        print(f"\n== level, {scope}: log2(est/true) per area, leave-one-area-out")
        print(lv[["quadrat", "n", "true_m2", *[f"err_{e}" for e in ESTIMATORS],
                  "sppi_now_cut", "sppi_diff_cut", "adjusted_cut"]].round(2).to_string(index=False))
        summ = {e: {"median_abs_log2": round(float(lv[f"err_{e}"].abs().median()), 3),
                    "mean_log2": round(float(lv[f"err_{e}"].mean()), 3),
                    "sum_ratio": round(float(lv[e].sum() / lv["true_m2"].sum()), 3),
                    "spearman": round(float(lv[[e, "true_m2"]].corr("spearman").iloc[0, 1]), 3)}
                for e in ESTIMATORS}
        print(pd.DataFrame(summ).T.to_string())
        res["level"][scope] = {"per_area": lv.round(4).to_dict("records"), "summary": summ}
    (a.out / "pakistan_sppi_epoch_level.json").write_text(json.dumps(res, indent=1, default=float) + "\n")
    keep = ["quadrat", "roof_area_m2", "pv_area_true_m2", "has_pv", "p_oof", "sppi_now",
            "sppi_early", "sppi_diff", "bright_now", "bright_early", "n_now", "n_early"]
    df[keep].to_parquet(Path("data/sppi_tests") / "pakistan_sppi_epochs.parquet")
    print(f"wrote {a.out / 'pakistan_sppi_epoch_level.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
