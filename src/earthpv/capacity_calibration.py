"""Candidate-precision calibration for the PV capacity atlas.

The pipeline serves two products from one recall-first model. The *leads* product
(postprocess -> export -> MapRoulette) tolerates false positives because humans
validate every candidate. The *capacity atlas* (density stage) has no human in the
loop, so raw candidate area systematically overstates MWp. This module estimates
P(real PV | model candidate) per area bin - `p_real` - which density uses to weight
candidate area into the calibrated `est_mwp_cal` estimator. The leads product never
consumes this table, and this module never consumes `rank_score`: that is the
separation between the two products.

`p_real` per bin combines independent evidence sources, in order of directness:

- **mapped fraction** - candidates within `min_distance_m` (default 100 m, matching
  the new-leads export filter) of an already-mapped OSM solar feature are taken as
  real. Computed offline from data that always exists.
- **manual review of the unmapped remainder** - a human verdict (high-res imagery)
  on a stratified per-bin sample of unmapped candidates measures P(real | unmapped)
  directly. This is the only instrument that works below ~500 m2, where glint has no
  discrimination; `earthpv calibrate-sample` emits the review file.
- **glint inversion on the unmapped remainder** - the glint instrument validates a
  true array in bin b with probability S_b (sensitivity, measured on 500
  OSM-confirmed Pakistan installations: results/glint_validation_pakistan/) and a
  no-PV building with probability f = 6/69 (Lahore controls). If a stratified
  sample of *unmapped* candidates in bin b glint-validates at rate v_b, the real
  fraction among them is

      p_u(b) = clip((v_b - f) / (S_b - f), 0, 1)

  This is only measurable where S_b - f is comfortably positive (>= ~500 m2) and
  the sample is big enough. `scripts/glint_candidate_precision.py` produces it.

      p_real(b) = mapped_frac(b) + (1 - mapped_frac(b)) * p_u(b)

Bins where p_u is unmeasurable fall back to the nearest measurable bin's p_u
(flagged `extrapolated`); with no sample at all, p_u = 0 everywhere and the table is
an honest lower bound (status `interim-mapped-only`).

**Model recall per bin** (v2): the same mapped OSM reference, in the reverse
direction - the fraction of independently-mapped installations of bin b that the
model matched with any candidate. It feeds density's recall-corrected
(Horvitz–Thompson) estimator: each surviving candidate stands in for 1/recall(b)
real installations of its size class, so `est_mwp_rc = sum(area * p_real / recall)`
estimates the *whole* population of that size class, not just the detected part.
The reference must predate the pipeline's own OSM contributions (else recall is
self-confirmed upward) and be restricted to imaged cells (else deflated by
never-imaged installations); the CLI handles both.

**Uncertainty** (v2): every rate in the table is a binomial estimate whose counts
are stored alongside it. `posterior_draws` samples Jeffreys-prior Beta posteriors
for all of them (mapped fraction, glint sample rate, sensitivity, false floor,
manual verdicts, recall) and pushes them through the same estimator, giving per-bin
and - in density - per-region/-country credible intervals instead of bare points.

The derived table is written to `configs/calibration/<aoi>_candidate_precision.yaml`
(checked in - `data/` is gitignored) with full provenance.
"""

from __future__ import annotations

import logging
from datetime import date
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import yaml

# Single source of the glint-study numbers (sensitivity on OSM-confirmed true PV per
# area bucket + control false-validation floor), shared with the leads-side boost.
from earthpv.postprocess import (
    _GLINT_BUCKET_EDGES_M2 as BIN_EDGES_M2,
    _GLINT_FALSE_N as FALSE_N,
    _GLINT_FALSE_N_VALIDATED as FALSE_VALIDATED_N,
    _GLINT_FALSE_VALIDATED as FALSE_FLOOR,
    _GLINT_STUDY_N as SENSITIVITY_N,
    _GLINT_STUDY_VALIDATED as SENSITIVITY_VALIDATED_N,
    _GLINT_VALIDATED_RATE as SENSITIVITY,
)

log = logging.getLogger(__name__)

BIN_LABELS = ("<100", "100-500", "500-1k", "1k-5k", "5k-50k", ">50k")
CALIBRATION_DIR = Path("configs/calibration")
# p_u is only invertible where the instrument discriminates and the sample carries
# signal: require S_b - f >= 0.05 and >= 30 sampled candidates in the bin.
MIN_DISCRIMINATION = 0.05
MIN_SAMPLE_N = 30
# A direct human verdict needs fewer samples than an inversion through a noisy
# instrument; below this the bin falls through to glint/extrapolation.
MIN_MANUAL_N = 20
# Mapped reference installations needed to measure model recall in a bin.
MIN_RECALL_N = 20
# Recall is clamped at use time: a bin measured at recall 0.01 would inflate its
# candidates 100x on a denominator this pipeline cannot pin down. 0.05 caps the
# Horvitz-Thompson inflation at 20x; bins below the floor are dominated by the
# `exp` metric's sub-threshold signal anyway.
DEFAULT_RECALL_FLOOR = 0.05
N_DRAWS = 4000
SEED = 20260723
CI_PCT = (5.0, 95.0)  # 90% equal-tailed credible interval

# --------------------------------------------------------------------------------------
# Area -> capacity conversion: two constants, because detected area means two things
# --------------------------------------------------------------------------------------
# A *rooftop* detection outlines the panel field on a roof, which is close to module
# area: ~5.5 m2 of c-Si module per kWp -> 0.18 kWp/m2 (grounded against the CEC
# datasheet database by pv_capacity.check_kwp_per_m2).
DEFAULT_KWP_PER_M2_MODULE = 0.18

# **A hand-mapped OSM rooftop polygon is not the same object at every size**, which the flat
# constant above silently assumes. Measured 2026-09-13 against MaStR: dissolved German OSM
# rooftop polygons were matched to registered rooftop units, restricted to the 2,780 polygons
# containing EXACTLY ONE unit so a polygon in a dense street could not collect its neighbours'
# address points (unrestricted, sub-200 m2 polygons appeared to carry 0.63 kWp/m2, which is
# three times full module coverage and therefore impossible):
#
#     < 200 m2    0.200 kWp/m2   n=207    small features really are arrays
#     200-500     0.189          n=384
#     500-2k      0.139          n=1,666
#     > 2k        0.051          n=523    roof and site outlines, not arrays
#
# The distortion is concentrated: 4,694 German polygons above 2,000 m2 hold 101.2 of 122.4 km2
# of OSM rooftop area, so the flat 0.18 turned 8.8 GWp into 22.0. `prepare_national_osm_solar`
# already anticipates this by reclassifying rooftop above MAX_CANDIDATE_M2 as ground, but the
# distortion starts fifty times lower than that cap.
#
# **Keyed by AOI, and every other country falls back to the flat constant**, because this is a
# measurement of GERMAN mapper convention against a German register. Pakistan's and France's
# published figures are unchanged by construction.
OSM_ROOFTOP_KWP_PER_M2_BY_AOI: dict[str, list[tuple[float, float]]] = {
    # (upper area bound in m2, kWp per m2); the last entry applies above the previous bound.
    "germany": [(200.0, 0.200), (500.0, 0.189), (2000.0, 0.139), (float("inf"), 0.051)],
}


def osm_rooftop_kwp_per_m2(area_m2, aoi: str | None = None):
    """kWp per m2 for hand-mapped OSM ROOFTOP polygons, size-dependent where measured.

    Falls back to the flat `DEFAULT_KWP_PER_M2_MODULE` for any AOI without a measured table,
    which is every AOI except Germany, so existing figures cannot move underneath a caller
    that does not opt in. Accepts a scalar or an array.
    """
    import numpy as np

    table = OSM_ROOFTOP_KWP_PER_M2_BY_AOI.get(str(aoi).lower()) if aoi else None
    if not table:
        return np.full_like(np.asarray(area_m2, dtype="float64"),
                            DEFAULT_KWP_PER_M2_MODULE, dtype="float64")
    a = np.asarray(area_m2, dtype="float64")
    out = np.full(a.shape, table[-1][1], dtype="float64")
    # Walk descending so each band overwrites only what is strictly below its bound.
    for bound, k in sorted(table, key=lambda t: -t[0]):
        out[a < bound] = k
    return out

# A *ground-mount* detection outlines the SITE, not the modules. The ground-PV training
# labels are OSM `power=plant` perimeters (labels.py), which enclose access roads,
# inter-row spacing and substations, so the model is taught to fill the fence line and a
# detected polygon is site area. Only the ground-cover ratio of it is module.
#
# Calibrated 2026-08-10 against the two named-plant ground-mount calibration boxes
# (docs/issues/pakistan-calibration-boxes.md, results/groundmount_quadrat_validation.csv)
# -- the only external nameplate-capacity anchors this project has for the constant,
# where before it was reasoned from a GCR assumption alone:
#   Quaid-e-Azam Solar Park: 400 MW operational (Wikipedia/PPDB/Global Energy Monitor)
#     / 8,904,839 m2 dissolved OSM footprint (labels.dissolve_overlapping; the raw,
#     un-dissolved pull nested a `generator` way inside its own `plant` perimeter,
#     which would have understated the implied constant by treating one site as two)
#     -> 0.0449 kWp/m2.
#   Sukkur solar farm: 150 MW combined (3 x 50 MW phases -- Helios/Meridian/HND-Scatec,
#     confirmed via Global Energy Monitor and Scatec's own financial-close reporting;
#     the single `plant:output:electricity=50 MW` OSM tag on the calibration box's
#     matched way describes only ONE phase, not the combined complex, so 50 MW alone
#     would have been a 3x undercount here) / 2,606,013 m2 -> 0.0576 kWp/m2.
# Geometric mean 0.0509, rounded to 0.05 -- close to the LOW end of the old GCR-reasoned
# range (0.045-0.11 for GCR 0.25-0.6), i.e. the old 0.07 point sat nearer the range's
# upper-middle than either measured site does. n=2 is not enough to claim a tight
# posterior, so the 90% range is kept close to its old width (log-ratio ~2.44) rather
# than collapsed to bracket only these two points -- other sites plausibly use tracking
# or wider row spacing this pair doesn't cover.
DEFAULT_KWP_PER_M2_LAND = 0.05
# 90% ranges for the two constants, carried as lognormal priors so the conversion enters
# the credible intervals instead of being treated as exact (it was the largest term
# previously excluded from them). Module: module-efficiency spread plus roof packing.
# Land: bracketed by the two measured plants above with a margin on each side for GCR
# regimes they don't cover (tracking, wider fixed-tilt spacing). Each range is centred
# geometrically on its point value, so the point is the prior's median.
KWP_MODULE_CI90 = (0.15, 0.21)
KWP_LAND_CI90 = (0.035, 0.075)
# Offset so the conversion draws are independent of the precision/recall draws, which
# use `seed` directly.
KWP_SEED_OFFSET = 7
_Z95 = 1.6448536269514722  # standard-normal 95th percentile


def default_table_path(aoi: str) -> Path:
    return CALIBRATION_DIR / f"{aoi}_candidate_precision.yaml"


def _lognormal_draws(
    rng: np.random.Generator, median: float, ci90: tuple[float, float], n: int
) -> np.ndarray:
    """Lognormal draws with the given median and (to within the median's own offset from
    the range's geometric centre) the given 90% range."""
    lo, hi = float(ci90[0]), float(ci90[1])
    if not 0 < lo < hi:
        raise ValueError(f"ci90 must satisfy 0 < lo < hi, got {ci90}")
    sigma = np.log(hi / lo) / (2.0 * _Z95)
    return float(median) * np.exp(rng.normal(0.0, sigma, n))


def kwp_draws(
    n_draws: int = N_DRAWS,
    module: float = DEFAULT_KWP_PER_M2_MODULE,
    land: float = DEFAULT_KWP_PER_M2_LAND,
    module_ci90: tuple[float, float] = KWP_MODULE_CI90,
    land_ci90: tuple[float, float] = KWP_LAND_CI90,
    seed: int | None = None,
) -> dict:
    """Prior draws for the two area->capacity constants, in kWp per m2.

    `module` converts rooftop panel area, `land` converts ground-mount *site* area; see
    the constants above for why they differ by ~2.5x. Both are lognormal (a strictly
    positive multiplicative factor) centred on their point value. Returns
    `{"module": (n_draws,), "land": (n_draws,), "module_point": float,
    "land_point": float}` so a caller can compose per-cell draw matrices and point
    estimates from one object.
    """
    rng = np.random.default_rng(SEED + KWP_SEED_OFFSET if seed is None else seed)
    return {
        "module": _lognormal_draws(rng, module, module_ci90, n_draws),
        "land": _lognormal_draws(rng, land, land_ci90, n_draws),
        "module_point": float(module),
        "land_point": float(land),
    }


def bin_index(area_m2: np.ndarray) -> np.ndarray:
    return np.digitize(np.asarray(area_m2, dtype=float), BIN_EDGES_M2)


def coverage_filter(features: gpd.GeoDataFrame, prob_dir: Path) -> gpd.GeoDataFrame:
    """Keep features whose representative point falls inside an inferred raster.

    A mapped installation the pipeline never imaged cannot be detected; counting it
    in the recall denominator would deflate recall and inflate the correction.
    """
    import rasterio
    from rasterio.warp import transform_bounds
    from shapely.geometry import box as shapely_box
    from shapely.strtree import STRtree

    tifs = sorted(Path(prob_dir).glob("*.tif"))
    if not tifs:
        raise FileNotFoundError(f"No probability rasters in {prob_dir}")
    boxes = []
    for tif in tifs:
        with rasterio.open(tif) as src:
            boxes.append(shapely_box(*transform_bounds(src.crs, "EPSG:4326", *src.bounds)))
    tree = STRtree(boxes)
    reps = features.geometry.representative_point()
    hits = tree.query(reps.values, predicate="within")
    keep = np.zeros(len(features), dtype=bool)
    keep[np.unique(hits[0])] = True
    return features[keep].reset_index(drop=True)


def _nearest_measured(bins: list[dict], key_source: str) -> None:
    """Fill unmeasured bins from the nearest measured bin (prefer the larger
    neighbour on ties - conservative for both p_u and recall)."""
    val_key = {"p_unmapped_source": "p_unmapped", "recall_source": "recall"}[key_source]
    measured = [i for i, r in enumerate(bins) if r[key_source] in ("measured", "manual")]
    for i, row in enumerate(bins):
        if row[val_key] is None:
            if measured:
                j = min(measured, key=lambda m: (abs(m - i), -m))
                row[val_key] = bins[j][val_key]
                row[key_source] = f"extrapolated from {bins[j]['label']}"
            else:
                row[val_key] = 0.0 if val_key == "p_unmapped" else None


def derive_table(
    cands: gpd.GeoDataFrame,
    mapped: gpd.GeoDataFrame | None,
    aoi: str,
    glint_sample: pd.DataFrame | None = None,
    sensitivity_override: dict[str, float] | None = None,
    min_distance_m: float = 100.0,
    manual_reviews: pd.DataFrame | None = None,
    recall_reference: gpd.GeoDataFrame | None = None,
    recall_reference_name: str = "none",
    recall_cands: gpd.GeoDataFrame | None = None,
    by_placement: bool = False,
    mapped_attrs: gpd.GeoDataFrame | None = None,
    p_unmapped_by_placement: dict[str, dict[str, tuple[int, int]]] | None = None,
    confidence_split: dict | None = None,
) -> dict:
    """Derive the per-bin p_real (+ recall + CI) table.

    `glint_sample` needs columns `bin_label`, `n`, `n_validated` (one row per bin),
    as written by `scripts/glint_candidate_precision.py analyze`. `manual_reviews`
    needs `bin_label`, `n`, `n_real` (aggregated by the CLI from a reviewed
    calibrate-sample file). `recall_reference` is a GeoDataFrame of mapped OSM solar
    *polygons* independent of this pipeline's own contributions, already restricted
    to imaged coverage (`coverage_filter`).

    `recall_cands` lets the recall check (below) be measured against a DIFFERENT
    candidate population than the one precision (`p_real`, mapped fraction) is measured
    against -- e.g. `cands` unioned with a second detector's candidates, so recall(b)
    reflects "did EITHER detector find this", while precision still only speaks to
    `cands`' own candidates (a second detector's own precision is a separate, unmeasured
    question, and conflating the two would silently launder it in). Defaults to `cands`,
    so every existing caller's behavior is unchanged.

    `by_placement`, if True, additionally derives `table["placement_bins"]`
    (`derive_placement_tables`) -- separate rooftop/ground precision+recall, so
    density.py's per-candidate weighting can stop applying rooftop's much higher
    mapped fraction to ground candidates in the same area bin. Needs `mapped_attrs`
    (a `placement`-carrying reference, e.g. `export.load_mapped_reference_attrs`'s
    output -- NOT `mapped`, which is boolean-only) to restrict the mapped-fraction
    test by placement; without it, falls back to the unrestricted `mapped` for both
    groups (see `derive_placement_tables`'s own docstring for what that costs).
    """
    from earthpv.export import new_lead_mask
    from earthpv.labels import geodesic_area_m2

    idx = bin_index(cands["area_m2"].to_numpy())
    if mapped is not None and not mapped.empty:
        is_mapped = ~new_lead_mask(cands, mapped, min_distance_m=min_distance_m)
    else:
        log.warning("No mapped OSM reference - mapped fraction is 0 everywhere")
        is_mapped = np.zeros(len(cands), dtype=bool)

    sample_by_bin: dict[str, tuple[int, int]] = {}
    if glint_sample is not None and len(glint_sample):
        for row in glint_sample.itertuples():
            sample_by_bin[str(row.bin_label)] = (int(row.n), int(row.n_validated))
    manual_by_bin: dict[str, tuple[int, int]] = {}
    if manual_reviews is not None and len(manual_reviews):
        for row in manual_reviews.itertuples():
            manual_by_bin[str(row.bin_label)] = (int(row.n), int(row.n_real))

    # Model recall per bin: mapped reference installations matched by any candidate.
    recall_by_bin: dict[str, tuple[int, int]] = {}
    recall_pop = cands if recall_cands is None else recall_cands
    if recall_reference is not None and not recall_reference.empty:
        ref = recall_reference[
            recall_reference.geometry.geom_type.isin(("Polygon", "MultiPolygon"))
        ].reset_index(drop=True)
        if len(ref) < len(recall_reference):
            log.info(
                "Recall reference: dropped %d point/line features (no measurable area)",
                len(recall_reference) - len(ref),
            )
        if not ref.empty:
            areas = np.array([geodesic_area_m2(g) for g in ref.geometry])
            ridx = bin_index(areas)
            matched = ~new_lead_mask(ref, recall_pop, min_distance_m=min_distance_m)
            for b, label in enumerate(BIN_LABELS):
                in_bin = ridx == b
                recall_by_bin[label] = (int(in_bin.sum()), int(matched[in_bin].sum()))

    bins: list[dict] = []
    for b, label in enumerate(BIN_LABELS):
        in_bin = idx == b
        n = int(in_bin.sum())
        n_mapped = int(is_mapped[in_bin].sum())
        # Glint sensitivity for this bin. The study constant is a rate measured on the
        # 500-target OSM-confirmed population; `sensitivity_override` replaces it with the
        # rate predicted for THIS candidate population's own glint opportunity (see
        # `glint_opportunity.population_sensitivity`). Measured 2026-08-12: within a single
        # size bin the validated rate varies about 2x between the lowest and highest
        # opportunity tertile (5k-50k m2: 0.036 -> 0.538), so dividing a candidate `v_b` by
        # a study `S_b` measured at different exposure biases the inversion.
        sens = float(SENSITIVITY[b])
        sens_source = "study"
        if sensitivity_override and label in sensitivity_override:
            sens = float(sensitivity_override[label])
            sens_source = "opportunity_adjusted"

        p_u: float | None = None
        source = "none"
        n_sample, n_validated = sample_by_bin.get(label, (0, 0))
        n_manual, n_real = manual_by_bin.get(label, (0, 0))
        if n_manual >= MIN_MANUAL_N:
            p_u = n_real / n_manual
            source = "manual"
        elif n_sample >= MIN_SAMPLE_N and sens - FALSE_FLOOR >= MIN_DISCRIMINATION:
            v = n_validated / n_sample
            p_u = float(np.clip((v - FALSE_FLOOR) / (sens - FALSE_FLOOR), 0.0, 1.0))
            source = "measured"

        recall_n, recall_matched = recall_by_bin.get(label, (0, 0))
        recall: float | None = None
        recall_source = "none"
        if recall_n >= MIN_RECALL_N:
            recall = recall_matched / recall_n
            recall_source = "measured"

        bins.append({
            "label": label,
            "n_candidates": n,
            "n_mapped": n_mapped,
            "mapped_frac": round(n_mapped / n, 4) if n else 0.0,
            "sensitivity": sens,
            "sensitivity_source": sens_source,
            "sensitivity_study": float(SENSITIVITY[b]),
            "sensitivity_n": int(SENSITIVITY_N[b]),
            "sensitivity_validated": int(SENSITIVITY_VALIDATED_N[b]),
            "glint_sample_n": n_sample,
            "glint_sample_validated": n_validated,
            "manual_n": n_manual,
            "manual_real": n_real,
            "p_unmapped": p_u,
            "p_unmapped_source": source,
            "recall_n": recall_n,
            "recall_matched": recall_matched,
            "recall": recall,
            "recall_source": recall_source,
        })

    _nearest_measured(bins, "p_unmapped_source")
    _nearest_measured(bins, "recall_source")

    for row in bins:
        row["p_unmapped"] = round(float(row["p_unmapped"]), 4)
        row["p_real"] = round(
            row["mapped_frac"] + (1.0 - row["mapped_frac"]) * row["p_unmapped"], 4
        )
        row["recall"] = None if row["recall"] is None else round(float(row["recall"]), 4)

    p_u_measured = any(r["p_unmapped_source"] in ("measured", "manual") for r in bins)
    status = "glint-calibrated" if p_u_measured else "interim-mapped-only"
    table = {
        "aoi": aoi,
        "status": status,
        "derived": date.today().isoformat(),
        "min_distance_m": min_distance_m,
        "false_floor": FALSE_FLOOR,
        "false_n": FALSE_N,
        "false_validated": FALSE_VALIDATED_N,
        "recall_reference": recall_reference_name,
        "recall_reference_n": int(sum(r["recall_n"] for r in bins)),
        "n_draws": N_DRAWS,
        "seed": SEED,
        "ci_pct": list(CI_PCT),
        "bin_edges_m2": list(BIN_EDGES_M2),
        "bins": bins,
        "provenance": (
            "p_real(b) = mapped_frac(b) + (1-mapped_frac(b)) * p_u(b); p_u from manual "
            "review of unmapped candidates where sampled (n>=20), else glint inversion "
            "p_u(b) = clip((v_b - f)/(S_b - f), 0, 1). S from the 500-target study on "
            "OSM-confirmed installations (results/glint_validation_pakistan/), f from "
            "69 Lahore no-PV controls, v from a stratified glint sample of unmapped "
            "candidates (scripts/glint_candidate_precision.py). recall(b) = fraction of "
            "coverage-restricted, pipeline-independent mapped OSM installations of bin b "
            "matched by any candidate; density divides by it (clamped at a floor) for "
            "the Horvitz-Thompson estimator est_mwp_rc. *_lo/*_hi are the 5th/95th "
            "percentiles of posteriors over every stored count (Jeffreys Beta for the "
            "direct rates; for glint bins a uniform-prior binomial-mixture likelihood "
            "k ~ Binom(n, p_u*S + (1-p_u)*f), which stays honestly flat where S ~ f). "
            "The p_real point clips p_u at 0, so where the observed glint rate sits "
            "below the false floor the floor-leaning point can fall below p_real_lo - "
            "the interval, not the point, is the uncertainty statement. "
            "interim-mapped-only means p_u=0 everywhere: an honest lower bound."
        ),
    }

    draws = posterior_draws(table)
    for i, row in enumerate(bins):
        lo, hi = np.percentile(draws["p_real"][i], CI_PCT)
        row["p_real_lo"], row["p_real_hi"] = round(float(lo), 4), round(float(hi), 4)
        if row["recall"] is not None:
            lo, hi = np.percentile(draws["recall"][i], CI_PCT)
            row["recall_lo"], row["recall_hi"] = round(float(lo), 4), round(float(hi), 4)

    if by_placement:
        table["placement_bins"] = derive_placement_tables(
            cands, bins, aoi, mapped_attrs=mapped_attrs, min_distance_m=min_distance_m,
            recall_reference=recall_reference, recall_cands=recall_pop,
            n_draws=N_DRAWS, seed=SEED,
            p_unmapped_by_placement=p_unmapped_by_placement,
            confidence_split=confidence_split,
        )
        if confidence_split:
            table["confidence_split"] = dict(confidence_split)
        # `status` is computed from the POOLED bins, which stay mapped-only when the
        # p_unmapped evidence is register-derived (it is attributable to a placement, so
        # it is only applied there). Saying "interim-mapped-only" would then describe a
        # table whose placement bins -- the ones `density` actually consumes when present
        # -- do carry measured p_unmapped. Only upgrade the mapped-only label; never
        # overwrite "glint-calibrated", which `_table_evidence` keys on.
        if table["status"] == "interim-mapped-only" and any(
            b.get("p_unmapped_source") == "mastr-geolocated"
            for bins_g in table["placement_bins"].values()
            for b in bins_g
        ):
            table["status"] = "register-calibrated-by-placement"
    return table


PLACEMENT_GROUPS = ("rooftop", "ground")
# The third pricing group of a table derived with a confidence split (2026-11-01): open-
# ground candidates (`placement == "no_building"`) whose peak probability is below the
# split, the class `export.low_confidence_rule` drops from lead files. It is priced on its
# own mapped fraction (0-1.3% in most countries against 2-53% for the open-ground outlines
# above 0.9; Germany's register 0-5% against 10-38%, results/fp_filter_survey/) instead of
# borrowing the ground bin's, which the confident outlines dominate. It converts at the land
# constant like every non-rooftop candidate, its recall is the ground group's (recall is a
# property of the mapped installations, found by any candidate), and it stays in the
# candidate population: nothing is excluded, only priced apart.
LOWCONF_GROUP = "ground_lowconf"


def default_confidence_split() -> dict:
    """The split `calibrate-candidates` derives by default: the lead files' rule."""
    from earthpv.export import LOWCONF_MAX_CONFIDENCE, LOWCONF_PLACEMENT

    return {"placement": LOWCONF_PLACEMENT, "below": float(LOWCONF_MAX_CONFIDENCE),
            "group": LOWCONF_GROUP}


def _placement_group(
    placement: np.ndarray, confidence: np.ndarray | None = None, split: dict | None = None,
) -> np.ndarray:
    """Rooftop vs everything else -- matches `density.py`'s own roof/ground split
    (`placement == "rooftop"` vs `no_building`/`ground_adjacent`) and the two area ->
    capacity constants (module vs land). With a table's `confidence_split`, the split's
    placement below its peak probability becomes `LOWCONF_GROUP`; the split needs the
    candidates' `confidence`, and a missing one is refused rather than priced as ground."""
    placement = np.asarray(placement).astype(str)
    out = np.where(placement == "rooftop", "rooftop", "ground").astype(object)
    if split:
        if confidence is None:
            raise ValueError(
                "this calibration table prices low-confidence open-ground candidates apart "
                "(confidence_split); pass the candidates' `confidence`")
        conf = np.nan_to_num(np.asarray(confidence, dtype=float), nan=1.0)
        low = (placement == str(split["placement"])) & (conf < float(split["below"]))
        out[low] = split.get("group", LOWCONF_GROUP)
    return out


def table_groups(table: dict) -> list[str]:
    """The pricing groups a table's `placement_bins` carries, in order."""
    return list(table.get("placement_bins") or PLACEMENT_GROUPS)


def reference_group(group: str) -> str:
    """The mapped-reference group a pricing group is matched and recalled against: the
    low-confidence group's installations are ground-mounted ones."""
    return "ground" if group == LOWCONF_GROUP else group


def derive_placement_tables(
    cands: gpd.GeoDataFrame,
    pooled_bins: list[dict],
    aoi: str,
    mapped_attrs: gpd.GeoDataFrame | None = None,
    min_distance_m: float = 100.0,
    recall_reference: gpd.GeoDataFrame | None = None,
    recall_cands: gpd.GeoDataFrame | None = None,
    n_draws: int = N_DRAWS,
    seed: int = SEED,
    p_unmapped_by_placement: dict[str, dict[str, tuple[int, int]]] | None = None,
    confidence_split: dict | None = None,
) -> dict:
    """Separate rooftop/ground precision+recall tables, so ground-mount stops
    borrowing rooftop's much higher mapped fraction in the same area bin.

    `confidence_split` (`default_confidence_split()`) adds a third table, `LOWCONF_GROUP`,
    for open-ground candidates below the split's peak probability; it is matched and
    recalled against the ground reference (`reference_group`). Its `p_unmapped` is a
    floor of 0 like ground's unless `p_unmapped_by_placement` carries rows for it (a
    register measured on the split population, scripts/mastr_p_unmapped.py --split).

    Pooling both placements into one set of bins was measured 2026-08-10 to matter a
    lot: nationally, only ~1% of surviving model-only ground candidates sit within
    100 m of ANY mapped OSM solar feature (vs ~14% for rooftop), so the pooled table's
    `p_real` for a mid-size bin is dominated by rooftop's much better corroboration
    and applied unchanged to ground candidates that have almost none of their own.

    `mapped_frac` and `recall` are pure geometric OSM matches - no glint needed - but
    they are split ASYMMETRICALLY, which is the important detail here.

    `mapped_frac` splits both sides: a rooftop candidate's corroboration comes from
    rooftop reference features, via `mapped_attrs` (must carry a `placement` column;
    `export.load_mapped_reference_attrs`'s output, NOT the boolean-only `mapped`
    `derive_table` itself uses). It falls back to the unrestricted reference with a
    warning if that column is missing - a rooftop candidate matching a ground reference
    100 m away is a rare, not a systematic, error, so the fallback is worth having.

    `recall` splits only the REFERENCE, by `recall_reference`'s own `placement` column,
    and matches it against the WHOLE candidate population. Precision asks "is this
    candidate real" and recall asks "was this real installation detected at all"; the
    finding candidate's own placement label answers the first question and is irrelevant
    to the second. Restricting it too was measured on Germany (2026-09-02) to be the
    dominant error in `est_mwp_rc` - see the comment at `pop_sub` for the 7.3x and 23.9x
    it cost in the two largest rooftop bins, and why footprint undersizing makes the
    error grow with installation size.

    `p_unmapped` (the glint-inversion component of precision) is NOT independently
    split: the existing glint sample (`data/glint/pakistan_cand_targets.parquet`,
    pulled 2026-07-19) predates three subsequent candidate-population regenerations
    (the 2026-07-29 OSM-geometry replacement, the 2026-08-06 edge-overlap fix, the
    2026-08-10 postprocess refresh) and cannot be reliably re-attributed to a
    placement it never recorded. Rather than fabricate a split or silently reuse a
    number that may not describe either group:
      - **ground** bins force `p_unmapped = 0.0` ("interim-mapped-only-by-placement"),
        an honest floor in the same sense this project already uses that label
        elsewhere (Gujarat's `recall-reference none`) -- so `p_real = mapped_frac`
        for ground, i.e. only geometrically-corroborated ground candidates count as
        real until a placement-specific glint pull exists.
      - **rooftop** bins inherit the pooled table's own `p_unmapped` per bin
        ("inherited-from-pooled"), since rooftop dominates the pooled population these
        values were fit on and a placement-restricted mapped_frac for rooftop is
        already a real improvement over the fully pooled number on its own.

    `p_unmapped_by_placement` overrides both defaults where supplied, as
    `{placement: {bin_label: (n_unmapped, n_confirmed)}}`. This exists because the
    objection above is specific to the *glint* sample -- it never recorded a placement.
    An external register that geolocates individual units does, so its verdicts can be
    attributed to rooftop vs ground directly. Germany's MaStR is the first such source
    (`scripts/mastr_p_unmapped.py`, 2026-09-01): it publishes per-unit coordinates for
    units >= 30 kWp, so a registered installation's address point falling inside an
    unmapped candidate polygon is direct evidence that candidate is real. Bins with
    fewer than `MIN_MANUAL_N` reviews fall back to the defaults above, and
    `_nearest_measured` then extrapolates across the gap as usual. Supplying nothing
    reproduces the previous behaviour exactly, so AOIs without such a register (all of
    them except Germany) are unaffected.

    Returns `{"rooftop": [...6 bins...], "ground": [...6 bins...]}`, each shaped like
    `derive_table`'s own `table["bins"]` (same keys, `p_real_lo`/`_hi` included via
    `posterior_draws` reused on a synthetic per-group table).
    """
    from earthpv.export import new_lead_mask
    from earthpv.labels import geodesic_area_m2

    cands = cands.reset_index(drop=True)
    if confidence_split and "confidence" not in cands.columns:
        raise ValueError("confidence_split needs the candidates' `confidence` column")
    groups = _placement_group(
        cands["placement"].to_numpy(),
        cands["confidence"].to_numpy() if confidence_split else None, confidence_split)
    group_list = PLACEMENT_GROUPS + ((LOWCONF_GROUP,) if confidence_split else ())
    if confidence_split and p_unmapped_by_placement and "ground" in p_unmapped_by_placement \
            and LOWCONF_GROUP not in p_unmapped_by_placement:
        log.warning(
            "p_unmapped_by_placement has ground rows but none for %s: the ground rows were "
            "measured on the unsplit population and now price only its confident part; "
            "re-measure with the split (scripts/mastr_p_unmapped.py --split)", LOWCONF_GROUP)
    recall_cands = cands if recall_cands is None else recall_cands
    # No `placement` split of `recall_cands` -- deliberately. See the comment at
    # `pop_sub` below: the finding candidate's own placement label is irrelevant to
    # whether a reference installation was detected, and restricting on it understated
    # rooftop recall by up to 24x.

    ref_groups = None
    if recall_reference is not None and not recall_reference.empty:
        if "placement" in recall_reference.columns:
            ref_groups = _placement_group(recall_reference["placement"].to_numpy())
        else:
            log.warning(
                "recall_reference has no `placement` column - recall split by "
                "placement will pool both groups against the same reference"
            )

    mapped_groups = None
    if mapped_attrs is not None and not mapped_attrs.empty:
        if "placement" in mapped_attrs.columns:
            mapped_groups = _placement_group(mapped_attrs["placement"].to_numpy())
        else:
            log.warning(
                "mapped_attrs has no `placement` column - mapped_frac split by "
                "placement will use the unrestricted reference for both groups"
            )

    pooled_p_u = {row["label"]: row["p_unmapped"] for row in pooled_bins}
    out: dict[str, list[dict]] = {}
    for g in group_list:
        rg = reference_group(g)
        g_cands = cands[groups == g].reset_index(drop=True)
        idx = bin_index(g_cands["area_m2"].to_numpy()) if len(g_cands) else np.array([], dtype=int)

        if mapped_attrs is not None and not mapped_attrs.empty:
            ref = mapped_attrs[mapped_groups == rg] if mapped_groups is not None else mapped_attrs
            is_mapped = (
                ~new_lead_mask(g_cands, ref, min_distance_m=min_distance_m)
                if len(g_cands) and not ref.empty else np.zeros(len(g_cands), dtype=bool)
            )
        else:
            is_mapped = np.zeros(len(g_cands), dtype=bool)

        recall_by_bin: dict[str, tuple[int, int]] = {}
        if recall_reference is not None and not recall_reference.empty:
            ref_sub = (
                recall_reference[ref_groups == rg] if ref_groups is not None else recall_reference
            )
            ref_sub = ref_sub[
                ref_sub.geometry.geom_type.isin(("Polygon", "MultiPolygon"))
            ].reset_index(drop=True)
            # Split the REFERENCE by placement but NOT the candidate population that
            # counts as having found it. Precision and recall are asymmetric here:
            # `mapped_frac` asks "is THIS candidate real", so its corroboration must come
            # from references of its own placement; recall asks "was this real
            # installation detected AT ALL", and whether `postprocess` happened to label
            # the finding candidate rooftop or no_building says nothing about that.
            #
            # Restricting it was measured on Germany (2026-09-02) to be the dominant
            # error in `est_mwp_rc`: rooftop recall in the 5k-50k bin read 0.096 against
            # rooftop candidates alone but 0.693 against any candidate (7.3x), and in the
            # >50k bin 0.036 against 0.852 (23.9x). The mechanism is VIDA footprint
            # undersizing -- a large array overruns its imagery-derived outline, so
            # `building_overlap_frac` drops and the candidate that correctly found a
            # rooftop installation is classified `ground_adjacent`/`no_building`. The
            # bigger the array the likelier that is, which is why the top bins were worst
            # hit, and `1/recall` then inflated those candidates by up to the 20x clamp.
            pop_sub = recall_cands
            if not ref_sub.empty:
                areas = np.array([geodesic_area_m2(geom) for geom in ref_sub.geometry])
                ridx = bin_index(areas)
                matched = (
                    ~new_lead_mask(ref_sub, pop_sub, min_distance_m=min_distance_m)
                    if not pop_sub.empty else np.zeros(len(ref_sub), dtype=bool)
                )
                for b, label in enumerate(BIN_LABELS):
                    in_bin = ridx == b
                    recall_by_bin[label] = (int(in_bin.sum()), int(matched[in_bin].sum()))

        bins: list[dict] = []
        for b, label in enumerate(BIN_LABELS):
            in_bin = idx == b
            n = int(in_bin.sum())
            n_mapped = int(is_mapped[in_bin].sum())
            mapped_frac = round(n_mapped / n, 4) if n else 0.0
            p_u = 0.0 if rg == "ground" else float(pooled_p_u.get(label, 0.0))
            p_u_source = ("interim-mapped-only-by-placement" if rg == "ground"
                          else "inherited-from-pooled")
            manual_n = manual_real = 0
            ext = (p_unmapped_by_placement or {}).get(g, {}).get(label)
            if ext is not None and int(ext[0]) >= MIN_MANUAL_N:
                manual_n, manual_real = int(ext[0]), int(ext[1])
                p_u = manual_real / manual_n
                p_u_source = "mastr-geolocated"

            recall_n, recall_matched = recall_by_bin.get(label, (0, 0))
            recall: float | None = None
            recall_source = "none"
            if recall_n >= MIN_RECALL_N:
                recall = round(recall_matched / recall_n, 4)
                recall_source = "measured"

            bins.append({
                "label": label, "n_candidates": n, "n_mapped": n_mapped,
                "mapped_frac": mapped_frac, "p_unmapped": round(p_u, 4),
                "p_unmapped_source": p_u_source,
                "manual_n": manual_n, "manual_real": manual_real,
                "p_real": round(mapped_frac + (1.0 - mapped_frac) * p_u, 4),
                "recall_n": recall_n, "recall_matched": recall_matched,
                "recall": recall, "recall_source": recall_source,
                # Placement-independent property of the glint instrument itself (from
                # the 500-target OSM-confirmed study), not fit on this group's own
                # candidates -- carried only so `posterior_draws` (reused as-is below)
                # has the key it unconditionally reads. Still unused by the branches
                # that would consume it: a placement table's `p_unmapped_source` is
                # never "measured" (the glint mixture branch). It CAN now be
                # "mastr-geolocated", but that branch draws a Beta on manual_n/
                # manual_real and does not read `sensitivity` either.
                "sensitivity": float(SENSITIVITY[b]),
            })
        _nearest_measured(bins, "recall_source")
        for row in bins:
            row["recall"] = None if row["recall"] is None else round(float(row["recall"]), 4)

        synthetic = {
            "seed": seed, "n_draws": n_draws,
            "false_validated": FALSE_VALIDATED_N, "false_n": FALSE_N,
            "bins": bins,
        }
        draws = posterior_draws(synthetic, n_draws=n_draws, seed=seed)
        for i, row in enumerate(bins):
            lo, hi = np.percentile(draws["p_real"][i], CI_PCT)
            row["p_real_lo"], row["p_real_hi"] = round(float(lo), 4), round(float(hi), 4)
            if row["recall"] is not None:
                lo, hi = np.percentile(draws["recall"][i], CI_PCT)
                row["recall_lo"], row["recall_hi"] = round(float(lo), 4), round(float(hi), 4)
        out[g] = bins
        log.info(
            "Placement table [%s]: n=%d mapped_frac(mean)=%.3f p_unmapped(mean)=%.3f "
            "p_real(mean)=%.3f (p_unmapped sources: %s)",
            g, len(g_cands), float(np.mean([r["mapped_frac"] for r in bins])),
            float(np.mean([r["p_unmapped"] for r in bins])),
            float(np.mean([r["p_real"] for r in bins])),
            ", ".join(sorted({r["p_unmapped_source"] for r in bins})),
        )
    return out


def _binom_mixture_posterior(
    rng: np.random.Generator, k: int, n: int, sens: np.ndarray, f: np.ndarray,
    grid_n: int = 201,
) -> np.ndarray:
    """Sample p_u | (k of n glint-validated) with per-draw sensitivity/false-floor.

    Uniform prior on a p_u grid; per draw d the validated probability is
    q = p_u * S_d + (1 - p_u) * f_d, likelihood Binomial(k; n, q). Returns one p_u
    sample per draw (inverse-CDF on the gridded posterior).
    """
    grid = np.linspace(0.0, 1.0, grid_n)
    q = np.clip(np.outer(sens, grid) + np.outer(f, 1.0 - grid), 1e-9, 1 - 1e-9)
    loglik = k * np.log(q) + (n - k) * np.log1p(-q)
    post = np.exp(loglik - loglik.max(axis=1, keepdims=True))
    cdf = np.cumsum(post, axis=1)
    cdf /= cdf[:, -1:]
    u = rng.random(len(sens))
    idx = np.array([np.searchsorted(cdf[d], u[d]) for d in range(len(sens))])
    return grid[np.minimum(idx, grid_n - 1)]


def posterior_draws(table: dict, n_draws: int | None = None, seed: int | None = None) -> dict:
    """Jeffreys Beta posterior draws for every bin-level rate in the table.

    Returns arrays shaped (n_bins, n_draws): `p_real`, `recall` (1.0 where
    unmeasured), and `lr` (per-draw glint likelihood ratio S_b/f, for the same
    posterior update `candidate_p_real` applies to glint-validated candidates).
    Reproducible from the YAML alone - all counts are stored in the table. Tables
    from before the counts existed degrade to point-mass draws.
    """
    rng = np.random.default_rng(table.get("seed", SEED) if seed is None else seed)
    n_draws = int(table.get("n_draws", N_DRAWS)) if n_draws is None else n_draws
    bins = table["bins"]
    nb = len(bins)

    k_f = int(table.get("false_validated", FALSE_VALIDATED_N))
    n_f = int(table.get("false_n", FALSE_N))
    f = rng.beta(k_f + 0.5, n_f - k_f + 0.5, size=n_draws)

    def beta_or_point(k: int | None, n: int | None, point: float) -> np.ndarray:
        if n:
            return rng.beta(k + 0.5, n - k + 0.5, size=n_draws)
        return np.full(n_draws, point)

    sens = np.empty((nb, n_draws))
    m = np.empty((nb, n_draws))
    p_u = np.zeros((nb, n_draws))
    recall = np.ones((nb, n_draws))
    for i, row in enumerate(bins):
        sens[i] = beta_or_point(
            row.get("sensitivity_validated"), row.get("sensitivity_n"), row["sensitivity"]
        )
        n_c = int(row["n_candidates"])
        k_m = row.get("n_mapped")
        if k_m is None:
            k_m = int(round(row["mapped_frac"] * n_c))
        m[i] = beta_or_point(k_m, n_c, row["mapped_frac"])

        source = row.get("p_unmapped_source", "none")
        if source in ("manual", "mastr-geolocated"):
            # Both are direct per-candidate verdicts on the unmapped remainder (a human
            # review, or a geolocated MaStR unit inside the polygon), so both carry a
            # Beta posterior on their own success counts rather than the glint mixture.
            p_u[i] = beta_or_point(row["manual_real"], row["manual_n"], row["p_unmapped"])
        elif source == "measured":
            # Proper likelihood, not the point inversion: the k validated of n sampled
            # are Binomial(n, p_u*S + (1-p_u)*f). Where a draw's S ~ f the likelihood
            # goes flat in p_u (instrument uninformative -> wide posterior), instead of
            # the ratio (v-f)/(S-f) blowing up to a spurious spike at 1.
            p_u[i] = _binom_mixture_posterior(
                rng, int(row["glint_sample_validated"]), int(row["glint_sample_n"]),
                sens[i], f,
            )

        if row.get("recall_source") == "measured":
            recall[i] = beta_or_point(row["recall_matched"], row["recall_n"], row["recall"])

    # Extrapolated bins copy the source bin's draws (fully correlated - they carry
    # no independent information).
    label_to_i = {row["label"]: i for i, row in enumerate(bins)}
    for i, row in enumerate(bins):
        for src_key, mat in (("p_unmapped_source", p_u), ("recall_source", recall)):
            source = row.get(src_key, "") or ""
            if source.startswith("extrapolated from "):
                mat[i] = mat[label_to_i[source.removeprefix("extrapolated from ")]]

    return {"p_real": m + (1.0 - m) * p_u, "recall": recall, "lr": sens / f}


# --------------------------------------------------------------------------------------
# Model outlines above the merge cap, priced by a manual review (`oversize_review`)
# --------------------------------------------------------------------------------------
# `postprocess.MAX_CANDIDATE_M2` keeps model outlines above 100,000 m2 out of capacity
# because in Pakistan they were merged false-positive sheets. In India most are real parks
# OpenStreetMap does not hold yet: reviewed 2026-10-28 (results/india_oversize_review/),
# the 30 largest new-lead outlines were all parks and 50 of 60 drawn by area from the rest,
# about 29 GWp the cap kept out of Best.
#
# **Only an outline a person has judged counts (owner, 2026-11-01).** A very large outline
# (a "blob", above the cap) never enters capacity until it is mapped in OpenStreetMap
# (then it comes in as mapped solar) or a person has judged it solar on the imagery the
# model saw (`scripts/oversize_review.py`'s disk review). `density.load_oversize_admission`
# admits exactly the outlines with a `pv` verdict in the block's `review_csv`, each whole
# (stratum `reviewed`, share real 1). From 2026-10-29 to 2026-11-01 India's unreviewed
# outlines were admitted at the share real of a review sample instead; the census and
# sample counts are kept in the block as the record of that review. Every country without
# the block keeps the cap exactly as before.
OVERSIZE_REVIEW_KEY = "oversize_review"
OVERSIZE_STRATA = ("census", "sample", "reviewed")

# **Large installations below the cap: a person's verdict replaces the size bin's P(real)
# (owner, 2026-11-10).** `scripts/oversize_review.py --kind large` draws the model's new
# leads from `min_area_m2` (default 10,000 m2) up to the cap for the same disk review, and
# `apply` writes this block. `density.load_oversize_admission` returns each judged lead's
# `p_real_judged`: 0 for `not_pv`; for `pv` 1 on the ground and 1/`rooftop_outline_ratio`
# on a roof; an unsure or unjudged lead keeps its bin's price. Unlike an admitted blob, a
# judged lead keeps its size bin's RECALL: it is one of the installations that recall was
# measured on, so it still stands in for the ones the model missed, and only its precision
# is replaced. Any named reviewer's verdict counts (owner, 2026-11-10); `reviewer` keeps
# every sitting's name on record.
LEAD_REVIEW_KEY = "lead_review"
# **A judged roof lead counts 1/2.5 of its outline (owner, 2026-11-10).** The model's roof
# outline is bigger than the array it found: 2.52 times the mapped array for outlines of
# 5,000-50,000 m2 (90% 2.43-2.61) and 2.54 above, in Pakistan (`scripts/candidate_area_bias.py`,
# `results/pakistan_candidate_area_bias.json`, open question 17), which a bin's P(real) used to
# absorb. A ground lead counts whole, as a judged park does: the land constant is already per
# m2 of site outline. The block records the ratio it was priced at (`rooftop_outline_ratio`);
# a block without one takes this.
LEAD_ROOF_OUTLINE_RATIO = 2.5
# **Each run's own ratio where it can be measured (owner, 2026-12-09).** The ratio differs by
# run (docs/experiments.md, "SPPI three more ways"), so `scripts/lead_roof_ratio.py` measures
# it on the run whose leads were judged, over the review's own pool (rooftop model outlines
# from `min_area_m2` up to the cap, matched to mapped arrays), and `apply` prices the block at
# it, floored at 1, where at least 40 roof outlines matched; with fewer the block keeps
# LEAD_ROOF_OUTLINE_RATIO. The measurement is recorded in the block under this key, and
# `oversize_review.py apply` keeps it.
LEAD_ROOF_RATIO_SOURCE_KEY = "rooftop_outline_ratio_measured"


def oversize_review_p_real(block: dict) -> dict[str, float]:
    """Point share real per stratum of an `oversize_review` block: the review's `census` and
    `sample` (the record of how the review was drawn), and `reviewed`, an outline judged
    solar one by one, which is what capacity admits."""
    return {
        "census": block["census_real"] / block["census_n"] if block.get("census_n") else 0.0,
        "sample": block["sample_real"] / block["sample_n"] if block.get("sample_n") else 0.0,
        "reviewed": 1.0,
    }


def oversize_review_draws(block: dict, n_draws: int, seed: int | None = None) -> dict[str, np.ndarray]:
    """Posterior draws of each stratum's share real (Jeffreys Beta on its own counts).

    A census stratum in which every outline was found real is a point mass at 1: there is
    nothing left to sample, and a Beta(n + 0.5, 0.5) would invent a false-positive rate
    the review did not see."""
    rng = np.random.default_rng((SEED if seed is None else seed) + 7)
    out = {"reviewed": np.ones(n_draws)}  # judged one by one: nothing left to sample
    for name in ("census", "sample"):
        n, k = int(block.get(f"{name}_n") or 0), int(block.get(f"{name}_real") or 0)
        if n == 0:
            out[name] = np.zeros(n_draws)
        elif k == n and name == "census":
            out[name] = np.ones(n_draws)
        else:
            out[name] = rng.beta(k + 0.5, n - k + 0.5, size=n_draws)
    return out


# Evidence a table can only LOSE by being re-derived with fewer inputs than the one it
# replaces. `write_table` refuses such an overwrite unless the caller says so explicitly.
# Not hypothetical: `configs/calibration/pakistan_candidate_precision.yaml` was
# regenerated 2026-08-14 without `--by-placement` and without the glint sample and the
# calibration boxes, quietly replacing the placement-split, glint-calibrated table the
# published atlas was actually built from with a pooled, mapped-only one derived from a
# different candidate population. Nothing errored; the loss was only visible by diffing
# the file against a backup.
def _table_evidence(table: dict) -> set[str]:
    evidence = set()
    if "placement_bins" in table:
        evidence.add("placement_bins")
    if table.get("status") == "glint-calibrated":
        evidence.add("glint-calibrated")
    if any(b.get("manual_n") for b in table.get("bins", [])):
        evidence.add("manual-reviews")
    # A register-derived per-placement p_unmapped lives only in `placement_bins`, so the
    # `bins` check above cannot see it. Without this, a bare `calibrate-candidates` re-run
    # would silently drop it -- the same regression the pooled/mapped-only overwrite of
    # 2026-08-14 caused for Pakistan.
    if any(
        b.get("p_unmapped_source") == "mastr-geolocated"
        for bins in (table.get("placement_bins") or {}).values()
        for b in bins
    ):
        evidence.add("register-p-unmapped")
    if table.get(OVERSIZE_REVIEW_KEY):
        evidence.add("oversize-review")
    if table.get(LEAD_REVIEW_KEY):
        evidence.add("lead-review")
    # A table pricing low-confidence open ground apart must not be silently replaced by one
    # that pools it back into the ground bins (a bare re-run with --no-confidence-split).
    if table.get("confidence_split"):
        evidence.add("confidence-split")
    return evidence


INTERIM_P_U_SOURCES = ("interim-mapped-only-by-placement", "none")


def split_ground_by_confidence(
    table: dict, cands: gpd.GeoDataFrame, mapped_attrs: gpd.GeoDataFrame,
    split: dict | None = None,
    p_unmapped_by_group: dict[str, dict[str, tuple[int, int]]] | None = None,
) -> dict:
    """Refine an existing placement table with a confidence split, keeping its evidence.

    Re-deriving a table from scratch needs every input it was built from (Pakistan's 30
    calibration boxes as they stood, Germany's register sample), so this splits only the
    ground bins of the table as it is: the rooftop bins, recall rows, provenance and any
    oversize review stay untouched. Each ground bin becomes two, `ground` (the confident
    part) and `LOWCONF_GROUP`, with candidate and mapped counts recounted on `cands` (the
    capacity-relevant population) against the ground half of `mapped_attrs` at the table's
    own `min_distance_m`. Both keep the bin's recall row: recall is the share of mapped
    ground installations found by ANY candidate, which the split does not change.
    `p_unmapped` is the floor of 0 where the bin's was (mapped-only); a measured one
    (register, glint, review) describes the unsplit population, so it must come per group
    from `p_unmapped_by_group` (scripts/mastr_p_unmapped.py --split) or the split is refused.
    `split_counts` records the recount against the stored totals, so drift since the table
    was derived is visible.
    """
    import copy

    from earthpv.export import new_lead_mask

    if "placement_bins" not in table:
        raise ValueError("table has no placement_bins to split (derive with --by-placement)")
    if table.get("confidence_split"):
        raise ValueError(f"table is already split: {table['confidence_split']}")
    split = split or default_confidence_split()
    out = copy.deepcopy(table)
    dist = float(table.get("min_distance_m") or 100.0)
    gmask = _placement_group(cands["placement"].to_numpy()) == "ground"
    gc = cands[gmask].reset_index(drop=True)
    low = _placement_group(gc["placement"].to_numpy(), gc["confidence"].to_numpy(),
                           split) == LOWCONF_GROUP
    ref = mapped_attrs[_placement_group(mapped_attrs["placement"].to_numpy()) == "ground"]
    is_mapped = (~new_lead_mask(gc, ref, min_distance_m=dist) if len(gc) and not ref.empty
                 else np.zeros(len(gc), dtype=bool))
    idx = bin_index(gc["area_m2"].to_numpy())
    new: dict[str, list[dict]] = {"ground": [], LOWCONF_GROUP: []}
    counts = []
    for b, row in enumerate(table["placement_bins"]["ground"]):
        label = row["label"]
        sel_all = idx == b
        counts.append({"label": label, "stored_n": int(row["n_candidates"]),
                       "stored_mapped": int(row.get("n_mapped") or 0),
                       "recount_n": int(sel_all.sum()), "recount_mapped": int(is_mapped[sel_all].sum()),
                       "lowconf_n": int((sel_all & low).sum())})
        for g, m in (("ground", ~low), (LOWCONF_GROUP, low)):
            sel = sel_all & m
            n, k = int(sel.sum()), int(is_mapped[sel].sum())
            r = dict(row)
            r.update(n_candidates=n, n_mapped=k, mapped_frac=round(k / n, 4) if n else 0.0)
            group_pu = (p_unmapped_by_group or {}).get(g)
            ext = (group_pu or {}).get(label)
            if ext is not None and int(ext[0]) >= MIN_MANUAL_N:
                r.update(manual_n=int(ext[0]), manual_real=int(ext[1]),
                         p_unmapped=round(int(ext[1]) / int(ext[0]), 4),
                         p_unmapped_source="mastr-geolocated")
            elif group_pu is not None or row.get("p_unmapped_source", "none") in INTERIM_P_U_SOURCES:
                # measured for this group but too thin in this bin: the floor, as
                # derive_placement_tables does
                r.update(p_unmapped=0.0, manual_n=0, manual_real=0,
                         p_unmapped_source="interim-mapped-only-by-placement")
            else:
                raise ValueError(
                    f"ground bin {label} carries a measured p_unmapped "
                    f"({row.get('p_unmapped_source')}) for the unsplit population; measure it "
                    f"per group and pass p_unmapped_by_group")
            r["p_real"] = round(r["mapped_frac"] + (1.0 - r["mapped_frac"]) * r["p_unmapped"], 4)
            new[g].append(r)
    for g, bins in new.items():
        synthetic = {"seed": table.get("seed", SEED), "n_draws": table.get("n_draws", N_DRAWS),
                     "false_validated": table.get("false_validated", FALSE_VALIDATED_N),
                     "false_n": table.get("false_n", FALSE_N), "bins": bins}
        draws = posterior_draws(synthetic)
        for i, r in enumerate(bins):
            lo, hi = np.percentile(draws["p_real"][i], CI_PCT)
            r["p_real_lo"], r["p_real_hi"] = round(float(lo), 4), round(float(hi), 4)
    out["placement_bins"] = {"rooftop": table["placement_bins"]["rooftop"],
                             "ground": new["ground"], LOWCONF_GROUP: new[LOWCONF_GROUP]}
    out["confidence_split"] = dict(split)
    out["split_counts"] = counts
    if any(r.get("p_unmapped_source") == "mastr-geolocated"
           for bins in out["placement_bins"].values() for r in bins) \
            and out.get("status") == "interim-mapped-only":
        out["status"] = "register-calibrated-by-placement"
    return out


def write_table(table: dict, path: Path, allow_downgrade: bool = False) -> Path:
    path = Path(path)
    if path.exists() and not allow_downgrade:
        try:
            existing = yaml.safe_load(path.read_text())
        except Exception as e:  # noqa: BLE001 -- an unreadable old table must not block a write
            log.warning("Could not read %s to check for an evidence downgrade (%s)", path, e)
            existing = None
        if existing:
            lost = _table_evidence(existing) - _table_evidence(table)
            if lost:
                raise ValueError(
                    f"{path} already carries {sorted(lost)} and the table about to replace "
                    f"it does not. Re-derive with the inputs that produced it (--by-placement, "
                    "--glint-sample, --calibration-box, --manual-reviews, "
                    "--mastr-p-unmapped as applicable), or "
                    "pass --allow-downgrade to overwrite deliberately. See "
                    "capacity_calibration._table_evidence."
                )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(table, sort_keys=False))
    log.info("Wrote calibration table (%s) -> %s", table["status"], path)
    return path


def load_table(path: Path) -> dict:
    table = yaml.safe_load(Path(path).read_text())
    edges = tuple(float(e) for e in table["bin_edges_m2"])
    if edges != tuple(float(e) for e in BIN_EDGES_M2):
        raise ValueError(
            f"{path}: bin_edges_m2 {edges} do not match the study edges {BIN_EDGES_M2} - "
            "re-derive with `earthpv calibrate-candidates`"
        )
    return table


def candidate_p_real(
    area_m2: np.ndarray,
    table: dict,
    glint_consistent: np.ndarray | None = None,
    min_consistent: int = 2,
    placement: np.ndarray | None = None,
    fixed: np.ndarray | None = None,
    confidence: np.ndarray | None = None,
    judged: np.ndarray | None = None,
) -> np.ndarray:
    """Per-candidate P(real): the bin prior, Bayes-updated where glint evidence exists.

    `fixed` (NaN where absent) replaces the result outright for candidates priced by their
    own review rather than by a size bin: an admitted outline above the merge cap
    (`oversize_review`, `density.capacity_relevant_candidates` writes `p_real_fixed`).
    `judged` (NaN where absent) does the same for a lead below the cap a person judged
    (`lead_review`, `p_real_judged`: 1 solar, 0 not); unlike `fixed` it leaves the
    candidate's recall to its size bin (`candidate_recall` is not told about it).

    A glint-validated candidate (>= `min_consistent` mutually-consistent spike dates)
    gets posterior odds = prior odds * LR with LR = S_b / f - the same measured
    evidence weight the leads-side rank boost uses. Candidates without a validated
    fit keep the prior: absence of glint is weak evidence (~70% of real arrays never
    validate), mirroring the reward-only convention of `add_glint_prior`.

    `placement`, if given and `table` carries `placement_bins`
    (`derive_placement_tables`), looks the bin prior up in that candidate's OWN
    placement group's subtable instead of the pooled one -- see that function's
    docstring for why pooling understated ground-mount's false-positive rate. Falls
    back to the pooled `table["bins"]` for a table with no placement split (older
    tables, or an AOI not yet re-derived with `--by-placement`). A table with a
    `confidence_split` also needs the candidates' peak probability, `confidence`.
    """
    idx = bin_index(area_m2)
    if placement is not None and "placement_bins" in table:
        groups = _placement_group(placement, confidence, table.get("confidence_split"))
        prior = np.empty(len(idx), dtype=float)
        for g in table_groups(table):
            gm = groups == g
            if gm.any():
                gbins = table["placement_bins"][g]
                prior[gm] = np.array([gbins[b]["p_real"] for b in idx[gm]], dtype=float)
    else:
        prior = np.array([table["bins"][b]["p_real"] for b in idx], dtype=float)
    if glint_consistent is None:
        out = prior
    else:
        validated = np.asarray(glint_consistent) >= min_consistent
        lr = np.asarray(SENSITIVITY, dtype=float)[idx] / FALSE_FLOOR
        prior_c = prior.clip(1e-6, 1 - 1e-6)
        odds = prior_c / (1.0 - prior_c) * lr
        posterior = odds / (1.0 + odds)
        out = np.where(validated, posterior, prior)
    if fixed is not None:
        fixed = np.asarray(fixed, dtype=float)
        out = np.where(np.isnan(fixed), out, fixed)
    if judged is not None:
        judged = np.asarray(judged, dtype=float)
        out = np.where(np.isnan(judged), out, judged)
    return out


def candidate_recall(
    area_m2: np.ndarray, table: dict, floor: float = DEFAULT_RECALL_FLOOR,
    placement: np.ndarray | None = None,
    fixed: np.ndarray | None = None,
    confidence: np.ndarray | None = None,
) -> np.ndarray:
    """Per-candidate model recall for its size bin, clamped to `floor`.

    Bins whose recall was never measured (recall None / absent - pre-v2 tables)
    return 1.0: no correction rather than a made-up one. `placement` selects the
    candidate's own placement group's subtable when `table` carries
    `placement_bins` -- see `candidate_p_real`. A candidate with a `fixed` p_real (not
    NaN, see `candidate_p_real`) gets 1.0: its review measured precision only, so it is
    not scaled up to stand for installations nobody found.
    """
    if fixed is not None:
        fixed_mask = ~np.isnan(np.asarray(fixed, dtype=float))
        out = candidate_recall(area_m2, table, floor=floor, placement=placement,
                               confidence=confidence)
        return np.where(fixed_mask, 1.0, out)
    idx = bin_index(area_m2)
    if placement is not None and "placement_bins" in table:
        groups = _placement_group(placement, confidence, table.get("confidence_split"))
        per_row = np.empty(len(idx), dtype=float)
        for g in table_groups(table):
            gm = groups == g
            if gm.any():
                gbins = table["placement_bins"][g]
                per_bin = np.array(
                    [1.0 if row.get("recall") is None else float(row["recall"]) for row in gbins]
                )
                per_row[gm] = per_bin[idx[gm]]
    else:
        per_bin = np.array(
            [1.0 if row.get("recall") is None else float(row["recall"]) for row in table["bins"]]
        )
        per_row = per_bin[idx]
    return np.maximum(per_row, floor)
