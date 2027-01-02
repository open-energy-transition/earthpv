#!/usr/bin/env python
"""Regenerate every figure the documentation site and the README embed.

Run with the pixi `default` environment (matplotlib + pillow only, no GPU):

    pixi run docs-figures
    # or
    .pixi/envs/default/bin/python scripts/build_docs_figures.py

Outputs land in `docs/assets/figures/`. Each chart is written twice, as
`<name>.svg` (light) and `<name>.dark.svg` (dark), so MkDocs Material can swap
them with the `#only-light` / `#only-dark` image suffixes and the site reads
correctly in both themes.

Numbers come from files on disk wherever a file exists, so a re-run after a new
pipeline pass picks up the new values:

  * glint sensitivity      results/glint_validation_pakistan/pakistan_stats_by_size.csv
  * calibration table      configs/calibration/pakistan_candidate_precision.yaml
  * hero capacity map      results/pakistan_pv_density_scientific.png (auto-cropped)
  * spectral signatures    results/detection_spectral_signatures.csv and
    and per-cue AUC        results/detection_feature_auc.csv, both written by
                           scripts/detection_domain_examples.py from gitignored data/
  * covered-roof spectra   results/roofclf_covered_roof_spectra.csv, written by
                           scripts/roofclf_covered_spectra.py from the same table

The one exception is the per-installation recall table, which `earthpv evaluate`
prints to stdout rather than writing to disk; it is transcribed into RECALL
below with the checkpoint it came from.

Palette: the three series slots of the interactive result pages' "night lights"
design system (amber / blue / aqua = the atlas's accent / large / domain), on the
same surfaces the docs site paints -- see docs/assets/stylesheets/extra.css, which
carries the same values as MkDocs Material variables. Slot order is fixed, so slot 1
is the primary series on every chart.
"""

from __future__ import annotations

import base64
import csv
import json
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib.ticker import FuncFormatter, NullFormatter, NullLocator  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "assets" / "figures"

_MISSING_REPORTED: set[str] = set()


def source(rel: str) -> Path | None:
    """One generated figure's input file, or None when this machine does not have it.

    `results/` is gitignored in its entirety, so a fresh checkout -- the docs CI above
    all -- carries none of the pipeline outputs these charts read, and an unguarded
    `open()` there fails the whole run before any figure is written. A missing source
    now skips just the figures that need it, says so, and leaves the committed SVG under
    `docs/assets/figures/` in place: the same degrade-and-announce behaviour
    `sync_interactive()` and `crop_hero_map()` have always had.

    Deliberately NOT used for inputs under `configs/`, which are tracked -- a missing
    file there is a real error and should still stop the run.
    """
    p = ROOT / rel
    if p.exists():
        return p
    if rel not in _MISSING_REPORTED:
        _MISSING_REPORTED.add(rel)
        print(f"  {rel} missing, skipping the figures that read it")
    return None


# --------------------------------------------------------------------------- theme


@dataclass(frozen=True)
class Theme:
    """One rendering mode. Series hues are the atlas slots, per mode."""

    name: str
    surface: str
    ink: str
    ink_dim: str
    ink_faint: str
    rule: str
    card: str
    s1: str
    s2: str
    s3: str
    s4: str


# `surface` is the page background these charts sit directly on, and `card` the panel
# fill the diagram boxes use, so both are the `--pv-page` / `--pv-panel` values from
# docs/assets/stylesheets/extra.css. `rule` is that stylesheet's hairline flattened
# against the surface and pushed a little harder, since a gridline has to read on its
# own where a table border has cell text next to it.
# s4 (violet) marks false alarms and hard negatives in the two flywheel figures. Until
# 2026-11-13 it was the "roofclf + SPPI" category of fig_capacity_composition.
LIGHT = Theme("light", "#f1ebdd", "#2a2216", "#5f5540", "#857a61", "#cfc0a5", "#faf6ec",
              "#c25e12", "#1c6fa8", "#1f9b8a", "#7550b0")
DARK = Theme("dark", "#100d09", "#f7f1e6", "#c9bda4", "#93866c", "#3a2d16", "#1a160f",
             "#f5a623", "#4fb2e8", "#2fd9c4", "#9c6fd1")
THEMES = (LIGHT, DARK)


def new_fig(t: Theme, w: float, h: float):
    fig, ax = plt.subplots(figsize=(w, h))
    fig.patch.set_facecolor(t.surface)
    ax.set_facecolor(t.surface)
    for spine in ax.spines.values():
        spine.set_visible(False)
    ax.tick_params(colors=t.ink_dim, labelsize=9, length=0)
    return fig, ax


def style_axes(ax, t: Theme, *, xgrid=False, ygrid=False):
    ax.grid(axis="y" if ygrid else "x", visible=xgrid or ygrid,
            color=t.rule, linewidth=0.8, zorder=0)
    ax.set_axisbelow(True)
    for lbl in ax.get_xticklabels() + ax.get_yticklabels():
        lbl.set_color(t.ink_dim)


def save(fig, t: Theme, stem: str):
    OUT.mkdir(parents=True, exist_ok=True)
    suffix = ".svg" if t.name == "light" else ".dark.svg"
    path = OUT / f"{stem}{suffix}"
    fig.savefig(path, format="svg", facecolor=t.surface, bbox_inches="tight", pad_inches=0.18)
    plt.close(fig)
    print(f"  wrote {path.relative_to(ROOT)}")


def titled(fig, t: Theme, title: str, subtitle: str = "", width: int = 96):
    """Left-aligned title block above the axes, wrapped so it never collides."""
    h = fig.get_size_inches()[1]
    line = 0.19 / h  # one 9.5pt line, in figure-height units
    lines = textwrap.wrap(subtitle, width) if subtitle else []
    top = 1.0 + (len(lines) + 1.4) * line
    fig.text(0.0, top, title, ha="left", va="baseline", color=t.ink,
             fontsize=12.5, fontweight="bold")
    for i, ln in enumerate(lines):
        fig.text(0.0, top - (i + 1.15) * line, ln, ha="left", va="baseline",
                 color=t.ink_dim, fontsize=9.5)


plt.rcParams.update({
    "font.family": "DejaVu Sans",
    "svg.fonttype": "none",
    "figure.dpi": 110,
})


# ------------------------------------------------------------------- source data

# Per-installation recall at threshold 0.3, checkpoint v2_combined/terramind-pv-epoch=39.
# Printed by `earthpv evaluate`; transcribed because that stage has no file output.
RECALL = {
    "buckets": ["250 - 500", "500 - 1000", ">= 1000"],
    "germany": [0.95, 0.84, 0.83],
    "punjab": [0.14, 0.16, 0.55],
    "punjab_germany_only": [None, None, 0.18],
}


def read_border_profile():
    f = source("results/border_array_size.csv")
    a = source("results/border_register_anchor.csv")
    if not f or not a:
        return None, None
    return list(csv.DictReader(f.open())), list(csv.DictReader(a.open()))


def fig_border_array_size(t: Theme):
    """The France-Germany border as a natural experiment on installation size.

    Left: median mapped array against signed distance to the border. Right: the same
    question asked of the two complete registers, which is the only unbiased version,
    because the left panel's German series comes from OSM at ~3.6% completeness and is
    biased toward larger arrays.
    """
    rows, anchor = read_border_profile()
    if not rows or not anchor:
        return
    fig, (ax, ax2) = plt.subplots(
        1, 2, figsize=(8.8, 3.5), gridspec_kw={"width_ratios": [1.6, 1.0]})
    fig.patch.set_facecolor(t.surface)
    for a in (ax, ax2):
        a.set_facecolor(t.surface)
        for sp in a.spines.values():
            sp.set_visible(False)
        a.tick_params(colors=t.ink_dim, labelsize=8, length=0)

    for side, colour in (("France", t.s2), ("Germany", t.s1)):
        r = [x for x in rows if x["side"] == side]
        if not r:
            continue
        mid = [(float(x["bin_lo_km"]) + float(x["bin_hi_km"])) / 2 for x in r]
        med = [float(x["median_m2"]) for x in r]
        ax.fill_between(mid, [float(x["p25_m2"]) for x in r],
                        [float(x["p75_m2"]) for x in r], color=colour, alpha=0.16,
                        linewidth=0)
        n = sum(int(x["n"]) for x in r)
        ax.plot(mid, med, color=colour, linewidth=2.2, marker="o", markersize=4,
                label=f"{side} (n={n:,})")
    ax.axvline(0, color=t.ink_dim, linewidth=1.1, linestyle="--", alpha=0.75)
    ax.text(0, ax.get_ylim()[1], " border", color=t.ink_dim, fontsize=8,
            ha="left", va="top")
    ax.set_yscale("log")
    # Log minor ticks render as bare dashes down the spine-less left edge; the decade
    # labels alone carry the scale here.
    ax.yaxis.set_minor_formatter(NullFormatter())
    ax.yaxis.set_minor_locator(NullLocator())
    ax.set_xlabel("distance to the France-Germany border (km)", color=t.ink_dim, fontsize=8.5)
    ax.set_ylabel("median mapped array (m$^2$)", color=t.ink_dim, fontsize=8.5)
    ax.set_title("Geolocated, but not equally complete", color=t.ink, fontsize=9.5,
                 loc="left", pad=6)
    leg = ax.legend(frameon=False, fontsize=8, loc="upper left")
    for txt in leg.get_texts():
        txt.set_color(t.ink_dim)
    style_axes(ax, t, ygrid=True)

    fr = next(x for x in anchor if x["side"] == "France")
    de = next(x for x in anchor if x["side"] == "Germany")
    vals = [float(fr["mean_kwp_per_unit"]), float(de["mean_kwp_per_unit"])]
    ax2.bar([0, 1], vals, width=0.55, color=[t.s2, t.s1])
    for i, (v, row) in enumerate(zip(vals, (fr, de))):
        ax2.text(i, v + 0.25, f"{v:.2f} kWp", ha="center", va="bottom", color=t.ink,
                 fontsize=9, fontweight="bold")
        ax2.text(i, 0.35, f"n={int(row['n_units']):,}", ha="center", va="bottom",
                 color=t.surface, fontsize=7.5)
    ax2.set_xticks([0, 1])
    ax2.set_xticklabels(["France\n(dep 67/68/57)", "Germany\n(BW/RP/SL)"], fontsize=8)
    ax2.set_ylabel("mean per sub-36 kW unit (kWp)", color=t.ink_dim, fontsize=8.5)
    ax2.set_ylim(0, max(vals) * 1.3)
    ax2.set_title(f"Both registers, same band: {vals[1] / vals[0]:.2f}x",
                  color=t.ink, fontsize=9.5, loc="left", pad=6)
    style_axes(ax2, t, ygrid=True)

    titled(fig, t,
           "Rooftop arrays double in size at the German border",
           "Left: median mapped array by distance to the border. France is flat at about "
           "21 m\u00b2 right up to it. The German series sits far higher but is erratic, because "
           "German OSM covers only ~3.6% of registered units and favours large arrays. "
           "Right: the unbiased version, both complete registers cut to the same sub-36 kW "
           "band. The real step is 1.95x, not the ~5x the left panel suggests. Same climate "
           "and building stock either side, different feed-in tariff history.")
    fig.tight_layout()
    save(fig, t, "border_array_size")



def read_germany_calibration():
    cliff = source("results/germany_mastr_coordinate_cliff.csv")
    gem = source("results/germany_roofclf_capacity_per_gemeinde.csv")
    cmp_ = source("results/germany_method_comparison.csv")
    if not (cliff and gem and cmp_):
        return None, None, None
    return (list(csv.DictReader(cliff.open())), list(csv.DictReader(gem.open())),
            list(csv.DictReader(cmp_.open())))


def fig_germany_calibration(t: Theme):
    """How Germany's rooftop capacity was calibrated without a single mapped quadrat.

    Three questions in order: why the register's coordinates cannot supervise the estimate,
    what the calibration actually is, and whether any of it beat a trivial baseline.
    """
    cliff, gem, cmp_ = read_germany_calibration()
    if not cliff:
        return
    fig, (ax1, ax2, ax3) = plt.subplots(
        1, 3, figsize=(12.4, 3.6), gridspec_kw={"width_ratios": [1.0, 1.15, 1.25]})
    fig.patch.set_facecolor(t.surface)
    for a in (ax1, ax2, ax3):
        a.set_facecolor(t.surface)
        for sp in a.spines.values():
            sp.set_visible(False)
        a.tick_params(colors=t.ink_dim, labelsize=8, length=0)

    # --- 1. the coordinate cliff -------------------------------------------------
    bands = [r["band"] for r in cliff]
    gwp = [float(r["gwp"]) for r in cliff]
    pct = [float(r["pct_geolocated"]) for r in cliff]
    below = [r["below_seg_floor"] == "True" for r in cliff]
    x = np.arange(len(bands))
    ax1.bar(x, gwp, width=0.62,
            color=[t.s2 if b else t.rule for b in below])
    for i, (g_, p_) in enumerate(zip(gwp, pct)):
        ax1.text(i, g_ + 0.7, f"{p_:.0f}%", ha="center", color=t.s1,
                 fontsize=8.5, fontweight="bold")
    ax1.set_xticks(x)
    ax1.set_xticklabels([b.replace(" kWp", "") for b in bands], fontsize=8)
    ax1.set_ylabel("registered capacity (GWp)", color=t.ink_dim, fontsize=8.5)
    ax1.set_xlabel("installation size (kWp)", color=t.ink_dim, fontsize=8.5)
    ax1.set_ylim(0, max(gwp) * 1.22)
    ax1.set_title("1. Coordinates stop where the capacity is",
                  color=t.ink, fontsize=9.5, loc="left", pad=6)
    ax1.text(0.02, 0.94, "orange % = share with coordinates\nblue = below the 400 m$^2$ floor",
             transform=ax1.transAxes, color=t.ink_dim, fontsize=7.6, va="top")
    style_axes(ax1, t, ygrid=True)

    # --- 2. the calibration itself -----------------------------------------------
    cm2 = np.array([float(r["credited_m2"]) for r in gem])
    truth = np.array([float(r["truth_kw"]) for r in gem])
    m = (cm2 > 0) & (truth > 0)
    cm2, truth = cm2[m], truth[m]
    ratio = truth.sum() / cm2.sum()
    ax2.scatter(cm2, truth, s=5, alpha=0.20, color=t.s2, linewidths=0)
    # Bound the line and the axes to where the municipalities actually are: a handful of
    # near-zero ones otherwise stretch a log axis across decades that hold no data.
    lo, hi = np.percentile(cm2, [0.5, 99.5])
    xs = np.array([lo, hi])
    ax2.plot(xs, xs * ratio, color=t.s1, linewidth=2.0,
             label=f"fitted {ratio:.3f} kWp/m$^2$")
    ax2.set_xscale("log")
    ax2.set_yscale("log")
    ax2.set_xlim(lo * 0.7, hi * 1.4)
    ax2.set_ylim(np.percentile(truth, 0.5) * 0.7, np.percentile(truth, 99.5) * 1.4)
    for axis in (ax2.xaxis, ax2.yaxis):
        axis.set_minor_formatter(NullFormatter())
        axis.set_minor_locator(NullLocator())
    ax2.set_xlabel("credited roof area per municipality (m$^2$)",
                   color=t.ink_dim, fontsize=8.5)
    ax2.set_ylabel("registered capacity (kWp)", color=t.ink_dim, fontsize=8.5)
    ax2.set_title(f"2. One constant, fitted on {len(cm2):,} municipalities",
                  color=t.ink, fontsize=9.5, loc="left", pad=6)
    leg = ax2.legend(frameon=False, fontsize=8, loc="lower right")
    for tx in leg.get_texts():
        tx.set_color(t.ink_dim)
    style_axes(ax2, t, ygrid=True)

    # --- 3. did any of it beat the baseline? -------------------------------------
    samples = ["PV-dense (selected)", "representative"]
    ests = ["roofclf, coordinate labels", "roofclf, register-count prior",
            "roof area x a constant"]
    colours = {ests[0]: t.s4, ests[1]: t.s2, ests[2]: t.s3}
    w = 0.26
    for i, est in enumerate(ests):
        vals = [next(float(r["median_municipal_abs_pct_err"]) for r in cmp_
                     if r["sample"] == s and r["estimator"] == est) for s in samples]
        pos = np.arange(len(samples)) + (i - 1) * w
        ax3.bar(pos, vals, width=w, color=colours[est], label=est)
        for p_, v_ in zip(pos, vals):
            ax3.text(p_, v_ + 1.2, f"{v_:.0f}", ha="center", color=t.ink, fontsize=7.6)
    ax3.set_xticks(np.arange(len(samples)))
    ax3.set_xticklabels(["55 PV-dense\nmunicipalities", "1,101 representative\nmunicipalities"],
                        fontsize=8)
    ax3.set_ylabel("median municipal error (%)", color=t.ink_dim, fontsize=8.5)
    ax3.set_ylim(0, 82)
    ax3.set_title("3. The apparent win was the sample",
                  color=t.ink, fontsize=9.5, loc="left", pad=6)
    leg = ax3.legend(frameon=False, fontsize=7.4, loc="upper left")
    for tx in leg.get_texts():
        tx.set_color(t.ink_dim)
    style_axes(ax3, t, ygrid=True)

    titled(fig, t,
           "Calibrating German rooftop PV without a single mapped quadrat",
           "Germany has no exhaustively mapped calibration boxes, so the usual coverage-ratio "
           "route is shut. MaStR is complete instead. (1) It publishes coordinates only at and "
           "above 30 kWp, so 42.1 of the 49.0 GWp below the detection floor can never be "
           "located, which is why training on coordinates made the estimate worse. (2) The "
           "calibration is one constant, kWp per credited roof area, fitted against the "
           "register per municipality. (3) Supervising with per-municipality COUNTS fixes the "
           "label problem, but on a representative sample it only ties multiplying roof area "
           "by a constant.",
           width=150)
    fig.tight_layout()
    save(fig, t, "germany_calibration")



def read_germany_validation_bands():
    f = source("results/germany_osm_validation_bands.csv")
    if not f:
        return None
    return list(csv.DictReader(f.open()))


def fig_germany_register_validation(t: Theme):
    """What a hand-mapped OSM polygon is worth, measured against a complete register.

    Left and centre are the rooftop finding, which is where the whole overstatement sat;
    right is the ground finding, which is about the polygon population rather than the
    constant.
    """
    rows = read_germany_validation_bands()
    if not rows:
        return
    rf = [r for r in rows if r["placement"] == "rooftop"]
    gr = [r for r in rows if r["placement"] == "ground"]
    fig, (ax1, ax2, ax3) = plt.subplots(
        1, 3, figsize=(12.4, 3.6), gridspec_kw={"width_ratios": [1.0, 1.1, 1.0]})
    fig.patch.set_facecolor(t.surface)
    for a in (ax1, ax2, ax3):
        a.set_facecolor(t.surface)
        for sp in a.spines.values():
            sp.set_visible(False)
        a.tick_params(colors=t.ink_dim, labelsize=8, length=0)

    # --- 1. the measured constant collapses with polygon size ---------------------
    lab = [r["band"] for r in rf]
    meas = [float(r["measured_kwp_per_m2"]) for r in rf]
    x = np.arange(len(lab))
    ax1.bar(x, meas, width=0.6, color=t.s2)
    ax1.axhline(0.18, color=t.s1, linewidth=1.8, linestyle="--")
    ax1.text(len(lab) - 0.45, 0.184, "assumed 0.18", color=t.s1, fontsize=8,
             ha="right", va="bottom", fontweight="bold")
    for i, (v, r) in enumerate(zip(meas, rf)):
        ax1.text(i, v + 0.006, f"{v:.3f}", ha="center", color=t.ink, fontsize=8.5,
                 fontweight="bold")
        ax1.text(i, 0.004, f"n={int(r['n_matched_one_unit'])}", ha="center",
                 color=t.surface, fontsize=7.2)
    ax1.set_xticks(x)
    ax1.set_xticklabels(lab, fontsize=8)
    ax1.set_xlabel("OSM rooftop polygon size (m$^2$)", color=t.ink_dim, fontsize=8.5)
    ax1.set_ylabel("measured kWp per m$^2$", color=t.ink_dim, fontsize=8.5)
    ax1.set_ylim(0, 0.23)
    ax1.set_title("1. Big polygons are roofs, not arrays", color=t.ink, fontsize=9.5,
                  loc="left", pad=6)
    style_axes(ax1, t, ygrid=True)

    # --- 2. and that is where all the area is --------------------------------------
    ga = [float(r["gwp_at_assumed"]) for r in rf]
    gm = [float(r["gwp_at_measured"]) for r in rf]
    w = 0.38
    ax2.bar(x - w / 2, ga, width=w, color=t.s1, label="at the assumed 0.18")
    ax2.bar(x + w / 2, gm, width=w, color=t.s2, label="at the measured constant")
    for i, r in enumerate(rf):
        ax2.text(i, max(ga[i], gm[i]) + 0.45, f"{float(r['area_km2']):.0f} km$^2$",
                 ha="center", color=t.ink_dim, fontsize=7.4)
    ax2.set_xticks(x)
    ax2.set_xticklabels(lab, fontsize=8)
    ax2.set_xlabel("OSM rooftop polygon size (m$^2$)", color=t.ink_dim, fontsize=8.5)
    ax2.set_ylabel("capacity credited (GWp)", color=t.ink_dim, fontsize=8.5)
    ax2.set_ylim(0, 21.5)
    ax2.set_title(f"2. {sum(ga):.1f} GWp claimed becomes {sum(gm):.1f}",
                  color=t.ink, fontsize=9.5, loc="left", pad=6)
    leg = ax2.legend(frameon=False, fontsize=7.8, loc="upper left")
    for tx in leg.get_texts():
        tx.set_color(t.ink_dim)
    style_axes(ax2, t, ygrid=True)

    # --- 3. ground: the constant was fine, the population was not -------------------
    glab = [r["band"] for r in gr]
    pct = [float(r["pct_with_registered_unit"]) for r in gr]
    gx = np.arange(len(glab))
    ax3.bar(gx, pct, width=0.6, color=[t.s3 if p > 0 else t.s1 for p in pct])
    for i, (v, r) in enumerate(zip(pct, gr)):
        ax3.text(i, v + 0.8, f"{v:.0f}%", ha="center", color=t.ink, fontsize=8.5,
                 fontweight="bold")
        # A zero bar has no inside to label, so the area goes above the percentage instead
        # of on top of it.
        if v > 4:
            ax3.text(i, 0.6, f"{float(r['area_km2']):.0f} km$^2$", ha="center",
                     color=t.surface, fontsize=7.2)
        else:
            ax3.text(i, v + 3.0, f"{float(r['area_km2']):.0f} km$^2$", ha="center",
                     color=t.ink_dim, fontsize=7.2)
    ax3.set_xticks(gx)
    ax3.set_xticklabels(glab, fontsize=8)
    ax3.set_xlabel("OSM ground polygon size", color=t.ink_dim, fontsize=8.5)
    ax3.set_ylabel("share containing a registered unit", color=t.ink_dim, fontsize=8.5)
    ax3.set_ylim(0, 32)
    ax3.set_title("3. Ground: 300 km$^2$ that is not PV", color=t.ink, fontsize=9.5,
                  loc="left", pad=6)
    style_axes(ax3, t, ygrid=True)

    titled(fig, t,
           "Validating Germany's hand-mapped OpenStreetMap tier against MaStR",
           "Germany's register is complete by law, so it can say what a mapped polygon is "
           "really worth. (1) Measured on the polygons containing exactly one registered "
           "unit, the rooftop constant falls from 0.200 kWp/m\u00b2 on small features, which are "
           "genuinely arrays, to 0.051 on large ones, which outline roofs and sites. (2) "
           "Almost all the mapped area sits in that largest band, so a flat 0.18 turned "
           "8.8 GWp into 22.0. (3) Ground-mount needed no constant change, but 300 km\u00b2 of "
           "polygons above 5 km\u00b2 contain no registered unit at all, and registration is "
           "mandatory.",
           width=150)
    fig.tight_layout()
    save(fig, t, "germany_register_validation")


def read_glint_by_size():
    path = source("results/glint_validation_pakistan/pakistan_stats_by_size.csv")
    if path is None:
        return None
    rows = list(csv.DictReader(path.open()))
    return {
        "buckets": [r["bucket"] for r in rows],
        "n": [int(float(r["n"])) for r in rows],
        "detected": [float(r["pct_detected"]) for r in rows],
        "validated": [float(r["pct_validated"]) for r in rows],
    }


def read_glint_observability():
    """Per-quadrat glint observability ceiling (scripts/glint_observability_ceiling.py)."""
    path = source("results/glint_observability_by_quadrat.csv")
    if path is None:
        return None
    rows = [r for r in csv.DictReader(path.open()) if int(r["n_scenes"]) > 0]
    rows.sort(key=lambda r: -float(r["ever_textbook_south"]))
    return rows


def read_glint_date_auc():
    """Standalone and incremental AUC for the glint-date feature (Step 2)."""
    base = source("results/glint_date_feature")
    if base is None:
        return None
    standalone = list(csv.DictReader((base / "standalone_auc.csv").open()))
    inc = list(csv.DictReader((base / "incremental_auc.csv").open()))
    means: dict[str, list[float]] = {}
    for r in inc:
        means.setdefault(r["features"], []).append(float(r["auc_within_size"]))
    return standalone, {k: sum(v) / len(v) for k, v in means.items()}


def fig_glint_observability(t: Theme):
    """Why a predicted glint date cannot rescue small-PV detection: almost no installed
    pose can ever glint into Sentinel-2's near-nadir view."""
    rows = read_glint_observability()
    if rows is None:
        return
    fig, ax = new_fig(t, 6.9, 4.2)
    y = range(len(rows))
    ever = [100 * float(r["ever_textbook_south"]) for r in rows]
    best = [100 * float(r["best_date_lit_frac"]) for r in rows]
    ax.barh(list(y), ever, 0.62, color=t.s2, label="could ever glint, any date", zorder=3)
    ax.barh(list(y), best, 0.62, color=t.s1, label="glint on the single best date", zorder=4)
    for i, (e, b) in enumerate(zip(ever, best)):
        ax.text(e + 0.4, i, f"{e:.0f}%", va="center", color=t.ink, fontsize=8.5)
    ax.set_yticks(list(y))
    ax.set_yticklabels([r["quadrat"].replace("_", " ") for r in rows], fontsize=8.5)
    ax.invert_yaxis()
    ax.set_xlim(0, max(ever) * 1.18)
    ax.xaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:.0f}%"))
    style_axes(ax, t, xgrid=True)
    leg = ax.legend(frameon=False, loc="lower right", fontsize=9)
    for txt in leg.get_texts():
        txt.set_color(t.ink_dim)
    titled(fig, t, "Almost no rooftop can ever glint into Sentinel-2",
           "Share of an assumed south-facing installed population (tilt 25+-8 deg) whose pose "
           "satisfies the specular condition on any scene in two years, per calibration "
           "quadrat, from real granule sun and view angles")
    save(fig, t, "glint_observability")


def fig_glint_pose_window(t: Theme):
    """The observable pose band itself: required tilt/azimuth per scene against where
    panels are actually installed."""
    import json as _json

    path = source("results/glint_observability_summary.json")
    if path is None:
        return
    data = _json.loads(path.read_text())
    scenes = data["per_quadrat_scenes"].get("lahore") or next(
        iter(data["per_quadrat_scenes"].values()))
    fig, ax = new_fig(t, 6.4, 3.9)
    ax.scatter(scenes["req_az"], scenes["req_tilt"], s=16, color=t.s1, alpha=0.85,
               zorder=4, label="pose that glints on some real Sentinel-2 scene")
    # The installed population this would have to overlap to be useful.
    rng = np.random.default_rng(0)
    ax.scatter(rng.normal(180, 25, 900), rng.normal(25, 8, 900).clip(0, 60), s=7,
               color=t.s2, alpha=0.30, zorder=3, label="assumed installed poses (south, tilt~25)")
    ax.set_xlabel("panel azimuth (deg from north)", color=t.ink_dim, fontsize=9)
    ax.set_ylabel("panel tilt (deg)", color=t.ink_dim, fontsize=9)
    ax.set_xlim(60, 300)
    ax.set_ylim(0, 55)
    style_axes(ax, t, xgrid=True, ygrid=True)
    leg = ax.legend(frameon=False, loc="upper right", fontsize=8.5)
    for txt in leg.get_texts():
        txt.set_color(t.ink_dim)
    titled(fig, t, "The glint window barely overlaps how panels are actually mounted",
           "Each amber point is the one panel pose that would reflect the sun into the sensor "
           "on one real Lahore scene. A panel only glints if its installed pose lands on that "
           "narrow locus.")
    save(fig, t, "glint_pose_window")


def fig_glint_date_auc(t: Theme):
    """The measured outcome: a glint-date feature adds nothing to roofclf."""
    read = read_glint_date_auc()
    if read is None:
        return
    standalone, inc_means = read
    fig, ax = new_fig(t, 6.6, 3.2)
    order = ["baseline (size+reflectance)", "+ glint_ratio", "+ glint_excess",
             "+ glint_max both bands"]
    labels = ["roofclf as it is\n(size + reflectance)", "+ glint / composite\nratio",
              "+ glint excess\nover composite", "+ glint max,\nboth bands"]
    vals = [inc_means[k] for k in order if k in inc_means]
    x = range(len(vals))
    colors = [t.s3] + [t.s1] * (len(vals) - 1)
    ax.bar(list(x), vals, 0.5, color=colors, zorder=3)
    for i, v in enumerate(vals):
        ax.text(i, v + 0.004, f"{v:.4f}", ha="center", color=t.ink, fontsize=9.5)
    ax.set_xticks(list(x))
    ax.set_xticklabels(labels[:len(vals)], fontsize=8.5)
    lo = min(vals)
    ax.set_ylim(lo - 0.03, max(vals) + 0.03)
    ax.set_ylabel("size-controlled AUC, spatial holdout", color=t.ink_dim, fontsize=9)
    style_axes(ax, t, ygrid=True)
    titled(fig, t, "Glint-date imagery adds nothing to the roof classifier",
           "Lahore quadrat, 13,500 buildings, trained on one half and tested on the other. "
           "Every glint-date feature moves size-controlled AUC by less than 0.0005.")
    save(fig, t, "glint_date_auc")


def read_calibration_recall():
    """Measured per-size-bin model recall + credible band from the calibration table's
    pooled `bins:` list.

    Stops at `placement_bins:`, which repeats the same six size labels twice more
    (rooftop, then ground) further down the same file -- a plain per-line `.strip()`
    used to erase the indentation that distinguishes them from the pooled list, so this
    was silently reading 18 bins as one series instead of 6, and the resulting bar chart
    was three copies of the same six labels crowded into one axis.
    """
    text = (ROOT / "configs/calibration/pakistan_candidate_precision.yaml").read_text()
    bins, cur = [], None
    for line in text.splitlines():
        if line.startswith("placement_bins:"):
            break
        s = line.strip()
        if s.startswith("- label:"):
            cur = {"label": s.split(":", 1)[1].strip()}
            bins.append(cur)
        elif cur is not None and ":" in s and s.startswith(("recall", "n_candidates")):
            k, v = s.split(":", 1)
            try:
                cur[k.strip()] = float(v.strip())
            except ValueError:
                pass
    return [b for b in bins if "recall" in b]


# ----------------------------------------------------------------------- figures


def fig_recall_by_size(t: Theme):
    fig, ax = new_fig(t, 6.6, 3.1)
    b = RECALL["buckets"]
    x = range(len(b))
    w = 0.34
    gap = 0.012  # 2px surface gap between adjacent fills at this figure scale
    ax.bar([i - w / 2 - gap for i in x], RECALL["germany"], w, color=t.s1,
           label="Germany validation states", zorder=3)
    ax.bar([i + w / 2 + gap for i in x], RECALL["punjab"], w, color=t.s2,
           label="Punjab validation cells", zorder=3)
    for i, (g, p) in enumerate(zip(RECALL["germany"], RECALL["punjab"])):
        ax.text(i - w / 2 - gap, g + 0.03, f"{g:.2f}", ha="center", color=t.ink, fontsize=9)
        ax.text(i + w / 2 + gap, p + 0.03, f"{p:.2f}", ha="center", color=t.ink, fontsize=9)
    ax.set_xticks(list(x))
    ax.set_xticklabels([f"{s} m$^2$" for s in b])
    ax.set_ylim(0, 1.30)
    ax.set_yticks([0, 0.25, 0.5, 0.75, 1.0])
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:.0%}"))
    style_axes(ax, t, ygrid=True)
    leg = ax.legend(frameon=False, loc="upper right", fontsize=9)
    for txt in leg.get_texts():
        txt.set_color(t.ink_dim)
    titled(fig, t, "Detection recall holds in Germany, drops on Pakistani rooftops",
           "Share of real installations recovered by at least one candidate, threshold 0.3, "
           "checkpoint v2_combined")
    save(fig, t, "recall_by_size")


def fig_glint_by_size(t: Theme):
    d = read_glint_by_size()
    if d is None:
        return
    fig, ax = new_fig(t, 6.8, 3.3)
    x = range(len(d["buckets"]))
    w = 0.34
    gap = 0.012
    ax.bar([i - w / 2 - gap for i in x], d["detected"], w, color=t.s1,
           label="at least one glint spike", zorder=3)
    ax.bar([i + w / 2 + gap for i in x], d["validated"], w, color=t.s2,
           label="spikes fit one fixed panel pose", zorder=3)
    ax.axhline(8.7, color=t.s3, linewidth=2, zorder=4)
    ax.text(1.42, 62, "8.7% false-validation floor (green line),\n"
            "measured on 69 control roofs with no PV",
            fontsize=8.5, color=t.s3, ha="left", va="bottom")
    for i, (det, val) in enumerate(zip(d["detected"], d["validated"])):
        ax.text(i - w / 2 - gap, det + 1.4, f"{det:.0f}", ha="center", color=t.ink, fontsize=9)
        ax.text(i + w / 2 + gap, val + 1.4, f"{val:.0f}", ha="center", color=t.ink, fontsize=9)
    ax.set_xticks(list(x))
    ax.set_xticklabels([f"{b}\nn={n}" for b, n in zip(d["buckets"], d["n"])], fontsize=8.5)
    ax.set_ylim(0, 96)
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:.0f}%"))
    style_axes(ax, t, ygrid=True)
    leg = ax.legend(frameon=False, loc="upper left", fontsize=9,
                    bbox_to_anchor=(-0.02, 1.02))
    for txt in leg.get_texts():
        txt.set_color(t.ink_dim)
    titled(fig, t, "Solar glint confirms PV, and does so more often on bigger arrays",
           "500 OSM-confirmed Pakistani installations, two years of Sentinel-2, "
           "grouped by installation area (m$^2$)")
    save(fig, t, "glint_by_size")


ESTIMATORS = [
    # (label, index into the atlas totals array, CI key or None, scope)
    ("Detected, rooftop", 0, None, "roof"),
    ("Calibrated, rooftop (headline)", 1, None, "roof"),
    ("Expected, rooftop", 2, None, "roof"),
    ("Recall-corrected, rooftop", 3, "rcr_ci", "roof"),
    ("Calibrated, all PV", 4, "ct_ci", "all"),
    ("Recall-corrected, all PV", 5, "rc_ci", "all"),
]


def read_atlas_composition():
    """Best/Verified capacity by method, from the composition breakdown's own embedded
    JSON (scripts/build_atlas_composition.py's output) -- itself sourced from the
    published evidence atlas's uncertainty composition, so this figure, that page, and
    the atlas headline can never quietly drift apart from each other."""
    path = source("results/pakistan_atlas_composition.html")
    if path is None:
        return None
    html = path.read_text()
    m = re.search(
        r'<script id="acmp-data" type="application/json">(.*?)</script>', html, flags=re.S,
    )
    if not m:
        raise SystemExit("could not locate the acmp-data block")
    return json.loads(m.group(1))


# Fixed order (never cycled): most-directly-measured method to least-direct, matching
# results/pakistan_atlas_composition.html's own ordering and the project's own trust
# hierarchy for these three sources.
COMPOSITION_METHODS = ["osm", "seg", "roofclf"]
COMPOSITION_SLOT = {"osm": "s3", "seg": "s2", "roofclf": "s1"}
COMPOSITION_LABEL = {
    "osm": "OSM-mapped", "seg": "Satellite: TerraMind segmentation",
    "roofclf": "Satellite: roofclf",
}


def fig_capacity_composition(t: Theme):
    d = read_atlas_composition()
    if d is None:
        return
    fig, ax = new_fig(t, 7.6, 2.6)
    by_method = {"Best estimate": d["best_by_method"], "Verified (floor)": d["verified_by_method"]}
    totals = {"Best estimate": d["mwp_best"], "Verified (floor)": d["mwp_verified"]}
    rows = ["Verified (floor)", "Best estimate"]  # bottom-to-top plot order
    xmax = max(totals.values()) / 1000.0
    for y, row in enumerate(rows):
        left = 0.0
        by_key = {m["method"]: m for m in by_method[row]}
        for method in COMPOSITION_METHODS:
            m = by_key.get(method)
            if m is None or m["mwp"] <= 0:
                continue
            v = m["mwp"] / 1000.0
            color = getattr(t, COMPOSITION_SLOT[method])
            ax.barh(y, v, left=left, height=0.5, color=color, zorder=3)
            if m["pct"] >= 8:
                ax.text(left + v / 2, y, f"{m['pct']:.0f}%", ha="center", va="center",
                        color=t.surface, fontsize=8.5, fontweight="bold")
            left += v
        ax.text(left + xmax * 0.015, y, f"{totals[row] / 1000.0:.1f} GWp",
                va="center", ha="left", color=t.ink, fontsize=9.5, fontweight="bold")
    ax.set_yticks(range(len(rows)))
    ax.set_yticklabels(rows, fontsize=9.5)
    ax.set_ylim(-0.65, len(rows) - 0.35)
    ax.set_xlim(0, xmax * 1.18)
    ax.set_xlabel("GWp", color=t.ink_dim, fontsize=9)
    style_axes(ax, t, xgrid=True)
    handles = [plt.Rectangle((0, 0), 1, 1, color=getattr(t, COMPOSITION_SLOT[m]))
               for m in COMPOSITION_METHODS]
    labels = [COMPOSITION_LABEL[m] for m in COMPOSITION_METHODS]
    leg = ax.legend(handles, labels, frameon=False, loc="upper center", fontsize=9,
                     ncol=4, bbox_to_anchor=(0.42, -0.32), handlelength=1.1,
                     columnspacing=1.2)
    for txt in leg.get_texts():
        txt.set_color(t.ink_dim)
    titled(fig, t, "roofclf alone supplies most of the Best-estimate headline",
           "Pakistan evidence atlas, both published tiers decomposed by the method "
           "that produced each MWp.")
    save(fig, t, "capacity_composition")


def fig_model_recall_bins(t: Theme):
    bins = read_calibration_recall()
    fig, ax = new_fig(t, 6.6, 3.0)
    labels = [b["label"].strip("'\"") for b in bins]
    vals = [b["recall"] * 100 for b in bins]
    los = [b.get("recall_lo", b["recall"]) * 100 for b in bins]
    his = [b.get("recall_hi", b["recall"]) * 100 for b in bins]
    x = list(range(len(bins)))
    ax.bar(x, vals, 0.52, color=t.s1, zorder=3)
    for i, (v, lo, hi) in enumerate(zip(vals, los, his)):
        ax.plot([i, i], [lo, hi], color=t.ink_dim, linewidth=1.5, zorder=4)
        ax.text(i, hi + 3, f"{v:.0f}%", ha="center", color=t.ink, fontsize=9)
    ax.set_xticks(x)
    ax.set_xticklabels([f"{s} m$^2$" for s in labels], fontsize=9)
    ax.set_ylim(0, 112)
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:.0f}%"))
    style_axes(ax, t, ygrid=True)
    titled(fig, t, "Measured model recall by installation size",
           "Share of a pre-pipeline OpenStreetMap reference matched by a candidate. "
           "This curve is what the recall correction divides by.")
    save(fig, t, "model_recall_bins")


INSTRUMENTS = [
    # row label, lo m2, hi m2, colour slot, note under the bar
    ("Aggregate density\nestimate", 20, 3_000_000, "s3",
     "capacity per building, cell and district; no per-object geometry"),
    ("Individual detection\nas polygons", 400, 3_000_000, "s1",
     "exported as leads, verified by mappers in OpenStreetMap"),
    ("Glint existence\nand pose check", 1_000, 3_000_000, "s2",
     "confirms one fixed panel plane; no discrimination below 500 m$^2$"),
]


def fig_size_spectrum(t: Theme):
    fig, ax = new_fig(t, 7.8, 3.2)
    ax.set_xscale("log")
    n = len(INSTRUMENTS)
    for i, (label, lo, hi, slot, note) in enumerate(INSTRUMENTS):
        y = n - 1 - i
        ax.barh(y, hi - lo, left=lo, height=0.30, color=getattr(t, slot), zorder=3)
        ax.text(lo * 1.18, y - 0.27, note, color=t.ink_dim, fontsize=8.5, va="top",
                zorder=6, bbox=dict(facecolor=t.surface, edgecolor="none", pad=1.5))
    ax.axvline(400, color=t.ink, linewidth=1.1, linestyle=(0, (4, 3)), zorder=5)
    ax.annotate("400 m$^2$, roughly four Sentinel-2 pixels:\n"
                "the floor for outlining an array at all",
                xy=(400, n - 0.62), xytext=(560, n - 0.30), fontsize=8.5, color=t.ink,
                ha="left", va="top",
                arrowprops=dict(arrowstyle="-", color=t.ink, linewidth=0.9))
    ax.set_xlim(20, 3_000_000)
    ax.set_ylim(-0.72, n - 0.20)
    ax.set_yticks(list(range(n))[::-1])
    ax.set_yticklabels([r[0] for r in INSTRUMENTS], fontsize=9.5)
    for lbl in ax.get_yticklabels():
        lbl.set_color(t.ink)
    ax.set_xticks([100, 1_000, 10_000, 100_000, 1_000_000])
    ax.set_xticklabels(["100 m$^2$\nsmall rooftop", "1,000 m$^2$\nlarge rooftop",
                        "1 ha\ncommercial", "10 ha", "100 ha\nutility plant"], fontsize=8.5)
    ax.grid(axis="x", color=t.rule, linewidth=0.8, zorder=0)
    ax.set_axisbelow(True)
    titled(fig, t, "Which instrument covers which installation size",
           "Sentinel-2 samples the ground at 10 m. Below 400 m$^2$ an array is a handful of "
           "mixed pixels, so it is counted rather than outlined.")
    save(fig, t, "size_spectrum")


def read_pose_points():
    """Fitted (tilt, azimuth) pairs, read out of the pose survey page."""
    path = source("results/glint_validation_pakistan/pv_pose_country2000.html")
    if path is None:
        return None
    html = path.read_text()
    m = re.search(r'id="pvdata"[^>]*>(.*?)</script>', html, flags=re.S)
    if not m:
        raise SystemExit("could not locate the pose data block")
    d = json.loads(m.group(1))
    # The page's data block carries only the fitted points; the checked total is in its
    # title. Read both, so the caption below cannot drift from what is plotted.
    n = re.search(r"Glint Survey \(n=(\d+)\)", html)
    if not n:
        raise SystemExit("could not locate the pose survey total")
    d["n_total"] = int(n.group(1))
    return d


def fig_pv_pose(t: Theme):
    """Polar view of the fitted panel poses: tilt as radius, azimuth as angle."""
    import math

    d = read_pose_points()
    if d is None:
        return
    fig = plt.figure(figsize=(6.4, 5.6))
    fig.patch.set_facecolor(t.surface)
    ax = fig.add_subplot(projection="polar")
    ax.set_facecolor(t.surface)
    ax.set_theta_zero_location("N")
    ax.set_theta_direction(-1)

    lo, hi = d["wedge"]
    mid = math.radians((lo + hi) / 2 % 360)
    ax.bar(x=math.radians((lo + hi) / 2), height=32, width=math.radians(hi - lo),
           bottom=0, color=t.rule, alpha=0.55, zorder=0, linewidth=0)
    ax.text(mid, 25, "never reachable\nfrom this orbit", ha="center",
            va="center", fontsize=8, color=t.ink_dim, zorder=6)

    groups = [("rooftop", "rooftop generator", t.s1), ("ground", "ground plant", t.s2)]
    for placement, label, col in groups:
        pts = [p for p in d["points"] if p["pl"] == placement]
        if not pts:
            continue
        ax.scatter([math.radians(p["az"]) for p in pts], [p["t"] for p in pts],
                   s=[max(9, min(90, p["a"] * 1.1)) for p in pts],
                   color=col, linewidths=0, label=label, alpha=0.85, zorder=3)

    ax.set_rlim(0, 32)
    ax.set_rticks([10, 20, 30])
    ax.set_rlabel_position(8)
    ax.set_yticklabels(["10", "20", "30 deg tilt"], fontsize=8, color=t.ink_dim)
    ax.set_xticks([math.radians(a) for a in range(0, 360, 45)])
    ax.set_xticklabels(["N", "NE", "E", "SE", "S", "SW", "W", "NW"],
                       fontsize=9, color=t.ink_dim)
    ax.grid(color=t.rule, linewidth=0.8)
    ax.spines["polar"].set_color(t.rule)
    leg = ax.legend(frameon=False, fontsize=8.5, loc="lower center",
                    bbox_to_anchor=(0.5, -0.20), ncol=2)
    for txt in leg.get_texts():
        txt.set_color(t.ink_dim)
    titled(fig, t, "How Pakistani solar panels are actually mounted",
           f"Fitted tilt and azimuth for {len(d['points']):,} installations whose Sentinel-2 "
           f"glints agree on one fixed panel plane, out of {d['n_total']:,} checked. The shaded "
           "wedge is unreachable by this sensor's fixed overpass time, not known to be empty.",
           width=76)
    save(fig, t, "pv_pose_polar")


# ------------------------------------------- how detection works, spatial and spectral
#
# Two pure-geometry figures (pixel grid, Hann taper) plus two data figures whose numbers
# come from tracked CSVs written by scripts/detection_domain_examples.py, which reads
# gitignored data/ (the roofclf building table and the national probability rasters).
# Re-run that script after a refit or a new national inference pass, then this one.


def _rotrect_coverage(area_m2: float, view_m: float, center, angle_deg: float,
                      aspect: float = 1.6, sub: int = 20):
    """Per-10 m-pixel coverage fraction of a rotated rectangular array, plus its corners.

    Supersamples each pixel `sub` x `sub` (0.5 m at sub=20), which is exactly how a
    10 m sensor mixes a sub-pixel target into its neighbours -- no shapely needed, so
    the docs CI (matplotlib only) can rebuild this figure.
    """
    import math

    length = math.sqrt(area_m2 * aspect)
    width = area_m2 / length
    n = int(view_m / 10)
    ax_ = np.linspace(0.25, view_m - 0.25, n * sub)
    xx, yy = np.meshgrid(ax_, ax_)
    th = math.radians(angle_deg)
    u = (xx - center[0]) * math.cos(th) + (yy - center[1]) * math.sin(th)
    v = -(xx - center[0]) * math.sin(th) + (yy - center[1]) * math.cos(th)
    inside = (np.abs(u) <= length / 2) & (np.abs(v) <= width / 2)
    cov = inside.reshape(n, sub, n, sub).mean(axis=(1, 3))
    corners = []
    for su, sv in ((-1, -1), (1, -1), (1, 1), (-1, 1), (-1, -1)):
        cu, cv = su * length / 2, sv * width / 2
        corners.append((center[0] + cu * math.cos(th) - cv * math.sin(th),
                        center[1] + cu * math.sin(th) + cv * math.cos(th)))
    return cov, corners


def fig_pixel_grid(t: Theme):
    """The spatial problem: the same 10 m grid over a 2,000, 400 and 100 m2 array."""
    from matplotlib.colors import LinearSegmentedColormap

    view = 120.0
    cases = [(2000.0, "2,000 m$^2$"), (400.0, "400 m$^2$"), (100.0, "100 m$^2$")]
    fig, axes = plt.subplots(1, 3, figsize=(8.4, 3.35))
    fig.patch.set_facecolor(t.surface)
    cmap = LinearSegmentedColormap.from_list("cov", [t.card, t.s1])
    for ax, (area, label) in zip(axes, cases):
        # Centre chosen once, off the pixel grid, the way a real roof sits.
        cov, corners = _rotrect_coverage(area, view, (63.0, 58.0), 20.0)
        ax.set_facecolor(t.surface)
        ax.imshow(cov, extent=(0, view, 0, view), origin="lower", cmap=cmap,
                  vmin=0, vmax=1, interpolation="nearest")
        for g in np.arange(0, view + 1, 10):
            ax.axhline(g, color=t.rule, linewidth=0.5)
            ax.axvline(g, color=t.rule, linewidth=0.5)
        ax.plot([c[0] for c in corners], [c[1] for c in corners],
                color=t.ink, linewidth=1.4)
        mostly = int((cov >= 0.5).sum())
        touched = int((cov > 0.01).sum())
        ax.set_title(f"{label}\n{mostly} of {touched} touched px mostly PV,\n"
                     f"peak cover {cov.max():.0%}",
                     fontsize=8.6, color=t.ink_dim, loc="left", pad=6)
        ax.set_xticks([])
        ax.set_yticks([])
        ax.set_xlim(0, view)
        ax.set_ylim(0, view)
        for sp in ax.spines.values():
            sp.set_color(t.rule)
    axes[0].plot([6, 16], [8, 8], color=t.ink, linewidth=1.6)
    axes[0].text(11, 11.5, "10 m", ha="center", fontsize=8, color=t.ink_dim)
    fig.subplots_adjust(wspace=0.10, left=0.01, right=0.99, top=0.83, bottom=0.02)
    titled(fig, t, "What Sentinel-2's 10 m pixels see of one solar array",
           "Shading is the share of each pixel actually covered by the array. At 2,000 m$^2$ "
           "there is a shape to outline; at 400 m$^2$, the segmentation floor, a handful of "
           "pixels; at 100 m$^2$ no pixel is even half PV, so the only evidence left is a "
           "shifted spectral signature in mixed pixels", width=110)
    save(fig, t, "pixel_grid")


def fig_hann_overlap(t: Theme):
    """The overlap-add invariant: Hann-tapered windows sum seamlessly, hard edges do not."""
    window, stride, n_win = 224, 104, 5
    total = stride * (n_win - 1) + window
    x = np.arange(total)
    hann = np.hanning(window)
    fig, ax = new_fig(t, 6.9, 2.9)
    hann_sum = np.zeros(total)
    box_sum = np.zeros(total)
    for i in range(n_win):
        s = i * stride
        w = np.zeros(total)
        w[s:s + window] = hann
        hann_sum += w
        box_sum[s:s + window] += 1.0
        ax.plot(x, w, color=t.s2, linewidth=1.0, alpha=0.75,
                label="one 224 px window, Hann-tapered" if i == 0 else None)
    ax.plot(x, box_sum / box_sum[window // 2], color=t.ink_faint, linewidth=1.6,
            linestyle="--", label="hard-edged windows: steps at every seam")
    ax.plot(x, hann_sum / hann_sum[window // 2], color=t.s1, linewidth=2.2,
            label="tapered windows: a smooth total weight")
    ax.set_xlim(0, total)
    ax.set_ylim(0, 1.75)
    ax.set_yticks([0, 0.5, 1.0, 1.5])
    ax.set_xticks([i * stride for i in range(n_win)] + [total])
    ax.set_xticklabels([f"{i * stride}" for i in range(n_win)] + [f"{total}"], fontsize=8)
    ax.set_xlabel("position across the cell, px (one window starts every 104 px)",
                  fontsize=8.5, color=t.ink_dim)
    style_axes(ax, t, ygrid=True)
    leg = fig.legend(frameon=False, loc="lower center", bbox_to_anchor=(0.5, -0.16),
                     fontsize=8.5, ncol=3)
    for txt in leg.get_texts():
        txt.set_color(t.ink_dim)
    titled(fig, t, "Why inference windows are tapered before they overlap",
           "Each window's prediction fades to zero at its own edges, so neighbouring "
           "windows blend instead of butting. The 104 px stride is deliberately not a "
           "multiple of the 16 px transformer patch, so patch-edge effects decorrelate "
           "between neighbours", width=100)
    save(fig, t, "hann_overlap")


BAND_LABELS = ["B02", "B03", "B04", "B05", "B06", "B07", "B08", "B8A", "B11", "B12"]


def read_spectral_signatures():
    path = source("results/detection_spectral_signatures.csv")
    if path is None:
        return None
    return list(csv.DictReader(path.open()))


def fig_spectral_signatures(t: Theme):
    """The spectral problem: PV and PV-free roofs of the same size, ten bands apart."""
    rows = read_spectral_signatures()
    if rows is None:
        return
    wl = [float(r["wavelength_nm"]) for r in rows]
    pv = [float(r["pv_med"]) for r in rows]
    npv = [float(r["nopv_med"]) for r in rows]
    fig, (ax, ax2) = plt.subplots(
        1, 2, figsize=(8.6, 3.4), gridspec_kw={"width_ratios": [1.45, 1.0]})
    fig.patch.set_facecolor(t.surface)
    for a in (ax, ax2):
        a.set_facecolor(t.surface)
        for sp in a.spines.values():
            sp.set_visible(False)
        a.tick_params(colors=t.ink_dim, labelsize=8, length=0)

    ax.fill_between(wl, [float(r["pv_q25"]) for r in rows],
                    [float(r["pv_q75"]) for r in rows], color=t.s1, alpha=0.18, linewidth=0)
    ax.fill_between(wl, [float(r["nopv_q25"]) for r in rows],
                    [float(r["nopv_q75"]) for r in rows], color=t.s2, alpha=0.18, linewidth=0)
    ax.plot(wl, pv, color=t.s1, linewidth=2.0, marker="o", markersize=3.5,
            label=f"roofs with mapped PV (n={int(rows[0]['n_pv']):,})")
    ax.plot(wl, npv, color=t.s2, linewidth=2.0, marker="o", markersize=3.5,
            label=f"PV-free roofs, same sizes (n={int(rows[0]['n_nopv']):,})")
    for w, r in zip(wl, rows):
        if r["band"] in {"B02", "B04", "B08", "B11", "B12"}:
            ax.text(w, float(r["pv_q25"]) - 0.012, r["band"], ha="center", va="top",
                    fontsize=7, color=t.ink_faint)
    ax.set_xlim(380, 2300)
    ax.set_ylim(0.15, 0.40)
    ax.set_xlabel("wavelength, nm", fontsize=8.5, color=t.ink_dim)
    ax.set_ylabel("median footprint reflectance", fontsize=8.5, color=t.ink_dim)
    ax.grid(axis="y", color=t.rule, linewidth=0.8)
    ax.set_axisbelow(True)
    leg = ax.legend(frameon=False, loc="upper left", fontsize=8)
    for txt in leg.get_texts():
        txt.set_color(t.ink_dim)

    diff = [100 * (p / n - 1) for p, n in zip(pv, npv)]
    xs = range(len(rows))
    ax2.bar(list(xs), diff, 0.62, color=t.s1, zorder=3)
    ax2.axhline(0, color=t.ink_dim, linewidth=0.9)
    for i, d in enumerate(diff):
        ax2.text(i, d - 0.35, f"{d:.0f}", ha="center", va="top", fontsize=7.5, color=t.ink)
    ax2.set_xticks(list(xs))
    ax2.set_xticklabels([r["band"] for r in rows], fontsize=7, rotation=45)
    ax2.set_ylim(min(diff) - 2.4, 1.4)
    ax2.set_ylabel("PV median vs PV-free, %", fontsize=8.5, color=t.ink_dim)
    ax2.grid(axis="y", color=t.rule, linewidth=0.8)
    ax2.set_axisbelow(True)

    fig.subplots_adjust(left=0.075, right=0.99, top=0.97, bottom=0.17, wspace=0.30)
    titled(fig, t, "A PV roof is a slightly different colour, not a different object",
           "Median 10-band spectrum of sub-400 m$^2$ buildings in the Rule-1 calibration "
           "quadrats, PV-free roofs resampled to the same roof-size mix. The gap is a few "
           "percent of reflectance -- darkest through red and near-infrared, smallest in "
           "blue and SWIR -- which is a statistical signal, never a per-roof proof", width=112)
    save(fig, t, "spectral_signatures")


def read_feature_auc():
    path = source("results/detection_feature_auc.csv")
    if path is None:
        return None
    return list(csv.DictReader(path.open()))


def fig_feature_auc(t: Theme):
    """No single cue suffices: per-feature separation vs the combinations in use."""
    rows = read_feature_auc()
    if rows is None:
        return
    rows = sorted(rows, key=lambda r: float(r["auc_folded"]))
    fig, ax = new_fig(t, 6.9, 3.3)
    y = range(len(rows))
    combined = {"roofclf", "sppi"}
    for i, r in enumerate(rows):
        a = float(r["auc_folded"])
        col = t.s1 if r["key"] in combined else t.s2
        ax.barh(i, a - 0.5, 0.6, left=0.5, color=col, zorder=3)
        ax.text(a + 0.004, i, f"{a:.2f}", va="center", color=t.ink, fontsize=8.5)
        if a > 0.6:
            ax.text(0.503, i, r["direction"], va="center", ha="left", fontsize=7,
                    color=t.surface, zorder=4)
        else:
            ax.text(a + 0.028, i, r["direction"], va="center", ha="left", fontsize=7,
                    color=t.ink_dim, zorder=4)
    ax.set_yticks(list(y))
    ax.set_yticklabels([r["label"] for r in rows], fontsize=8.5)
    ax.axvline(0.5, color=t.ink_dim, linewidth=1.0)
    ax.text(0.5, len(rows) - 0.15, "coin flip", fontsize=7.5, color=t.ink_dim,
            ha="center", va="bottom")
    ax.set_xlim(0.5, 0.84)
    ax.set_xticks([0.5, 0.6, 0.7, 0.8])
    style_axes(ax, t, xgrid=True)
    titled(fig, t, "Each spectral cue is weak; the detectors are the combination",
           "AUC separating PV from size-matched PV-free roofs under 400 m$^2$, same sample "
           "as the spectrum figure. roofclf's score is out-of-fold (no building scored by a "
           "model that saw its quadrat) and pooled across quadrats; the per-fold skill "
           "numbers on the roofclf page are the ones to quote", width=110)
    save(fig, t, "feature_auc")


def read_covered_spectra():
    path = source("results/roofclf_covered_roof_spectra.csv")
    if path is None:
        return None
    return list(csv.DictReader(path.open()))


def fig_roofclf_covered_spectra(t: Theme):
    """Why roofclf reads the near infrared: mostly covered roofs against bare ones.

    Bands are evenly spaced rather than placed by wavelength, with one empty slot for the
    865 -> 1,610 nm jump, which is where silicon's band edge sits and gets its line."""
    rows = read_covered_spectra()
    if rows is None:
        return
    xs = [i if i < 8 else i + 1 for i in range(len(rows))]
    bare = [float(r["free_med"]) for r in rows]
    cov = [float(r["covered_med"]) for r in rows]
    fig, ax = new_fig(t, 7.6, 3.7)
    ax.fill_between(xs, [float(r["free_q25"]) for r in rows],
                    [float(r["free_q75"]) for r in rows], color=t.ink_faint, alpha=0.16,
                    linewidth=0, zorder=1)
    ax.plot(xs, bare, color=t.ink_faint, linewidth=2.0, marker="o", markersize=4, zorder=3,
            label=f"PV-free roofs, same sizes (n={int(rows[0]['n_free']):,}), "
                  "middle half shaded")
    ax.plot(xs, cov, color=t.s1, linewidth=2.2, marker="o", markersize=4, zorder=4,
            label=f"roofs at least 60% covered by PV (n={int(rows[0]['n_covered']):,})")
    # Label only the bands the argument rests on: blue, the near-infrared peak, and the
    # two shortwave bands either side of the silicon story.
    for x, r, b, c in zip(xs, rows, bare, cov):
        if r["band"] not in {"B02", "B08", "B11", "B12"}:
            continue
        pct = f"−{100 * (1 - c / b):.0f}%"
        above = r["band"] == "B11"
        ax.text(x, (b + 0.009) if above else (c - 0.009), pct, ha="center",
                va="bottom" if above else "top", fontsize=9,
                fontweight="bold" if r["band"] == "B08" else "normal",
                color=t.s1 if r["band"] == "B08" else t.ink, zorder=5)
    ax.axvline(8, color=t.ink_dim, linewidth=1.0, linestyle=(0, (4, 3)), zorder=2)
    ax.text(7.9, 0.392, "1,100 nm", ha="right", va="bottom", fontsize=8.5, color=t.ink)
    ax.text(7.85, 0.172, "← silicon absorbs", ha="right", va="bottom", fontsize=8,
            color=t.ink_dim)
    ax.text(8.15, 0.172, "silicon transparent →", ha="left", va="bottom", fontsize=8,
            color=t.ink_dim)
    for x, name in ((1, "visible"), (5, "near infrared"), (9.6, "shortwave infrared")):
        ax.text(x, 0.392, name, ha="center", va="bottom", fontsize=8.5, color=t.ink_dim)
    ax.set_yticks([0.20, 0.25, 0.30, 0.35])
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:.2f}"))
    ax.set_xticks(xs)
    ax.set_xticklabels([f"{r['band']}\n{int(r['wavelength_nm']):,}" for r in rows],
                       fontsize=8)
    ax.set_xlim(-0.6, 10.6)
    ax.set_ylim(0.165, 0.39)
    ax.set_ylabel("median footprint reflectance", fontsize=8.5, color=t.ink_dim)
    ax.set_xlabel("Sentinel-2 band and centre wavelength, nm", fontsize=8.5, color=t.ink_dim)
    style_axes(ax, t, ygrid=True)
    leg = ax.legend(frameon=False, loc="upper left", fontsize=8, bbox_to_anchor=(0.0, 0.93))
    for txt in leg.get_texts():
        txt.set_color(t.ink_dim)
    titled(fig, t, "Panels darken a roof most in the near infrared, least just past 1,100 nm",
           "Median Sentinel-2 reflectance over building footprints in the 30 Pakistani "
           "calibration quadrats. Silicon absorbs everything shorter than about 1,100 nm, so "
           "the gap widens with the roof's own near-infrared brightness and nearly closes in "
           "B11, where light passes through the cell and reflects off its back", width=112)
    save(fig, t, "roofclf_covered_spectra")


# ----------------------------------------- the building join, calibration and MaStR


def fig_building_prior(t: Theme):
    """The ranking prior postprocess computes from the building join, drawn exactly."""
    fig, (ax, ax2) = plt.subplots(1, 2, figsize=(8.4, 3.0))
    fig.patch.set_facecolor(t.surface)
    for a in (ax, ax2):
        a.set_facecolor(t.surface)
        for sp in a.spines.values():
            sp.set_visible(False)
        a.tick_params(colors=t.ink_dim, labelsize=8, length=0)
        a.grid(axis="y", color=t.rule, linewidth=0.8)
        a.set_axisbelow(True)
        a.set_ylim(0, 1.12)
        a.set_yticks([0, 0.25, 0.5, 0.75, 1.0])

    frac = np.linspace(0, 1, 200)
    on_roof = np.clip(np.maximum(np.clip(frac / 0.5, 0, 1), 0.15), 0, 1)
    ax.plot(frac, on_roof, color=t.s1, linewidth=2.2)
    ax.axvline(0.5, color=t.ink_faint, linewidth=0.9, linestyle="--")
    ax.text(0.52, 0.25, "full prior once half the\ncandidate sits on a roof",
            fontsize=7.5, color=t.ink_dim)
    ax.set_xlabel("share of the candidate on a footprint", fontsize=8.5, color=t.ink_dim)
    ax.set_ylabel("building prior", fontsize=8.5, color=t.ink_dim)

    dist = np.linspace(0, 200, 400)
    beside = np.clip(np.maximum(0.5 * np.exp(-dist / 30.0), 0.15), 0, 1)
    ax2.plot(dist, beside, color=t.s2, linewidth=2.2)
    ax2.axhline(0.15, color=t.ink_faint, linewidth=0.9, linestyle="--")
    ax2.text(78, 0.20, "floor 0.15: a candidate with no building\n"
             "near it is reordered, never dropped", fontsize=7.5, color=t.ink_dim)
    ax2.set_xlabel("distance to the nearest footprint, m (no overlap)",
                   fontsize=8.5, color=t.ink_dim)

    fig.subplots_adjust(left=0.07, right=0.99, top=0.97, bottom=0.18, wspace=0.22)
    titled(fig, t, "The building prior reorders the queue and removes nothing",
           "rank_score = confidence x (0.5 + 0.5 x prior), so even the 0.15 floor keeps "
           "57.5% of a candidate's confidence: an unmapped roof or a ground-mount plant "
           "still surfaces. The prior is the larger of the two curves below", width=104)
    save(fig, t, "building_prior")


def read_calibration_placement():
    """The `placement_bins:` tables from the tracked candidate-precision YAML.

    Same file `read_calibration_recall` reads, but the section it deliberately stops at:
    two more six-bin lists (rooftop, then ground) distinguished only by indentation, so
    this parser tracks the two-space placement keys explicitly.
    """
    text = (ROOT / "configs/calibration/pakistan_candidate_precision.yaml").read_text()
    out: dict[str, list[dict]] = {}
    placement, cur, active = None, None, False
    for line in text.splitlines():
        if line.startswith("placement_bins:"):
            active = True
            continue
        if not active:
            continue
        if line and not line.startswith(" "):
            break  # next top-level key
        if re.match(r"^  \w+:$", line):
            placement = line.strip()[:-1]
            out[placement] = []
            cur = None
            continue
        s = line.strip()
        if s.startswith("- label:"):
            cur = {"label": s.split(":", 1)[1].strip().strip("'\"")}
            out[placement].append(cur)
        elif cur is not None and ":" in s:
            k, v = s.split(":", 1)
            try:
                cur[k.strip()] = float(v.strip())
            except ValueError:
                pass
    return out


def fig_calibration_placement(t: Theme):
    """Why the calibration is split by placement: same size bin, different p_real."""
    d = read_calibration_placement()
    if not d.get("rooftop") or not d.get("ground"):
        return
    labels = [b["label"] for b in d["rooftop"]]
    x = np.arange(len(labels))
    w, gap = 0.34, 0.012
    fig, ax = new_fig(t, 6.9, 3.4)
    for off, key, col, lab in ((-1, "rooftop", t.s1, "rooftop candidates"),
                               (+1, "ground", t.s2, "ground candidates")):
        bins = d[key]
        vals = [b["p_real"] for b in bins]
        ax.bar(x + off * (w / 2 + gap), vals, w, color=col, label=lab, zorder=3)
        for i, b in enumerate(bins):
            xi = x[i] + off * (w / 2 + gap)
            ax.plot([xi, xi], [b["p_real_lo"], b["p_real_hi"]],
                    color=t.ink_dim, linewidth=1.3, zorder=4)
            ax.text(xi, b["p_real_hi"] + 0.025, f"{b['p_real']:.2f}",
                    ha="center", color=t.ink, fontsize=8)
    ax.set_xticks(list(x))
    ax.set_xticklabels([f"{s} m$^2$" for s in labels], fontsize=8.5)
    ax.set_ylim(0, 1.12)
    ax.set_yticks([0, 0.25, 0.5, 0.75, 1.0])
    style_axes(ax, t, ygrid=True)
    leg = ax.legend(frameon=False, loc="upper right", fontsize=9)
    for txt in leg.get_texts():
        txt.set_color(t.ink_dim)
    titled(fig, t, "The same size bin, two very different precisions",
           "Measured P(candidate is real PV) per size bin and placement, with 90% "
           "credible intervals, from the tracked Pakistan calibration table. Pooling the "
           "two let bright bare ground borrow rooftop's OSM corroboration rate, which is "
           "why the split is now the default", width=106)
    save(fig, t, "calibration_placement")


# Transcribed from docs/methods/mastr-validation.md's size table (measured 2026-08-11 on
# 4,411,015 MaStR rooftop units, 74.8 GWp, cutoff 2025-09-30) -- the register itself is a
# multi-GB download, so like RECALL above these are constants with a named source. Update
# together with that page if the register is ever re-aggregated.
MASTR_SIZE_SHARE = {
    "kwp": [10, 30, 72, 100, 300, 1000],
    "capacity_share": [24.0, 56.8, 65.5, 72.6, 83.2, 96.4],
    "count_share": [60.0, 93.9, 97.2, 98.5, 99.6, 100.0],
}


# MaStR publishes per-unit coordinates only at or above 30 kWp. Measured 2026-09-01 on the
# open-mastr sqlite dump (`ArtDerSolaranlage = Gebaeudesolaranlage`, commissioned by
# 2025-09-30); like MASTR_SIZE_SHARE above these are constants with a named source, because
# the register is a multi-GB download the docs CI does not have. Regenerate with
# scripts/mastr_p_unmapped.py's own query if the register is ever refreshed.
MASTR_COORD_CLIFF = {
    "band": ["0-20", "20-25", "25-29", "29-30", "30-31", "31-40", "40-72", "72-300", ">300"],
    "pct_with_coords": [0.0, 0.0, 0.0, 0.0, 15.75, 53.97, 96.29, 99.67, 99.98],
    "units": [3803514, 169646, 73215, 120750, 10121, 53726, 81530, 103248, 20111],
}


def fig_mastr_coord_cliff(t: Theme):
    """The 30 kWp privacy cliff: why a register can localise only the large half."""
    fig, ax = new_fig(t, 6.9, 3.4)
    band = MASTR_COORD_CLIFF["band"]
    x = np.arange(len(band))
    pct = MASTR_COORD_CLIFF["pct_with_coords"]
    cols = [t.s2 if p < 50 else t.s1 for p in pct]
    ax.bar(x, pct, 0.66, color=cols, zorder=3)
    for xi, p, n in zip(x, pct, MASTR_COORD_CLIFF["units"]):
        ax.text(xi, p + 2.6, f"{p:.4g}%", ha="center", color=t.ink, fontsize=8)
        ax.text(xi, -7.5, f"{n/1000:,.0f}k", ha="center", color=t.ink_faint, fontsize=7.5)
    ax.axvline(3.5, color=t.ink_dim, linewidth=1.2, linestyle=(0, (4, 3)), zorder=4)
    ax.text(3.62, 78, "30 kWp", color=t.ink_dim, fontsize=8.5)
    ax.set_xticks(list(x))
    ax.set_xticklabels(band, fontsize=8.5)
    ax.set_xlabel("registered unit size (kWp)", color=t.ink_dim, fontsize=9)
    ax.set_ylim(-12, 112)
    ax.set_yticks([0, 25, 50, 75, 100])
    style_axes(ax, t, ygrid=True)
    titled(fig, t, "A complete register localises only the large half",
           "Share of German MaStR rooftop units carrying published coordinates, by unit "
           "size, with unit counts beneath each bar. Zero of the 4.17M units below 30 kWp "
           "have one: a privacy policy, not missing data. That is why the register can "
           "measure precision above the 400 m\u00b2 floor and not below it", width=106)
    save(fig, t, "mastr_coord_cliff")


def read_mastr_p_unmapped():
    """Per-placement, per-bin p_unmapped measured from geolocated MaStR units."""
    path = source("results/germany_mastr_p_unmapped.csv")
    if path is None:
        return None
    rows = [r for r in csv.DictReader(path.read_text().splitlines())]
    out: dict[str, list[dict]] = {}
    for r in rows:
        out.setdefault(r["placement"], []).append(
            {"label": r["bin_label"], "p_unmapped": float(r["p_unmapped"]),
             "obs": float(r["obs"]), "f": float(r["f_chance"]), "n": int(r["n"])}
        )
    return out


def fig_mastr_p_unmapped(t: Theme):
    """What the register buys: a measured p_unmapped where the table shipped 0.0."""
    d = read_mastr_p_unmapped()
    if not d or not d.get("rooftop") or not d.get("ground"):
        return
    order = ["<100", "100-500", "500-1k", "1k-5k", "5k-50k", ">50k"]
    fig, ax = new_fig(t, 6.9, 3.4)
    x = np.arange(len(order))
    w, gap = 0.34, 0.012
    for off, key, col, lab in ((-1, "rooftop", t.s1, "rooftop candidates"),
                               (+1, "ground", t.s2, "ground candidates")):
        by = {b["label"]: b for b in d[key]}
        for i, label in enumerate(order):
            b = by.get(label)
            if b is None:
                continue
            xi = x[i] + off * (w / 2 + gap)
            ax.bar(xi, b["p_unmapped"], w, color=col, zorder=3,
                   label=lab if i == 0 else None)
            # the chance floor subtracted off, drawn as the sliver above the bar
            if b["f"] > 0.004:
                ax.bar(xi, b["f"], w, bottom=b["p_unmapped"], color=t.ink_faint,
                       zorder=3, label="chance (displaced control)" if (i, off) == (4, -1) else None)
            ax.text(xi, b["obs"] + 0.028, f"{b['p_unmapped']:.2f}",
                    ha="center", color=t.ink, fontsize=8)
    ax.axhline(0.0, color=t.rule, linewidth=1.0)
    ax.set_xticks(list(x))
    ax.set_xticklabels([f"{s} m$^2$" for s in order], fontsize=8.5)
    ax.set_ylim(0, 0.92)
    ax.set_yticks([0, 0.2, 0.4, 0.6, 0.8])
    style_axes(ax, t, ygrid=True)
    leg = ax.legend(frameon=False, loc="upper left", fontsize=9)
    for txt in leg.get_texts():
        txt.set_color(t.ink_dim)
    titled(fig, t, "Register evidence replaces a zero",
           "P(candidate is real | not mapped in OSM), measured by testing whether a "
           "geolocated MaStR unit falls inside each unmapped candidate polygon. The "
           "German table shipped 0.0 for every bar. Grey slivers are the false-match rate "
           "from the same polygons displaced 500-1000 m, subtracted off", width=106)
    save(fig, t, "mastr_p_unmapped")


def fig_mastr_size_share(t: Theme):
    """Two thirds of a complete register's rooftop capacity sits below the floor."""
    fig, ax = new_fig(t, 6.9, 3.4)
    kwp = MASTR_SIZE_SHARE["kwp"]
    ax.plot(kwp, MASTR_SIZE_SHARE["count_share"], color=t.s2, linewidth=2.0, marker="o",
            markersize=4, label="share of installations (count)")
    ax.plot(kwp, MASTR_SIZE_SHARE["capacity_share"], color=t.s1, linewidth=2.2,
            marker="o", markersize=4, label="share of capacity (the one to quote)")
    ax.set_xscale("log")
    ax.axvline(72, color=t.s3, linewidth=1.6)
    ax.text(66, 8, "72 kWp = 400 m$^2$ of module,\nthe segmentation floor",
            fontsize=8, color=t.s3, ha="right")
    ax.annotate("65.5%", (72, 65.5), textcoords="offset points", xytext=(10, -14),
                fontsize=9.5, color=t.ink, fontweight="bold")
    ax.annotate("97.2%", (72, 97.2), textcoords="offset points", xytext=(10, 4),
                fontsize=9.5, color=t.ink)
    ax.set_xticks(kwp)
    ax.set_xticklabels([f"{k}" for k in kwp], fontsize=8.5)
    ax.minorticks_off()
    ax.set_xlabel("unit size, kWp (cumulative: at or below this size)",
                  fontsize=8.5, color=t.ink_dim)
    ax.set_ylim(0, 112)
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:.0f}%"))
    style_axes(ax, t, ygrid=True)
    leg = ax.legend(frameon=False, loc="lower right", fontsize=9)
    for txt in leg.get_texts():
        txt.set_color(t.ink_dim)
    titled(fig, t, "Germany's complete register, cut at this project's own floor",
           "Cumulative share of MaStR rooftop capacity and installation count below each "
           "unit size; 4.4M units, 74.8 GWp. Quoting the count share (97.2%) when the "
           "reader hears capacity overstates the gap: the capacity share is 65.5%",
           width=104)
    save(fig, t, "mastr_size_share")


# ----------------------------------- capacity metrics, domain band, attribution gap


def read_metrics_example():
    path = source("results/capacity_metrics_example.csv")
    if path is None:
        return None
    return next(iter(csv.DictReader(path.open())))


def fig_capacity_metrics(t: Theme):
    """det -> cal -> rc on one real candidate, corrections labelled with their source."""
    ex = read_metrics_example()
    pl = read_calibration_placement()
    if ex is None or not pl.get("rooftop"):
        return
    b = next(r for r in pl["rooftop"] if r["label"] == ex["bin"])
    det = float(ex["area_m2"]) * float(ex["kwp_per_m2_module"])
    cal = det * b["p_real"]
    rc = cal / max(b["recall"], 0.05)
    cal_lo, cal_hi = det * b["p_real_lo"], det * b["p_real_hi"]
    rc_lo = det * b["p_real_lo"] / max(b["recall_hi"], 0.05)
    rc_hi = det * b["p_real_hi"] / max(b["recall_lo"], 0.05)

    fig, ax = new_fig(t, 6.9, 3.6)
    x = [0, 1, 2]
    vals = [det, cal, rc]
    ax.bar(x, vals, 0.5, color=[t.s2, t.s1, t.s1], zorder=3)
    for xi, lo, hi in ((1, cal_lo, cal_hi), (2, rc_lo, rc_hi)):
        ax.plot([xi, xi], [lo, hi], color=t.ink_dim, linewidth=1.5, zorder=4)
    for xi, v in zip(x, vals):
        ax.text(xi, v + rc_hi * 0.045, f"{v:,.0f} kWp", ha="center", color=t.ink,
                fontsize=10, fontweight="bold")
    ax.set_xticks(x)
    ax.set_xticklabels([
        "detected  (*_det)\nthe polygon at face value:\nincludes false positives",
        "calibrated  (*_cal)\nthe headline accounting:\nonly what is probably real",
        "recall-corrected  (*_rc)\nthe population estimate:\nmisses included",
    ], fontsize=8)
    # The two measured corrections, written on the arrows between the bars.
    ax.annotate("", xy=(0.78, cal), xytext=(0.28, det),
                arrowprops=dict(arrowstyle="->", color=t.ink_dim, linewidth=1.2))
    ax.text(0.53, rc_hi * 0.17,
            f"x P(real) = {b['p_real']:.2f}\nmeasured for rooftop\n{ex['bin']} m$^2$ "
            "candidates", ha="center", fontsize=7.5, color=t.ink_dim)
    ax.annotate("", xy=(1.78, rc), xytext=(1.28, cal),
                arrowprops=dict(arrowstyle="->", color=t.ink_dim, linewidth=1.2))
    ax.text(1.53, rc_hi * 0.17,
            f"$\\div$ recall = {b['recall']:.2f}\nmeasured against\npre-pipeline OSM",
            ha="center", fontsize=7.5, color=t.ink_dim)
    ax.set_ylim(0, rc_hi * 1.16)
    style_axes(ax, t, ygrid=True)
    titled(fig, t, "From one detected polygon to the headline estimator",
           f"A real {float(ex['area_m2']):,.0f} m$^2$ rooftop candidate "
           f"({ex['lat']}N {ex['lon']}E) at 0.18 kWp/m$^2$, corrected by its own size "
           "and placement bin's measured precision and recall from the tracked "
           "calibration table. Whiskers span the bins' 90% intervals combined naively; "
           "the pipeline composes them by posterior draws instead. The fourth metric, "
           "expected, lives on pixels rather than candidates: an upper-leaning ceiling",
           width=100)
    save(fig, t, "capacity_metrics")


def read_density_domain():
    cells = source("results/density_domain_cells.csv")
    quads = source("results/density_domain_quadrats.csv")
    if cells is None or quads is None:
        return None
    return list(csv.DictReader(cells.open())), list(csv.DictReader(quads.open()))


def fig_density_domain(t: Theme):
    """Where roofclf is allowed to count: the quadrat-spanned building-density band."""
    d = read_density_domain()
    if d is None:
        return
    cells, quads = d
    dens = np.array([float(r["density"]) for r in cells])
    nb = np.array([int(r["n_buildings"]) for r in cells])
    lo, hi = float(quads[0]["band_lo"]), float(quads[0]["band_hi"])
    inside = (dens >= lo) & (dens <= hi)

    fig, ax = new_fig(t, 6.9, 3.5)
    # Log bins with the band edges forced onto bin boundaries, so the shading is crisp.
    bins = np.unique(np.concatenate([
        np.logspace(np.log10(max(dens.min(), 0.3)), np.log10(dens.max() * 1.05), 36),
        [lo, hi],
    ]))
    counts, edges = np.histogram(dens, bins=bins)
    centers = (edges[:-1] + edges[1:]) / 2
    in_band = (centers >= lo) & (centers <= hi)
    ax.bar(edges[:-1], counts, np.diff(edges), align="edge",
           color=[t.s1 if b else t.ink_faint for b in in_band], zorder=3)
    ax.set_xscale("log")
    ax.axvline(lo, color=t.ink_dim, linewidth=1.0)
    ax.axvline(hi, color=t.ink_dim, linewidth=1.0)

    ymax = counts.max()
    for r in quads:
        q = float(r["density"])
        excl = r["excluded"] == "1"
        ax.plot([q, q], [-ymax * 0.075, -ymax * 0.015],
                color=t.ink_faint if excl else t.s2,
                linewidth=1.1 if excl else 1.4, clip_on=False, zorder=5)
    ax.plot([], [], color=t.s2, linewidth=1.4,
            label="a calibration quadrat's own density")
    ax.plot([], [], color=t.ink_faint, linewidth=1.1,
            label="registered, excluded from the fit")

    n_cells, pct_cells = int(inside.sum()), 100 * inside.mean()
    pct_bldg = 100 * nb[inside].sum() / nb.sum()
    ax.text(np.sqrt(lo * hi), ymax * 0.96,
            f"calibrated domain: {n_cells:,} of {len(dens):,} cells "
            f"({pct_cells:.1f}%),\ncarrying {pct_bldg:.1f}% of national buildings",
            ha="center", va="top", fontsize=8.5, color=t.ink)
    ax.text(4.5, ymax * 0.62,
            "sparser than any quadrat:\nroofclf refuses to\ncount these cells",
            ha="center", fontsize=7.5, color=t.ink_dim)
    ax.set_xlabel("buildings per km$^2$ in a 0.1$\\degree$ cell (log scale)",
                  fontsize=8.5, color=t.ink_dim)
    ax.set_ylabel("national cells", fontsize=8.5, color=t.ink_dim)
    ax.set_ylim(0, ymax * 1.08)
    style_axes(ax, t, ygrid=True)
    leg = ax.legend(frameon=False, loc="upper left", fontsize=8)
    for txt in leg.get_texts():
        txt.set_color(t.ink_dim)
    titled(fig, t, "Where roofclf is allowed to count",
           "Every Pakistani 0.1$\\degree$ cell by its VIDA building density. roofclf's "
           "capacity functions only count cells inside the density band the calibration "
           "quadrats themselves span (ticks below the axis): a quadrat only widens the "
           "band if its own density falls outside it", width=104)
    save(fig, t, "density_domain")


# Transcribed from docs/methods/density.md's attribution-gap section (measured
# 2026-08-06 on a matched candidate snapshot): 46.4% of rooftop-placed candidate area
# sits on no building; the mean on-roof share of a rooftop candidate is 58.8%.
GAP_PCT, MEAN_OVERLAP_PCT = 46.4, 58.8


def fig_attribution_gap(t: Theme):
    """Why per-building sums are ~half the region total: the off-roof polygon area."""
    fig, ax = new_fig(t, 6.9, 3.5)
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 52)
    ax.set_aspect("equal")
    ax.set_xticks([])
    ax.set_yticks([])
    ax.grid(False)

    # Two footprints and one rooftop-classified candidate spanning them (axis-aligned so
    # the intersections are exact rectangles; a sketch of the mechanism, not data).
    b1, b2 = (8, 10, 26, 34), (40, 8, 62, 30)      # (x0, y0, x1, y1)
    cand = (17, 13, 55, 42)
    for x0, y0, x1, y1, name in (( *b1, "building A"), (*b2, "building B")):
        ax.add_patch(plt.Rectangle((x0, y0), x1 - x0, y1 - y0, facecolor=t.card,
                                   edgecolor=t.ink_faint, linewidth=1.0, zorder=2))
        ax.text((x0 + x1) / 2, y0 - 2.6, name, ha="center", fontsize=8, color=t.ink_dim)
    cx0, cy0, cx1, cy1 = cand
    ax.add_patch(plt.Rectangle((cx0, cy0), cx1 - cx0, cy1 - cy0, facecolor=t.s1,
                               alpha=0.22, edgecolor=t.s1, linewidth=1.8, zorder=3))
    for bx0, by0, bx1, by1 in (b1, b2):
        ix0, iy0 = max(cx0, bx0), max(cy0, by0)
        ix1, iy1 = min(cx1, bx1), min(cy1, by1)
        ax.add_patch(plt.Rectangle((ix0, iy0), ix1 - ix0, iy1 - iy0, facecolor=t.s1,
                                   alpha=0.75, edgecolor="none", zorder=4))

    ax.annotate("credited to A's row,\ncapped at A's roof area", (21, 24),
                xytext=(2, 47), fontsize=7.5, color=t.ink,
                arrowprops=dict(arrowstyle="->", color=t.ink_dim, linewidth=1.0))
    ax.annotate("credited to B's row", (47, 22), xytext=(69, 14), fontsize=7.5,
                color=t.ink, arrowprops=dict(arrowstyle="->", color=t.ink_dim,
                                             linewidth=1.0))
    ax.annotate("off any roof: in the region total,\nin nobody's per-building row",
                (33, 37), xytext=(60, 44), fontsize=7.5, color=t.ink,
                arrowprops=dict(arrowstyle="->", color=t.ink_dim, linewidth=1.0))
    ax.text(cx0 + 1.5, cy1 - 1.5, "one rooftop-classified candidate", fontsize=7.5,
            color=t.ink_dim, ha="left", va="top")
    for sp in ax.spines.values():
        sp.set_visible(False)
    titled(fig, t, "Two accounting methods over the same candidate",
           "The region total counts the candidate's full polygon once; the per-building "
           "table only counts its roof intersections. Measured nationally, "
           f"{GAP_PCT}% of rooftop-placed candidate area sits on no footprint (mean "
           f"on-roof share {MEAN_OVERLAP_PCT}%), so per-building sums are a structural, "
           "roof-anchored floor at roughly half the region total -- not a bug",
           width=102)
    save(fig, t, "attribution_gap")


# ------------------------------------------------ PV size against building size


def read_pv_vs_building():
    bins = source("results/pv_size_vs_building_bins.csv")
    scatter = source("results/pv_size_vs_building_scatter.csv")
    if bins is None or scatter is None:
        return None
    return list(csv.DictReader(bins.open())), list(csv.DictReader(scatter.open()))


def fig_pv_vs_building(t: Theme):
    """How much PV a roof of a given size actually carries, from the quadrat truth."""
    d = read_pv_vs_building()
    if d is None:
        return
    bins, scatter = d
    roof = [float(r["roof_med"]) for r in bins]
    n_total = sum(int(r["n"]) for r in bins)

    fig, (ax, ax2) = plt.subplots(
        1, 2, figsize=(8.8, 3.7), gridspec_kw={"width_ratios": [1.35, 1.0]})
    fig.patch.set_facecolor(t.surface)
    for a in (ax, ax2):
        a.set_facecolor(t.surface)
        for sp in a.spines.values():
            sp.set_visible(False)
        a.tick_params(colors=t.ink_dim, labelsize=8, length=0)
        a.set_xscale("log")
        a.set_xlabel("building roof area, m$^2$", fontsize=8.5, color=t.ink_dim)
        a.grid(axis="y", color=t.rule, linewidth=0.8)
        a.set_axisbelow(True)

    ax.set_yscale("log")
    ax.scatter([float(r["roof_area_m2"]) for r in scatter],
               [float(r["pv_area_m2"]) for r in scatter],
               s=5, color=t.s2, alpha=0.28, linewidths=0, zorder=2)
    ax.fill_between(roof, [float(r["pv_q25"]) for r in bins],
                    [float(r["pv_q75"]) for r in bins], color=t.s1, alpha=0.20,
                    linewidth=0, zorder=3)
    ax.plot(roof, [float(r["pv_med"]) for r in bins], color=t.s1, linewidth=2.2,
            marker="o", markersize=3.5, zorder=4, label="median array (IQR shaded)")
    lims = (8, 40000)
    ax.plot(lims, lims, color=t.ink_faint, linewidth=1.0, linestyle="--", zorder=1)
    ax.text(3000, 5200, "array = whole roof", fontsize=7.5, color=t.ink_dim,
            rotation=30, rotation_mode="anchor")
    ax.axhline(400, color=t.s3, linewidth=1.2)
    ax.text(9.5, 460, "400 m$^2$: the segmentation floor", fontsize=7.5, color=t.s3)
    ax.set_xlim(*lims)
    ax.set_ylim(1, 40000)
    ax.set_ylabel("mapped PV on the building, m$^2$", fontsize=8.5, color=t.ink_dim)
    leg = ax.legend(frameon=False, loc="upper left", fontsize=8)
    for txt in leg.get_texts():
        txt.set_color(t.ink_dim)

    ax2.fill_between(roof, [float(r["cov_q25"]) for r in bins],
                     [float(r["cov_q75"]) for r in bins], color=t.s1, alpha=0.20,
                     linewidth=0)
    ax2.plot(roof, [float(r["cov_med"]) for r in bins], color=t.s1, linewidth=2.2,
             marker="o", markersize=3.5)
    ax2.axhline(1.0, color=t.ink_faint, linewidth=1.0, linestyle="--")
    ax2.set_xlim(*lims)
    ax2.set_ylim(0, 1.25)
    ax2.set_yticks([0, 0.25, 0.5, 0.75, 1.0])
    ax2.set_ylabel("share of the roof covered", fontsize=8.5, color=t.ink_dim)

    fig.subplots_adjust(left=0.07, right=0.99, top=0.97, bottom=0.16, wspace=0.28)
    titled(fig, t, "How much PV a roof of a given size actually carries",
           f"{n_total:,} PV-carrying buildings from the Rule-1 quadrats (parcel label). "
           "Arrays track roof size across three decades but rarely fill the roof, and a "
           "building just above the 400 m$^2$ floor typically carries an array well "
           "below it -- why a big building can be a real segmentation miss, and what the "
           "coverage-ratio conversion exists to price", width=112)
    save(fig, t, "pv_vs_building")


# Areas named on the chart, with the label's offset in points from the roofclf marker.
RANKING_LABELLED = {"quetta": ("Quetta", (7, -9), "left"),
                    "attock_periurban": ("Attock", (0, 7), "center"),
                    "hasal": ("Hasal", (-5, 2), "right"),
                    "lahore": ("Lahore", (9, -3), "left")}
RANKING_MIN_N = 20      # flagged roofs and PV roofs an area needs to be drawn
FILL_ROOF_BINS = ("(0.0, 100.0]", "(100.0, 200.0]", "(200.0, 400.0]")
FILL_ROOF_LABELS = ("roofs up to 100 m$^2$", "100-200 m$^2$", "200-400 m$^2$")


def read_ranking_vs_level():
    by_area = source("results/pakistan_roofclf_precision_by_area.csv")
    by_size = source("results/pakistan_roofclf_osm_positive_check/by_size.csv")
    sel = source("results/pakistan_roofclf_osm_positive_check/selection.csv")
    if by_area is None or by_size is None or sel is None:
        return None
    return (list(csv.DictReader(by_area.open())), list(csv.DictReader(by_size.open())),
            list(csv.DictReader(sel.open())))


def fig_ranking_vs_level(t: Theme):
    """roofclf's ranking holds everywhere it is tested; only complete areas can give a level."""
    d = read_ranking_vs_level()
    if d is None:
        return
    by_area, by_size, sel = d
    fig, (ax, ax2) = plt.subplots(
        1, 2, figsize=(9.6, 4.1), gridspec_kw={"width_ratios": [1.0, 1.05]})
    fig.patch.set_facecolor(t.surface)
    for a in (ax, ax2):
        a.set_facecolor(t.surface)
        for sp in a.spines.values():
            sp.set_visible(False)
        a.tick_params(colors=t.ink_dim, labelsize=8, length=0)
        a.set_axisbelow(True)

    # Left: per-area precision against the area's base rate, at the same flagged count.
    rows = [r for r in by_area if r["area"] != "ALL"
            and int(r["n_flagged"]) >= RANKING_MIN_N and int(r["n_pv"]) >= RANKING_MIN_N]
    pooled = next(r for r in by_area if r["area"] == "ALL")
    ax.grid(color=t.rule, linewidth=0.8)
    ax.plot([0, 0.32], [0, 0.32], color=t.ink_faint, linewidth=1.0, linestyle="--", zorder=1)
    ax.text(0.30, 0.255, "chance", fontsize=7.5, color=t.ink_dim, rotation=33,
            ha="right", rotation_mode="anchor")
    for r in rows:
        b, p, pa = float(r["base_rate"]), float(r["precision"]), float(r["precision_roof_area_only"])
        ax.plot([b, b], [pa, p], color=t.ink_faint, linewidth=0.9, zorder=2)
        ax.scatter([b], [pa], s=16, facecolor=t.surface, edgecolor=t.ink_dim, linewidth=0.9,
                   zorder=3)
        ax.scatter([b], [p], s=10 + 0.025 * int(r["n_flagged"]), color=t.s1, alpha=0.9,
                   linewidths=0, zorder=4)
        if r["area"] in RANKING_LABELLED:
            name, off, ha = RANKING_LABELLED[r["area"]]
            ax.annotate(name, (b, p), xytext=off, textcoords="offset points", fontsize=7,
                        color=t.ink_dim, ha=ha)
    pb, pp = float(pooled["base_rate"]), float(pooled["precision"])
    ppa = float(pooled["precision_roof_area_only"])
    ax.scatter([pb], [pp], s=70, marker="D", color=t.ink, zorder=5)
    ax.scatter([pb], [ppa], s=40, marker="D", facecolor=t.surface, edgecolor=t.ink,
               linewidth=1.1, zorder=5)
    ax.annotate(f"all {len(by_area) - 1} areas together:\nchance {pb:.2f}\n"
                f"roof size {ppa:.2f}\nroofclf {pp:.2f}", (pb, pp), xytext=(0.205, 0.04),
                textcoords="data", fontsize=7.5, color=t.ink, va="bottom",
                arrowprops={"arrowstyle": "-", "color": t.ink_dim, "linewidth": 0.8,
                            "shrinkB": 6})
    ax.scatter([], [], s=30, color=t.s1, label="roofclf, flagged roofs")
    ax.scatter([], [], s=16, facecolor=t.surface, edgecolor=t.ink_dim,
               label="same number picked by roof size")
    leg = ax.legend(frameon=False, loc="upper left", fontsize=7.5, handletextpad=0.3)
    for txt in leg.get_texts():
        txt.set_color(t.ink_dim)
    ax.set_xlim(0, 0.3)
    ax.set_ylim(0, 0.82)
    ax.set_xlabel("share of the area's roofs carrying mapped PV", fontsize=8.5, color=t.ink_dim)
    ax.set_ylabel("share of picked roofs carrying mapped PV", fontsize=8.5, color=t.ink_dim)
    ax.set_title("Ranking: every area well above chance, at its own level",
                 fontsize=9, color=t.ink, loc="left")

    # Right: PV roofs mapped elsewhere vs the pricing areas' PV roofs, all shares in [0, 1].
    # Both densities pooled, roofclf-led arrays excluded (the check's cleaner variant).
    rows_all = [r for r in by_size
                if r["band"] == "all" and r["variant"] == "excl_roofclf_leads"]
    items = []   # (label, inside, outside, group)
    for r in rows_all:
        lo, hi = r["array_bin"].split("-")
        out = r["flag_national_adj"] or r["flag_national_raw"]
        if r["flag_quadrat"] and out:
            items.append((f"arrays {float(lo):g}-{float(hi):g} m$^2$", float(r["flag_quadrat"]),
                          float(out), "flag"))

    def pooled(side_n: str, share: str) -> float:
        n = [float(r[side_n]) for r in rows_all]
        return sum(k * float(r[share]) for k, r in zip(n, rows_all)) / sum(n)

    items.append(("near a segmentation lead", pooled("n_quadrat", "quadrat_seg_near_share"),
                  pooled("n_national", "national_seg_near_share"), "sel"))
    share = {(r["side"], r["bin"]): float(r["value"]) for r in sel
             if r["measure"] == "array_size_share" and r["value"]}
    big = ("(100.0, 200.0]", "(200.0, 400.0]")
    items.append(("arrays of 100-400 m$^2$", sum(share[("quadrats", b)] for b in big),
                  sum(share[("national_mapped", b)] for b in big), "sel"))
    fill = {(r["side"], r["bin"]): r["value"] for r in sel
            if r["measure"] == "median_fill_on_pv_roof"}
    for b, lab in zip(FILL_ROOF_BINS, FILL_ROOF_LABELS):
        q, n = fill.get(("quadrats", b)), fill.get(("national_mapped", b))
        if q and n:
            items.append((f"panel cover, {lab}", float(q), float(n), "sel"))
    n_flag = sum(1 for i in items if i[3] == "flag")
    ys = [len(items) - i + (0.0 if i >= n_flag else 1.1) for i in range(len(items))]
    for y, (lab, q, n, grp) in zip(ys, items):
        ax2.plot([q, n], [y, y], color=t.ink_faint, linewidth=1.4, zorder=2)
        ax2.scatter([q], [y], s=34, facecolor=t.surface, edgecolor=t.ink, linewidth=1.1, zorder=3)
        ax2.scatter([n], [y], s=34, color=t.s3, zorder=4)
        ax2.text(1.03, y, f"x{n / q:.1f}" if grp == "sel" else f"{n - q:+.2f}",
                 fontsize=7.5, va="center", ha="left",
                 color=t.ink if grp == "sel" else t.ink_dim)
    ax2.set_yticks(ys)
    ax2.set_yticklabels([i[0] for i in items], fontsize=7.5)
    top_flag, top_sel = ys[0] + 0.8, ys[n_flag] + 0.8
    ax2.text(0.0, top_flag, "Sensitivity: share of PV roofs flagged (transfers)",
             fontsize=8, color=t.ink, fontweight="bold", va="center")
    ax2.text(0.0, top_sel, "Selection: what got mapped (does not)",
             fontsize=8, color=t.ink, fontweight="bold", va="center")
    ax2.set_xlim(0, 1.0)
    ax2.set_ylim(min(ys) - 0.7, top_flag + 0.6)
    ax2.grid(axis="x", color=t.rule, linewidth=0.8)
    ax2.scatter([], [], s=34, facecolor=t.surface, edgecolor=t.ink, label="calibration areas")
    ax2.scatter([], [], s=34, color=t.s3, label="mapped elsewhere in OSM")
    leg2 = ax2.legend(frameon=False, loc="lower right", fontsize=7.5, handletextpad=0.3)
    for txt in leg2.get_texts():
        txt.set_color(t.ink_dim)
    ax2.set_title("Mapped PV elsewhere: tests the ranking, not the level",
                  fontsize=9, color=t.ink, loc="left")

    fig.subplots_adjust(left=0.07, right=0.95, top=0.9, bottom=0.13, wspace=0.62)
    titled(fig, t, "A ranking can be checked anywhere; a level only where every roof is known",
           f"Pakistan, roofclf's out-of-fold scores on the {len(by_area) - 1} calibration areas "
           f"it is fitted on (areas with {RANKING_MIN_N}+ flagged and PV roofs drawn); right, "
           "PV roofs under 400 m$^2$ mapped in OpenStreetMap outside the areas against those "
           "inside the 19 areas that set the price. Mapped elsewhere, a PV roof scores as it "
           "does inside; but what gets mapped is selected, and no roof without PV is mapped, "
           "so that set cannot price anything", width=118)
    save(fig, t, "ranking_vs_level")


# ----------------------------------------------------- hand-authored SVG diagrams

PIPELINE_STRIP = """<svg xmlns="http://www.w3.org/2000/svg" width="900" height="214"
     viewBox="0 0 900 214" font-family="DejaVu Sans, system-ui, sans-serif">
  <rect width="900" height="214" rx="10" fill="{surface}"/>
  <text x="30" y="34" font-size="14" font-weight="600" fill="{ink}">Two products from one model</text>

  <rect x="30" y="56" width="180" height="60" rx="7" fill="{card}" stroke="{rule}"/>
  <text x="48" y="82" font-size="12" font-weight="600" fill="{ink}">Sentinel-2 L2A</text>
  <text x="48" y="100" font-size="10.5" fill="{dim}">dry-season composites</text>

  <rect x="238" y="56" width="180" height="60" rx="7" fill="{card}" stroke="{rule}"/>
  <text x="256" y="82" font-size="12" font-weight="600" fill="{ink}">TerraMind-tiny</text>
  <text x="256" y="100" font-size="10.5" fill="{dim}">probability raster</text>

  <rect x="446" y="26" width="204" height="60" rx="7" fill="{card}" stroke="{s1}"/>
  <text x="464" y="52" font-size="12" font-weight="600" fill="{s1}">Leads product</text>
  <text x="464" y="70" font-size="10.5" fill="{dim}">polygons for human review</text>

  <rect x="446" y="116" width="204" height="60" rx="7" fill="{card}" stroke="{s3}"/>
  <text x="464" y="142" font-size="12" font-weight="600" fill="{s3}">Capacity product</text>
  <text x="464" y="160" font-size="10.5" fill="{dim}">MWp per building and cell</text>

  <rect x="678" y="26" width="192" height="60" rx="7" fill="{card}" stroke="{rule}"/>
  <text x="696" y="52" font-size="12" font-weight="600" fill="{ink}">OpenStreetMap</text>
  <text x="696" y="70" font-size="10.5" fill="{dim}">MapRoulette challenge</text>

  <rect x="678" y="116" width="192" height="60" rx="7" fill="{card}" stroke="{rule}"/>
  <text x="696" y="142" font-size="12" font-weight="600" fill="{ink}">PyPSA-Earth</text>
  <text x="696" y="160" font-size="10.5" fill="{dim}">0.1 degree grid CSV</text>

  <g stroke="{dim}" stroke-width="1.6" fill="none">
    <path d="M210,86 H236"/>
    <path d="M418,86 H432 V56 H444"/>
    <path d="M418,86 H432 V146 H444"/>
  </g>
  <g stroke="{s1}" stroke-width="1.6" fill="none"><path d="M650,56 H676"/></g>
  <g stroke="{s3}" stroke-width="1.6" fill="none"><path d="M650,146 H676"/></g>

  <text x="30" y="200" font-size="10.5" fill="{dim}">False positives are useful on the top path and forbidden on the bottom one, so only the bottom path is precision-calibrated.</text>
</svg>
"""

# What light does in a module against a roof, for docs/methods/roofclf-physics.md. The
# layers are drawn in material colours (dark silicon, grey metal, pale concrete) that stay
# the same in both themes, because the point is that one is dark and the other is not;
# only text, rules and the two light paths follow the theme. Amber = the light silicon
# keeps (below 1,100 nm), teal = the light it lets through.
LIGHT_PATHS = """<svg xmlns="http://www.w3.org/2000/svg" width="760" height="360"
     viewBox="0 0 760 360" font-family="DejaVu Sans, system-ui, sans-serif">
  <defs>
    <marker id="lp-keep-{sfx}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M0 0L10 5L0 10z" fill="{s1}"/></marker>
    <marker id="lp-pass-{sfx}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M0 0L10 5L0 10z" fill="{s3}"/></marker>
  </defs>
  <rect width="760" height="360" rx="10" fill="{surface}"/>
  <text x="24" y="30" font-size="14" font-weight="600" fill="{ink}">A module absorbs the light that a roof sends back</text>
  <text x="24" y="50" font-size="10.5" fill="{dim}">Cross-sections, not to scale</text>

  <text x="24" y="86" font-size="12" font-weight="600" fill="{ink}">Solar module</text>
  <rect x="176" y="120" width="220" height="20" fill="{card}" stroke="{dim}"/>
  <rect x="176" y="140" width="220" height="5" fill="{s2}" fill-opacity="0.6" stroke="{dim}"/>
  <rect x="176" y="145" width="220" height="50" fill="#2f3742" stroke="{dim}"/>
  <rect x="176" y="195" width="220" height="8" fill="#9aa0a6" stroke="{dim}"/>
  <text x="168" y="134" text-anchor="end" font-size="10.5" fill="{dim}">Glass</text>
  <text x="168" y="148" text-anchor="end" font-size="10.5" fill="{dim}">Anti-reflection coating</text>
  <text x="168" y="174" text-anchor="end" font-size="10.5" fill="{dim}">Silicon cell</text>
  <text x="168" y="203" text-anchor="end" font-size="10.5" fill="{dim}">Metal rear contact</text>
  <path d="M240 92V178" fill="none" stroke="{s1}" stroke-width="2.5" marker-end="url(#lp-keep-{sfx})"/>
  <path d="M252 140L276 98" fill="none" stroke="{s1}" stroke-opacity="0.55" stroke-width="1.5" marker-end="url(#lp-keep-{sfx})"/>
  <path d="M320 92L336 199L352 92" fill="none" stroke="{s3}" stroke-width="2.5" marker-end="url(#lp-pass-{sfx})"/>
  <line x1="420" x2="440" y1="108" y2="108" stroke="{s1}" stroke-width="2.5"/>
  <text x="448" y="112" font-size="11" font-weight="600" fill="{ink}">Visible and near infrared, below 1,100 nm</text>
  <text x="448" y="128" font-size="10.5" fill="{dim}">absorbed by the silicon, becomes current</text>
  <line x1="420" x2="440" y1="150" y2="150" stroke="{s1}" stroke-opacity="0.55" stroke-width="1.5"/>
  <text x="448" y="154" font-size="10.5" fill="{dim}">a little reflected, mostly blue</text>
  <line x1="420" x2="440" y1="180" y2="180" stroke="{s3}" stroke-width="2.5"/>
  <text x="448" y="184" font-size="11" font-weight="600" fill="{ink}">Shortwave infrared, above 1,100 nm</text>
  <text x="448" y="200" font-size="10.5" fill="{dim}">passes through and reflects off the back</text>

  <line x1="24" x2="736" y1="226" y2="226" stroke="{rule}"/>

  <text x="24" y="250" font-size="12" font-weight="600" fill="{ink}">Ordinary roof</text>
  <rect x="176" y="290" width="220" height="28" fill="#d8d0c0" stroke="{dim}"/>
  <text x="168" y="308" text-anchor="end" font-size="10.5" fill="{dim}">Concrete, metal or brick</text>
  <path d="M220 254L246 288L272 254" fill="none" stroke="{s1}" stroke-width="2.5" marker-end="url(#lp-keep-{sfx})"/>
  <path d="M316 254L342 288L368 254" fill="none" stroke="{s3}" stroke-width="2.5" marker-end="url(#lp-pass-{sfx})"/>
  <line x1="420" x2="440" y1="270" y2="270" stroke="{s1}" stroke-width="2.5"/>
  <text x="448" y="274" font-size="11" font-weight="600" fill="{ink}">Visible and near infrared</text>
  <text x="448" y="290" font-size="10.5" fill="{dim}">scattered back, more in the near infrared</text>
  <text x="448" y="306" font-size="10.5" fill="{dim}">than in blue</text>
  <line x1="420" x2="440" y1="326" y2="326" stroke="{s3}" stroke-width="2.5"/>
  <text x="448" y="330" font-size="11" font-weight="600" fill="{ink}">Shortwave infrared</text>
  <text x="448" y="346" font-size="10.5" fill="{dim}">scattered back as well</text>
</svg>
"""


# ---------------------------------------------------- generated architecture diagram
#
# Unlike PIPELINE_STRIP above, this one is built programmatically: too many
# boxes (18) and cross-lane arrows to hand-place reliably as a static template.

ARCH_W = 1200
ARCH_MARGIN = 40


def _row_x(n, gap=20, x0=ARCH_MARGIN, width=ARCH_W - 2 * ARCH_MARGIN):
    bw = (width - gap * (n - 1)) / n
    return [x0 + i * (bw + gap) for i in range(n)], bw


def _elbow(sx, sy, tx, ty):
    mid = (sy + ty) / 2
    return f"M{sx:.0f},{sy:.0f} V{mid:.0f} H{tx:.0f} V{ty:.0f}"


def _esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _svg_box(parts, boxes, t: Theme, key, x, y, w, h, title, lines, stroke=None):
    """Draw one labelled card and remember its rectangle under `key`.

    Shared by both generated diagrams (architecture, roofclf) so a palette or padding
    change lands on both at once; the arrow routing is what actually differs between
    them, and that stays local to each builder.
    """
    boxes[key] = (x, y, w, h)
    s = stroke or t.rule
    sw = 1.8 if stroke else 1.1
    parts.append(f'<rect x="{x:.0f}" y="{y:.0f}" width="{w:.0f}" height="{h:.0f}" rx="8" '
                 f'fill="{t.card}" stroke="{s}" stroke-width="{sw}"/>')
    parts.append(f'<text x="{x + 16:.0f}" y="{y + 23:.0f}" font-size="12.2" '
                 f'font-weight="600" fill="{t.ink}">{_esc(title)}</text>')
    for i, ln in enumerate(lines):
        parts.append(f'<text x="{x + 16:.0f}" y="{y + 23 + 17 * (i + 1):.0f}" '
                     f'font-size="10.1" fill="{t.ink_dim}">{_esc(ln)}</text>')


def _svg_anchor(boxes, k, side):
    x, y, w, h = boxes[k]
    return {
        "top": (x + w / 2, y),
        "bottom": (x + w / 2, y + h),
        "left": (x, y + h / 2),
        "right": (x + w, y + h / 2),
    }[side]


def _svg_markers(t: Theme, extra: tuple[str, ...] = ()) -> list[str]:
    """Arrowhead markers, one per series colour. Ids carry the theme name because both
    SVGs of a pair can end up in one DOM (the light/dark image pair) and a duplicated
    marker id would make one of them pick the other's colour."""
    return [
        f'<marker id="ah-{color.lstrip("#")}-{t.name}" viewBox="0 0 10 10" refX="9" '
        f'refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
        f'<path d="M0,0 L10,5 L0,10 z" fill="{color}"/></marker>'
        for color in (t.ink_dim, t.s1, t.s2, t.s3, *extra)
    ]


def build_architecture_svg(t: Theme) -> str:
    boxes: dict[str, tuple[float, float, float, float]] = {}
    parts: list[str] = []

    def box(key, x, y, w, h, title, lines, stroke=None):
        _svg_box(parts, boxes, t, key, x, y, w, h, title, lines, stroke)

    def anchor(k, side):
        return _svg_anchor(boxes, k, side)

    def arrow(k1, k2, color, *, dashed=False, from_side="bottom", to_side="top",
              route=None, label=None):
        sx, sy = anchor(k1, from_side)
        tx, ty = anchor(k2, to_side)
        label_xy = None
        if route == "under":
            drop = max(sy, ty) + 22
            path = f"M{sx:.0f},{sy:.0f} V{drop:.0f} H{tx:.0f} V{ty:.0f}"
            label_xy = ((sx + tx) / 2, drop + 13)
        elif route == "loop-left":
            gx, turn_y = 18, 204
            path = f"M{sx:.0f},{sy:.0f} H{gx} V{turn_y} H{tx:.0f} V{ty:.0f}"
            label_xy = ((gx + tx) / 2, turn_y - 7)
        elif from_side == "right" and to_side == "left" and abs(sy - ty) < 1:
            path = f"M{sx:.0f},{sy:.0f} H{tx:.0f}"
        else:
            path = _elbow(sx, sy, tx, ty)
        dash = ' stroke-dasharray="6,4"' if dashed else ""
        marker_id = f"ah-{color.lstrip('#')}-{t.name}"
        parts.append(f'<path d="{path}" stroke="{color}" stroke-width="1.7" fill="none" '
                     f'marker-end="url(#{marker_id})"{dash}/>')
        if label:
            mx, my = label_xy if label_xy else ((sx + tx) / 2, (sy + ty) / 2 - 6)
            parts.append(f'<text x="{mx:.0f}" y="{my:.0f}" font-size="9.2" fill="{color}" '
                         f'text-anchor="middle">{_esc(label)}</text>')

    def lane_label(text, y):
        parts.append(f'<text x="{ARCH_MARGIN}" y="{y:.0f}" font-size="11.3" '
                     f'font-weight="600" fill="{t.ink_dim}">{_esc(text)}</text>')

    def note(text, y, x=ARCH_MARGIN):
        parts.append(f'<text x="{x}" y="{y:.0f}" font-size="9.6" font-style="italic" '
                     f'fill="{t.ink_dim}">{_esc(text)}</text>')

    # ---- layout: 6 lanes, top to bottom -------------------------------------------

    title = "How raw data becomes a mapping lead and a capacity number"
    subtitle = ("Four instruments read the same Sentinel-2 composites and combine into two "
                "products: OpenStreetMap mapping leads and a calibrated capacity atlas.")
    parts.append(f'<text x="{ARCH_MARGIN}" y="38" font-size="17.5" font-weight="600" '
                 f'fill="{t.ink}">{_esc(title)}</text>')
    parts.append(f'<text x="{ARCH_MARGIN}" y="60" font-size="12" fill="{t.ink_dim}">'
                 f'{_esc(subtitle)}</text>')

    # Lane A - raw data
    lane_label("Raw data", 84)
    xa, wa = _row_x(3, gap=50)
    box("a1", xa[0], 90, wa, 84, "Sentinel-2 L2A",
        ["10-band dry-season composites,", "reused per tile or built on demand", "by compose"])
    box("a2", xa[1], 90, wa, 84, "OSM / Overture solar labels",
        ["mapped installations, plus live", "Overpass pulls for new areas"])
    box("a3", xa[2], 90, wa, 84, "VIDA / Overture buildings",
        ["imagery-derived footprints,", "includes small unmapped roofs"])

    # Lane B - train
    lane_label("Train", 228)
    xb, wb = _row_x(2, gap=80)
    box("b1", xb[0], 234, wb, 84, "chips",
        ["jittered positive windows,", "labels burned to per-pixel masks"])
    box("b2", xb[1], 234, wb, 84, "TerraMind-tiny fine-tune",
        ["TerraTorch + Lightning,", "checkpoint monitors val mIoU"])

    # Lane C - inference signals
    lane_label("Inference - four instruments, same Sentinel-2 imagery", 372)
    xc, wc = _row_x(4, gap=20)
    box("c1", xc[0], 378, wc, 106, "Segmentation raster", ["infer: per-pixel PV", "probability, primary", "≥ 400 m² instrument"], stroke=t.s1)
    box("c2", xc[1], 378, wc, 106, "Fraction head", ["alt checkpoint: per-pixel", "PV coverage fraction,", "drops the polygon"], stroke=t.s3)
    box("c3", xc[2], 378, wc, 106, "Glint matched filter", ["specular flash geometry,", "corroborates only", "(never demotes)"], stroke=t.s2)
    box("c5", xc[3], 378, wc, 106, "roofclf", ["per-building classifier:", "size + reflectance,", "calibration quadrats"], stroke=t.s1)
    note("Glint reads the composites directly, no model fit; segmentation and the fraction head share one TerraMind checkpoint; roofclf trains separately on calibration-quadrat labels.", 502)

    # Lane D - combine and rank
    lane_label("Combine & rank", 538)
    xd, wd = _row_x(3, gap=50)
    box("d1", xd[0], 544, wd, 100, "postprocess",
        ["polygonize, join to building", "footprint, rank_score for", "the leads queue"])
    box("d2", xd[1], 544, wd, 100, "density",
        ["per-building / cell / region", "MWp: _det / _exp / _cal,", "≥ 400 m² only"])
    box("d3", xd[2], 544, wd, 100, "sub-400 m² capacity",
        ["domain-restricted roofclf,", "priced by score, building-", "density-matched cells"])

    # Lane E - plausibility gate
    lane_label("Plausibility gate", 664)
    ew, ex = 460.0, (ARCH_W - 460.0) / 2
    box("e1", ex, 670, ew, 62, "check-density",
        ["ground:rooftop capacity ratio + single-cell concentration checks"], stroke=t.s2)

    # Lane F - outputs
    lane_label("Outputs", 780)
    xf, wf = _row_x(4, gap=20)
    box("f1", xf[0], 786, wf, 94, "MapRoulette leads",
        ["→ OpenStreetMap,", "a human verifies every", "candidate"], stroke=t.s1)
    box("f2", xf[1], 786, wf, 94, "Capacity atlas / dashboard",
        ["MWp per building, cell", "and region, ≥ 400 m²"], stroke=t.s3)
    box("f3", xf[2], 786, wf, 94, "PyPSA-Earth grid CSV",
        ["0.1° cell capacity for", "power-system modelling"], stroke=t.s3)
    box("f4", xf[3], 786, wf, 94, "Evidence atlas",
        ["Best estimate, sub-400 m²", "plus ≥ 400 m²"], stroke=t.s2)

    note("Building footprints also feed roofclf and the sub-400 m² capacity step directly (arrows omitted for clarity).", 936)
    note("Solid grey = the main trunk. Blue = load-bearing instruments. Orange = glint, corroborates only. Aqua = auxiliary instruments not (yet) in the headline number.", 954)

    # ---- arrows -------------------------------------------------------------------

    arrow("a1", "b1", t.ink_dim)
    arrow("a2", "b1", t.ink_dim)
    arrow("b1", "b2", t.ink_dim, from_side="right", to_side="left")
    arrow("b2", "c1", t.ink_dim)
    arrow("c1", "d1", t.s1)
    arrow("c1", "d2", t.s1)
    arrow("c2", "d2", t.s3, dashed=True)
    arrow("c3", "d1", t.s2)
    arrow("c5", "d3", t.s1)
    arrow("d1", "f1", t.ink_dim)
    arrow("d2", "e1", t.ink_dim)
    arrow("e1", "f2", t.ink_dim)
    arrow("f2", "f3", t.ink_dim, from_side="right", to_side="left")
    arrow("f2", "f4", t.ink_dim, from_side="bottom", to_side="bottom", route="under",
          label="+ existing ≥ 400 m² total")
    arrow("d3", "f4", t.s2)
    arrow("f1", "a2", t.s2, dashed=True, from_side="left", to_side="bottom", route="loop-left",
          label="verified leads become new training labels")

    markers = _svg_markers(t)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{ARCH_W}" height="988" '
        f'viewBox="0 0 {ARCH_W} 988" font-family="DejaVu Sans, system-ui, sans-serif">'
        f'<defs>{"".join(markers)}</defs>'
        f'<rect width="{ARCH_W}" height="988" rx="10" fill="{t.surface}"/>'
        f'{"".join(parts)}</svg>'
    )


def write_architecture_diagram():
    OUT.mkdir(parents=True, exist_ok=True)
    for t in THEMES:
        svg = build_architecture_svg(t)
        suffix = ".svg" if t.name == "light" else ".dark.svg"
        path = OUT / f"architecture{suffix}"
        path.write_text(svg)
        print(f"  wrote {path.relative_to(ROOT)}")


# ---------------------------------------------------- generated roofclf flow chart
#
# The architecture diagram shows roofclf as one box among four instruments, which is the
# right altitude there and useless for someone trying to follow what roofclf actually
# does. This one zooms into that single box: quadrat labels in at the top, two atlas
# numbers out at the bottom, one lane per stage of docs/methods/roofclf.md.
#
# Figures on this site read their numbers from files wherever a file exists, but data/ is
# gitignored and the docs CI has none of it, so the counts below are transcribed from the
# run that produced the published atlas and named here with their source file. Refresh
# them together with the prose on the roofclf page after a refit.
ROOFCLF_W = 1200
ROOFCLF_H = 1064
# Transcribed by hand from `data/roofclf/summary.json` and
# `data/roofclf_national_with_sppi/<aoi>/density/*_summary.json`, because `data/` is
# gitignored and the docs CI cannot read either. That makes these the one place in this
# script that CAN drift from the pipeline, and they have: they sat two revisions behind
# their own alt text until 2026-08-15. Re-transcribe them in the same commit as any
# pipeline run that moves the atlas, and check the numbers in `docs/methods/roofclf.md`'s
# image alt text against them.
# data/roofclf/summary.json (41-area refit without bf_confidence, 2026-11-07)
ROOFCLF_STATS = {
    "n_quadrats": 41,
    "auc": 0.846,
    "auc_within_size": 0.815,
    "threshold": 0.2470,
    "precision": 0.50,
    "recall": 0.64,
}
# data/roofclf_national_with_sppi/pakistan/density/*_summary.json (probability-weighted,
# coverage ratio on the 19 pinned areas, 2026-11-07; roofs under 50 m2 unpriced, 2026-12-03)
ROOFCLF_CAPACITY = {
    "n_domain_cells": 2957,
    "n_national_cells": 4470,
    "floor_m2": 50,
    "best_sub400": 22346,
    "best_ge400_roof": 7258,
}


def build_roofclf_svg(t: Theme) -> str:
    boxes: dict[str, tuple[float, float, float, float]] = {}
    parts: list[str] = []
    s = ROOFCLF_STATS
    cap = ROOFCLF_CAPACITY

    def box(key, x, y, w, h, title, lines, stroke=None):
        _svg_box(parts, boxes, t, key, x, y, w, h, title, lines, stroke)

    def arrow(k1, k2, color, *, from_side="bottom", to_side="top"):
        """Lane-to-lane connector. A vertical hop turns 12 px below the source box rather
        than halfway down the gap, because halfway is exactly where the next lane's label
        and the previous lane's footnote sit -- routing high keeps the gap's text band
        clear."""
        sx, sy = _svg_anchor(boxes, k1, from_side)
        tx, ty = _svg_anchor(boxes, k2, to_side)
        if from_side in ("left", "right") and abs(sy - ty) < 1:
            path = f"M{sx:.0f},{sy:.0f} H{tx:.0f}"
        else:
            turn = sy + 12
            path = f"M{sx:.0f},{sy:.0f} V{turn:.0f} H{tx:.0f} V{ty:.0f}"
        parts.append(f'<path d="{path}" stroke="{color}" stroke-width="1.7" fill="none" '
                     f'marker-end="url(#ah-{color.lstrip("#")}-{t.name})"/>')

    # Lane labels and footnotes are collected separately and emitted last, each on its own
    # surface-coloured plate. This flow has six lanes stacked in one column, so a connector
    # dropping from lane N to lane N+1 necessarily crosses the text in the gap between them;
    # painting that text over the lines is what keeps it readable.
    overlay: list[str] = []

    def _plate(text, x, y, size, above, below):
        w = len(text) * size * 0.54
        overlay.append(f'<rect x="{x - 4:.0f}" y="{y - above:.0f}" width="{w:.0f}" '
                       f'height="{above + below:.0f}" fill="{t.surface}"/>')

    def lane_label(text, y):
        _plate(text, ARCH_MARGIN, y, 11.3, 11, 4)
        overlay.append(f'<text x="{ARCH_MARGIN}" y="{y:.0f}" font-size="11.3" '
                       f'font-weight="600" fill="{t.ink_dim}">{_esc(text)}</text>')

    def note(text, y):
        _plate(text, ARCH_MARGIN, y, 9.6, 9, 4)
        overlay.append(f'<text x="{ARCH_MARGIN}" y="{y:.0f}" font-size="9.6" font-style="italic" '
                       f'fill="{t.ink_dim}">{_esc(text)}</text>')

    title = "roofclf: from a hand-mapped square kilometre to a national capacity number"
    subtitle = ("One question per building: does this roof carry PV. Asked exactly where the "
                "segmentation model cannot outline anything.")
    parts.append(f'<text x="{ARCH_MARGIN}" y="38" font-size="17.5" font-weight="600" '
                 f'fill="{t.ink}">{_esc(title)}</text>')
    parts.append(f'<text x="{ARCH_MARGIN}" y="60" font-size="12" fill="{t.ink_dim}">'
                 f'{_esc(subtitle)}</text>')

    # Lane A - inputs
    lane_label("1. Inputs, per calibration quadrat", 92)
    xa, wa = _row_x(3, gap=50)
    box("a1", xa[0], 100, wa, 86, "Calibration quadrat",
        ["a boundary a mapper declared", "Rule-1 complete: every visible", "panel inside it is mapped"])
    box("a2", xa[1], 100, wa, 86, "VIDA building footprints",
        ["every roof inside the boundary,", "including the sub-pixel ones", "OSM has never mapped"])
    box("a3", xa[2], 100, wa, 86, "Sentinel-2 composite",
        ["the same 10-band dry-season", "median the segmentation model", "reads. No new imagery"])

    # Lane B - the table
    lane_label("2. One row per building (roofclf.building_table)", 232)
    xb, wb = _row_x(2, gap=80)
    box("b1", xb[0], 240, wb, 92, "Label: has_pv",
        ["mapped PV covering 5% or more of", "the footprint is a positive; every", "other roof is a TRUE negative"])
    box("b2", xb[1], 240, wb, 92, "Features",
        ["log roof area, plus the 10 band", "means over the polygon and NDVI,", "NDBI, brightness and two ratios"])
    note("A no-PV building only counts as a negative because the quadrat is exhaustively "
         "mapped. Ordinary OpenStreetMap cannot supply that below 400 m2.", 362)

    # Lane C - fit and measure
    lane_label("3. Fit and measure honestly (earthpv roof-classifier)", 394)
    xc, wc = _row_x(3, gap=30)
    box("c1", xc[0], 402, wc, 104, "L2 logistic regression",
        ["scipy L-BFGS on standardised", "features. Linear on purpose: the", "output is summed, not thresholded"], stroke=t.s1)
    box("c2", xc[1], 402, wc, 104, "Leave one quadrat out",
        [f"{s['n_quadrats']} folds, each scored by a model", f"that never saw it: {s['auc']:.3f} AUC,",
         f"{s['auc_within_size']:.3f} within roof-size band"], stroke=t.s1)
    box("c3", xc[2], 402, wc, 104, "Deployment threshold",
        [f"p >= {s['threshold']:.4f}: precision {s['precision']:.2f}", f"at recall {s['recall']:.2f}. Sets the",
         "leads; Best sums scores"], stroke=t.s1)
    note("Folds are spatial by construction. A random split would put neighbouring roofs in "
         "train and test and report skill the model does not have.", 540)

    # Lane D - national scoring
    lane_label("4. Score the country (earthpv roofclf-score-national)", 572)
    dw, dx = ROOFCLF_W - 2 * ARCH_MARGIN, ARCH_MARGIN
    box("d1", dx, 580, dw, 88, "Every VIDA building, one 0.1 degree cell at a time",
        ["75.7M buildings get a p_roofclf from the same composites the segmentation model reads.",
         "Composite fill pixels are masked out, and overlapping tiles are deduped onto one canonical cell,",
         "because both once turned into millions of false positives along cell edges."], stroke=t.s1)

    # Lane E - probability to capacity
    lane_label("5. Probability to capacity (earthpv sub400-capacity, ge400-roof-capacity)", 706)
    xe, we = _row_x(3, gap=30)
    box("e1", xe[0], 714, we, 108, "Restrict to a known domain",
        ["keep only cells whose building", "density falls in the quadrats'",
         f"own range: {cap['n_domain_cells']:,} of {cap['n_national_cells']:,} cells"], stroke=t.s3)
    box("e2", xe[1], 714, we, 108, "Remove what is already counted",
        ["drop any building within 30 m", "of an existing detection or a mapped",
         f"OSM installation, and roofs < {cap['floor_m2']} m2"], stroke=t.s3)
    box("e3", xe[2], 714, we, 108, "Roof area to MWp",
        ["each roof weighted by its score,", "a coverage ratio per size bin and", "density band, the module constant"], stroke=t.s3)
    note("Every roof counts in proportion to its score, not only those above the threshold: "
         "held out by quadrat, that cut the median PV-area error from 0.39 to 0.09.", 856)

    # Lane F - into the atlas
    lane_label("6. Into the evidence atlas", 886)
    xf, wf = _row_x(1, gap=60)
    box("f1", xf[0], 894, wf, 94, "Best estimate",
        [f"roofclf alone in domain {cap['best_sub400']:,} MWp, plus {cap['best_ge400_roof']:,} MWp of "
         ">= 400 m2 roofs, both priced by score,",
         "and each cell floored at the capacity hand-mapped in OpenStreetMap"], stroke=t.s1)

    note("roofclf also REPLACES the segmentation model's own rooftop estimate for buildings "
         "at or above 400 m2 inside the same domain, where it measures better.", 1020)
    # Colour names have to hold in both themes, so the legend says warm / teal
    # rather than orange / aqua: the same slots render amber and aqua against the dark
    # surface.
    note("Warm outline = the roofclf trunk. Teal = the calibration steps that decide where "
         "roofclf is allowed to speak at all.", 1038)

    for a, b in (("a1", "b1"), ("a2", "b1"), ("a2", "b2"), ("a3", "b2")):
        arrow(a, b, t.ink_dim)
    arrow("b1", "c1", t.ink_dim)
    arrow("b2", "c1", t.ink_dim)
    arrow("c1", "c2", t.s1, from_side="right", to_side="left")
    arrow("c2", "c3", t.s1, from_side="right", to_side="left")
    arrow("c3", "d1", t.s1)
    arrow("d1", "e1", t.s3)
    arrow("e1", "e2", t.s3, from_side="right", to_side="left")
    arrow("e2", "e3", t.s3, from_side="right", to_side="left")
    arrow("e3", "f1", t.s1)

    markers = _svg_markers(t)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{ROOFCLF_W}" height="{ROOFCLF_H}" '
        f'viewBox="0 0 {ROOFCLF_W} {ROOFCLF_H}" font-family="DejaVu Sans, system-ui, sans-serif">'
        f'<defs>{"".join(markers)}</defs>'
        f'<rect width="{ROOFCLF_W}" height="{ROOFCLF_H}" rx="10" fill="{t.surface}"/>'
        f'{"".join(parts)}{"".join(overlay)}</svg>'
    )


def write_roofclf_diagram():
    OUT.mkdir(parents=True, exist_ok=True)
    for t in THEMES:
        svg = build_roofclf_svg(t)
        suffix = ".svg" if t.name == "light" else ".dark.svg"
        path = OUT / f"roofclf_flow{suffix}"
        path.write_text(svg)
        print(f"  wrote {path.relative_to(ROOT)}")


# ---------------------------------------------- generated evidence-atlas workflow diagram
#
# The architecture diagram above maps the whole system at once, auxiliary instruments
# included; this one is the companion the README and the Overview page embed. It shows
# only the main workflow -- the two detectors that feed the published evidence atlas,
# the ground truth both are measured against, and how their numbers are de-duplicated
# and floored into one headline figure. Path colours follow COMPOSITION_SLOT (blue =
# segmentation, orange = roofclf, teal = hand-mapped OSM) so this diagram and the atlas
# composition chart never disagree on what a source looks like.

EVW_W = 1150
EVW_H = 890
# Transcribed from the 2026-08-20 Box 18 refit's published atlas (`data/` and `results/`
# are gitignored, so the docs CI can read neither) -- same caveat as ROOFCLF_STATS
# above: re-transcribe these in the same commit as any pipeline run that moves the
# atlas, together with the alt text in README.md and docs/overview.md.
def _evw_headline():
    """Best estimate and its 90% range, read from the PUBLISHED atlas rather than typed
    here. Hardcoding them meant this diagram kept drawing 18,827 MWp after the 2026-09-21
    rescoring moved the headline to 24,330 -- a figure generated from a stale constant is
    exactly what the "every figure is generated from a tracked source" rule exists to
    prevent. Falls back to the last published values if the atlas is not on disk, so a
    docs-only checkout still builds."""
    path = source("docs/assets/interactive/pakistan_evidence_atlas.html")
    if path is None:
        return 24438, 20894, 33666
    m = re.search(r'<script id="pv" type="application/json">(.*?)</script>',
                  path.read_text(), flags=re.S)
    if not m:
        raise SystemExit("could not locate the atlas pv-data block")
    t = json.loads(m.group(1))["totals"]
    lo, hi = t["mwp_best_ci"]
    return round(t["mwp_best"]), round(lo), round(hi)


_EVW_BEST, _EVW_LO, _EVW_HI = _evw_headline()
EVW_STATS = {
    "n_quadrats": 30,
    "pct_domain_cells": 66,       # 2,957 of 4,463 national cells
    "pct_domain_buildings": 95,   # 94.7% of national buildings
    "mwp_best": _EVW_BEST,
    "ci_lo": _EVW_LO,
    "ci_hi": _EVW_HI,
}


def build_evidence_workflow_svg(t: Theme) -> str:
    boxes: dict[str, tuple[float, float, float, float]] = {}
    parts: list[str] = []
    s = EVW_STATS

    def box(key, x, y, w, h, title, lines, stroke=None):
        _svg_box(parts, boxes, t, key, x, y, w, h, title, lines, stroke)

    def arrow(k1, k2, color, *, from_side="bottom", to_side="top", label=None):
        sx, sy = _svg_anchor(boxes, k1, from_side)
        tx, ty = _svg_anchor(boxes, k2, to_side)
        if abs(sy - ty) < 1:  # horizontal hop between neighbours in one lane
            path = f"M{sx:.0f},{sy:.0f} H{tx:.0f}"
        else:
            path = _elbow(sx, sy, tx, ty)
        marker_id = f"ah-{color.lstrip('#')}-{t.name}"
        parts.append(f'<path d="{path}" stroke="{color}" stroke-width="1.7" fill="none" '
                     f'marker-end="url(#{marker_id})"/>')
        if label:
            mx, my = (sx + tx) / 2, (sy + ty) / 2 - 6
            parts.append(f'<text x="{mx:.0f}" y="{my:.0f}" font-size="9.2" fill="{color}" '
                         f'text-anchor="middle">{_esc(label)}</text>')

    def lane_label(text, y):
        parts.append(f'<text x="{ARCH_MARGIN}" y="{y:.0f}" font-size="11.3" '
                     f'font-weight="600" fill="{t.ink_dim}">{_esc(text)}</text>')

    def note(text, y):
        parts.append(f'<text x="{ARCH_MARGIN}" y="{y:.0f}" font-size="9.6" '
                     f'font-style="italic" fill="{t.ink_dim}">{_esc(text)}</text>')

    title = "How the evidence atlas is built"
    subtitle = ("Two detectors, split by placement and calibration coverage rather than by "
                "size alone, measured against hand-mapped ground truth and combined into one "
                "defensible figure.")
    parts.append(f'<text x="{ARCH_MARGIN}" y="38" font-size="17.5" font-weight="600" '
                 f'fill="{t.ink}">{_esc(title)}</text>')
    parts.append(f'<text x="{ARCH_MARGIN}" y="60" font-size="12" fill="{t.ink_dim}">'
                 f'{_esc(subtitle)}</text>')

    # Lane A - inputs
    lane_label("What goes in - all of it free and global", 84)
    xa, wa = _row_x(3, gap=40, width=EVW_W - 2 * ARCH_MARGIN)
    box("a1", xa[0], 90, wa, 88, "Sentinel-2 imagery",
        ["10 m dry-season composites,", "refreshed every five days;", "both detectors read it"])
    box("a2", xa[1], 90, wa, 88, "OpenStreetMap solar",
        ["hand-mapped installations:", "training labels, and counted", "directly in the atlas"],
        stroke=t.s3)
    box("a3", xa[2], 90, wa, 88, "Building footprints",
        ["VIDA (Google + Microsoft):", "every roof, including small", "unmapped ones"])

    # Lane B - the two detectors
    lane_label("Two detectors", 232)
    xb, wb = _row_x(2, gap=90, width=EVW_W - 2 * ARCH_MARGIN)
    box("b1", xb[0], 238, wb, 88, "Segmentation (TerraMind fine-tune)",
        ["outlines individual arrays ≥ 400 m² directly in the pixels;",
         "the only instrument for ground-mount PV at any size,",
         "and the source of every human-checkable mapping lead"], stroke=t.s2)
    box("b2", xb[1], 238, wb, 88, "roofclf (per-building classifier)",
        ["asks \"does this roof carry PV?\" for every building;",
         "the only instrument below 400 m², and the better",
         "rooftop one wherever it has been calibrated"], stroke=t.s1)

    # Lane C - calibration against ground truth. Keep this label short: the arrows out
    # of lane B drop through the label band, and a long label collides with them.
    lane_label("Calibration", 380)
    xc, wc = _row_x(3, gap=40, width=EVW_W - 2 * ARCH_MARGIN)
    box("c1", xc[0], 386, wc, 88, "Precision + recall calibration",
        ["each detection weighted by", "measured P(real | size, glint,",
         "placement), then recall-corrected"], stroke=t.s2)
    box("c0", xc[1], 386, wc, 88, f"Ground truth: {s['n_quadrats']} quadrats",
        ["hand-mapped boxes with every", "visible panel traced; the",
         "measuring stick for both sides"])
    box("c2", xc[2], 386, wc, 88, "Coverage ratio + area recall",
        ["fit per building size and density", "stratum; trusted only where cell density",
         f"matches: {s['pct_domain_cells']}% of cells, {s['pct_domain_buildings']}% of buildings"],
        stroke=t.s1)

    # Lane D - combine
    lane_label("Combined, never double-counted", 528)
    dw = 640.0
    box("d1", (EVW_W - dw) / 2, 534, dw, 122, "One best instrument per component",
        ["ground-mount at any size: segmentation",
         "rooftop ≥ 400 m²: roofclf inside its calibrated cells, segmentation elsewhere",
         "rooftop < 400 m²: roofclf, inside its calibrated cells",
         "OSM-mapped installations a detection missed fill in its estimate of misses",
         "each cell floored at the capacity hand-mapped in OSM"])

    # Lane E - output
    lane_label("Published output", 710)
    ew = 500.0
    box("e1", (EVW_W - ew) / 2, 716, ew, 64, "Evidence atlas",
        [f"Best estimate {s['mwp_best']:,} MWp, 90% range {s['ci_lo']:,} - {s['ci_hi']:,},",
         "per 0.1° cell and province, with the size split made explicit"], stroke=t.s3)

    note("Hand-mapped OSM also flows into the combine step directly, as its own component "
         "and as part of the per-cell floor (long arrow omitted for clarity).", 816)
    note("Blue = segmentation path, orange = roofclf path, teal = hand-mapped OpenStreetMap "
         "- the same colours the atlas composition chart uses for these sources.", 834)
    note("The 90% range composes the measured calibration uncertainties above instead of "
         "hiding them; the headline is a modelled estimate, not a metered figure.", 852)

    arrow("a1", "b1", t.s2)
    arrow("a1", "b2", t.s1)
    arrow("a2", "b1", t.ink_dim, label="training labels")
    arrow("a3", "b2", t.ink_dim, label="one row per roof")
    arrow("b1", "c1", t.s2)
    arrow("b2", "c2", t.s1)
    arrow("c0", "c1", t.ink_dim, from_side="left", to_side="right")
    arrow("c0", "c2", t.ink_dim, from_side="right", to_side="left")
    arrow("c1", "d1", t.s2)
    arrow("c2", "d1", t.s1)
    arrow("d1", "e1", t.ink_dim)

    markers = _svg_markers(t)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{EVW_W}" height="{EVW_H}" '
        f'viewBox="0 0 {EVW_W} {EVW_H}" font-family="DejaVu Sans, system-ui, sans-serif">'
        f'<defs>{"".join(markers)}</defs>'
        f'<rect width="{EVW_W}" height="{EVW_H}" rx="10" fill="{t.surface}"/>'
        f'{"".join(parts)}</svg>'
    )


def write_evidence_workflow_diagram():
    OUT.mkdir(parents=True, exist_ok=True)
    for t in THEMES:
        svg = build_evidence_workflow_svg(t)
        suffix = ".svg" if t.name == "light" else ".dark.svg"
        path = OUT / f"evidence_workflow{suffix}"
        path.write_text(svg)
        print(f"  wrote {path.relative_to(ROOT)}")


# ------------------------------------------------------------- the mapping flywheel
#
# Six stations clockwise round an elliptical ring, OpenStreetMap at the hub. The teal
# spokes are what passes through the map (mapped panels in; the atlas counts them and the
# models learn from them), the violet dashes are what does not: a false alarm is no map
# object, so it reaches the next model through the hard negatives, training chips of
# look-alikes that hold no solar. The pale band marks the stations people do, and the dashed
# frame round the whole wheel is the LLM assistant. Detail lives in the page prose: the
# figure is drawn to stay legible at the docs column width (about 575 px), so it carries
# titles, not paragraphs. Angles run clockwise from east, as SVG's y axis points down.

FLY_W = 760
FLY_CX, FLY_CY = 380, 348
FLY_RX, FLY_RY = 285, 220  # the station ring
FLY_HUB = 92
FLY_LOGO = 80              # the OpenStreetMap logo inside the hub, px square
FLY_PILL = (222, 54)       # station card, width x height
FLY_FRAME_TOP = 78
FLY_NEG = (168, 50)        # the hard-negative card between the hub and station 1
FLY_NEG_DY = -142          # its centre, from the hub's
FLY_NEG_X = 114            # the false alarms' way up, between the hub and the cards

FLY_STATIONS = [
    # (angle, title, subtitle, done by people)
    (-90, "Detect from space", "Sentinel-2, open models", False),
    (-30, "Publish the atlas", "estimate, leads, areas", False),
    (30, "Check the leads", "judge them, then map", True),
    (90, "Map calibration areas", "every panel inside the line", True),
    (150, "Local datasets", "registers, statistics", True),
    (210, "Retrain the model", "recalibrate on new labels", False),
]
# Spokes through the hub, by station index: (station, direction).
FLY_SPOKES = [(2, "in"), (3, "in"), (5, "out"), (1, "out")]

# The logo exactly as Wikimedia Commons serves File:Openstreetmap_logo.svg (SHA-1
# 37bbac95921b47fa7d8148289412cdc28eebcaf2): Ken Vermette, CC BY-SA 3.0, a trademark of the
# OpenStreetMap Foundation. The figure credits it under the wheel.
OSM_LOGO = ROOT / "scripts" / "figure_assets" / "openstreetmap_logo.svg"


def _osm_logo(x: float, y: float, size: float) -> str:
    """The OpenStreetMap logo as a nested <svg> at (x, y), its ids prefixed so they cannot
    clash with the figure's own."""
    src = OSM_LOGO.read_text()
    body = src[src.index(">", src.index("<svg")) + 1:src.rindex("</svg>")]
    body = re.sub(r'\bid="([^"]+)"', r'id="osm-\1"', body)
    body = re.sub(r'(url\(#|href="#)', r"\1osm-", body)
    body = re.sub(r"\n\s*", "", body)
    return (f'<svg x="{x:.1f}" y="{y:.1f}" width="{size}" height="{size}" '
            f'viewBox="0 0 256 256" xmlns:xlink="http://www.w3.org/1999/xlink">{body}</svg>')


def _negatives_path(t: Theme, cx, cy, *, start_x, start_y, channel, neg, neg_dy, end_x,
                    end_dy, width=2.2) -> list[str]:
    """The violet loop inside the wheel: from station 3's left edge up between hub and cards
    to the hard-negative card, and from there to station 6."""
    nw, nh = neg
    x, y, r = cx + channel, cy + neg_dy, 12
    stroke = (f'fill="none" stroke="{t.s4}" stroke-width="{width}" stroke-dasharray="6 4" '
              f'marker-end="url(#ah-{t.s4.lstrip("#")}-{t.name})"')
    return [
        f'<path d="M{start_x - 2:.1f},{start_y:.1f} H{x + r:.1f} '
        f'Q{x:.1f},{start_y:.1f} {x:.1f},{start_y - r:.1f} V{y + r:.1f} '
        f'Q{x:.1f},{y:.1f} {x - r:.1f},{y:.1f} H{cx + nw / 2 + 4:.1f}" {stroke}/>',
        f'<path d="M{cx - nw / 2 - 2:.1f},{cy + end_dy:.1f} H{end_x + 4:.1f}" {stroke}/>',
        f'<rect x="{cx - nw / 2:.1f}" y="{y - nh / 2:.1f}" width="{nw}" height="{nh}" rx="9" '
        f'fill="{t.card}" stroke="{t.s4}" stroke-width="1.8"/>',
    ]


def build_flywheel_svg(t: Theme) -> str:
    cx, cy = FLY_CX, FLY_CY
    pw, ph = FLY_PILL
    parts: list[str] = []

    def at(deg):
        a = np.radians(deg)
        return cx + FLY_RX * np.cos(a), cy + FLY_RY * np.sin(a)

    def in_pill(x, y, margin):
        return any(abs(x - px) <= pw / 2 + margin and abs(y - py) <= ph / 2 + margin
                   for px, py in (at(s[0]) for s in FLY_STATIONS))

    def ring_arc(d0, d1):
        """The ring between two angles, trimmed to where it leaves both cards."""
        ts = np.linspace(d0, d1, 400)
        free = [d for d in ts if not in_pill(*at(d), margin=7)]
        a0, a1 = free[0], free[-1]
        (x0, y0), (x1, y1) = at(a0), at(a1)
        return f"M{x0:.1f},{y0:.1f} A{FLY_RX},{FLY_RY} 0 0 1 {x1:.1f},{y1:.1f}"

    def text(x, y, s, size=12, fill=None, weight=None, anchor="start"):
        w = f' font-weight="{weight}"' if weight else ""
        parts.append(f'<text x="{x:.0f}" y="{y:.0f}" font-size="{size}" '
                     f'fill="{fill or t.ink_dim}" text-anchor="{anchor}"{w}>{_esc(s)}</text>')

    def marker(color):
        return f"url(#ah-{color.lstrip('#')}-{t.name})"

    parts.append(f'<text x="24" y="36" font-size="18.5" font-weight="600" fill="{t.ink}">'
                 'The mapping flywheel</text>')
    text(24, 59, "Each turn leaves the map more complete and the models more local.", size=13)

    # The assistant's frame round the whole wheel, labelled on its top edge.
    frame_bottom = cy + FLY_RY + ph / 2 + 92
    parts.append(f'<rect x="12" y="{FLY_FRAME_TOP}" width="{FLY_W - 24}" '
                 f'height="{frame_bottom - FLY_FRAME_TOP:.0f}" rx="12" fill="none" '
                 f'stroke="{t.ink_dim}" stroke-width="1.4" stroke-dasharray="6 5"/>')
    parts.append(f'<rect x="26" y="{FLY_FRAME_TOP - 10}" width="118" height="20" '
                 f'fill="{t.surface}"/>')
    text(34, FLY_FRAME_TOP + 5, "LLM assistant", size=12.5, fill=t.ink, weight="600")

    # The people band, under the stations it spans.
    people = [s[0] for s in FLY_STATIONS if s[3]]
    (x0, y0), (x1, y1) = at(people[0] - 16), at(people[-1] + 16)
    parts.append(f'<path d="M{x0:.1f},{y0:.1f} A{FLY_RX},{FLY_RY} 0 0 1 {x1:.1f},{y1:.1f}" '
                 f'fill="none" stroke="{t.s3}" stroke-opacity="0.16" stroke-width="78" '
                 f'stroke-linecap="round"/>')

    n = len(FLY_STATIONS)
    for i in range(n):
        d0 = FLY_STATIONS[i][0]
        d1 = FLY_STATIONS[(i + 1) % n][0]
        d1 += 360 if d1 < d0 else 0
        parts.append(f'<path d="{ring_arc(d0, d1)}" fill="none" stroke="{t.ink_dim}" '
                     f'stroke-width="2.2" marker-end="{marker(t.ink_dim)}"/>')

    for i, direction in FLY_SPOKES:
        px, py = at(FLY_STATIONS[i][0])
        dx, dy = px - cx, py - cy
        length = np.hypot(dx, dy)
        # where the centre-to-card line meets the card's edge
        hit = max(1 - (pw / 2) / abs(dx) if abs(dx) > 1e-6 else -1,
                  1 - (ph / 2) / abs(dy) if abs(dy) > 1e-6 else -1)
        near, far = (FLY_HUB + 7) / length, hit - 8 / length
        a, b = (far, near) if direction == "in" else (near, far)
        parts.append(f'<path d="M{cx + a * dx:.1f},{cy + a * dy:.1f} '
                     f'L{cx + b * dx:.1f},{cy + b * dy:.1f}" stroke="{t.s3}" '
                     f'stroke-width="2.2" marker-end="{marker(t.s3)}"/>')

    # False alarms: station 3 -> hard negatives -> station 6, past the map.
    px3, py3 = at(FLY_STATIONS[2][0])
    px6, _ = at(FLY_STATIONS[5][0])
    parts.extend(_negatives_path(t, cx, cy, start_x=px3 - pw / 2, start_y=py3,
                                 channel=FLY_NEG_X, neg=FLY_NEG, neg_dy=FLY_NEG_DY,
                                 end_x=px6 + pw / 2, end_dy=FLY_NEG_DY + 14))
    text(cx, cy + FLY_NEG_DY - 3, "Hard negatives", size=13.5, fill=t.ink, weight="600",
         anchor="middle")
    text(cx, cy + FLY_NEG_DY + 14, "look-alikes, no solar", size=11.5, anchor="middle")
    text(cx + FLY_NEG_X + 10, cy - 2, "false alarms", size=12, fill=t.ink, weight="600")
    text(cx + FLY_NEG_X + 10, cy + 14, "people found", size=11.5)

    parts.append(f'<circle cx="{cx}" cy="{cy}" r="{FLY_HUB}" fill="{t.card}" stroke="{t.s3}" '
                 f'stroke-width="2.2"/>')
    parts.append(_osm_logo(cx - FLY_LOGO / 2, cy - 64, FLY_LOGO))
    text(cx, cy + 36, "OpenStreetMap", size=14.5, fill=t.s3, weight="600", anchor="middle")
    text(cx, cy + 53, "every checked panel,", size=11, anchor="middle")
    text(cx, cy + 67, "openly licensed", size=11, anchor="middle")

    for i, (deg, title, sub, by_people) in enumerate(FLY_STATIONS, start=1):
        px, py = at(deg)
        stroke = t.s3 if by_people else t.rule
        parts.append(f'<rect x="{px - pw / 2:.1f}" y="{py - ph / 2:.1f}" width="{pw}" '
                     f'height="{ph}" rx="9" fill="{t.card}" stroke="{stroke}" '
                     f'stroke-width="1.4"/>')
        nx = px - pw / 2 + 22
        parts.append(f'<circle cx="{nx:.1f}" cy="{py:.1f}" r="13" fill="none" '
                     f'stroke="{t.ink}" stroke-width="1.4"/>')
        text(nx, py + 5, str(i), size=13, fill=t.ink, weight="600", anchor="middle")
        text(nx + 22, py - 3, title, size=13.5, fill=t.ink, weight="600")
        text(nx + 22, py + 15, sub, size=11.5)

    # What the assistant does and the line it does not cross, inside its own frame.
    cap_y = cy + FLY_RY + ph / 2 + 38
    text(cx, cap_y, "Runs the pipeline, finds and reads local data, prepares areas and "
         "review pages,", anchor="middle")
    text(cx, cap_y + 18, "answers mapping questions. It never edits OpenStreetMap or signs off "
         "a number: people do.", fill=t.ink, anchor="middle")

    # Legend: one key per encoding the wheel uses.
    ly = frame_bottom + 32
    for kx, kind, label in [(24, "spoke", "through OpenStreetMap: counted, and learned from"),
                            (430, "band", "stations people do")]:
        if kind == "spoke":
            parts.append(f'<path d="M{kx},{ly - 4} H{kx + 30}" stroke="{t.s3}" '
                         f'stroke-width="2.2" marker-end="{marker(t.s3)}"/>')
        else:
            parts.append(f'<rect x="{kx}" y="{ly - 14}" width="30" height="20" rx="10" '
                         f'fill="{t.s3}" fill-opacity="0.16"/>')
        text(kx + 40, ly + 1, label, size=12)
    ly += 26
    parts.append(f'<path d="M24,{ly - 4} H54" stroke="{t.s4}" stroke-width="2.2" '
                 f'stroke-dasharray="6 4" marker-end="{marker(t.s4)}"/>')
    text(64, ly + 1, "around the map: false alarms show which look-alikes the next model must "
         "learn to ignore", size=12)

    note_y = ly + 30
    text(24, note_y, "Only free, openly licensed imagery reaches the models. People read the "
         "high-resolution", size=11.5)
    text(24, note_y + 16, "layers, inside the editor, where their licences allow it.", size=11.5)
    text(24, note_y + 36, "OpenStreetMap logo: Ken Vermette, CC BY-SA 3.0; a trademark of the "
         "OpenStreetMap Foundation.", size=10.5)

    height = note_y + 36 + 18
    markers = _svg_markers(t, (t.s4,))
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{FLY_W}" height="{height:.0f}" '
        f'viewBox="0 0 {FLY_W} {height:.0f}" '
        f'font-family="DejaVu Sans, system-ui, sans-serif">'
        f'<defs>{"".join(markers)}</defs>'
        f'<rect width="{FLY_W}" height="{height:.0f}" rx="10" fill="{t.surface}"/>'
        f'{"".join(parts)}</svg>'
    )


def write_flywheel_diagram():
    OUT.mkdir(parents=True, exist_ok=True)
    for t in THEMES:
        suffix = ".svg" if t.name == "light" else ".dark.svg"
        path = OUT / f"osm_ai_flywheel{suffix}"
        path.write_text(build_flywheel_svg(t))
        print(f"  wrote {path.relative_to(ROOT)}")


# The same wheel for a LinkedIn post: portrait 4:5, the tallest image the feed shows uncropped,
# with fewer and larger words because most people meet it on a phone. 720 x 900 units, rendered
# at 1.5x to the 1080 x 1350 px LinkedIn recommends. Needs Firefox, so `docs-figures` does not
# redraw it: `python scripts/build_docs_figures.py --linkedin`.
LI_W, LI_H, LI_SCALE = 720, 900, 1.5
LI_CX, LI_CY = 360, 440
LI_RX, LI_RY = 282, 284
LI_HUB, LI_LOGO = 94, 84
LI_PILL = (200, 92)
LI_NEG, LI_NEG_DY, LI_NEG_X = (184, 64), -170, 120
LI_STATIONS = [  # (title lines, subtitle), in FLY_STATIONS' order
    (("Detect from", "space"), "free Sentinel-2 images"),
    (("Publish", "the atlas"), "capacity and leads"),
    (("Check", "the leads"), "solar or false alarm?"),
    (("Map calibration", "areas"), "every single panel"),
    (("Find local", "datasets"), "registers, statistics"),
    (("Retrain", "the model"), "on solar + look-alikes"),
]


def build_flywheel_linkedin_svg(t: Theme, negatives: bool = True) -> str:
    """The LinkedIn wheel; `negatives=False` leaves out the false alarms' loop."""
    cx, cy = LI_CX, LI_CY
    pw, ph = LI_PILL
    parts: list[str] = []
    centres = [(cx + LI_RX * np.cos(np.radians(s[0])), cy + LI_RY * np.sin(np.radians(s[0])))
               for s in FLY_STATIONS]

    def text(x, y, s, size=16, fill=None, weight=400, anchor="start", family=""):
        fam = f' font-family="{family}"' if family else ""
        parts.append(f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" font-weight="{weight}" '
                     f'fill="{fill or t.ink_dim}" text-anchor="{anchor}"{fam}>{_esc(s)}</text>')

    def marker(color):
        return f"url(#ah-{color.lstrip('#')}-{t.name})"

    def at(deg):
        a = np.radians(deg)
        return cx + LI_RX * np.cos(a), cy + LI_RY * np.sin(a)

    def free(x, y, margin=8):
        return not any(abs(x - px) <= pw / 2 + margin and abs(y - py) <= ph / 2 + margin
                       for px, py in centres)

    text(cx, 50, "The mapping flywheel", size=40, fill=t.ink, weight=600, anchor="middle",
         family="'Source Serif 4', serif")
    text(cx, 82, "People and AI map the world's solar. Each turn improves the map and the "
         "model.", size=19, anchor="middle")

    people = [s[0] for s in FLY_STATIONS if s[3]]
    (x0, y0), (x1, y1) = at(people[0] - 14), at(people[-1] + 14)
    parts.append(f'<path d="M{x0:.1f},{y0:.1f} A{LI_RX},{LI_RY} 0 0 1 {x1:.1f},{y1:.1f}" '
                 f'fill="none" stroke="{t.s3}" stroke-opacity="0.16" stroke-width="84" '
                 f'stroke-linecap="round"/>')
    for i in range(len(FLY_STATIONS)):
        d0, d1 = FLY_STATIONS[i][0], FLY_STATIONS[(i + 1) % len(FLY_STATIONS)][0]
        d1 += 360 if d1 < d0 else 0
        arc = [at(d) for d in np.linspace(d0, d1, 400) if free(*at(d))]
        (x0, y0), (x1, y1) = arc[0], arc[-1]
        parts.append(f'<path d="M{x0:.1f},{y0:.1f} A{LI_RX},{LI_RY} 0 0 1 {x1:.1f},{y1:.1f}" '
                     f'fill="none" stroke="{t.ink_dim}" stroke-width="3" '
                     f'marker-end="{marker(t.ink_dim)}"/>')
    for i, direction in FLY_SPOKES:
        dx, dy = centres[i][0] - cx, centres[i][1] - cy
        length = np.hypot(dx, dy)
        hit = max(1 - (pw / 2) / abs(dx) if abs(dx) > 1e-6 else -1,
                  1 - (ph / 2) / abs(dy) if abs(dy) > 1e-6 else -1)
        near, far = (LI_HUB + 6) / length, hit - 7 / length
        a, b = (far, near) if direction == "in" else (near, far)
        parts.append(f'<path d="M{cx + a * dx:.1f},{cy + a * dy:.1f} '
                     f'L{cx + b * dx:.1f},{cy + b * dy:.1f}" stroke="{t.s3}" stroke-width="3" '
                     f'marker-end="{marker(t.s3)}"/>')

    if negatives:
        parts.extend(_negatives_path(
            t, cx, cy, start_x=centres[2][0] - pw / 2, start_y=centres[2][1],
            channel=LI_NEG_X, neg=LI_NEG, neg_dy=LI_NEG_DY, end_x=centres[5][0] + pw / 2,
            end_dy=LI_NEG_DY + 12, width=3))
        text(cx, cy + LI_NEG_DY - 3, "Hard negatives", size=21, fill=t.ink, weight=600,
             anchor="middle")
        text(cx, cy + LI_NEG_DY + 19, "look-alikes, no solar", size=16, anchor="middle")
        text(cx + LI_NEG_X + 14, cy - 2, "false alarms", size=18, fill=t.ink, weight=600)
        text(cx + LI_NEG_X + 14, cy + 18, "people found", size=16)

    parts.append(f'<circle cx="{cx}" cy="{cy}" r="{LI_HUB}" fill="{t.card}" stroke="{t.s3}" '
                 f'stroke-width="3"/>')
    parts.append(_osm_logo(cx - LI_LOGO / 2, cy - 74, LI_LOGO))
    text(cx, cy + 32, "OpenStreetMap", size=20, fill=t.s3, weight=600, anchor="middle")
    text(cx, cy + 53, "every checked", size=16, anchor="middle")
    text(cx, cy + 71, "panel, open", size=16, anchor="middle")

    for i, ((px, py), (title, sub)) in enumerate(zip(centres, LI_STATIONS)):
        if i == 5 and not negatives:
            sub = "on the new mapping"
        stroke = t.s3 if FLY_STATIONS[i][3] else t.rule
        parts.append(f'<rect x="{px - pw / 2:.1f}" y="{py - ph / 2:.1f}" width="{pw}" '
                     f'height="{ph}" rx="12" fill="{t.card}" stroke="{stroke}" '
                     f'stroke-width="2"/>')
        nx, tx = px - pw / 2 + 25, px - pw / 2 + 48
        parts.append(f'<circle cx="{nx:.1f}" cy="{py - 18:.1f}" r="15" fill="none" '
                     f'stroke="{t.ink}" stroke-width="1.8"/>')
        text(nx, py - 12, str(i + 1), size=18, fill=t.ink, weight=600, anchor="middle")
        text(tx, py - 20, title[0], size=21, fill=t.ink, weight=600)
        text(tx, py + 3, title[1], size=21, fill=t.ink, weight=600)
        text(tx, py + 30, sub, size=15.5)

    ly = 806
    keys = [(24, "mapped solar: counted and learned from", t.s3, "")]
    if negatives:
        keys.append((376, "false alarms: learned to ignore", t.s4, ' stroke-dasharray="6 4"'))
    for kx, label, color, dash in keys:
        parts.append(f'<path d="M{kx},{ly - 5} h34" stroke="{color}" stroke-width="3"{dash} '
                     f'marker-end="{marker(color)}"/>')
        text(kx + 44, ly, label, size=16.5)
    # Without the loop its key's place goes to the people band.
    bx, by = (24, ly + 29) if negatives else (376, ly)
    parts.append(f'<rect x="{bx}" y="{by - 16}" width="34" height="20" rx="10" fill="{t.s3}" '
                 f'fill-opacity="0.22"/>')
    helper = "An AI assistant helps at every step, but never edits the map."
    if negatives:
        text(bx + 44, by, f"done by people. {helper}", size=16.5)
    else:
        text(bx + 44, by, "done by people", size=16.5)
        text(24, ly + 29, helper, size=16.5)
    text(24, 866, "EarthPV, by Open Energy Transition", size=16.5, fill=t.ink, weight=600)
    text(24, 885, "OpenStreetMap logo: Ken Vermette, CC BY-SA 3.0; a trademark of the "
         "OpenStreetMap Foundation.", size=12.5)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{LI_W}" height="{LI_H}" '
        f'viewBox="0 0 {LI_W} {LI_H}" font-family="&apos;Source Sans 3&apos;, sans-serif">'
        f'<defs>{"".join(_svg_markers(t, (t.s4,)))}</defs>'
        f'<rect width="{LI_W}" height="{LI_H}" fill="{t.surface}"/>{"".join(parts)}</svg>'
    )


def write_flywheel_linkedin():
    """Render the LinkedIn version to PNG in both themes, with and without the hard
    negatives (`_simple`), in the site's own faces."""
    firefox = shutil.which("firefox")
    if not firefox:
        sys.exit("firefox not found on PATH: the LinkedIn image needs it")
    faces = "".join(
        f"@font-face{{font-family:'{name}';font-weight:200 900;src:url(data:font/woff2;base64,"
        f"{base64.b64encode((ROOT / 'docs/assets/fonts' / file).read_bytes()).decode()})}}"
        for name, file in [("Source Sans 3", "source-sans-3-latin-wght-normal.woff2"),
                           ("Source Serif 4", "source-serif-4-latin-opsz-normal.woff2")])
    w, h = int(LI_W * LI_SCALE), int(LI_H * LI_SCALE)
    # The snap Firefox reads neither /tmp nor the external drive (see screenshot_pages.py).
    stage_root = Path.home() / "earthpv-screenshots"
    stage_root.mkdir(exist_ok=True)

    def render(job: tuple[Theme, bool]):
        t, negatives = job
        suffix = ".png" if t.name == "light" else ".dark.png"
        stem = "mapping_flywheel_linkedin" + ("" if negatives else "_simple")
        path = OUT / f"{stem}{suffix}"
        with tempfile.TemporaryDirectory(dir=stage_root) as tmp:
            page, shot = Path(tmp) / "page.html", Path(tmp) / "shot.png"
            page.write_text(
                f"<!doctype html><meta charset=utf-8><style>{faces}html,body{{margin:0;"
                f"overflow:hidden}}svg{{display:block;width:{w}px;height:{h}px}}</style>"
                + build_flywheel_linkedin_svg(t, negatives))
            (Path(tmp) / "profile").mkdir()
            subprocess.run([firefox, "--headless", "--no-remote", "--profile",
                            f"{tmp}/profile", "--screenshot", str(shot),
                            f"--window-size={w},{h}", page.as_uri()],
                           check=True, cwd=tmp, timeout=120, capture_output=True)
            shutil.copyfile(shot, path)
        print(f"  wrote {path.relative_to(ROOT)}")

    with ThreadPoolExecutor(2) as pool:
        list(pool.map(render, [(t, neg) for neg in (True, False) for t in THEMES]))


# ------------------------------------------------ the flywheel, stage by stage (Contribute)
#
# The same six stations as the wheel above, unrolled into a column so each can say who does
# it, what it hands on and which quality level it builds; station 3 opens into its two ways
# of checking a lead, the review page and the editor. OpenStreetMap is a spine on the right:
# teal spokes carry what people map into it and back out as counted capacity and as labels.
# The amber dashed path is the review page's shortcut, a verdict counted without mapping.
# The violet one is the false alarms' way to stage 6, where they become hard negatives.
# The return path on the left closes the loop. Medal colours are the site's --pv-tier-* tokens.

STG_W = 760
STG_LOOP_X = 32
STG_X, STG_CW = 52, 496           # stage cards
STG_SPINE_X, STG_SPINE_W = 612, 128
STG_GAP = 26                      # between cards
STG_SUB_H = 90                    # a sub-card inside station 3
TIER_COLOURS = {"bronze": ("#b5793e", "Bronze"), "silver": ("#8f9aa6", "Silver"),
                "gold": ("#c9a227", "Gold")}

# (number, title, actor, people?, detail lines, hands on, tiers)
STG_STAGES = [
    ("1", "Detect from space", "model", False,
     ["The country's own model reads dry-season Sentinel-2 imagery",
      "and outlines every array of about 400 m² and up; classifiers",
      "score the roofs and farm plots below that size. Solar glint",
      "across the scene archive confirms the larger installations."],
     "model outlines of every size", ["bronze", "gold"]),
    ("2", "Publish the atlas", "model", False,
     ["Verified and Best capacity per 0.1° cell with a 90% range,",
      "the leads people have judged solar, and calibration areas to",
      "map, with a star on the one to start with."],
     "the atlas and its downloads", ["bronze"]),
    ("3", "Check the leads", None, True, [],
     "a third of the large leads checked", ["silver"]),
    ("4", "Map calibration areas", "you, in iD or JOSM", True,
     ["Every visible panel inside a 1 to 3 km box, down to the",
      "smallest rooftop unit. A half-mapped area is left out."],
     "complete areas: the small-array fit", ["silver", "gold"]),
    ("5", "Find local datasets", "you, in a browser", True,
     ["A register, statistics office, net-metering list or study:",
      "what it counts, as of when, and under which licence."],
     "drawn beside the atlas; a full register calibrates it", ["gold"]),
    ("6", "Retrain and recalibrate", "model and maintainer", False,
     ["The model is fine-tuned again on the country's OpenStreetMap",
      "solar; complete areas refit the small-installation estimate,",
      "which people then check on cells drawn at random. Hard",
      "negatives, chips of look-alikes such as pools, mines or oil",
      "palm with no solar in them, teach it what to leave out."],
     "a more local model, back to stage 1", ["silver", "gold"]),
]
# Station 3's two ways in: (title, actor, detail lines, hands on).
STG_CHECKS = [
    ("Judge on a review page", "you, on your PC",
     ["One picture per outline of 1 ha and up, from the imagery the",
      "model saw: 1 solar, 2 not solar, 3 unsure, 4 bright roof."],
     "counted at the next rebuild"),
    ("Map in JOSM or iD", "you, in an editor",
     ["The confirmed leads, largest first: each one judged solar by",
      "a person. Trace from imagery, never from the lead."],
     "installations traced in OpenStreetMap"),
]


def build_flywheel_stages_svg(t: Theme) -> str:
    parts: list[str] = []

    def text(x, y, s, size=12, fill=None, weight=None, anchor="start", extra=""):
        w = f' font-weight="{weight}"' if weight else ""
        parts.append(f'<text x="{x:.0f}" y="{y:.0f}" font-size="{size}" '
                     f'fill="{fill or t.ink_dim}" text-anchor="{anchor}"{w}{extra}>'
                     f'{_esc(s)}</text>')

    def marker(color):
        return f"url(#ah-{color.lstrip('#')}-{t.name})"

    def chip(right, y, label, people):
        """An actor chip ending at `right`, centred on `y`: teal-tinted for people."""
        w = len(label) * 6.4 + 18
        fill = (f'fill="{t.s3}" fill-opacity="0.16" stroke="{t.s3}" stroke-opacity="0.5"'
                if people else f'fill="none" stroke="{t.rule}"')
        parts.append(f'<rect x="{right - w:.1f}" y="{y - 10:.1f}" width="{w:.1f}" height="20" '
                     f'rx="10" {fill} stroke-width="1"/>')
        text(right - w / 2, y + 4, label, size=11, fill=t.ink if people else t.ink_dim,
             anchor="middle")

    def medals(right, y, tiers):
        """The tiers a stage builds, right-aligned and centred on `y`."""
        x = right
        for tier in reversed(tiers):
            colour, name = TIER_COLOURS[tier]
            x -= len(name) * 6.3
            text(x, y + 4, name, size=11, fill=t.ink)
            x -= 11
            parts.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="6" fill="{colour}"/>')
            x -= 16

    def hands_on(x, y, s):
        text(x, y, "→ " + s, size=12, fill=t.ink, weight="600")

    def spoke(y, direction, label):
        """A teal spoke between the card column and the OpenStreetMap spine at `y`."""
        a, b = STG_X + STG_CW + 3, STG_SPINE_X - 4
        x0, x1 = (a, b) if direction == "in" else (b, a)
        parts.append(f'<path d="M{x0:.1f},{y:.1f} H{x1:.1f}" stroke="{t.s3}" '
                     f'stroke-width="2.2" marker-end="{marker(t.s3)}"/>')
        text((a + b) / 2, y - 7, label, size=10.5, fill=t.s3, anchor="middle", weight="600")

    parts.append(f'<text x="24" y="36" font-size="18.5" font-weight="600" fill="{t.ink}">'
                 'One turn of the mapping flywheel</text>')
    text(24, 59, "Who does each stage, what it hands on, and the quality level it builds.",
         size=13)

    # Lay the cards out first: (top, height) per stage, and station 3's sub-cards.
    y, boxes, subs = 84, [], []
    for n, _title, _actor, _people, lines, _out, _tiers in STG_STAGES:
        if n == "3":
            h = 40 + 2 * STG_SUB_H + 34 + 30
            subs = [y + 40, y + 40 + STG_SUB_H + 34]
        else:
            h = 42 + 17 * len(lines) + 30
        boxes.append((y, h))
        y += h + STG_GAP
    bottom = y - STG_GAP
    card_r = STG_X + STG_CW

    # OpenStreetMap, the spine every mapped panel passes through (stations 2 to 6).
    s_top, s_bot = boxes[1][0], boxes[5][0] + boxes[5][1]
    parts.append(f'<rect x="{STG_SPINE_X}" y="{s_top}" width="{STG_SPINE_W}" '
                 f'height="{s_bot - s_top}" rx="12" fill="{t.card}" stroke="{t.s3}" '
                 f'stroke-width="2.2"/>')
    sx = STG_SPINE_X + STG_SPINE_W / 2
    logo_y = boxes[2][0] + boxes[2][1] - 40
    parts.append(_osm_logo(sx - 32, logo_y, 64))
    text(sx, logo_y + 86, "OpenStreetMap", size=12.5, fill=t.s3, weight="600", anchor="middle")
    for k, line in enumerate(["every checked panel,", "openly licensed"]):
        text(sx, logo_y + 104 + 14 * k, line, size=10.5, anchor="middle")

    # The return path: stage 6 hands a more local model back to stage 1.
    (y1, h1), (y6, h6) = boxes[0], boxes[5]
    m1, m6 = y1 + h1 / 2, y6 + h6 / 2
    lx, r = STG_LOOP_X, 12
    parts.append(f'<path d="M{STG_X - 2},{m6:.1f} H{lx + r} Q{lx},{m6:.1f} {lx},{m6 - r:.1f} '
                 f'V{m1 + r:.1f} Q{lx},{m1:.1f} {lx + r},{m1:.1f} H{STG_X - 3}" fill="none" '
                 f'stroke="{t.ink_dim}" stroke-width="2.2" marker-end="{marker(t.ink_dim)}"/>')
    mid = (m1 + m6) / 2
    text(lx - 9, mid, "each turn starts from a more complete map and a more local model",
         size=11.5, anchor="middle", extra=f' transform="rotate(-90 {lx - 9} {mid:.0f})"')

    for i, ((n, title, actor, people, lines, out, tiers), (top, h)) in enumerate(
            zip(STG_STAGES, boxes)):
        stroke = t.s3 if people else t.rule
        parts.append(f'<rect x="{STG_X}" y="{top}" width="{STG_CW}" height="{h}" rx="10" '
                     f'fill="{t.card}" stroke="{stroke}" stroke-width="1.4"/>')
        nx, ty = STG_X + 24, top + 24
        parts.append(f'<circle cx="{nx}" cy="{ty}" r="13" fill="none" stroke="{t.ink}" '
                     f'stroke-width="1.4"/>')
        text(nx, ty + 5, n, size=13, fill=t.ink, weight="600", anchor="middle")
        text(nx + 24, ty + 5, title, size=14.5, fill=t.ink, weight="600")
        if actor:
            chip(card_r - 14, ty, actor, people)
        for k, line in enumerate(lines):
            text(nx + 24, top + 50 + 17 * k, line)
        hands_on(nx + 24, top + h - 14, out)
        medals(card_r - 14, top + h - 18, tiers)
        if i < len(STG_STAGES) - 1:
            ax = STG_X + 24
            parts.append(f'<path d="M{ax},{top + h + 2} V{top + h + STG_GAP - 3}" '
                         f'stroke="{t.ink_dim}" stroke-width="2.2" '
                         f'marker-end="{marker(t.ink_dim)}"/>')

    # Station 3's two ways of checking a lead, the first feeding the second.
    sub_x, sub_w = STG_X + 46, STG_CW - 60
    for (title, actor, lines, out), sy in zip(STG_CHECKS, subs):
        parts.append(f'<rect x="{sub_x}" y="{sy}" width="{sub_w}" height="{STG_SUB_H}" rx="8" '
                     f'fill="{t.surface}" stroke="{t.s3}" stroke-opacity="0.6" '
                     f'stroke-width="1.2"/>')
        text(sub_x + 14, sy + 23, title, size=13.5, fill=t.ink, weight="600")
        chip(sub_x + sub_w - 12, sy + 19, actor, True)
        for k, line in enumerate(lines):
            text(sub_x + 14, sy + 44 + 16 * k, line, size=11.5)
        hands_on(sub_x + 14, sy + STG_SUB_H - 11, out)
    ax = sub_x + 40
    parts.append(f'<path d="M{ax},{subs[0] + STG_SUB_H + 2} V{subs[1] - 3}" stroke="{t.ink}" '
                 f'stroke-width="2.2" marker-end="{marker(t.ink_dim)}"/>')
    text(ax + 12, subs[0] + STG_SUB_H + 22, "judged solar: into the confirmed-lead file, "
         "for mappers", size=11.5, fill=t.ink)

    # Spokes through OpenStreetMap, and the verdicts' shortcut into the atlas.
    spoke(boxes[1][0] + 30, "out", "counted")
    spoke(subs[1] + STG_SUB_H / 2, "in", "mapped")
    spoke(boxes[3][0] + boxes[3][1] / 2, "in", "mapped")
    spoke(boxes[5][0] + 30, "out", "labels")
    vy0, vy1 = subs[0] + STG_SUB_H / 2, boxes[1][0] + boxes[1][1] - 26
    vx = card_r + 18
    parts.append(f'<path d="M{sub_x + sub_w + 2},{vy0:.1f} H{vx} V{vy1:.1f} H{card_r + 3}" '
                 f'fill="none" stroke="{t.s1}" stroke-width="2.2" stroke-dasharray="6 4" '
                 f'marker-end="{marker(t.s1)}"/>')
    vm = (vy0 + vy1) / 2
    text(vx + 13, vm, "verdicts", size=10.5, fill=t.s1, weight="600", anchor="middle",
         extra=f' transform="rotate(90 {vx + 13} {vm:.0f})"')

    # False alarms: from the review page down to the retraining, past the map. The path hugs
    # the cards and enters stage 6 from above, clear of the spokes' labels.
    nx, ny0, ny1 = card_r + 7, vy0 + 24, boxes[5][0]
    parts.append(f'<path d="M{sub_x + sub_w + 2},{ny0:.1f} H{nx} V{ny1 - 14:.1f} H{card_r - 60} '
                 f'V{ny1 - 3}" fill="none" stroke="{t.s4}" stroke-width="2.2" '
                 f'stroke-dasharray="6 4" marker-end="{marker(t.s4)}"/>')
    nm = boxes[4][0] + boxes[4][1] / 2
    text(nx + 13, nm, "false alarms", size=10.5, fill=t.s4, weight="600", anchor="middle",
         extra=f' transform="rotate(90 {nx + 13} {nm:.0f})"')

    # Legend: one key per encoding.
    ly = bottom + 36
    parts.append(f'<rect x="24" y="{ly - 10}" width="34" height="20" rx="10" fill="none" '
                 f'stroke="{t.rule}"/>')
    text(68, ly + 4, "the pipeline does it", size=11.5)
    parts.append(f'<rect x="230" y="{ly - 10}" width="34" height="20" rx="10" fill="{t.s3}" '
                 f'fill-opacity="0.16" stroke="{t.s3}" stroke-opacity="0.5"/>')
    text(274, ly + 4, "people do it", size=11.5)
    for k, tier in enumerate(("bronze", "silver", "gold")):
        parts.append(f'<circle cx="{430 + 16 * k}" cy="{ly}" r="6" '
                     f'fill="{TIER_COLOURS[tier][0]}"/>')
    text(476, ly + 4, "the quality level a stage builds", size=11.5)
    ly2 = ly + 28
    parts.append(f'<path d="M24,{ly2} H54" stroke="{t.s3}" stroke-width="2.2" '
                 f'marker-end="{marker(t.s3)}"/>')
    text(68, ly2 + 4, "through OpenStreetMap: counted, and learned from", size=11.5)
    parts.append(f'<path d="M430,{ly2} H460" stroke="{t.s1}" stroke-width="2.2" '
                 f'stroke-dasharray="6 4" marker-end="{marker(t.s1)}"/>')
    text(476, ly2 + 4, "a verdict, counted without mapping", size=11.5)
    ly3 = ly2 + 28
    parts.append(f'<path d="M24,{ly3} H54" stroke="{t.s4}" stroke-width="2.2" '
                 f'stroke-dasharray="6 4" marker-end="{marker(t.s4)}"/>')
    text(68, ly3 + 4, "false alarms: they show which look-alikes become hard negatives",
         size=11.5)
    note_y = ly3 + 32
    text(24, note_y, "OpenStreetMap logo: Ken Vermette, CC BY-SA 3.0; a trademark of the "
         "OpenStreetMap Foundation.", size=10.5)

    height = note_y + 18
    markers = _svg_markers(t, (t.s4,))
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{STG_W}" height="{height:.0f}" '
        f'viewBox="0 0 {STG_W} {height:.0f}" '
        f'font-family="DejaVu Sans, system-ui, sans-serif">'
        f'<defs>{"".join(markers)}</defs>'
        f'<rect width="{STG_W}" height="{height:.0f}" rx="10" fill="{t.surface}"/>'
        f'{"".join(parts)}</svg>'
    )


def write_flywheel_stages_diagram():
    OUT.mkdir(parents=True, exist_ok=True)
    for t in THEMES:
        suffix = ".svg" if t.name == "light" else ".dark.svg"
        path = OUT / f"mapping_flywheel_stages{suffix}"
        path.write_text(build_flywheel_stages_svg(t))
        print(f"  wrote {path.relative_to(ROOT)}")


def write_svg_pair(template: str, stem: str):
    for t in THEMES:
        svg = template.format(surface=t.surface, ink=t.ink, dim=t.ink_dim, rule=t.rule,
                              card=t.card, s1=t.s1, s2=t.s2, s3=t.s3, sfx=t.name)
        suffix = ".svg" if t.name == "light" else ".dark.svg"
        path = OUT / f"{stem}{suffix}"
        OUT.mkdir(parents=True, exist_ok=True)
        path.write_text(svg)
        print(f"  wrote {path.relative_to(ROOT)}")


# ------------------------------------------------------------------- raster crop


GLINT_HERO_SRC = ROOT / "docs" / "glint_examples_HR" / "glint8.png"


def derive_glint_example():
    """Half-size, JPEG-compressed copy of the README/Overview glint hero.

    The gallery page keeps the full-resolution PNG (1.3 MB); the two landing-page
    embeds only need half the pixels and a fraction of the bytes, so they read this
    derived copy instead. The source is tracked, so CI can rebuild it too.
    """
    try:
        from PIL import Image
    except ImportError:
        print("  pillow not installed, skipping glint example derivation")
        return
    if not GLINT_HERO_SRC.exists():
        print(f"  {GLINT_HERO_SRC.relative_to(ROOT)} missing, skipping glint example")
        return
    OUT.mkdir(parents=True, exist_ok=True)
    im = Image.open(GLINT_HERO_SRC).convert("RGB")
    im = im.resize((im.width // 2, im.height // 2), Image.LANCZOS)
    dst = OUT / "glint_example.jpg"
    im.save(dst, quality=82, optimize=True)
    print(f"  wrote {dst.relative_to(ROOT)} ({im.width}x{im.height})")


def crop_hero_map():
    """Trim the whitespace margins off the scientific capacity map for embedding."""
    try:
        from PIL import Image, ImageChops
    except ImportError:
        print("  pillow not installed, skipping hero crop")
        return
    Image.MAX_IMAGE_PIXELS = None
    src = ROOT / "results/pakistan_pv_density_scientific.png"
    if not src.exists():
        print(f"  {src.relative_to(ROOT)} missing, skipping hero crop")
        return
    im = Image.open(src).convert("RGB")
    bg = Image.new("RGB", im.size, im.getpixel((0, 0)))
    bbox = ImageChops.difference(im, bg).getbbox()
    if bbox:
        pad = 24
        bbox = (max(0, bbox[0] - pad), max(0, bbox[1] - pad),
                min(im.width, bbox[2] + pad), min(im.height, bbox[3] + pad))
        im = im.crop(bbox)
    im.thumbnail((2200, 2200), Image.LANCZOS)
    dst = OUT / "pakistan_capacity_map.png"
    OUT.mkdir(parents=True, exist_ok=True)
    im.save(dst, optimize=True)
    print(f"  wrote {dst.relative_to(ROOT)} ({im.width}x{im.height})")


# Data-dependent rasters generated outside this script (they read gitignored `data/`, so CI
# cannot rebuild them) and tracked in `results/`. Copied in verbatim; regenerate with
# `python scripts/plot_calib_quadrat.py`.
STATIC_RASTERS = [
    ("results/coastal-Karachi.png", "coastal-Karachi.png"),
    # composite -> probability -> polygon walk-through, the building join, and the
    # quadrat map; regenerate with `python scripts/detection_domain_examples.py`.
    ("results/segmentation_examples.png", "segmentation_examples.png"),
    ("results/candidate_placement.png", "candidate_placement.png"),
    ("results/quadrat_map.png", "quadrat_map.png"),
]


def copy_static_rasters():
    import shutil

    OUT.mkdir(parents=True, exist_ok=True)
    for src_rel, name in STATIC_RASTERS:
        src = ROOT / src_rel
        if not src.exists():
            print(f"  {src_rel} missing, skipping")
            continue
        shutil.copyfile(src, OUT / name)
        print(f"  wrote {(OUT / name).relative_to(ROOT)}")


# Interactive pages the site embeds in an iframe. MkDocs only serves what lives
# under `docs/`, so the tracked originals in `results/` are copied in here.
#
# The evidence atlas is the exception (2026-08-06): it is this project's primary
# output, so its canonical copy lives directly at
# `docs/assets/interactive/pakistan_evidence_atlas.html` -- write there directly
# (`earthpv atlas --aoi <aoi> --out docs/assets/interactive/pakistan_evidence_atlas.html`)
# rather than through `results/` and this sync step. The other pages below still
# follow the `results/` + sync pattern; the same move is a reasonable follow-up for
# each but has not been done.
INTERACTIVE = [
    ("results/glint_validation_pakistan/pv_pose_country2000.html", "pakistan_pv_pose.html"),
    ("results/pakistan_pv_density/pakistan_pv_density_map.html", "pakistan_density_map.html"),
    ("results/pakistan_pv_growth_atlas.html", "pakistan_growth_atlas.html"),
    ("results/pakistan_atlas_composition.html", "pakistan_atlas_composition.html"),
    # Germany's evidence atlas is written by `earthpv atlas` into the density output
    # tree rather than to results/, so this row points at data/ instead. Both are
    # gitignored; the copy under docs/assets/interactive/ is what actually ships.
    ("data/predictions/germany/density/germany_pv_evidence_atlas.html",
     "germany_pv_evidence_atlas.html"),
    # France's two pages were previously copied by scripts/rebuild_france_atlases_v5.sh,
    # which meant `pixi run docs-figures` could not refresh them and a stale copy could
    # ship unnoticed. Owned by the sync step now, like every other interactive page.
    ("results/france_pv_evidence_atlas.html", "france_pv_evidence_atlas.html"),
    ("results/france_pv_comparison_atlas.html", "france_pv_comparison_atlas.html"),
    # Zambia: segmentation-only (no calibration quadrats yet), written by
    # scripts/run_zambia_pipeline.sh. Skipped with a notice until that run lands.
    ("results/zambia_pv_evidence_atlas.html", "zambia_pv_evidence_atlas.html"),
    # Nigeria: segmentation-only like Zambia, but on v5_combined_france rather than v4
    # -- the v4/v5 comparison in docs/results/nigeria.md is why.
    ("results/nigeria_pv_evidence_atlas.html", "nigeria_pv_evidence_atlas.html"),
    # Vietnam: segmentation-only, on its own LOCALIZED checkpoint v9_combined_vietnam (the
    # owner's ship rule picked it over v5 on the held-out Central Highlands), written by
    # scripts/run_country_compute.sh. docs/results/vietnam.md has the comparison.
    ("results/vietnam_pv_evidence_atlas.html", "vietnam_pv_evidence_atlas.html"),
    # India: segmentation-only, national, on v5_combined_france. Its localized v10 was
    # trained and lost the held-out Gujarat box under the same ship rule, so v5 ships.
    # Written by scripts/run_country_compute.sh; docs/results/india.md has the comparison.
    ("results/india_pv_evidence_atlas.html", "india_pv_evidence_atlas.html"),
    # Egypt: segmentation-only, national, on its own LOCALIZED checkpoint v12_combined_egypt
    # (it beat v5 on the held-out Cairo Governorate). Written by
    # scripts/run_country_compute.sh; docs/results/egypt.md has the comparison.
    ("results/egypt_pv_evidence_atlas.html", "egypt_pv_evidence_atlas.html"),
    # Yemen: segmentation-only, national, on its own LOCALIZED checkpoint v13_combined_yemen
    # (it tied v5 at zero on the held-out 'Amran Governorate; a tie goes to the localized
    # model). Written by scripts/run_country_compute.sh; docs/results/yemen.md explains.
    ("results/yemen_pv_evidence_atlas.html", "yemen_pv_evidence_atlas.html"),
    # South Africa: segmentation-only, national, on its own LOCALIZED checkpoint
    # v14_combined_south_africa (it beat v5 on the held-out Western Cape). Written by
    # scripts/run_country_compute.sh; docs/results/south-africa.md has the comparison.
    ("results/south_africa_pv_evidence_atlas.html", "south_africa_pv_evidence_atlas.html"),
    # Morocco: segmentation-only, north of 27 deg 40' N, on its own LOCALIZED checkpoint
    # v11_combined_morocco (it tied v5 near 1.0 on the held-out Draa-Tafilalet parks; a tie
    # goes to the localized model). Written by scripts/run_country_compute.sh;
    # docs/results/morocco.md explains.
    ("results/morocco_pv_evidence_atlas.html", "morocco_pv_evidence_atlas.html"),
    # Poland: segmentation-only, national, on its own LOCALIZED checkpoint v15_combined_poland
    # (it beat v5 on the held-out Lublin cells). docs/results/poland.md explains.
    ("results/poland_pv_evidence_atlas.html", "poland_pv_evidence_atlas.html"),
    # Namibia: segmentation-only, national, on its own LOCALIZED checkpoint
    # v17_combined_namibia (it beat v5 on the held-out Erongo cells). docs/results/namibia.md
    # explains.
    ("results/namibia_pv_evidence_atlas.html", "namibia_pv_evidence_atlas.html"),
    # Turkey: segmentation-only, national, on its own LOCALIZED checkpoint
    # v19_combined_turkiye (a tie with v5 on the held-out Gaziantep cells, shipped under the
    # tie rule). docs/results/turkiye.md explains.
    ("results/turkiye_pv_evidence_atlas.html", "turkiye_pv_evidence_atlas.html"),
    # Spain: segmentation-only, national, on its own LOCALIZED checkpoint v26_combined_spain
    # (it beat v5 on the held-out cells). docs/results/spain.md explains.
    ("results/spain_pv_evidence_atlas.html", "spain_pv_evidence_atlas.html"),
    # Belgium: segmentation-only, national, on its own LOCALIZED checkpoint v31_combined_belgium
    # (it beat v5 on the held-out cells). docs/results/belgium.md explains.
    ("results/belgium_pv_evidence_atlas.html", "belgium_pv_evidence_atlas.html"),
    # Portugal: segmentation-only, national with the Azores and Madeira, on its own LOCALIZED
    # checkpoint v30_combined_portugal (it beat v5 on the held-out cells).
    ("results/portugal_pv_evidence_atlas.html", "portugal_pv_evidence_atlas.html"),
    # Netherlands: segmentation-only, national, on the GENERAL checkpoint v5_combined_france at
    # threshold 0.98 (the localized v32 lost on the held-out province). docs/results/ explains.
    ("results/netherlands_pv_evidence_atlas.html", "netherlands_pv_evidence_atlas.html"),
    # Luxembourg: segmentation-only, national, on its own LOCALIZED checkpoint
    # v33_combined_luxembourg (a tie with v5 on the held-out Canton Mersch, shipped under the
    # tie rule). docs/results/luxembourg.md explains.
    ("results/luxembourg_pv_evidence_atlas.html", "luxembourg_pv_evidence_atlas.html"),
    # Italy: segmentation-only, national, on its own LOCALIZED checkpoint v34_combined_italy
    # (the average of epochs 21 and 29, which beat v5 on the held-out Nord-Ovest).
    # docs/results/italy.md explains.
    ("results/italy_pv_evidence_atlas.html", "italy_pv_evidence_atlas.html"),
    # Denmark: segmentation-only, national, on its own LOCALIZED checkpoint, since 2026-11-19
    # the ResNet-50 v37r_resnet50_denmark (it beat v5 and the TerraMind v37_combined_denmark
    # on the held-out Nordjylland; run in data/predictions_resnet_20261119).
    # docs/results/denmark.md explains.
    ("results/denmark_pv_evidence_atlas.html", "denmark_pv_evidence_atlas.html"),
    # Texas: a US state run as an AOI of its own (counties as regions), segmentation-only,
    # on its own LOCALIZED checkpoint, since 2026-11-20 the ResNet-50 v39r_resnet50_texas (it
    # beat v5 and the TerraMind v39_combined_texas on the held-out Bexar County; run in
    # data/predictions_resnet_20261119). docs/results/texas.md explains.
    ("results/texas_pv_evidence_atlas.html", "texas_pv_evidence_atlas.html"),
    # California: the second US state run as an AOI of its own (counties as regions),
    # segmentation-only, on its own LOCALIZED checkpoint v38_combined_california (an average
    # of epochs 32 and 40; beat v5 on the held-out Santa Clara County).
    # docs/results/california.md explains.
    ("results/california_pv_evidence_atlas.html", "california_pv_evidence_atlas.html"),
    # Mexico, Chile and Australia (2026-11-22), first iterations published before their
    # blob and large-installation reviews: segmentation-only, Mexico and Chile on their own
    # localized ResNet-50s (v40r, v44r), Australia on the general v28 (its localized v46r
    # lost on New South Wales). docs/results/<country>.md explains.
    ("results/mexico_pv_evidence_atlas.html", "mexico_pv_evidence_atlas.html"),
    ("results/chile_pv_evidence_atlas.html", "chile_pv_evidence_atlas.html"),
    ("results/australia_pv_evidence_atlas.html", "australia_pv_evidence_atlas.html"),
    # Indonesia (2026-11-25), a first iteration published before its reviews: segmentation
    # only, on the general v28 at 0.98 (its localized v48r lost on East Java).
    # docs/results/indonesia.md explains.
    ("results/indonesia_pv_evidence_atlas.html", "indonesia_pv_evidence_atlas.html"),
    # EuropePV wave 1 and the United Kingdom (2026-12-02), first iterations published before
    # their blob and large-installation reviews: segmentation-only, each on its own localized
    # ResNet-50 except Slovenia, Croatia and Switzerland, where the general v28 won the
    # held-out test. Switzerland followed the same day, once its atlas build no longer failed
    # on Basel-Stadt (scripts/official_capacity.py `switzerland_bfe`).
    # docs/results/<country>.md explains.
    ("results/austria_pv_evidence_atlas.html", "austria_pv_evidence_atlas.html"),
    ("results/croatia_pv_evidence_atlas.html", "croatia_pv_evidence_atlas.html"),
    ("results/czechia_pv_evidence_atlas.html", "czechia_pv_evidence_atlas.html"),
    ("results/greece_pv_evidence_atlas.html", "greece_pv_evidence_atlas.html"),
    ("results/hungary_pv_evidence_atlas.html", "hungary_pv_evidence_atlas.html"),
    ("results/slovakia_pv_evidence_atlas.html", "slovakia_pv_evidence_atlas.html"),
    ("results/slovenia_pv_evidence_atlas.html", "slovenia_pv_evidence_atlas.html"),
    ("results/switzerland_pv_evidence_atlas.html", "switzerland_pv_evidence_atlas.html"),
    ("results/united_kingdom_pv_evidence_atlas.html", "united_kingdom_pv_evidence_atlas.html"),
    # EuropePV, the Baltics (2026-12-04), first iterations published before their blob and
    # large-installation reviews: segmentation-only, each on its own localized ResNet-50
    # (v65r Estonia, v64r Latvia, v63r Lithuania). docs/results/<country>.md explains.
    ("results/estonia_pv_evidence_atlas.html", "estonia_pv_evidence_atlas.html"),
    ("results/latvia_pv_evidence_atlas.html", "latvia_pv_evidence_atlas.html"),
    ("results/lithuania_pv_evidence_atlas.html", "lithuania_pv_evidence_atlas.html"),
    # EuropePV wave 1's Bulgaria (2026-12-09), a first iteration published before its blob
    # and large-installation reviews: segmentation-only, on its own localized ResNet-50
    # (v58r). docs/results/bulgaria.md explains.
    ("results/bulgaria_pv_evidence_atlas.html", "bulgaria_pv_evidence_atlas.html"),
    # EuropePV wave 2's Finland (2026-12-10), a first iteration published before its blob
    # and large-installation reviews: segmentation-only, on the general v28 (its localized
    # v66r lost on the holdout). docs/results/finland.md explains.
    ("results/finland_pv_evidence_atlas.html", "finland_pv_evidence_atlas.html"),
    # EuropePV wave 2's Norway and Ireland (2026-12-11), first iterations published before
    # their blob and large-installation reviews: segmentation-only, each on its own
    # localized ResNet-50 (v67r, v72r). docs/results/norway.md and ireland.md explain.
    ("results/norway_pv_evidence_atlas.html", "norway_pv_evidence_atlas.html"),
    ("results/ireland_pv_evidence_atlas.html", "ireland_pv_evidence_atlas.html"),
    # EuropePV wave 2's Romania (2026-12-12), a first iteration published before its blob and
    # large-installation reviews: segmentation-only, on its localized ResNet-50 (v59r).
    # docs/results/romania.md explains.
    ("results/romania_pv_evidence_atlas.html", "romania_pv_evidence_atlas.html"),
    # EuropePV wave 2's Serbia, Bosnia and Herzegovina and North Macedonia (2026-12-16),
    # first iterations published before their blob and large-installation reviews:
    # segmentation-only, all three on the general v28 (Serbia's and Bosnia's localized
    # ResNet-50s lost on the holdout, North Macedonia's failed the whole-cell guard).
    # docs/results/serbia.md, bosnia-herzegovina.md and north-macedonia.md explain.
    ("results/serbia_pv_evidence_atlas.html", "serbia_pv_evidence_atlas.html"),
    ("results/bosnia_herzegovina_pv_evidence_atlas.html",
     "bosnia_herzegovina_pv_evidence_atlas.html"),
    ("results/north_macedonia_pv_evidence_atlas.html", "north_macedonia_pv_evidence_atlas.html"),
    # Japan (2026-12-12), a first iteration published before its blob and large-installation
    # reviews: segmentation-only, on its localized ResNet-50 (v68r). docs/results/japan.md
    # explains.
    ("results/japan_pv_evidence_atlas.html", "japan_pv_evidence_atlas.html"),
    # Florida (2026-12-13), the third US state run as an AOI, a first iteration published
    # before its blob and large-installation reviews: segmentation-only, on its localized
    # ResNet-50 (v81r). docs/results/florida.md explains.
    ("results/florida_pv_evidence_atlas.html", "florida_pv_evidence_atlas.html"),
    # Oregon and Washington (2026-12-16), first iterations published before their blob and
    # large-installation reviews: segmentation-only, both on Oregon's localized ResNet-50
    # (v82r; Washington's labels were too few to train on). docs/results/ explains.
    ("results/oregon_pv_evidence_atlas.html", "oregon_pv_evidence_atlas.html"),
    ("results/washington_pv_evidence_atlas.html", "washington_pv_evidence_atlas.html"),
    # Canada and Shandong (2026-12-16), first iterations published before their blob and
    # large-installation reviews: segmentation-only, each on its localized ResNet-50 (v84r,
    # v71r). Shandong is a Chinese province run as an AOI. docs/results/ explains.
    ("results/canada_pv_evidence_atlas.html", "canada_pv_evidence_atlas.html"),
    ("results/shandong_pv_evidence_atlas.html", "shandong_pv_evidence_atlas.html"),
    # Jiangsu (2026-12-17), the second Chinese province, a first iteration published before
    # its blob and large-installation reviews: segmentation-only, on its localized ResNet-50
    # (v70r). docs/results/jiangsu.md explains.
    ("results/jiangsu_pv_evidence_atlas.html", "jiangsu_pv_evidence_atlas.html"),
    # EuropePV wave 2's Albania, Montenegro and Moldova (2026-12-17), first iterations
    # published before their blob and large-installation reviews: segmentation-only, all
    # three on the general v28, since OpenStreetMap mapped too little solar in any of them to
    # train a localized model and test it on a held-out region. docs/results/albania.md,
    # montenegro.md and moldova.md explain.
    ("results/albania_pv_evidence_atlas.html", "albania_pv_evidence_atlas.html"),
    ("results/montenegro_pv_evidence_atlas.html", "montenegro_pv_evidence_atlas.html"),
    ("results/moldova_pv_evidence_atlas.html", "moldova_pv_evidence_atlas.html"),
    # Kosovo (2026-12-17), the same way, published once two OSM parks whose names mark them
    # as planned were left out by the owner (configs/osm_lifecycle_overrides.yaml).
    # docs/results/kosovo.md explains.
    ("results/kosovo_pv_evidence_atlas.html", "kosovo_pv_evidence_atlas.html"),
    # Tunisia (2026-12-22, issue #58), a first iteration with its blob and large-installation
    # reviews done and the parks judged solar mapped in OpenStreetMap: segmentation-only, on
    # the general v28 (the localized retrain is requested). docs/results/tunisia.md explains.
    ("results/tunisia_pv_evidence_atlas.html", "tunisia_pv_evidence_atlas.html"),
    # Singapore and Malaysia (2026-12-24/27, the seasia campaign, configs/combined/seasia.yaml):
    # first-iteration Bronze atlases, localized ResNet-50 shipped after the wholecell guard
    # overrode the chip-holdout decision (v28 won the chips, drew too many false objects on
    # whole cells). No calibration quadrats, no register: segmentation-only. docs/results/
    # singapore.md and malaysia.md explain.
    ("results/singapore_pv_evidence_atlas.html", "singapore_pv_evidence_atlas.html"),
    ("results/malaysia_pv_evidence_atlas.html", "malaysia_pv_evidence_atlas.html"),
    # Brunei (2026-12-30, seasia campaign), first iteration. docs/results/brunei.md explains.
    ("results/brunei_pv_evidence_atlas.html", "brunei_pv_evidence_atlas.html"),
    # Cambodia (2026-12-30, seasia campaign), first iteration. docs/results/cambodia.md explains.
    ("results/cambodia_pv_evidence_atlas.html", "cambodia_pv_evidence_atlas.html"),
    # Laos (2026-12-30, seasia campaign), first iteration. docs/results/laos.md explains.
    ("results/laos_pv_evidence_atlas.html", "laos_pv_evidence_atlas.html"),
    # Myanmar (2026-12-30, seasia campaign), first iteration. docs/results/myanmar.md explains.
    ("results/myanmar_pv_evidence_atlas.html", "myanmar_pv_evidence_atlas.html"),
    # Philippines (2027-01-02, seasia campaign), blob review done. docs/results/philippines.md.
    ("results/philippines_pv_evidence_atlas.html", "philippines_pv_evidence_atlas.html"),
    ("results/training_data_registry.html", "training_data_registry.html"),
    # PVscope: one 640 m Peshawar West window of Sentinel-2 pixels against mapped rooftop PV,
    # as a 3D band cube and in spectral space. Written by scripts/build_pvscope.py;
    # docs/methods/pvscope.md embeds it.
    ("results/pakistan_pvscope.html", "pvscope.html"),
    # The default pipeline drawn step by step: a hand-written page with no generator,
    # embedded by docs/pipeline-diagram.md. Tracked in results/ (a .gitignore exception) so
    # the docs workflow copies it on a bare checkout.
    ("results/earthpv_pipeline_diagram.html", "earthpv_pipeline_diagram.html"),
    # Argentina (2026-12-28), contributed: segmentation-only on the general v28.
    # docs/results/argentina.md explains.
    ("results/argentina_pv_evidence_atlas.html", "argentina_pv_evidence_atlas.html"),
]


def sync_interactive():
    dst_dir = ROOT / "docs" / "assets" / "interactive"
    dst_dir.mkdir(parents=True, exist_ok=True)
    for src_rel, name in INTERACTIVE:
        src = ROOT / src_rel
        if not src.exists():
            print(f"  {src_rel} missing, skipping")
            continue
        (dst_dir / name).write_bytes(src.read_bytes())
        # An atlas links its per-cell GeoParquet by a sibling filename built from its own
        # stem. Most sources keep their name through the sync, but pakistan_pv_growth_atlas
        # is published as pakistan_growth_atlas, so copying the HTML alone leaves the link
        # pointing at a file that is not here. Copy the sibling under the PUBLISHED stem.
        pq = src.with_name(src.stem + "_capacity_by_cell.parquet")
        if pq.exists():
            published = (dst_dir / name).with_name(
                Path(name).stem + "_capacity_by_cell.parquet")
            published.write_bytes(pq.read_bytes())
            # and keep the href in step with the name we just wrote it under
            html = (dst_dir / name).read_text()
            (dst_dir / name).write_text(
                html.replace(pq.name, published.name))
        print(f"  wrote docs/assets/interactive/{name}")


# National-dashboard bundles (earthpv.dashboard.build_national_dashboard): each is a
# directory of a few files (the tab shell plus one copy per panel), not a single file,
# so this is a directory copy rather than a row in INTERACTIVE above.
INTERACTIVE_DIRS = [
    ("results/pakistan_pv_dashboard", "pakistan_dashboard"),
]


def sync_interactive_dirs():
    import shutil

    dst_root = ROOT / "docs" / "assets" / "interactive"
    for src_rel, name in INTERACTIVE_DIRS:
        src = ROOT / src_rel
        if not src.exists():
            print(f"  {src_rel} missing, skipping")
            continue
        shutil.copytree(src, dst_root / name, dirs_exist_ok=True)
        print(f"  wrote docs/assets/interactive/{name}/")


LOGO_SRC = ROOT / "docs" / "assets" / "earthpv-logo.png"
# The site's header bar, `--pv-bar` in the light scheme: the favicon plate matches the
# bar the logo sits on rather than being its own colour.
BRAND_BAR = (42, 34, 22)


def derive_logo():
    """Trim and recolour the source logo into the variants the site and README need.

    The source is a black mark on transparency, off-centre with wide margins. Black is
    invisible on the dark header bar and on a dark README, so a white variant is
    generated from the same alpha channel; nothing is redrawn.
    """
    try:
        from PIL import Image, ImageDraw
    except ImportError:
        print("  pillow not installed, skipping logo derivation")
        return
    if not LOGO_SRC.exists():
        print(f"  {LOGO_SRC.relative_to(ROOT)} missing, skipping logo derivation")
        return
    OUT.mkdir(parents=True, exist_ok=True)

    src = Image.open(LOGO_SRC).convert("RGBA")
    alpha = src.split()[-1]
    box = alpha.getbbox()
    mark = src.crop(box)

    # Square canvas with a small even margin, so the mark scales predictably wherever
    # it is placed and never sits off-centre.
    side = int(max(mark.size) * 1.08)
    for name, rgb in (("earthpv-logo-mark", (0, 0, 0)), ("earthpv-logo-mark-white", (255, 255, 255))):
        canvas = Image.new("RGBA", (side, side), (0, 0, 0, 0))
        tinted = Image.new("RGBA", mark.size, rgb + (0,))
        tinted.putalpha(mark.split()[-1])
        canvas.paste(tinted, ((side - mark.width) // 2, (side - mark.height) // 2), tinted)
        out = canvas.resize((512, 512), Image.LANCZOS)
        out.save(OUT / f"{name}.png", optimize=True)
        print(f"  wrote docs/assets/figures/{name}.png")

    # Favicon: the white mark on the brand bar colour, rounded, at browser-tab scale.
    size = 256
    fav = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    plate = Image.new("RGBA", (size, size), BRAND_BAR + (255,))
    rounded = Image.new("L", (size, size), 0)
    ImageDraw.Draw(rounded).rounded_rectangle([0, 0, size - 1, size - 1], radius=size // 5, fill=255)
    fav.paste(plate, (0, 0), rounded)
    white = Image.open(OUT / "earthpv-logo-mark-white.png").resize(
        (int(size * 0.74), int(size * 0.74)), Image.LANCZOS)
    fav.paste(white, ((size - white.width) // 2, (size - white.height) // 2), white)
    fav.save(OUT / "favicon.png", optimize=True)
    print("  wrote docs/assets/figures/favicon.png")


def main():
    print("charts")
    for t in THEMES:
        fig_recall_by_size(t)
        fig_glint_by_size(t)
        fig_capacity_composition(t)
        fig_model_recall_bins(t)
        fig_size_spectrum(t)
        fig_pv_pose(t)
        fig_glint_observability(t)
        fig_glint_pose_window(t)
        fig_glint_date_auc(t)
        fig_pixel_grid(t)
        fig_hann_overlap(t)
        fig_spectral_signatures(t)
        fig_feature_auc(t)
        fig_roofclf_covered_spectra(t)
        fig_building_prior(t)
        fig_calibration_placement(t)
        fig_mastr_size_share(t)
        fig_mastr_coord_cliff(t)
        fig_mastr_p_unmapped(t)
        fig_capacity_metrics(t)
        fig_density_domain(t)
        fig_attribution_gap(t)
        fig_pv_vs_building(t)
        fig_ranking_vs_level(t)
        fig_border_array_size(t)
        fig_germany_calibration(t)
        fig_germany_register_validation(t)
    print("diagrams")
    write_flywheel_diagram()
    write_flywheel_stages_diagram()
    write_svg_pair(PIPELINE_STRIP, "two_products")
    write_svg_pair(LIGHT_PATHS, "roofclf_light_paths")
    write_architecture_diagram()
    write_roofclf_diagram()
    write_evidence_workflow_diagram()
    print("logo")
    derive_logo()
    print("rasters")
    crop_hero_map()
    derive_glint_example()
    print("static rasters")
    copy_static_rasters()
    print("interactive pages")
    sync_interactive()
    sync_interactive_dirs()


if __name__ == "__main__":
    if "--linkedin" in sys.argv[1:]:
        write_flywheel_linkedin()
    else:
        main()
