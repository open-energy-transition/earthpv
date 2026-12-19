"""Figures + numbers for the year-long per-pixel glint test on Lahore's calibration areas.

Reads the `analysis/` outputs of scripts/glint_quadrat_analyze.py prep for every
(quadrat, year) run present and writes results/glint_quadrat_year/{*.png, summary.json}.

Usage:
  .pixi/envs/default/bin/python scripts/glint_quadrat_report.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from scipy import stats  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from earthpv import glint  # noqa: E402
from earthpv.config import DATA_DIR  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
CUBE_ROOT = DATA_DIR / "glint" / "quadrat_year"
OUT = ROOT / "results" / "glint_quadrat_year"
QUADS = {"lahore_calib_6p61km2": "DHA Phase 5", "sundar_calib_4p34km2": "Sundar Industrial Estate"}
YEARS = {"y2026": "Nov 2025 - Oct 2026", "y2020": "Nov 2019 - Oct 2020 (placebo)"}

SURF, INK, INK2, GRID = "#fcfcfb", "#0b0b0b", "#52514e", "#e4e3df"
C_NOW, C_NULL, C3, C4 = "#2a78d6", "#eb6834", "#1baf7a", "#6250d6"
plt.rcParams.update({
    "figure.facecolor": SURF, "axes.facecolor": SURF, "savefig.facecolor": SURF,
    "axes.edgecolor": INK2, "axes.labelcolor": INK, "xtick.color": INK2, "ytick.color": INK2,
    "text.color": INK, "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.6,
    "axes.spines.top": False, "axes.spines.right": False, "font.size": 10,
    "axes.titlesize": 11, "axes.titleweight": "bold", "legend.frameon": False,
})


def wilson(k, n, z=1.96):
    if n == 0:
        return np.nan, np.nan, np.nan
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * np.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return p, max(c - h, 0), c + h


def load(q, tag):
    a = CUBE_ROOT / q / tag / "analysis"
    if not (a / "scene_gamma.csv").exists():
        return None
    return dict(
        px=pd.read_csv(a / "pixel_spike_rates.csv"),
        inst=pd.read_parquet(a / "installations.parquet"),
        null=pd.read_parquet(a / "null_installations.parquet"),
        clus=pd.read_parquet(a / "clusters.parquet"),
        gam=pd.read_csv(a / "scene_gamma.csv"),
        sc=pd.read_csv(a / "scenes.csv"),
        c100=pd.read_csv(a / "cells_100m.csv"),
        c200=pd.read_csv(a / "cells_200m.csv"),
        dir=a,
    )


def size_bins(a):
    return pd.cut(a, [0, 50, 100, 500, 1000, 1e7], labels=["<50", "50-100", "100-500", "500-1k", ">=1k"],
                  right=False)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    runs = {(q, t): load(q, t) for q in QUADS for t in YEARS}
    runs = {k: v for k, v in runs.items() if v is not None}
    summary = {}

    # ---------------------------------------------------------------- numbers
    for (q, t), r in runs.items():
        key = f"{q}:{t}"
        s = {}
        sc = r["sc"]
        s["acquisitions_read"] = int(len(sc))
        s["scenes_usable"] = int((sc.scene_clear >= 0.5).sum())
        s["median_shift_px"] = float(np.median(np.hypot(sc.shift_dx, sc.shift_dy)))
        px = r["px"].set_index("cls")
        s["pixel_rates_per_1e4"] = {c: dict(rate=float(px.loc[c, "rate_per_1e4_pixel_scenes"]),
                                            spikes=int(px.loc[c, "spikes"]),
                                            pixel_scenes=int(px.loc[c, "pixel_scenes"]))
                                    for c in px.index}
        i, n = r["inst"], r["null"]
        s["installations"] = int(len(i))
        s["inst_detect"] = {}
        for lab, g in i.groupby(size_bins(i.area_m2), observed=False):
            gn = n[n.src.isin(g.index)]
            k1, n1 = int((g.n_spike_scenes > 0).sum()), len(g)
            k0, n0 = int((gn.n_spike_scenes > 0).sum()), len(gn)
            s["inst_detect"][str(lab)] = dict(n=n1, k=k1, rate=k1 / n1 if n1 else None,
                                              null_k=k0, null_rate=k0 / n0 if n0 else None)
        k1, k0 = int((i.n_spike_scenes > 0).sum()), int((n.n_spike_scenes > 0).sum())
        s["inst_detect_all"] = dict(n=len(i), k=k1, null_k=k0)
        c = r["clus"]
        s["clusters"] = int(len(c))
        s["clusters_with_spike"] = int((c.n_spike_scenes > 0).sum())
        g = r["gam"]
        g = g[g.scene_clear >= 0.8]
        zz = g.gamma_B08 / g.se_B08
        s["gamma_B08"] = dict(n=int(len(g)), median=float(g.gamma_B08.median()),
                              max=float(g.gamma_B08.max()), min=float(g.gamma_B08.min()),
                              n_pos_3se=int((zz > 3).sum()), n_neg_3se=int((zz < -3).sum()),
                              median_se=float(g.se_B08.median()))
        vis = g[["gamma_B02", "gamma_B03", "gamma_B04"]].mean(1)
        s["gamma_VIS_max"] = float(vis.max())
        for cell, d in (("100m", r["c100"]), ("200m", r["c200"])):
            d = d[d.pixel_scenes > 0]
            rho_s = stats.spearmanr(d.spikes, d.pv_m2).statistic if d.spikes.std() > 0 else np.nan
            rho_c = stats.spearmanr(d.score, d.pv_m2).statistic
            rho_b = stats.spearmanr(d.score, d.bld_m2).statistic
            s[f"cells_{cell}"] = dict(n=int(len(d)), spearman_spikes_pv=float(rho_s),
                                      spearman_score_pv=float(rho_c), spearman_score_bld=float(rho_b),
                                      spikes_total=int(d.spikes.sum()))
        summary[key] = s

    # outline-predicted glint capability, timing of spikes, seasonal per-pixel AUC
    for (q, t), r in runs.items():
        i, n = r["inst"], r["null"]
        no = pd.read_parquet(r["dir"] / "null_orient_installations.parquet")
        cap = i.n_cap_dates.values > 0
        out = {}
        for lab, cmask in (("capable", cap), ("not_capable", ~cap)):
            mn = cmask[n.src.values]
            mo = cmask[no.src.values]
            out[lab] = dict(n=int(cmask.sum()), k=int((i.n_spike_scenes.values[cmask] > 0).sum()),
                            clusters=int(i[cmask & (i.n_spike_scenes.values > 0)].cluster.nunique()),
                            null_k=int((n.n_spike_scenes.values[mn] > 0).sum()), null_n=int(mn.sum()),
                            orient_null_k=int((no.n_spike_scenes.values[mo] > 0).sum()),
                            orient_null_n=int(mo.sum()))

        def on_cap(sp, cp):
            a = set(sp.split(",")) - {""}
            b = set(cp.split(",")) - {""}
            return len(a & b), len(a)
        x = np.array([on_cap(a_, b_) for a_, b_ in zip(i.spike_t, i.cap_t)] or [(0, 0)]).sum(0)
        y = np.array([on_cap(a_, i.cap_t.values[k]) for a_, k in zip(n.spike_t, n.src)] or [(0, 0)]).sum(0)
        out["spike_dates_on_predicted"] = dict(mapped=[int(x[0]), int(x[1])], null=[int(y[0]), int(y[1])])
        sc = r["sc"]
        p_date = i.n_cap_dates[cap].mean() / max((sc.scene_clear >= 0.8).sum(), 1)
        out["chance_share_predicted_dates"] = float(p_date)
        m = np.load(r["dir"] / "maps.npz")
        cls, pvf = m["cls"], m["pv_frac"]
        for b in ("seas_B08", "seas_B04"):
            a, bb = m[b][pvf >= 0.3], m[b][cls == "roof_noPV"]
            a, bb = a[np.isfinite(a)], bb[np.isfinite(bb)]
            out[f"{b}_auc_pv30_vs_roof"] = float(stats.mannwhitneyu(a, bb).statistic / len(a) / len(bb))
        summary[f"{q}:{t}"]["capability"] = out

    # facing-direction families (2026 vs placebo, DHA)
    fam = {}
    for (q, t), r in runs.items():
        i = r["inst"]
        e = i[i.elong >= 1.5]
        b = pd.cut(e.face_az, [90, 135, 160, 200, 225, 270.01], right=False,
                   labels=["90-135 (E-SE)", "135-160 (SE)", "160-200 (S)", "200-225 (SSW)", "225-270 (SW-W)"])
        fam[f"{q}:{t}"] = {str(k): dict(n=len(g), k=int((g.n_spike_scenes > 0).sum()))
                           for k, g in e.groupby(b, observed=False)}
    summary["facing_families"] = fam

    # observability: orientations within the specular lobe on usable scenes
    obs = {}
    tilts = np.arange(0, 46, 1.0)
    azs = np.arange(60, 301, 2.0)
    TT, AA = np.meshgrid(tilts, azs, indexing="ij")
    for (q, t), r in runs.items():
        if t != "y2026":
            continue
        sc = r["sc"][r["sc"].scene_clear >= 0.5]
        cnt = {}
        for tol in (5.0, 10.0):
            m = np.zeros(TT.shape, int)
            for _, x in sc.iterrows():
                mis = glint.misalignment_deg(x.sun_zen, x.sun_az, x.view_zen, x.view_az, TT, AA)
                m += mis <= tol
            cnt[tol] = m
        obs[q] = cnt
        # share of orientation space a panel can sit in and still glint >= once a year,
        # within the plausible frame set tilt 10-35, az 90-270
        box = (TT >= 10) & (TT <= 35) & (AA >= 90) & (AA <= 270)
        summary[f"{q}:observable"] = {
            f"tol{int(k)}": float((v[box] >= 1).mean()) for k, v in cnt.items()}
        # for DHA's mapped arrays: facing from the outline, tilt 10-35 uniform
        i = r["inst"]
        fa = i.face_az.values
        share = {}
        for k, v in cnt.items():
            ok = []
            for a in fa:
                col = np.argmin(np.abs(azs - a))
                ok.append((v[(tilts >= 10) & (tilts <= 35), col] >= 1).mean())
            share[f"tol{int(k)}"] = float(np.mean(ok))
        summary[f"{q}:mapped_arrays_observable"] = share

    (OUT / "summary.json").write_text(json.dumps(summary, indent=1, default=float))

    # ---------------------------------------------------------------- figures
    fig_geometry(runs, obs, tilts, azs)
    fig_rates(runs)
    fig_installations(runs)
    fig_gamma(runs)
    fig_density(runs)
    fig_examples(runs)
    fig_timing(runs)
    fig_seasonal_pixels(runs)
    fig_orientation(runs, summary)
    (OUT / "summary.json").write_text(json.dumps(summary, indent=1, default=float))
    print(json.dumps(summary, indent=1, default=float)[:6000])


def fig_geometry(runs, obs, tilts, azs):
    qs = [q for q in QUADS if q in obs]
    fig, axes = plt.subplots(1, len(qs), figsize=(6.2 * len(qs), 4.6), squeeze=False)
    for ax, q in zip(axes[0], qs):
        v = obs[q][5.0]
        im = ax.pcolormesh(azs, tilts, v, cmap="Blues", shading="nearest", vmin=0,
                           vmax=max(v.max(), 1))
        sc = runs[(q, "y2026")]["sc"]
        sc = sc[sc.scene_clear >= 0.5]
        for orb, colr in zip(sorted(sc.rel_orbit.unique()), (C_NULL, C4)):
            o = sc[sc.rel_orbit == orb]
            look = "east" if o.view_az.median() < 180 else "west"
            ax.scatter(o.spec_az, o.spec_tilt, s=12, c=colr, edgecolor=SURF, linewidth=0.6,
                       zorder=3, label=f"glinting orientation on a clear date, orbit R{int(orb):03d} (sensor to the {look})")
        i = runs[(q, "y2026")]["inst"]
        hist, edges = np.histogram(i.face_az, bins=np.arange(90, 272, 4))
        ax2 = ax.inset_axes([0, 1.02, 1, 0.18], sharex=ax)
        ax2.bar(edges[:-1] + 2, hist, width=3.4, color=INK2)
        ax2.set_axis_off()
        ax.set_xlim(85, 275)
        ax.set_ylim(0, 45)
        ax.set_xlabel("panel azimuth (deg from north)")
        ax.set_ylabel("panel tilt (deg)")
        ax.set_title(f"{QUADS[q]}: clear dates per year a panel can glint",
                     pad=40, loc="left")
        from matplotlib.patches import Patch
        ax.add_artist(ax.legend(handles=[Patch(color=INK2, label="bars above: mapped arrays, facing "
                                               "perpendicular to the outline's long axis")],
                                loc="lower right", fontsize=7.5))
        ax.axvline(180, color=INK2, lw=0.8, ls=":")
        cb = fig.colorbar(im, ax=ax, shrink=0.8)
        cb.set_label("clear dates in the lobe")
        ax.legend(loc="upper right", fontsize=7.5)
    fig.tight_layout()
    fig.savefig(OUT / "fig_geometry.png", dpi=150)
    plt.close(fig)


def fig_rates(runs):
    order = ["open_noPV", "roof_noPV", "pv_00-05", "pv_05-15", "pv_15-30", "pv_30-60", "pv_60+"]
    labels = ["open ground\nno PV", "roofs\nno PV", "PV fill\n<5%", "5-15%", "15-30%", "30-60%", ">60%"]
    qs = [q for q in QUADS if (q, "y2026") in runs]
    fig, axes = plt.subplots(1, len(qs), figsize=(6.2 * len(qs), 3.8), squeeze=False, sharey=True)
    for ax, q in zip(axes[0], qs):
        for j, (t, col) in enumerate((("y2026", C_NOW), ("y2020", C_NULL))):
            if (q, t) not in runs:
                continue
            px = runs[(q, t)]["px"].set_index("cls").reindex(order)
            k, n = px.spikes.values, px.pixel_scenes.values
            rate = 1e4 * k / n
            lo = 1e4 * stats.chi2.ppf(0.025, 2 * k) / 2 / n
            hi = 1e4 * stats.chi2.ppf(0.975, 2 * (k + 1)) / 2 / n
            x = np.arange(len(order)) + (j - 0.5) * 0.36
            ax.bar(x, rate, width=0.32, color=col, label=YEARS[t])
            ax.errorbar(x, rate, yerr=[rate - np.nan_to_num(lo), hi - rate], fmt="none",
                        ecolor=INK, elinewidth=0.8, capsize=2)
        ax.set_xticks(range(len(order)), labels, fontsize=8.5)
        ax.set_title(f"{QUADS[q]}: spikes per 10,000 clear pixel-dates", loc="left")
        ax.legend(fontsize=8.5)
    axes[0][0].set_ylabel("spikes per 10,000 pixel-dates (95% CI)")
    fig.tight_layout()
    fig.savefig(OUT / "fig_spike_rates.png", dpi=150)
    plt.close(fig)


def fig_installations(runs):
    qs = [q for q in QUADS if (q, "y2026") in runs]
    fig, axes = plt.subplots(1, len(qs), figsize=(6.2 * len(qs), 3.8), squeeze=False)
    for ax, q in zip(axes[0], qs):
        series = []
        for t in ("y2026", "y2020"):
            if (q, t) not in runs:
                continue
            i, n = runs[(q, t)]["inst"], runs[(q, t)]["null"]
            series.append((f"mapped PV, {t[1:]}", i, None, C_NOW if t == "y2026" else C3))
            series.append((f"same outlines on PV-free roofs, {t[1:]}", n, i,
                           C_NULL if t == "y2026" else C4))
        cats = ["<50", "50-100", "100-500", "500-1k", ">=1k"]
        w = 0.8 / len(series)
        for j, (lab, d, ref, col) in enumerate(series):
            area = d.area_m2 if ref is None else ref.area_m2.values[d.src.values]
            b = size_bins(pd.Series(np.asarray(area)))
            ps, los, his = [], [], []
            for c in cats:
                m = (b == c).values
                p, lo, hi = wilson(int((d.n_spike_scenes.values[m] > 0).sum()), int(m.sum()))
                ps.append(100 * p)
                los.append(100 * lo)
                his.append(100 * hi)
            x = np.arange(len(cats)) - 0.4 + (j + 0.5) * w
            ps, los, his = map(np.array, (ps, los, his))
            ax.bar(x, ps, width=w * 0.9, color=col, label=lab)
            ax.errorbar(x, ps, yerr=[ps - los, his - ps], fmt="none", ecolor=INK, elinewidth=0.7,
                        capsize=1.5)
        cnt = size_bins(runs[(q, "y2026")]["inst"].area_m2).value_counts().reindex(cats)
        ax.set_xticks(range(len(cats)), [f"{c} m²\nn={int(v)}" for c, v in zip(cats, cnt)], fontsize=8.5)
        ax.set_ylabel("installations with >= 1 spike (%)")
        ax.set_title(f"{QUADS[q]}: installations that spiked at least once", loc="left")
        ax.legend(fontsize=7.5)
    fig.tight_layout()
    fig.savefig(OUT / "fig_installations.png", dpi=150)
    plt.close(fig)


def fig_gamma(runs):
    qs = [q for q in QUADS if (q, "y2026") in runs]
    fig, axes = plt.subplots(2, len(qs), figsize=(6.2 * len(qs), 6.4), squeeze=False)
    for col, q in enumerate(qs):
        ax = axes[0][col]
        for t, c in (("y2026", C_NOW), ("y2020", C_NULL)):
            if (q, t) not in runs:
                continue
            g = runs[(q, t)]["gam"]
            g = g[g.scene_clear >= 0.8].copy()
            d = pd.to_datetime(g.datetime)
            doy = (d - pd.to_datetime([f"{x.year if x.month >= 11 else x.year - 1}-11-01" for x in d]).tz_localize("UTC")).dt.days
            ax.errorbar(doy, 100 * g.gamma_B08, yerr=200 * g.se_B08, fmt="o", ms=3.5, color=c,
                        ecolor=c, elinewidth=0.8, label=YEARS[t])
        ax.axhline(0, color=INK2, lw=0.8)
        ax.set_xticks([0, 61, 120, 181, 242, 304], ["Nov", "Jan", "Mar", "May", "Jul", "Sep"])
        ax.set_ylabel("PV excess, B08 (% reflectance\nat 100% fill, ±2 SE)")
        ax.set_title(f"{QUADS[q]}: PV-pixel excess brightness per date",
                     loc="left")
        ax.legend(fontsize=8.5)
        ax = axes[1][col]
        for t, c in (("y2026", C_NOW), ("y2020", C_NULL)):
            if (q, t) not in runs:
                continue
            g = runs[(q, t)]["gam"]
            g = g[g.scene_clear >= 0.8]
            ax.errorbar(g.spec_az, 100 * g.gamma_B08, yerr=200 * g.se_B08, fmt="o", ms=3.5,
                        color=c, ecolor=c, elinewidth=0.8, label=YEARS[t])
        ax.axhline(0, color=INK2, lw=0.8)
        ax.set_xlabel("azimuth a panel must face to glint that date (deg)")
        ax.set_ylabel("PV excess, B08 (%)")
        ax.legend(fontsize=8.5)
    fig.tight_layout()
    fig.savefig(OUT / "fig_ensemble.png", dpi=150)
    plt.close(fig)


def fig_density(runs):
    qs = [q for q in QUADS if (q, "y2026") in runs]
    fig, axes = plt.subplots(1, len(qs), figsize=(6.2 * len(qs), 3.8), squeeze=False)
    for ax, q in zip(axes[0], qs):
        for t, c in (("y2026", C_NOW), ("y2020", C_NULL)):
            if (q, t) not in runs:
                continue
            d = runs[(q, t)]["c200"]
            d = d[d.pixel_scenes > 0]
            rate = 1e4 * d.spikes / d.pixel_scenes
            rho = stats.spearmanr(d.spikes, d.pv_m2).statistic if d.spikes.std() > 0 else np.nan
            jit = np.random.default_rng(0).uniform(-0.15, 0.15, len(d))
            ax.scatter(d.pv_m2, rate + jit * (rate.max() > 0) * 0.0, s=14, color=c, alpha=0.75,
                       edgecolor=SURF, linewidth=0.5, label=f"{YEARS[t]}  (Spearman {rho:.2f})")
        ax.set_xlabel("mapped PV area in the 200 m cell (m²)")
        ax.set_ylabel("spikes per 10,000 pixel-dates")
        ax.set_title(f"{QUADS[q]}: spike rate vs mapped PV, 200 m cells", loc="left")
        ax.legend(fontsize=8.5)
    fig.tight_layout()
    fig.savefig(OUT / "fig_density.png", dpi=150)
    plt.close(fig)


def fig_examples(runs, n_each=4, half=10):
    """Strongest spikes on mapped-PV pixels and on PV-free roofs, DHA 2026."""
    key = ("lahore_calib_6p61km2", "y2026")
    if key not in runs:
        return
    a = runs[key]["dir"]
    qdir = a.parent
    maps = np.load(a / "maps.npz")
    zmin, spk, cls = maps["zmin"].astype(np.float32), maps["spk"], maps["cls"]
    pvf = maps["pv_frac"]
    sc = runs[key]["sc"]
    picks = []
    for kind, m in (("on mapped PV", np.char.startswith(cls, "pv_")), ("on a PV-free roof", cls == "roof_noPV")):
        t, y, x = np.nonzero(spk & m[None])
        if len(t) == 0:
            continue
        o = np.argsort(-zmin[t, y, x])
        used = set()
        for j in o:
            k = (t[j], y[j] // 8, x[j] // 8)
            if k in used:
                continue
            used.add(k)
            picks.append((kind, t[j], y[j], x[j]))
            if sum(p[0] == kind for p in picks) >= n_each:
                break
    if not picks:
        return
    med = None
    fig, axes = plt.subplots(2, len(picks), figsize=(2.1 * len(picks), 4.6), squeeze=False)
    for col, (kind, t, y, x) in enumerate(picks):
        r = sc.iloc[t]
        z = np.load(qdir / "scenes" / f"{r.item_id}.npz")
        if med is None:
            good = sc[sc.scene_clear >= 0.9].item_id.tolist()[:25]
            stack = [np.stack([(np.load(qdir / "scenes" / f"{i}.npz")[b].astype(np.float32) - 1000) / 1e4
                               for b in ("B04", "B03", "B02")], -1) for i in good]
            med = np.median(stack, 0)
        img = np.stack([(z[b].astype(np.float32) - r.boa_offset) / 1e4 for b in ("B04", "B03", "B02")], -1)
        H, W = pvf.shape
        y0, y1, x0, x1 = max(y - half, 0), min(y + half + 1, H), max(x - half, 0), min(x + half + 1, W)
        for row, im in enumerate((med, img)):
            ax = axes[row][col]
            crop = np.clip(im[y0:y1, x0:x1] / 0.30, 0, 1) ** 0.8
            ax.imshow(crop, interpolation="nearest")
            ax.contour(pvf[y0:y1, x0:x1] > 0.15, levels=[0.5], colors=["#e87ba4"], linewidths=0.7)
            ax.plot(x - x0, y - y0, "s", mfc="none", mec="#eda100", ms=9, mew=1.2)
            ax.set_xticks([])
            ax.set_yticks([])
            ax.grid(False)
            if row == 0:
                ax.set_title(f"{kind}\nz={zmin[t, y, x]:.0f}", fontsize=8.5, fontweight="normal")
            else:
                ax.set_xlabel(pd.Timestamp(r.datetime).strftime("%Y-%m-%d"), fontsize=8.5)
    axes[0][0].set_ylabel("usual (median)", fontsize=8.5)
    axes[1][0].set_ylabel("spike date", fontsize=8.5)
    fig.suptitle("DHA Phase 5: strongest single-date spikes, 210 m crops (pink: mapped PV; square: spike pixel)",
                 fontsize=10, x=0.01, ha="left")
    fig.tight_layout()
    fig.savefig(OUT / "fig_examples.png", dpi=150)
    plt.close(fig)


def fig_orientation(runs, summary):
    """DHA: arrays clustered by outline axis (modulo 90 deg). Family B's axes (~54 deg,
    i.e. 144/234) put one candidate facing on the orbit's glint track; family A's
    (~15 deg, i.e. 105/195) do not."""
    q = "lahore_calib_6p61km2"
    fams = [("A", "axes ~105°/195°\n(main street grid)", lambda a: (a <= 25) | (a >= 85)),
            ("B", "axes ~144°/234°\n(rotated blocks)", lambda a: (a >= 40) & (a <= 65))]
    fig, ax = plt.subplots(figsize=(7.6, 3.8))
    series = [("y2026", "mapped PV", C_NOW), ("y2026", "outlines on random PV-free roofs", C_NULL),
              ("y2026", "outlines on PV-free roofs, same grid orientation", C4),
              ("y2020", "mapped PV, placebo year 2020", C3)]
    w = 0.8 / len(series)
    out = {}
    for j, (t, lab, col) in enumerate(series):
        if (q, t) not in runs:
            continue
        r = runs[(q, t)]
        i = r["inst"]
        ax90 = i.face_az.values % 90
        if "random" in lab:
            d, src = r["null"], r["null"].src.values
        elif "same grid" in lab:
            d = pd.read_parquet(r["dir"] / "null_orient_installations.parquet")
            src = d.src.values
        else:
            d, src = i, np.arange(len(i))
        for k, (f, flab, rule) in enumerate(fams):
            m = rule(ax90[src])
            kk, nn = int((d.n_spike_scenes.values[m] > 0).sum()), int(m.sum())
            p, lo, hi = wilson(kk, nn)
            out[f"{t}:{lab}:{f}"] = dict(k=kk, n=nn)
            x = k - 0.4 + (j + 0.5) * w
            ax.bar(x, 100 * p, width=w * 0.9, color=col, label=lab if k == 0 else None)
            ax.errorbar(x, 100 * p, yerr=[[100 * (p - lo)], [100 * (hi - p)]], fmt="none",
                        ecolor=INK, elinewidth=0.8, capsize=2)
            ax.text(x, 100 * hi + 0.4, f"{kk}/{nn}", ha="center", fontsize=7, color=INK2, rotation=90,
                    va="bottom")
    ax.set_xticks(range(len(fams)), [f[1] for f in fams])
    ax.set_ylabel("installations with >= 1 spike (%)")
    ax.set_ylim(0, 30)
    ax.set_title("DHA Phase 5: arrays clustered by outline orientation", loc="left")
    ax.legend(fontsize=7.5, loc="upper left")
    fig.tight_layout()
    fig.savefig(OUT / "fig_orientation.png", dpi=150)
    plt.close(fig)
    summary["dha_orientation_families"] = out


def fig_timing(runs):
    """Per clear date: installations spiking (mapped vs PV-free-roof null), with the
    specular azimuth of the date; DHA and Sundar, both years."""
    keys = [k for k in [(q, t) for q in QUADS for t in YEARS] if k in runs]
    fig, axes = plt.subplots(len(keys), 1, figsize=(10, 2.3 * len(keys)), squeeze=False, sharex=True)
    for ax, (q, t) in zip(axes[:, 0], keys):
        r = runs[(q, t)]
        sc = r["sc"].copy()
        sc["t"] = np.arange(len(sc))
        d = pd.to_datetime(sc.datetime)
        y0 = d.dt.year.where(d.dt.month >= 11, d.dt.year - 1)
        sc["doy"] = (d - pd.to_datetime(y0.astype(str) + "-11-01").dt.tz_localize("UTC")).dt.days
        def per_date(df):
            c = np.zeros(len(sc), int)
            for st in df.spike_t:
                for x in str(st).split(","):
                    if x != "":
                        c[int(x)] += 1
            return c
        cm, cn = per_date(r["inst"]), per_date(r["null"])
        ok = (sc.scene_clear >= 0.8).values
        ax.vlines(sc.doy[ok] - 0.8, 0, cm[ok], color=C_NOW, lw=2.2, label="mapped PV installations spiking")
        ax.vlines(sc.doy[ok] + 0.8, 0, cn[ok], color=C_NULL, lw=2.2, label="same outlines on PV-free roofs")
        ax.plot(sc.doy[ok], np.zeros(ok.sum()) - 0.6, "|", color=INK2, ms=5)
        ax.set_ylim(-1.2, max(cm.max(), cn.max(), 3) * 1.15)
        ax.set_ylabel("installations")
        ax.set_title(f"{QUADS[q]}, {YEARS[t]}", loc="left", fontsize=10)
        if ax is axes[0, 0]:
            ax.legend(fontsize=8.5, loc="upper right")
    axes[-1, 0].set_xticks([0, 30, 61, 92, 120, 151, 181, 212, 242, 273, 304, 334],
                           ["Nov", "Dec", "Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct"])
    axes[-1, 0].set_xlabel("ticks under the axis: clear dates (>= 80% clear)")
    fig.tight_layout()
    fig.savefig(OUT / "fig_timing.png", dpi=150)
    plt.close(fig)


def fig_seasonal_pixels(runs):
    qs = [q for q in QUADS if (q, "y2026") in runs]
    fig, axes = plt.subplots(1, len(qs), figsize=(6.2 * len(qs), 3.6), squeeze=False)
    bins = np.linspace(-0.0025, 0.0035, 61)
    for ax, q in zip(axes[0], qs):
        for t, ls in (("y2026", "-"), ("y2020", ":")):
            if (q, t) not in runs:
                continue
            m = np.load(runs[(q, t)]["dir"] / "maps.npz")
            x, cls, pvf = m["seas_B08"], m["cls"], m["pv_frac"]
            a, b = x[pvf >= 0.3], x[cls == "roof_noPV"]
            a, b = a[np.isfinite(a)], b[np.isfinite(b)]
            auc = stats.mannwhitneyu(a, b).statistic / len(a) / len(b)
            ax.hist(a, bins, density=True, histtype="step", color=C_NOW, ls=ls, lw=1.6,
                    label=f"pixels >= 30% PV, {t[1:]} (AUC {auc:.2f})")
            ax.hist(b, bins, density=True, histtype="step", color=C_NULL, ls=ls, lw=1.6,
                    label=f"PV-free roofs, {t[1:]}")
        ax.set_xlabel("B08 change per degree of sun zenith (reflectance/deg)")
        ax.set_ylabel("density")
        ax.set_title(f"{QUADS[q]}: per-pixel seasonal response", loc="left")
        ax.legend(fontsize=7.5)
    fig.tight_layout()
    fig.savefig(OUT / "fig_seasonal_pixels.png", dpi=150)
    plt.close(fig)


if __name__ == "__main__":
    main()
