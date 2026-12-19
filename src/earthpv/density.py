"""Per-building PV density and PyPSA-ready grid / admin-region aggregates.

The `infer -> postprocess -> export` chain produces *individual installation
candidates* for human OSM validation. This stage instead answers "how much PV sits
on the buildings of each area" - the input energy-system models (PyPSA / PyPSA-Earth)
actually consume. It runs entirely on the artifacts already on disk (per-cell
probability rasters + `candidates.parquet` + the VIDA building footprints); no GPU,
no retraining.

Two PV-area metrics are reported per building, because the model is deliberately
recall-first (many false positives) and neither number is unconditionally honest:

- **detected** (`*_det`): area of the thresholded, merged `candidates.parquet`
  polygons intersecting the footprint. Crisp, consistent with the human-facing
  product; the precision-honest floor.
- **expected** (`*_exp`): probability-weighted area, sum of per-pixel probability
  (above a small noise floor) times 100 m² over the footprint. Integrates
  sub-threshold signal; an upper-leaning expectation for sensitivity bands.

With a calibration table (capacity_calibration) two more estimators join at the
cell/region level: **calibrated** (`*_cal`, candidates weighted by a measured
P(real | size, glint)) and **recall-corrected** (`*_rc`, the calibrated area further
divided by the model's measured per-size-bin recall - a Horvitz-Thompson estimate of
the whole >= detection-floor population, with 90% credible intervals from posterior
draws over every calibration count; see `_candidate_uncertainty`).

Area becomes capacity through **two** constants, not one, because detected area means
two different things (capacity_calibration.DEFAULT_KWP_PER_M2_{MODULE,LAND}): a rooftop
detection is ~module area, a ground-mount detection is *site* area, of which only the
ground-cover ratio is module. Every all-PV estimator is therefore split by `placement`
before conversion (`_ratios`), and both constants carry lognormal priors that propagate
into the credible intervals (`_composed_mwp_draws`).

Candidates above `postprocess.MAX_CANDIDATE_M2` are excluded here (not from the leads
product): a single multi-km2 polygon is a merged false-positive sheet or a whole plant
site, and converting it as one installation's panel area is what let a handful of blobs
dominate a country total.

Three layers are written to `data/predictions/<aoi>/density/`:
  buildings.geoparquet  - one row per building carrying a PV signal
  grid.geoparquet/.csv  - one row per 0.1 deg cell (the pipeline's native grid)
  regions.*             - one row per Overture province (and optionally district)

Double counting is avoided at the source: adjacent per-cell rasters overlap by a
few pixels, so every building is assigned to exactly one cell by its representative
point, and each cell's building-independent raster sum is cropped to the canonical
0.1 deg box (see `cell_manifest`).
"""

from __future__ import annotations

import json
import logging
import urllib.request
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio
import rasterio.features
import rasterio.transform
from rasterio.warp import transform_bounds
from rasterio.windows import Window, from_bounds
from rasterio.windows import transform as window_transform
from shapely.geometry import box as shapely_box
from shapely.geometry import shape as shapely_shape
from tqdm import tqdm

from earthpv import overture
from earthpv.buildings import _iso3_for, fetch_vida_buildings
from earthpv.capacity_calibration import (
    DEFAULT_KWP_PER_M2_LAND,
    DEFAULT_KWP_PER_M2_MODULE,
)
from earthpv.compose import CELL_DEG, _aoi_boundary
from earthpv.config import Settings
from earthpv.labels import geodesic_area_m2, resolve_aoi
from earthpv.postprocess import MAX_CANDIDATE_M2

log = logging.getLogger(__name__)

PIXEL_M2 = 100.0  # 10 m x 10 m Sentinel-2 pixel
# Retained name for the rooftop/module constant (pv_capacity imports it); the ground-mount
# constant is DEFAULT_KWP_PER_M2_LAND. See capacity_calibration for both derivations.
DEFAULT_KWP_PER_M2 = DEFAULT_KWP_PER_M2_MODULE

# Additive per-cell columns summed up into region totals (never average ratios).
_SUM_COLS = [
    "n_buildings", "roof_area_m2", "n_pv_buildings",
    "pv_area_det_roof_m2", "pv_area_det_total_m2", "pv_area_det_roofcand_m2",
    "pv_area_cal_roof_m2", "pv_area_cal_total_m2", "pv_area_cal_roofcand_m2",
    "pv_area_exp_m2", "pv_area_exp_roof_m2",
    # A count, not an area: how many of a region's cells the expected-area instrument
    # actually covered. Summed like the areas so region rows carry their own coverage.
    "exp_covered",
]
# The subset of _SUM_COLS that describes the *candidate* population rather than the
# building/raster layers. These are recomputed from the (oversize-filtered) candidate
# frame by `candidate_cell_totals` on every run, so the filter takes effect without
# rebuilding the expensive per-cell partials; any copies in cached partials are dropped.
_CAND_COLS = [
    "pv_area_det_total_m2", "pv_area_det_roofcand_m2",
    "pv_area_cal_total_m2", "pv_area_cal_roofcand_m2",
]

# The OSM layer's ground cap and the screen evidence that lifts it, shared with
# scripts/prepare_national_osm_solar.py (derivation of the 5 km2 cap there) so the candidate
# side of the atlas applies the same rule as the Verified side: see
# `capacity_relevant_candidates`.
OSM_GROUND_MAX_M2 = 5_000_000.0
SCREEN_MIN_IMAGED_FRAC = 0.9
SCREEN_MIN_DET_FRAC = 0.5


def default_osm_screen_path(aoi: str | None) -> Path | None:
    """The ground-perimeter screen `run_country_compute.sh` writes before `density`
    (scripts/screen_osm_ground_perimeters.py), or None when this AOI has none."""
    if not aoi:
        return None
    p = Path("results") / f"{aoi}_osm_ground_screen" / "screen_full.csv"
    return p if p.exists() else None


def load_osm_screen(aoi: str | None) -> pd.DataFrame | None:
    p = default_osm_screen_path(aoi)
    if p is None:
        return None
    scr = pd.read_csv(p, usecols=["id", "imaged_frac", "det_frac"])
    log.info("OSM ground screen for %s: %s (%d perimeters)", aoi, p, len(scr))
    return scr.drop_duplicates("id")

# Building-density range (buildings/km2) spanned by every currently Rule-1-complete
# calibration quadrat -- 23 quadrats as of 2026-08-11 (widened from 22 quadrats,
# 277.75-5258.00, measured earlier the same day). Deliberately the FULL span, not just
# the subset `sub400_capacity.select_calibrated_quadrats` trusts for precision/coverage-
# ratio (narrower, because that selection drops quadrats for being poorly *calibrated*,
# not for having an untrustworthy *density measurement*): a quadrat like Quetta or Mardan
# is still real, Rule-1 ground truth about what building density looks like there, even
# where its roofclf precision is excluded elsewhere. This is the only ground truth this
# project has about how much the segmentation-based estimators (det/cal/rc, all floored
# at >=400 m2) actually miss -- see CLAUDE.md's "Sub-400 m2 instruments" section. A
# region/cell whose settlement density falls outside this range has NO calibration
# evidence either way: the flag below says so, it does not correct anything. Deliberately
# segmentation-only (`aggregate`'s `exp_source` gate) -- the fraction-head/roofclf
# sub-400 instrument is a separate, differently-calibrated product (`sub400_capacity.py`)
# and must not share this flag, but DOES share this same range for its own domain
# restriction (`sub400_capacity.national_cell_domain`) -- widening it here widens both
# simultaneously.
#
# The lower edge moved 553.40 -> 277.75 -> 141.00 -> 123.5 -> 48.5 across four widenings,
# 2026-08-11/13. `muzaffargarh_rural_wide_calib_2km` (4 km2, deliberately drawn to
# include open farmland alongside a village rather than tracing a settlement's built-up
# edge -- see CLAUDE.md for why two earlier attempts at a range-extending quadrat both
# landed INSIDE the existing range instead) set the first new floor at 277.75. A second
# quadrat picked the same way, `khairpur_rural_calib_2km` (4 km2, Khairpur District,
# Sindh -- chosen for geographic diversity from the Muzaffargarh-area quadrats),
# measured 141.00, pushing the floor down again. A third, `bahawalnagar_rural_calib_
# 4p00km2` (4 km2, Bahawalnagar District, Punjab -- hand-drawn in JOSM by the owner,
# shifted east from an originally-proposed plain square after a VIDA pre-check),
# measured 123.5 bldg/km2 -- lower than the pre-check's own square (49.5, at a
# location the owner's edit moved away from) but still below the floor it was meant to
# test, so it counts as a genuine widening by the same rule the first two used. A
# fourth, `nasirabad_rural_calib_2km` (4 km2, Nasirabad District, Balochistan -- this
# project's first confirmed-ZERO-installation Rule-1 quadrat, own density measured at
# 48.5 independent of that; see docs/issues/pakistan-calibration-boxes.md's Box 15 for
# why the zero is trusted), pushed the floor down again to 48.5, past a fifth quadrat
# added the same day, `tank_rural_calib_2km` (Tank District, Khyber Pakhtunkhwa, 55.75
# bldg/km2, inside the range but not itself the new floor). All four are genuine
# widenings, not recalibrations: together they grew the roofclf domain restriction from
# 163 to 2,957 of Pakistan's 4,463 national cells (3.7% -> 66.3% of cells, 24.5% ->
# 94.7% of national buildings) -- by far the largest single jump, since Pakistan's
# national building-density distribution turns out to have a lot of mass between 48.5
# and 123.5 bldg/km2.
CALIBRATED_BLDG_DENSITY_KM2 = (48.5, 5258.00)

# Per-AOI density domains. The module-level constant above stays Pakistan's, unchanged and
# still the default, so every existing Pakistani call site behaves exactly as before.
#
# The domain is NOT a property of the method, it is the density span of a country's own
# Rule-1-complete calibration quadrats, and the two countries barely overlap: France's
# fourteen hand-mapped communes run 17.5 bldg/km2 (Notre-Dame-de-Londres) to 390.8
# (Saint-Genis-Laval), an order of magnitude below Pakistan's dense end. Applying
# Pakistan's (48.5, 5258.00) to France would flag three genuinely-calibrated communes as
# "below the calibrated range" and would call the whole French urban population calibrated
# on the strength of Pakistani industrial quadrats.
#
# Saint-Gely-du-Fesc is excluded from France's range for the same reason it is excluded
# from every fit: the mapper marked it unfinished, so it is not Rule-1 complete.
CALIBRATED_BLDG_DENSITY_BY_AOI = {
    "pakistan": (48.5, 5258.00),
    "punjab": (48.5, 5258.00),
    "france": (17.5, 390.8),
    # Yemen's 23 Rule-1 areas, owner-mapped 2026-10-23 to 25: nine building boxes and, since
    # the owner's both-ways rule (2026-10-25), the 14 farm areas, from Abs (abs_f8, 93
    # buildings on 9 km2, no PV) at 10.33 bldg/km2 to Al Wehdah at 834.0, both from
    # results/yemen_calibration_quadrats.csv. Five areas sit below 42; several are confirmed
    # empty, which lets the sparse band's coverage ratio sit near zero where that was mapped.
    "yemen": (10.33, 834.0),
}


def calibrated_density_range(aoi: str | None = None) -> tuple[float, float]:
    """The building-density band this AOI's coverage-ratio fit was actually measured over.

    Falls back to Pakistan's band for an AOI with no entry, which is the historical
    behaviour, but warns: silently borrowing another country's domain is how a capacity
    figure ends up claiming calibration it does not have.
    """
    if aoi is None:
        return CALIBRATED_BLDG_DENSITY_KM2
    key = str(aoi).lower()
    if key in CALIBRATED_BLDG_DENSITY_BY_AOI:
        return CALIBRATED_BLDG_DENSITY_BY_AOI[key]
    log.warning(
        "AOI %r has no entry in CALIBRATED_BLDG_DENSITY_BY_AOI; falling back to Pakistan's "
        "(%.1f, %.1f) bldg/km2. Fit this AOI's own range from its Rule-1-complete quadrats "
        "before publishing a domain-restricted capacity figure for it.",
        aoi, *CALIBRATED_BLDG_DENSITY_KM2,
    )
    return CALIBRATED_BLDG_DENSITY_KM2


def _candidates_fingerprint(cand_path: Path, n_rows: int) -> dict:
    """Cheap, exact-enough identity of a candidates.parquet snapshot: file mtime/size
    catch essentially any rewrite (in-place edits, OSM-geometry-replace, a fresh
    postprocess run), `n_rows` catches the one pathological case where a rewrite
    preserves both by coincidence. Stored alongside cached cell partials so a later
    run can tell whether they still match -- see the `RuntimeError`s in `run_density`.
    """
    st = cand_path.stat()
    return {"path": str(cand_path), "mtime": st.st_mtime, "size": st.st_size, "n_rows": n_rows}


def _dedup_osm_oversize(over_osm: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Dissolve OSM-sourced oversize candidates that describe the same real
    installation more than once, via `labels.dissolve_overlapping`.

    Measured 2026-08-10 (`docs/issues/pakistan-calibration-boxes.md`'s ground-mount
    validation): among 28 `geometry_source == "osm"` oversize candidates nationally, 4
    pairs geometrically overlap -- 3 are exact duplicates (same `osm_matched_id`,
    identical area) and 1 is Quaid-e-Azam Solar Park's own outer-envelope/member-way
    pair, which have DIFFERENT `osm_matched_id`s (`postprocess.replace_with_osm_geometry`
    matches each model candidate to its OWN nearest OSM feature independently, so an
    outer envelope and a way nested inside it can each survive as separate candidate
    rows describing the same site twice). Unlike a keep-only-the-largest dedup (the
    original form of this function), this UNIONS the overlapping geometries -- QASP's
    member way sits only 77% inside its own plant perimeter, so keep-largest-drop-rest
    would silently lose the other 23% instead of counting it once.

    Returns a GeoDataFrame indexed by `over_osm`'s ORIGINAL index (one row per cluster
    -- the kept, now-dissolved representative) with `geometry`/`area_m2` updated to the
    union. Now that `postprocess.replace_with_osm_geometry` matches against an
    already-dissolved OSM reference (`labels.dissolve_overlapping`, wired in
    2026-08-10), new duplicate pairs of this shape should not recur going forward --
    this stays as a defense-in-depth backstop for candidates matched before that fix,
    or from a stale/un-refreshed OSM pull.
    """
    from earthpv.labels import dissolve_overlapping

    tagged = over_osm.assign(_orig_index=over_osm.index)
    dissolved = dissolve_overlapping(tagged, group_col=None)
    return dissolved.set_index("_orig_index")


def recorded_calibration_table(candidates_path: Path) -> dict | None:
    """The table `density` priced a run's candidates with, from the `meta.json` of the
    `density/` directory beside them, which is where the atlas reads it too. A run with a table
    of its own (another model's candidates) has outlines the checked-in table's review does not
    name. None when no table is recorded, leaving `load_oversize_admission` on the AOI's."""
    from earthpv import capacity_calibration as cc

    meta = Path(candidates_path).parent / "density" / "meta.json"
    recorded = json.loads(meta.read_text()).get("calibration") if meta.exists() else None
    return cc.load_table(Path(recorded)) if recorded and Path(recorded).exists() else None


def load_oversize_admission(
    aoi: str | None, cands: gpd.GeoDataFrame, table: dict | None = None,
    max_candidate_m2: float = MAX_CANDIDATE_M2,
) -> pd.DataFrame | None:
    """Which model outlines above the merge cap a manual review admits to capacity.

    Driven by the AOI's calibration table (`capacity_calibration.OVERSIZE_REVIEW_KEY`); None
    when the table carries no review, which is every country but those that measured it, so
    their cap is unchanged. The pool is the one the review drew from: model-drawn outlines
    (`geometry_source != "osm"`) above `max_candidate_m2` that are new leads against the
    review's `mapped_reference` at its `min_distance_m` (`export.new_lead_mask`, the
    export's own rule).

    **Admitted are only the outlines a person judged solar (owner, 2026-11-01)**: those with
    a `pv` verdict in the block's `review_csv`, matched by `candidate_index` and checked by
    area, each whole (`p_real_fixed` 1, stratum `reviewed`). An outline nobody has judged
    stays out of capacity, as does one judged not solar, until it is mapped in OSM, when
    the map counts it and its verdict rests. A verdict naming an outline these candidates do
    not hold at that area is an error: the review describes another candidate file. Returns
    `p_real_fixed` and `oversize_stratum` indexed like
    `cands`, for `capacity_relevant_candidates(..., oversize_admission=...)`; None when no
    outline is admitted.

    **And the leads below the cap a person judged (`lead_review`, owner, 2026-11-10)**, in
    the same frame as column `p_real_judged` (solar 1 on the ground and 1/2.5 on a roof, not
    solar 0; NaN on a blob row, as
    `p_real_fixed` is NaN on a lead row): `_lead_verdicts`. Every caller passes this frame
    on, so each one prices the verdicts without a change of its own.
    """
    from earthpv import capacity_calibration as cc

    if not aoi or cands.empty:
        return None
    if table is None:
        path = cc.default_table_path(aoi)
        if not path.exists():
            return None
        table = cc.load_table(path)
    parts = [f for f in (_blob_admission(aoi, cands, table, max_candidate_m2),
                         _lead_verdicts(aoi, cands, table, max_candidate_m2)) if f is not None]
    if not parts:
        return None
    out = pd.concat(parts)
    for col in ("oversize_stratum", "p_real_fixed", "p_real_judged"):
        if col not in out.columns:
            out[col] = None if col == "oversize_stratum" else np.nan
    return out


def judged_of(cands: pd.DataFrame) -> np.ndarray | None:
    """A frame's `p_real_judged` for `candidate_p_real(judged=...)`; None when it has none."""
    return cands["p_real_judged"].to_numpy(float) if "p_real_judged" in cands.columns else None


def _blob_admission(aoi: str, cands: gpd.GeoDataFrame, table: dict | None,
                    max_candidate_m2: float) -> pd.DataFrame | None:
    """The outlines above the cap judged solar, as `load_oversize_admission` describes."""
    from earthpv import capacity_calibration as cc

    block = (table or {}).get(cc.OVERSIZE_REVIEW_KEY)
    if not block:
        return None
    if float(block.get("max_candidate_m2", max_candidate_m2)) != float(max_candidate_m2):
        raise ValueError(
            f"{aoi}: the oversize review was drawn above {block['max_candidate_m2']:.0f} m2, "
            f"this run caps at {max_candidate_m2:.0f} m2 -- the review does not describe it")
    from earthpv.export import new_lead_mask

    src = cands.get("geometry_source", pd.Series("model", index=cands.index)).fillna("model")
    pool = cands[(cands["area_m2"].to_numpy(float) > max_candidate_m2) & (src != "osm").to_numpy()]
    if pool.empty:
        return None
    ref = gpd.read_parquet(block["mapped_reference"])[["geometry"]]
    new = new_lead_mask(pool, ref, min_distance_m=float(block["min_distance_m"]))
    pool = pool[new]
    # `excluded_regions` kept the sampled share out of regions where the review found
    # terrain, not parks; a person's verdict on one outline outranks it, so it no longer
    # filters what is admitted.
    rev = pd.read_csv(block["review_csv"])
    pv = rev[rev["verdict"].fillna("") == "pv"]
    known = pv["candidate_index"].isin(cands.index)
    if not known.all():
        raise ValueError(
            f"{aoi}: {int((~known).sum())} outlines judged solar in {block['review_csv']} are "
            "not in this run's candidates (another candidate file?)")
    area = cands.loc[pv["candidate_index"], "area_m2"].to_numpy(float)
    if not np.allclose(area, pv["area_m2"].to_numpy(float), rtol=1e-6, atol=1.0):
        raise ValueError(f"{aoi}: {block['review_csv']}: a reviewed outline's area differs "
                         "from the candidate it names (another candidate file?)")
    pv = pv[pv["candidate_index"].isin(pool.index)]  # the rest are mapped since
    if pv.empty:
        return None
    p = cc.oversize_review_p_real(block)
    return pd.DataFrame({"oversize_stratum": "reviewed", "p_real_fixed": p["reviewed"]},
                        index=pd.Index(pv["candidate_index"].to_numpy(), name=pool.index.name))


def _lead_verdicts(aoi: str, cands: gpd.GeoDataFrame, table: dict | None,
                   max_candidate_m2: float) -> pd.DataFrame | None:
    """`p_real_judged` for every lead below the cap with a `pv` or `not_pv` verdict in the
    `lead_review` block's `review_csv` (`scripts/oversize_review.py --kind large`).

    The pool is the one the review drew from: model-drawn outlines from the block's
    `min_area_m2` up to the cap that are new leads against its `mapped_reference` at its
    `min_distance_m`. A judged lead that has been mapped since leaves the pool: the map
    counts it, its candidate is priced by its bin again, and its verdict rests. A verdict
    naming an outline these candidates do not hold at that area is an error, as for blobs.
    An unsure or blank verdict changes nothing. A `pv` lead on a roof is priced at
    1/`rooftop_outline_ratio` (the model's roof outline over its array: the run's own ratio
    where `scripts/lead_roof_ratio.py` measured it, else 2.5), on the ground at 1; `not_pv`
    at 0."""
    from earthpv import capacity_calibration as cc

    block = (table or {}).get(cc.LEAD_REVIEW_KEY)
    if not block:
        return None
    if float(block.get("max_candidate_m2", max_candidate_m2)) != float(max_candidate_m2):
        raise ValueError(
            f"{aoi}: the large installation review was drawn below {block['max_candidate_m2']:.0f}"
            f" m2, this run caps at {max_candidate_m2:.0f} m2 -- the review does not describe it")
    from earthpv.export import new_lead_mask

    rev = pd.read_csv(block["review_csv"])
    judged = rev[rev["verdict"].fillna("").isin(("pv", "not_pv"))]
    if judged.empty:
        return None
    known = judged["candidate_index"].isin(cands.index)
    if not known.all():
        raise ValueError(
            f"{aoi}: {int((~known).sum())} judged outlines in {block['review_csv']} are not in "
            "this run's candidates (another candidate file?)")
    area = cands.loc[judged["candidate_index"], "area_m2"].to_numpy(float)
    if not np.allclose(area, judged["area_m2"].to_numpy(float), rtol=1e-6, atol=1.0):
        raise ValueError(f"{aoi}: {block['review_csv']}: a judged outline's area differs from "
                         "the candidate it names (another candidate file?)")
    src = cands.get("geometry_source", pd.Series("model", index=cands.index)).fillna("model")
    a = cands["area_m2"].to_numpy(float)
    pool = cands[(a >= float(block["min_area_m2"])) & (a <= max_candidate_m2)
                 & (src != "osm").to_numpy()]
    pool = pool[pool.index.isin(judged["candidate_index"])]
    if pool.empty:
        return None
    ref = gpd.read_parquet(block["mapped_reference"])[["geometry"]]
    pool = pool[new_lead_mask(pool, ref, min_distance_m=float(block["min_distance_m"]))]
    judged = judged[judged["candidate_index"].isin(pool.index)]  # the rest are mapped since
    if judged.empty:
        return None
    ratio = float(block.get("rooftop_outline_ratio", cc.LEAD_ROOF_OUTLINE_RATIO))
    if not ratio >= 1.0:
        raise ValueError(f"{aoi}: lead_review rooftop_outline_ratio {ratio} is below 1")
    roof = (cands.loc[judged["candidate_index"], "placement"].astype(str).to_numpy() == "rooftop"
            if "placement" in cands.columns else np.zeros(len(judged), bool))
    pv = judged["verdict"].to_numpy() == "pv"
    return pd.DataFrame(
        {"p_real_judged": np.where(pv, np.where(roof, 1.0 / ratio, 1.0), 0.0)},
        index=pd.Index(judged["candidate_index"].to_numpy(), name=cands.index.name))


def capacity_relevant_candidates(
    cands: gpd.GeoDataFrame, max_candidate_m2: float = MAX_CANDIDATE_M2,
    osm_screen: pd.DataFrame | None = None,
    oversize_admission: pd.DataFrame | None = None,
) -> tuple[gpd.GeoDataFrame, dict]:
    """The candidate population that actually earns capacity.

    A multi-km2 contiguous polygon is a merged false-positive sheet or a whole plant
    site, not one installation's panel area, and unfiltered they dominated the
    Pakistan country total (see `postprocess.MAX_CANDIDATE_M2`) -- kept in
    `candidates.parquet` for the human-validated leads product, excluded HERE only.

    EXCEPT a candidate whose `geometry_source` is "osm": that shape is the real,
    human-mapped OSM footprint (`postprocess.replace_with_osm_geometry`), not a
    `polygonize_chips`-merged blob, so it cannot be the unconstrained-false-positive-
    sheet failure mode this filter exists to catch, regardless of its area. Measured
    2026-08-10 against the two ground-mount calibration boxes
    (`docs/issues/pakistan-calibration-boxes.md`): Quaid-e-Azam Solar Park's true
    footprint was captured almost exactly by two now-exempted OSM-matched candidates
    that were previously dropped entirely, leaving only a 13,086 m2 fragment (0.15% of
    true area) counted. Exempting them first requires deduping OSM-sourced oversize
    candidates that geometrically overlap (`_dedup_osm_oversize`) -- even with
    `labels.dissolve_overlapping` now applied to the OSM reference before matching
    (2026-08-10), a candidate matched under the old, un-dissolved reference (or from a
    stale OSM pull) can still carry this shape.

    Returns `(filtered_cands, stats)`. `stats` is exactly the set of keys
    `run_density`'s `meta.json` records for this step
    (`n_oversize_excluded`/`oversize_area_m2`/`n_osm_oversize_exempted`/
    `osm_oversize_exempted_area_m2`/`n_osm_oversize_dedup_dropped`/
    `osm_oversize_dedup_dropped_area_m2`) -- shared so `atlas.build_evidence_atlas`'s
    OSM-matched/unmatched split uses IDENTICAL population logic to what actually earns
    capacity, rather than matching against candidates this function would exclude (a
    real bug otherwise: an OSM installation matched only by a non-exempt oversize blob
    would be marked "already found by the model" while contributing zero to the
    model's own capacity number -- measured 2026-08-10 at 1,704 MWp nationally).

    **Two limits on the exemption (2026-10-11, see docs/results/india.md), both mirroring rules
    the OSM layer (`scripts/prepare_national_osm_solar.py`) already applies to Verified:**

    - An exempted outline is a SITE, so it is never `rooftop`: `postprocess` places a
      candidate by its VIDA overlap, and VIDA traces a park's panel rows as buildings.
      India had 101 park outlines (50.5 km2) placed `rooftop`, converting at the module
      constant and the rooftop `p_real`, 2.3x what the same outline earns as ground --
      2,891 of the 4,109 MWp of rooftop segmentation. The OSM layer reclassifies a
      `rooftop` feature above the same cap to ground; this does the same.
    - With `osm_screen` (the ground-perimeter screen, `load_osm_screen`), an exempted
      outline above `OSM_GROUND_MAX_M2` that fails the screen's evidence (imaged
      >= `SCREEN_MIN_IMAGED_FRAC` and detected >= `SCREEN_MIN_DET_FRAC`) is credited at
      its DETECTED share only: `area_m2` becomes outline area x `det_frac`, the share of
      the imaged part the model lights up, applied to the whole outline (an unimaged
      part is a compose gap, not evidence of absence), and an outline with nothing
      imaged earns nothing. Without it, an outline the gate drops from Verified came
      back into Best whole: India's Khavda RE Park (88.3 km2, 19% detected) and NTPC
      Khavda (62.0 km2, 22%) were 3,789 MWp of Best against zero in Verified. Refusing
      the exemption instead would zero them, since the model's own polygons there are
      merged blobs above the cap. Geometry is kept (it decides the cell and the OSM
      match); only the credited area shrinks. Since 2026-10-28 the Verified layer carries
      the same outline at the same share (`prepare_national_osm_solar.py`'s
      `screen_credit`) rather than dropping it: here the size bin's `p_real` still applies,
      so on its own this figure is about half the credited area, and Best takes the
      Verified one through its per-cell floor.

    **And model outlines a person judged solar (2026-10-28, docs/results/india.md; one by
    one since 2026-11-01).** With `oversize_admission` (`load_oversize_admission`, present
    only where the AOI's calibration table carries an `oversize_review`), a model-drawn
    outline above the cap with no mapped solar nearby and a `pv` verdict is kept, placed as
    ground, and carries `p_real_fixed` (1) and `oversize_stratum` (`reviewed`). An outline
    nobody has judged stays out. Callers that only describe the size-bin population
    (`calibrate-candidates`) do not pass it.
    """
    stats = {
        "n_oversize_excluded": 0, "oversize_area_m2": 0.0,
        "n_osm_oversize_exempted": 0, "osm_oversize_exempted_area_m2": 0.0,
        "n_osm_oversize_dedup_dropped": 0, "osm_oversize_dedup_dropped_area_m2": 0.0,
        "n_osm_oversize_roof_to_ground": 0, "osm_oversize_roof_to_ground_area_m2": 0.0,
        "osm_screen_applied": osm_screen is not None,
        "n_osm_oversize_screen_limited": 0, "osm_oversize_screen_outline_area_m2": 0.0,
        "osm_oversize_screen_credited_area_m2": 0.0,
        "n_oversize_admitted": 0, "oversize_admitted_area_m2": 0.0,
    }
    if not max_candidate_m2 or cands.empty:
        return cands, stats
    cands = cands.copy()
    over = pd.Series(cands["area_m2"].to_numpy(float) > max_candidate_m2, index=cands.index)
    geometry_source = cands.get(
        "geometry_source", pd.Series("model", index=cands.index)
    ).fillna("model")
    is_osm_over = over & (geometry_source == "osm")
    exempt = pd.Series(False, index=cands.index)
    if is_osm_over.any():
        osm_over = cands[is_osm_over]
        dissolved = _dedup_osm_oversize(osm_over)
        stats["n_osm_oversize_dedup_dropped"] = int(len(osm_over) - len(dissolved))
        stats["osm_oversize_dedup_dropped_area_m2"] = float(
            osm_over["area_m2"].sum() - dissolved["area_m2"].sum()
        )
        # Write the dissolved (unioned) geometry/area back onto the surviving
        # representative row -- a partial (not fully nested) overlap would otherwise
        # silently lose whichever part of the smaller geometry sits outside the
        # larger one, understating this candidate's true area.
        cands.loc[dissolved.index, "geometry"] = dissolved.geometry.to_numpy()
        cands.loc[dissolved.index, "area_m2"] = dissolved["area_m2"].to_numpy()
        exempt.loc[dissolved.index] = True
        if "placement" in cands.columns:
            roof = cands.loc[dissolved.index, "placement"].astype(str) == "rooftop"
            roof_ix = roof.index[roof.to_numpy()]
            stats["n_osm_oversize_roof_to_ground"] = int(len(roof_ix))
            stats["osm_oversize_roof_to_ground_area_m2"] = float(cands.loc[roof_ix, "area_m2"].sum())
            cands.loc[roof_ix, "placement"] = "ground_adjacent"
            if len(roof_ix):
                log.warning(
                    "OSM-oversize: %d exempted outlines (%.2f km2) placed `rooftop` by VIDA "
                    "overlap reclassified as ground -- a site, not a roof",
                    len(roof_ix), stats["osm_oversize_roof_to_ground_area_m2"] / 1e6,
                )
        if osm_screen is not None:
            exempted = cands.loc[dissolved.index]
            scr = osm_screen.set_index("id")
            mid = exempted.get("osm_matched_id", pd.Series(None, index=exempted.index))
            imaged = mid.map(scr["imaged_frac"]).astype(float)
            det = mid.map(scr["det_frac"]).astype(float)
            passes = (imaged >= SCREEN_MIN_IMAGED_FRAC) & (det >= SCREEN_MIN_DET_FRAC)
            limited = (exempted["area_m2"].to_numpy(float) > OSM_GROUND_MAX_M2) & ~passes.to_numpy()
            lim_ix = exempted.index[limited]
            if len(lim_ix):
                outline = cands.loc[lim_ix, "area_m2"].to_numpy(float)
                credited = outline * det.loc[lim_ix].fillna(0.0).to_numpy()
                cands.loc[lim_ix, "area_m2"] = credited
                stats["n_osm_oversize_screen_limited"] = int(len(lim_ix))
                stats["osm_oversize_screen_outline_area_m2"] = float(outline.sum())
                stats["osm_oversize_screen_credited_area_m2"] = float(credited.sum())
                exempt.loc[lim_ix[credited <= 0]] = False   # nothing imaged: excluded below
                log.warning(
                    "OSM-oversize: %d exempted outlines above %.0f km2 fail the ground screen "
                    "(imaged >= %.0f%% and detected >= %.0f%%) -- credited at their detected "
                    "share, %.2f of %.2f km2 (the Verified layer credits them at the same share)",
                    len(lim_ix), OSM_GROUND_MAX_M2 / 1e6, 100 * SCREEN_MIN_IMAGED_FRAC,
                    100 * SCREEN_MIN_DET_FRAC, credited.sum() / 1e6, outline.sum() / 1e6,
                )
        stats["n_osm_oversize_exempted"] = int(len(dissolved))
        stats["osm_oversize_exempted_area_m2"] = float(dissolved["area_m2"].sum())
        if stats["n_osm_oversize_dedup_dropped"]:
            log.warning(
                "OSM-oversize dedup: %d/%d geometrically-overlapping OSM-sourced "
                "oversize candidates (%.2f km2) dropped as redundant matches for an "
                "already-counted installation",
                stats["n_osm_oversize_dedup_dropped"], len(osm_over),
                stats["osm_oversize_dedup_dropped_area_m2"] / 1e6,
            )
    # Model outlines above the cap that a person judged solar (`load_oversize_admission`):
    # new leads, priced whole rather than by a size bin, and always a site (ground) for the
    # same reason an exempted OSM outline is.
    has_blobs = (oversize_admission is not None and len(oversize_admission)
                 and oversize_admission["p_real_fixed"].notna().any())
    if has_blobs:
        from earthpv.capacity_calibration import OVERSIZE_STRATA
        adm = oversize_admission.reindex(cands.index)
        admitted = over & ~is_osm_over & adm["p_real_fixed"].notna()
        cands["p_real_fixed"] = np.where(admitted, adm["p_real_fixed"], np.nan)
        cands["oversize_stratum"] = np.where(admitted, adm["oversize_stratum"], None)
        if "placement" in cands.columns:
            cands.loc[admitted, "placement"] = "ground_adjacent"
        exempt |= admitted
        stats["n_oversize_admitted"] = int(admitted.sum())
        stats["oversize_admitted_area_m2"] = float(cands.loc[admitted, "area_m2"].sum())
        for s in OVERSIZE_STRATA:
            m = admitted & (cands["oversize_stratum"] == s)
            stats[f"n_oversize_admitted_{s}"] = int(m.sum())
            stats[f"oversize_admitted_{s}_area_m2"] = float(cands.loc[m, "area_m2"].sum())
        log.warning(
            "Oversize review: %d model outlines above %.0f m2 (%.2f km2) with no mapped solar "
            "nearby ADMITTED to capacity, each judged solar by a person",
            stats["n_oversize_admitted"], max_candidate_m2,
            stats["oversize_admitted_area_m2"] / 1e6,
        )
    # Leads below the cap a person judged (`_lead_verdicts`): their size bin's P(real) is
    # replaced by the verdict (`p_real_judged`), their placement and recall stay their own.
    # They stay in the frame either way, so `process_cell` keeps the candidate set its
    # cached partials were built from, and the detected-area columns (`*_det`) keep them:
    # a verdict says what the outline is, not what the model drew.
    if (oversize_admission is not None and len(oversize_admission)
            and "p_real_judged" in oversize_admission.columns
            and oversize_admission["p_real_judged"].notna().any()):
        jud = oversize_admission["p_real_judged"].reindex(cands.index)
        judged = ~over & ~(geometry_source == "osm") & jud.notna()
        if judged.any():
            cands["p_real_judged"] = np.where(judged, jud, np.nan)
            pv = judged & (cands["p_real_judged"] > 0)
            stats["n_lead_judged_pv"] = int(pv.sum())
            stats["lead_judged_pv_area_m2"] = float(cands.loc[pv, "area_m2"].sum())
            # A roof lead counts 1/rooftop_outline_ratio of its outline (`_lead_verdicts`).
            stats["lead_judged_pv_credited_area_m2"] = float(
                (cands.loc[pv, "area_m2"] * cands.loc[pv, "p_real_judged"]).sum())
            stats["n_lead_judged_not_pv"] = int((judged & ~pv).sum())
            stats["lead_judged_not_pv_area_m2"] = float(cands.loc[judged & ~pv, "area_m2"].sum())
            log.warning(
                "Large installation review: %d leads below %.0f m2 judged solar (%.2f km2 of "
                "outline, %.2f km2 credited) and %d not (%.2f km2) priced by the verdict instead "
                "of their size bin's P(real)",
                stats["n_lead_judged_pv"], max_candidate_m2,
                stats["lead_judged_pv_area_m2"] / 1e6,
                stats["lead_judged_pv_credited_area_m2"] / 1e6, stats["n_lead_judged_not_pv"],
                stats["lead_judged_not_pv_area_m2"] / 1e6,
            )
    drop = over & ~exempt
    stats["n_oversize_excluded"] = int(drop.sum())
    stats["oversize_area_m2"] = float(cands.loc[drop, "area_m2"].sum())
    if stats["n_oversize_excluded"]:
        log.warning(
            "Excluding %d/%d oversize candidates (> %.0f m2) from capacity: %.1f%% of "
            "candidate area, largest %.2f km2 -- separately, %d OSM-verified oversize "
            "candidates (%.2f km2) EXEMPTED from this exclusion instead (see above)",
            stats["n_oversize_excluded"], len(cands), max_candidate_m2,
            100.0 * stats["oversize_area_m2"] / max(float(cands["area_m2"].sum()), 1e-9),
            float(cands.loc[drop, "area_m2"].max()) / 1e6,
            stats["n_osm_oversize_exempted"], stats["osm_oversize_exempted_area_m2"] / 1e6,
        )
    return cands[~drop].reset_index(drop=True), stats


def priced_candidates(
    aoi: str, cands: gpd.GeoDataFrame, table: dict | None,
    max_candidate_m2: float = MAX_CANDIDATE_M2,
) -> tuple[gpd.GeoDataFrame, dict]:
    """The candidate population `run_density` prices, with its `p_real`: the blob filter
    and review admission of `capacity_relevant_candidates`, then the table's precision.

    The same steps `run_density` takes, gathered for callers that re-bin a finished run
    onto another grid (`earthpv.combine`); `run_density` keeps its own inline sequence so
    its per-building partials are built exactly as before. `combine` checks the two agree
    by reproducing the run's own grid totals from this frame before it uses it.
    """
    from earthpv import capacity_calibration as cc

    cands, stats = capacity_relevant_candidates(
        cands, max_candidate_m2, osm_screen=load_osm_screen(aoi),
        oversize_admission=load_oversize_admission(aoi, cands, table, max_candidate_m2))
    if table is not None and not cands.empty:
        glint = cands.get("glint_consistent")
        cands["p_real"] = cc.candidate_p_real(
            cands["area_m2"].to_numpy(), table,
            glint_consistent=None if glint is None else glint.to_numpy(),
            placement=cands["placement"].astype(str).to_numpy()
            if "placement" in cands.columns else None,
            fixed=cands["p_real_fixed"].to_numpy() if "p_real_fixed" in cands.columns else None,
            confidence=cands["confidence"].to_numpy(float)
            if "confidence" in cands.columns else None,
            judged=judged_of(cands),
        )
    return cands, stats


def candidate_estimates(
    cands: gpd.GeoDataFrame, table: dict | None, origin: tuple[float, float],
    manifest_cells: set[str], recall_floor: float, kwp_module: float, kwp_land: float,
    country=None,
) -> pd.DataFrame:
    """One row per priced candidate: where it is and what it adds, so a finished run can be
    re-binned onto any grid and split at any border without re-running `density`.

    `cell` is this AOI's own cell (by representative point, as every cell total assigns
    it), `gcell` the global cell (`earthpv.global_grid`), `in_manifest` whether `density`
    counted it at all, and `in_country` whether the point lies inside `country` (the AOI's
    border; None when it is unknown). A border cell is kept whole by
    `clip_manifest_to_boundary`, so a country's own total includes the detections on the
    far side of its border; `in_country` is what lets a combined atlas count each of them
    once. `est_kwp_rc` is the point recall-corrected capacity: rooftop-placed at the module
    constant, the rest at the land constant, exactly as `_ratios` converts cell totals.
    """
    from earthpv import capacity_calibration as cc
    from earthpv import global_grid

    if cands.empty:
        return pd.DataFrame()
    reps = cands.geometry.representative_point()
    x, y = reps.x.to_numpy(), reps.y.to_numpy()
    minx, miny = origin
    ix = np.floor((x - minx) / CELL_DEG).astype(int)
    iy = np.floor((y - miny) / CELL_DEG).astype(int)
    cell = np.array([f"{i:04d}_{j:04d}" for i, j in zip(ix, iy)], dtype=object)
    area = cands["area_m2"].to_numpy(float)
    placement = (cands["placement"].astype(str).to_numpy()
                 if "placement" in cands.columns else np.full(len(cands), "unknown", object))
    roof = placement == "rooftop"
    p_real = cands["p_real"].to_numpy(float) if "p_real" in cands.columns else np.ones(len(cands))
    fixed = cands["p_real_fixed"].to_numpy(float) if "p_real_fixed" in cands.columns else None
    confidence = cands["confidence"].to_numpy(float) if "confidence" in cands.columns else None
    if table is not None:
        recall = cc.candidate_recall(
            area, table, floor=recall_floor,
            placement=placement if "placement" in cands.columns else None,
            fixed=fixed, confidence=confidence)
        rc_area = area * p_real / recall
    else:
        recall = np.full(len(cands), np.nan)
        rc_area = np.full(len(cands), np.nan)
    if country is not None:
        import shapely

        in_country = shapely.contains_xy(country, x, y)
    else:
        in_country = np.full(len(cands), None, dtype=object)
    out = pd.DataFrame({
        "candidate_row": cands.index.to_numpy(),
        "x": x, "y": y, "cell": cell,
        "gcell": global_grid.names_for_points(x, y),
        "in_manifest": np.isin(cell, list(manifest_cells)),
        "in_country": in_country,
        "area_m2": area, "placement": placement,
        "confidence": confidence if confidence is not None else np.nan,
        "p_real": p_real, "recall": recall, "rc_area_m2": rc_area,
        "est_kwp_rc": rc_area * np.where(roof, kwp_module, kwp_land),
        "admitted": ~np.isnan(fixed) if fixed is not None else False,
    })
    return out


def _completeness_flag(density_km2: pd.Series, aoi: str | None = None) -> pd.Series:
    """'below'/'in'/'above' the calibration quadrats' building-density range -- see
    `CALIBRATED_BLDG_DENSITY_KM2`. Below-range is the common case (rural Pakistan is far
    sparser than any hand-mapped quadrat) and is exactly where the recall correction's
    true miss rate is least known, not where it is worst; the label says "unmeasured",
    not "bad".

    An AOI with no band of its own gets `no_calibrated_range`, not a comparison against
    Pakistan's. `calibrated_density_range` falls back to Pakistan for backwards
    compatibility and warns, but a WARNING does not survive into the published CSV while
    a per-region label does: Zambia has no quadrats at all, and every one of its regions
    came out "below_calibrated_range" on 2026-09-13 -- which reads as a measured statement
    about a band that has never been fitted for that country."""
    if aoi is not None and str(aoi).lower() not in CALIBRATED_BLDG_DENSITY_BY_AOI:
        return pd.Series("no_calibrated_range", index=density_km2.index, dtype=object)
    lo, hi = calibrated_density_range(aoi)
    return pd.cut(
        density_km2.astype(float), bins=[-np.inf, lo, hi, np.inf],
        labels=["below_calibrated_range", "in_calibrated_range", "above_calibrated_range"],
    ).astype(str)


# --------------------------------------------------------------------------------------
# Cell bookkeeping
# --------------------------------------------------------------------------------------
def _grid_origin(aoi: str, cfg: dict, settings: Settings) -> tuple[float, float]:
    """The (minx, miny) origin of the 0.1 deg cell grid, replicating compose exactly.

    compose snaps the AOI boundary's lower-left to `grid_origin` (mod CELL_DEG); the
    canonical cell names inference wrote derive from this origin, so we must match it
    bit-for-bit to decode raster centres back to canonical (ix, iy).
    """
    boundary = _aoi_boundary(aoi, cfg, settings)
    bbox = tuple(boundary.total_bounds) if boundary is not None else tuple(cfg["bbox"])
    minx, miny = bbox[0], bbox[1]
    if cfg.get("grid_origin"):
        gx, gy = cfg["grid_origin"]
        minx = gx + np.floor((minx - gx) / CELL_DEG) * CELL_DEG
        miny = gy + np.floor((miny - gy) / CELL_DEG) * CELL_DEG
    return float(minx), float(miny)


def cell_manifest(prob_dir: Path, origin: tuple[float, float]) -> gpd.GeoDataFrame:
    """Map every probability raster to its canonical 0.1 deg cell, deduping overlaps.

    A handful of rasters carry legacy off-grid names (a different AOI's grid origin)
    whose coverage duplicates a canonical cell. We key on the raster *centre* under
    this AOI's origin, and where several rasters land in one cell keep the one whose
    filename already equals the canonical name (else the first). This is the single
    source of truth for which raster serves which cell.
    """
    minx, miny = origin
    rows = []
    for tif in sorted(Path(prob_dir).glob("*.tif")):
        with rasterio.open(tif) as src:
            w, s, e, n = transform_bounds(src.crs, "EPSG:4326", *src.bounds)
        cx, cy = (w + e) / 2, (s + n) / 2
        ix = int(np.floor((cx - minx) / CELL_DEG))
        iy = int(np.floor((cy - miny) / CELL_DEG))
        rows.append({"file": tif.stem, "path": str(tif), "ix": ix, "iy": iy})
    if not rows:
        raise FileNotFoundError(f"No probability rasters in {prob_dir}")

    df = pd.DataFrame(rows)
    df["cell"] = df.apply(lambda r: f"{r.ix:04d}_{r.iy:04d}", axis=1)
    kept, dropped = [], []
    for cell, grp in df.groupby("cell"):
        if len(grp) == 1:
            kept.append(grp.iloc[0])
            continue
        exact = grp[grp.file == cell]
        chosen = (exact.iloc[0] if len(exact) else grp.iloc[0])
        kept.append(chosen)
        dropped += [r.file for _, r in grp.iterrows() if r.path != chosen.path]
    if dropped:
        log.info("Deduped %d overlapping/off-grid rasters: %s", len(dropped), dropped)

    man = pd.DataFrame(kept).reset_index(drop=True)
    man["lon0"] = minx + man.ix * CELL_DEG
    man["lat0"] = miny + man.iy * CELL_DEG
    geom = [shapely_box(x, y, x + CELL_DEG, y + CELL_DEG) for x, y in zip(man.lon0, man.lat0)]
    return gpd.GeoDataFrame(man, geometry=geom, crs="EPSG:4326")


def clip_manifest_to_boundary(
    manifest: gpd.GeoDataFrame, aoi: str, cfg: dict, settings: Settings
) -> gpd.GeoDataFrame:
    """Drop cells that fall outside the AOI's own boundary.

    `cell_manifest` enumerates whatever probability rasters exist, and `infer` writes one
    for every composited cell, so anything `compose` built ends up in the capacity total.
    Until 2026-09-16 `compose._aoi_boundary` returned None for a `subtype: country` AOI
    with no `source_region`, which meant no border clip on either its building pass or its
    label pass -- so France, Zambia and Nigeria composited, inferred and then AGGREGATED
    cells outside the country. Measured on France: 795 of 6,774 cells, 11.7%, more than
    0.1 deg beyond the border (the whole lon -5.10 column is Atlantic and Spain, and the
    50.0-50.4N band is the Channel and England).

    Fixing compose stops new foreign cells being built. It does not remove the ones
    already on disk, and those are deliberately being kept for a future Europe-wide map,
    so the clip has to happen here too or a country's own total keeps counting its
    neighbours. This is the same class of error as the national OSM pulls that were only
    clipped to their borders on 2026-09-15 (CLAUDE.md, "A national OSM pull is not
    national until it is clipped to the border"), two stages further down.

    **`intersects`, not centroid-within.** A cell straddling the border holds real
    capacity on this side of it, and dropping it would understate a coastal or frontier
    province. The region join downstream is centroid-based, so a half-in cell contributes
    to the national grid without being claimed by a province -- the conservative pairing.

    A no-op where `_aoi_boundary` yields nothing (it then logs and keeps every cell),
    so an AOI whose boundary lookup fails degrades to the old behaviour rather than
    silently emptying its grid.
    """
    boundary = _aoi_boundary(aoi, cfg, settings)
    if boundary is None:
        log.warning(
            "No boundary for '%s' -> density cannot clip foreign cells; every inferred "
            "cell is counted, including any outside the country", aoi,
        )
        return manifest
    import shapely

    keep = shapely.intersects(boundary.geometry.union_all(), manifest.geometry.values)
    n_drop = int((~keep).sum())
    if n_drop:
        log.info(
            "Boundary clip: dropped %d of %d cells outside %s (%.1f%%); %d remain",
            n_drop, len(manifest), aoi, 100.0 * n_drop / len(manifest), int(keep.sum()),
        )
    if not keep.any():
        raise ValueError(
            f"Boundary clip removed every cell for '{aoi}'. The boundary and the cell grid "
            "disagree -- check division.iso3 and grid_origin before re-running."
        )
    return manifest[keep].reset_index(drop=True)


# --------------------------------------------------------------------------------------
# Per-cell zonal statistics
# --------------------------------------------------------------------------------------
def _canonical_window(src, lon0: float, lat0: float) -> Window:
    """Pixel window of the canonical 0.1 deg box within the raster (clipped to it).

    The raster is ~0.101 deg wide (overlaps its neighbours); cropping the
    building-independent expected-area sum to the exact box stops those overlap
    strips being counted in two cells.
    """
    w, s, e, n = transform_bounds(
        "EPSG:4326", src.crs, lon0, lat0, lon0 + CELL_DEG, lat0 + CELL_DEG
    )
    win = from_bounds(w, s, e, n, transform=src.transform).round_offsets().round_lengths()
    return win.intersection(Window(0, 0, src.width, src.height))


def per_building_raster_stats(
    bu_utm: gpd.GeoDataFrame, prob: np.ndarray, transform, min_prob: float,
    scale: float = 1.0,
) -> pd.DataFrame:
    """Expected PV area, pixel count and peak probability per building.

    Buildings are rasterized to their footprint pixels at native 10 m
    (`all_touched=False`); ~half of Pakistani footprints are sub-pixel and get zero
    pixels this way, so those fall back to the probability of their centroid pixel
    times the footprint area. Expected area is capped at the roof area (a 100 m2
    pixel overhangs a small roof).

    `prob` is whichever raster the caller chose as the expected-area instrument (see
    `process_cell`): segmentation class probability, or a fraction head's per-pixel PV
    coverage fraction. `scale` divides the summed area by a measured aggregate
    over-prediction factor and is applied *before* the roof-area cap.
    """
    n = len(bu_utm)
    out = pd.DataFrame(
        {"pv_area_exp_m2": np.zeros(n), "n_px": np.zeros(n, int), "pv_prob_max": np.zeros(n)}
    )
    if n == 0:
        return out
    roof = bu_utm["area_m2"].to_numpy(float)
    idx = rasterio.features.rasterize(
        ((g, i) for i, g in enumerate(bu_utm.geometry, start=1)),
        out_shape=prob.shape, transform=transform, fill=0, all_touched=False, dtype="int32",
    )
    flat = idx.ravel()
    weighted = np.where(prob >= min_prob, prob, 0.0).ravel()
    exp_px = np.bincount(flat, weights=weighted, minlength=n + 1)[1:]
    n_px = np.bincount(flat, minlength=n + 1)[1:]
    max_p = np.zeros(n + 1)
    np.maximum.at(max_p, flat, prob.ravel())
    max_p = max_p[1:]

    pv_area = exp_px * PIXEL_M2
    zero = n_px == 0
    if zero.any():
        pts = bu_utm.geometry.representative_point()
        xs, ys = pts.x.to_numpy()[zero], pts.y.to_numpy()[zero]
        rr, cc = rasterio.transform.rowcol(transform, xs, ys)
        rr = np.clip(np.asarray(rr), 0, prob.shape[0] - 1)
        cc = np.clip(np.asarray(cc), 0, prob.shape[1] - 1)
        p_c = prob[rr, cc]
        p_c = np.where(p_c >= min_prob, p_c, 0.0)
        pv_area[zero] = p_c * roof[zero]
        max_p[zero] = prob[rr, cc]
    if scale != 1.0:
        pv_area = pv_area / scale

    out["pv_area_exp_m2"] = np.minimum(pv_area, roof)
    out["n_px"] = n_px.astype(int)
    out["pv_prob_max"] = max_p
    return out


def per_building_detected(bu: gpd.GeoDataFrame, cands: gpd.GeoDataFrame) -> pd.DataFrame:
    """Thresholded PV area per building from the merged candidate polygons.

    For each candidate intersecting the cell, the footprint-candidate intersection
    area (geodesic) is added to every building it overlaps; the best-overlap
    candidate's confidence and placement are recorded. Area is capped at the roof.
    `pv_area_cal_m2` is the same sum with each candidate weighted by its `p_real`
    (capacity_calibration; 1.0 when uncalibrated, making cal == det).
    """
    n = len(bu)
    det = np.zeros(n)
    cal = np.zeros(n)
    conf = np.full(n, np.nan)
    placement = np.array([""] * n, dtype=object)
    best_area = np.zeros(n)
    if n == 0 or cands.empty:
        return pd.DataFrame(
            {"pv_area_det_m2": det, "pv_area_cal_m2": cal,
             "pv_conf_det": conf, "pv_placement": placement}
        )
    sindex = bu.sindex
    for cand in cands.itertuples():
        hits = sindex.query(cand.geometry, predicate="intersects")
        p_real = float(getattr(cand, "p_real", 1.0))
        for bi in hits:
            inter = geodesic_area_m2(bu.geometry.iloc[bi].intersection(cand.geometry))
            if inter <= 0:
                continue
            det[bi] += inter
            cal[bi] += inter * p_real
            if inter > best_area[bi]:
                best_area[bi] = inter
                conf[bi] = float(getattr(cand, "confidence", np.nan))
                placement[bi] = getattr(cand, "placement", "") or ""
    roof = bu["area_m2"].to_numpy(float)
    det = np.minimum(det, roof)
    cal = np.minimum(cal, roof)
    return pd.DataFrame({"pv_area_det_m2": det, "pv_area_cal_m2": cal,
                         "pv_conf_det": conf, "pv_placement": placement})


def candidate_cell_totals(
    cands: gpd.GeoDataFrame, origin: tuple[float, float], manifest_cells: set[str]
) -> pd.DataFrame:
    """Per-cell candidate-population areas, split into rooftop-placed and everything else.

    One row per cell that has candidates, with the four `_CAND_COLS`. Candidates are
    assigned to exactly one cell by representative point, matching how
    `_candidate_uncertainty` assigns them, so the point columns and the draw matrices
    describe the same population.

    The rooftop/other split is what makes the two-constant capacity conversion possible:
    `*_roofcand` converts at the module constant, the remainder (total minus roofcand,
    i.e. `ground_adjacent` + `no_building`) at the land constant. Deriving these here
    rather than in `process_cell` keeps them a pure function of the candidate frame handed
    in, so an oversize filter or a re-calibration takes effect on a plain re-run.
    """
    cols = ["cell", *_CAND_COLS]
    if cands.empty:
        return pd.DataFrame({c: pd.Series(dtype="float64") for c in cols}).astype({"cell": object})
    minx, miny = origin
    reps = cands.geometry.representative_point()
    ix = np.floor((reps.x.to_numpy() - minx) / CELL_DEG).astype(int)
    iy = np.floor((reps.y.to_numpy() - miny) / CELL_DEG).astype(int)
    cell = np.array([f"{i:04d}_{j:04d}" for i, j in zip(ix, iy)])

    area = cands["area_m2"].to_numpy(float)
    p_real = (
        cands["p_real"].to_numpy(float) if "p_real" in cands.columns else np.ones(len(cands))
    )
    roof = (
        cands["placement"].astype(str).to_numpy() == "rooftop"
        if "placement" in cands.columns else np.zeros(len(cands), bool)
    )
    df = pd.DataFrame({
        "cell": cell,
        "pv_area_det_total_m2": area,
        "pv_area_det_roofcand_m2": np.where(roof, area, 0.0),
        "pv_area_cal_total_m2": area * p_real,
        "pv_area_cal_roofcand_m2": np.where(roof, area * p_real, 0.0),
    })
    keep = df["cell"].isin(manifest_cells)
    if not keep.all():
        log.info("Cell totals: %d candidates outside manifest cells ignored", int((~keep).sum()))
    return df[keep].groupby("cell", as_index=False)[_CAND_COLS].sum()


def process_cell(
    row, cands: gpd.GeoDataFrame, con, iso3: str, min_prob: float,
    min_building_exp_m2: float, cells_dir: Path, force: bool,
    exp_source: str = "segmentation", exp_path: str | None = None, exp_scale: float = 1.0,
) -> None:
    """Resumable per-cell unit: write buildings partial + one summary row.

    Every raster read here serves the *expected-area* metric (`pv_area_exp_*`,
    `pv_prob_max`); the detected and calibrated columns come from candidate polygons.
    So `exp_path` swaps the instrument wholesale: pass a fraction head's per-pixel PV
    coverage raster for this cell and `pv_area_exp` becomes an integral of predicted
    coverage rather than of segmentation class probability. That is the estimator that
    can see sub-400 m2 arrays at all, because the segmentation model is trained with
    everything below `chips.MIN_PV_AREA` burned as ignore and therefore has no reason to
    put probability mass there. `exp_scale` divides by a measured aggregate
    over-prediction factor. When `exp_path` is None the segmentation raster is used, as
    before.
    """
    part = cells_dir / f"{row.cell}.parquet"
    summ = cells_dir / f"{row.cell}.summary.parquet"
    if part.exists() and summ.exists() and not force:
        return

    lon0, lat0 = float(row.lon0), float(row.lat0)
    # The cell's geographic footprint and CRS always come from the canonical (segmentation)
    # raster, so cell geometry and building assignment stay identical whichever instrument
    # supplies the expected-area values.
    with rasterio.open(row.path) as src:
        win = _canonical_window(src, lon0, lat0)
        prob = src.read(1, window=win).astype("float32") / 255.0
        win_tf = window_transform(win, src.transform)
        crs = src.crs
        grid_shape = (src.height, src.width)
        w4, s4, e4, n4 = transform_bounds(src.crs, "EPSG:4326", *src.bounds)
    # exp_covered: 1 when the chosen instrument actually supplied values for this cell.
    # In segmentation mode that is always true. In fraction mode the fraction run may
    # cover fewer cells than the segmentation run, and those cells' expected area is
    # *absent*, not zero -- aggregates must report the coverage, not average in the gap.
    exp_covered = 1
    if exp_source == "fraction":
        if exp_path is None:
            exp_covered = 0
            prob = np.zeros_like(prob)
        else:
            with rasterio.open(exp_path) as esrc:
                if esrc.crs != crs or (esrc.height, esrc.width) != grid_shape:
                    raise ValueError(
                        f"cell {row.cell}: expected-area raster {exp_path} is not on the "
                        f"same grid as {row.path} ({esrc.crs}/{(esrc.height, esrc.width)} "
                        f"vs {crs}/{grid_shape})"
                    )
                prob = esrc.read(1, window=win).astype("float32") / 255.0

    # Buildings whose representative point falls in this cell's canonical box only
    # (half-open) so each building nationwide is processed by exactly one cell.
    bu = fetch_vida_buildings((w4, s4, e4, n4), iso3, con=con).reset_index(drop=True)
    if not bu.empty:
        rp = bu.geometry.representative_point()
        in_box = (
            (rp.x >= lon0) & (rp.x < lon0 + CELL_DEG)
            & (rp.y >= lat0) & (rp.y < lat0 + CELL_DEG)
        )
        bu = bu[in_box.to_numpy()].reset_index(drop=True)

    # Candidates intersecting the cell, for the per-building detected area. Cell-level
    # candidate-population totals are NOT computed here - `candidate_cell_totals` derives
    # them from the whole candidate frame at aggregate time, so they always reflect the
    # current oversize filter rather than whatever was in force when a partial was written.
    box_geom = shapely_box(lon0, lat0, lon0 + CELL_DEG, lat0 + CELL_DEG)
    cand_hits = (
        cands.iloc[cands.sindex.query(box_geom, predicate="intersects")]
        if not cands.empty else cands
    )

    n_buildings = len(bu)
    roof_area = float(bu["area_m2"].sum()) if n_buildings else 0.0
    # Building-independent expected area over the cropped box (no overlap double-count).
    exp_cell = float(np.where(prob >= min_prob, prob, 0.0).sum() * PIXEL_M2) / exp_scale

    if n_buildings:
        rstats = per_building_raster_stats(
            bu.to_crs(crs), prob, win_tf, min_prob, scale=exp_scale
        )
        dstats = per_building_detected(bu, cand_hits)
        b = bu.copy()
        b["building_uid"] = [f"{row.cell}_{i:06d}" for i in range(n_buildings)]
        b["cell"] = row.cell
        rp = b.geometry.representative_point()
        b["lon"], b["lat"] = rp.x.to_numpy(), rp.y.to_numpy()
        b = b.rename(columns={"area_m2": "roof_area_m2"})
        b["pv_area_det_m2"] = dstats["pv_area_det_m2"].to_numpy()
        b["pv_area_cal_m2"] = dstats["pv_area_cal_m2"].to_numpy()
        b["pv_area_exp_m2"] = rstats["pv_area_exp_m2"].to_numpy()
        b["pv_prob_max"] = rstats["pv_prob_max"].round(3).to_numpy()
        b["pv_conf_det"] = dstats["pv_conf_det"].to_numpy()
        b["pv_placement"] = dstats["pv_placement"].to_numpy()
        b["pv_ratio_det"] = (b.pv_area_det_m2 / b.roof_area_m2.clip(lower=1e-6)).clip(upper=1.0)
        b["pv_ratio_exp"] = (b.pv_area_exp_m2 / b.roof_area_m2.clip(lower=1e-6)).clip(upper=1.0)
        keep = (b.pv_area_det_m2 > 0) | (b.pv_area_exp_m2 >= min_building_exp_m2)
        cols = [
            "building_uid", "cell", "geometry", "lon", "lat", "roof_area_m2", "bf_confidence",
            "pv_area_det_m2", "pv_area_cal_m2", "pv_area_exp_m2", "pv_ratio_det", "pv_ratio_exp",
            "pv_conf_det", "pv_prob_max", "pv_placement",
        ]
        signal = gpd.GeoDataFrame(b[keep][cols], geometry="geometry", crs="EPSG:4326")
        summary = {
            "n_buildings": n_buildings,
            "roof_area_m2": roof_area,
            "n_pv_buildings": int((b.pv_area_det_m2 > 0).sum()),
            "pv_area_det_roof_m2": float(b.pv_area_det_m2.sum()),
            "pv_area_cal_roof_m2": float(b.pv_area_cal_m2.sum()),
            "pv_area_exp_roof_m2": float(b.pv_area_exp_m2.sum()),
        }
    else:
        signal = gpd.GeoDataFrame(
            {c: [] for c in [
                "building_uid", "cell", "lon", "lat", "roof_area_m2", "bf_confidence",
                "pv_area_det_m2", "pv_area_cal_m2", "pv_area_exp_m2", "pv_ratio_det",
                "pv_ratio_exp", "pv_conf_det", "pv_prob_max", "pv_placement"]},
            geometry=[], crs="EPSG:4326",
        )
        summary = {
            "n_buildings": 0, "roof_area_m2": 0.0, "n_pv_buildings": 0,
            "pv_area_det_roof_m2": 0.0, "pv_area_cal_roof_m2": 0.0,
            "pv_area_exp_roof_m2": 0.0,
        }

    summary.update({
        "cell": row.cell, "ix": int(row.ix), "iy": int(row.iy),
        "lon0": lon0, "lat0": lat0,
        "pv_area_exp_m2": exp_cell,
        "exp_covered": exp_covered,
    })

    cells_dir.mkdir(parents=True, exist_ok=True)
    tmp = part.with_suffix(".parquet.tmp")
    signal.to_parquet(tmp)
    tmp.rename(part)
    tmp = summ.with_suffix(".parquet.tmp")
    pd.DataFrame([summary]).to_parquet(tmp)
    tmp.rename(summ)


# --------------------------------------------------------------------------------------
# Admin regions
# --------------------------------------------------------------------------------------
GEOBOUNDARIES_API = "https://www.geoboundaries.org/api/current/gbOpen/{iso3}/{level}/"
GEOBOUNDARIES_CACHE = "data/geoboundaries/gb_{iso3}_{level}.geojson"


def _repair_mojibake(name: str | None) -> str | None:
    """Undo UTF-8 read as Latin-1 in a boundary name ("SANTAR\u00c3\\x89M" becomes "SANTAR\u00c9M").

    geoBoundaries' Portuguese ADM1 has 6 of its 20 names like this. Left alone they reach the
    atlas garbled, and the control character they carry is not allowed in YAML, where
    `pick_val_region.py` records region names. A correctly encoded accented name does not
    decode as UTF-8 and comes back unchanged.
    """
    if name is None:
        return None
    try:
        return name.encode("latin-1").decode("utf-8")
    except UnicodeError:
        return name


def fetch_geoboundaries(iso3: str, level: str) -> gpd.GeoDataFrame | None:
    """Admin polygons from geoBoundaries (open data, CC-BY): level 'ADM1' = provinces,
    'ADM2' = districts.

    This is the admin source in practice because Overture's S3 divisions endpoint
    times out from this machine even bbox-pruned; geoBoundaries is a light CDN fetch.

    **Cached on disk** (`GEOBOUNDARIES_CACHE`) after the first successful fetch, and
    retried with backoff before giving up. `compose._aoi_boundary` calls this on every
    compose pass, and a `None` here silently degrades compose to the raw bbox, which moves
    the grid origin and can rename every cell (docs/issues/europe-download-campaign.md).
    Over a multi-week unattended run one transient CDN failure is near-certain, so the
    layer is fetched once and read locally from then on. Delete the file to refresh it.
    """
    import time

    cache = Path(GEOBOUNDARIES_CACHE.format(iso3=iso3, level=level))
    gj = None
    if cache.exists():
        try:
            gj = json.loads(cache.read_text())
        except Exception as e:  # noqa: BLE001 - a corrupt cache is refetched
            log.warning("geoBoundaries cache %s unreadable (%s); refetching", cache, e)
    if gj is None:
        headers = {"User-Agent": "earthpv/1.0 (research tool; contact via repo issues)"}
        last_err = None
        for attempt, wait in enumerate((0, 10, 30, 90)):
            if wait:
                time.sleep(wait)
            try:
                meta = json.load(urllib.request.urlopen(urllib.request.Request(
                    GEOBOUNDARIES_API.format(iso3=iso3, level=level), headers=headers),
                    timeout=60))
                gj = json.load(urllib.request.urlopen(urllib.request.Request(
                    meta["gjDownloadURL"], headers=headers), timeout=300))
                break
            except Exception as e:  # noqa: BLE001 - network failures degrade to no layer
                last_err = e
                log.warning("geoBoundaries %s/%s fetch attempt %d failed: %s",
                            iso3, level, attempt + 1, e)
        if gj is None:
            log.warning("geoBoundaries %s/%s fetch failed: %s", iso3, level, last_err)
            return None
        if gj.get("features"):
            cache.parent.mkdir(parents=True, exist_ok=True)
            tmp = cache.with_suffix(".tmp")
            tmp.write_text(json.dumps(gj))
            tmp.replace(cache)
    feats = gj.get("features", [])
    if not feats:
        return None
    rows = [{
        "id": f["properties"].get("shapeID"),
        "name": _repair_mojibake(f["properties"].get("shapeName")),
        "country": f["properties"].get("shapeGroup", iso3),
        "geometry": shapely_shape(f["geometry"]),
    } for f in feats]
    return gpd.GeoDataFrame(rows, geometry="geometry", crs="EPSG:4326")


def drop_nested_duplicates(gdf: gpd.GeoDataFrame, kind: str) -> gpd.GeoDataFrame:
    """Drop a same-name admin polygon that is geometrically nested inside another.

    Overture's `division_area` publishes coastal divisions twice: once as land and
    once including territorial waters. Germany's four coastal states (Niedersachsen,
    Schleswig-Holstein, Mecklenburg-Vorpommern, Hamburg) therefore arrived as 20
    region rows for 16 Bundeslaender, each pair perfectly nested. Nothing downstream
    deduplicates, so the evidence atlas listed those states twice and its
    point-in-polygon province join matched 1,152 of Germany's 4,656 cells to both
    rows -- a 19.7% double-count in the province table (the headline total is summed
    from the grid, so it was unaffected).

    The land polygon is the one to keep: it is the smaller of a nested pair, its
    `area_km2` is the one a per-km2 density column should divide by, and a maritime
    outline would attribute open water to a state.

    Nesting is the whole test, so genuinely distinct divisions that share a name
    (India has several) are left alone -- they are disjoint.
    """
    if gdf is None or gdf.empty or "name" not in gdf.columns:
        return gdf
    dup_names = gdf.loc[gdf["name"].duplicated(keep=False), "name"].unique()
    if len(dup_names) == 0:
        return gdf
    # EPSG:6933 is equal-area worldwide; the test is relative area plus nesting, and a
    # region-specific projection would be wrong for some AOI.
    metric = gdf.to_crs("EPSG:6933") if gdf.crs and gdf.crs.to_epsg() != 6933 else gdf
    drop: list = []
    for nm in dup_names:
        idx = list(gdf.index[gdf["name"] == nm])
        geoms = {i: metric.geometry.loc[i] for i in idx}
        for i in idx:
            gi = geoms[i]
            if gi is None or gi.is_empty:
                continue
            for j in idx:
                if i == j:
                    continue
                gj = geoms[j]
                if gj is None or gj.is_empty or gj.area <= gi.area:
                    continue
                # i nested in j (allow slivers from differing coastline sources)
                if gi.intersection(gj).area >= 0.999 * gi.area:
                    drop.append(j)
                    break
    drop = sorted(set(drop))
    if not drop:
        return gdf
    log.warning(
        "%s layer: dropped %d polygon(s) that nest a same-named one (%s) -- Overture "
        "publishes coastal divisions as both land and land-plus-territorial-waters; "
        "keeping the land outline",
        kind, len(drop), ", ".join(sorted(set(str(n) for n in gdf.loc[drop, "name"]))),
    )
    return gdf.drop(index=drop)


def is_subnational(cfg: dict) -> bool:
    """A state or province run as an AOI of its own (`division.subtype: region`, e.g.
    California and Texas from 2026-11-10), as opposed to a whole country."""
    return (cfg.get("division") or {}).get("subtype") == "region"


def aoi_border(aoi: str, cfg: dict, settings: Settings):
    """The outline a run's hand-mapped population is clipped to (one shapely geometry, or
    None when no boundary can be had).

    A country is its geoBoundaries ADM1 union, the clip `prepare_national_osm_solar.py` and
    `solar_thermal_plants.py` have always applied. A state or province is its own polygon
    (`compose._aoi_boundary`): the national union would let California's page count the
    Nevada parks inside its bbox, which `atlas --include-offgrid-osm` keeps.
    """
    if is_subnational(cfg):
        b = _aoi_boundary(aoi, cfg, settings)
        return None if b is None else b.to_crs("EPSG:4326").geometry.union_all()
    iso3 = _iso3_for(cfg)
    adm1 = fetch_geoboundaries(iso3, "ADM1") if iso3 else None
    return None if adm1 is None else adm1.to_crs("EPSG:4326").geometry.union_all()


def subnational_units(aoi: str, cfg: dict, settings: Settings) -> gpd.GeoDataFrame | None:
    """A state or province AOI's own ADM2 units (US counties): those with more than half
    their area inside `compose._aoi_boundary` (a representative point dropped Texas's
    Aransas County, mostly bay, whose point fell in the water outside the land outline).

    They stand where a country's provinces stand: `load_admin`'s regions, hence the atlas's
    province chart and its cell count (the union of the regions), and the holdout's
    candidate regions in `scripts/pick_val_region.py`. The country's ADM1 layer would be
    every state of the country, and the holdout could land in a neighbouring one.
    """
    import shapely

    iso3 = _iso3_for(cfg)
    boundary = _aoi_boundary(aoi, cfg, settings)
    adm2 = fetch_geoboundaries(iso3, "ADM2") if iso3 else None
    if boundary is None or adm2 is None or adm2.empty:
        return None
    adm2 = adm2.to_crs("EPSG:4326")
    outline = boundary.geometry.union_all()
    adm2 = adm2[adm2.intersects(outline)]
    share = shapely.area(shapely.intersection(adm2.geometry.values, outline)) / shapely.area(
        adm2.geometry.values)
    return adm2[share > 0.5].reset_index(drop=True)


def load_admin(
    aoi: str, cfg: dict, settings: Settings, iso3: str, labels_dir: Path,
    districts: bool, regions_file: Path | None,
) -> tuple[gpd.GeoDataFrame | None, gpd.GeoDataFrame | None]:
    """Province (and optional district) polygons.

    Order per level: explicit `--regions-file` (regions only) -> cached parquet ->
    geoBoundaries -> Overture divisions. Any failure degrades to no layer for that
    level (with a rerun hint) rather than aborting the whole run.
    """
    country = (cfg.get("division") or {}).get("country")
    # A state or province AOI: its regions are its own ADM2 units, and there is no finer
    # layer to add as districts (`subnational_units`).
    sub = is_subnational(cfg)

    def _load(kind: str, subtype: str, adm: str) -> gpd.GeoDataFrame | None:
        if regions_file and kind == "region":
            return gpd.read_parquet(regions_file).to_crs("EPSG:4326")
        cache = Path(labels_dir) / f"{aoi}_{kind}s.parquet"
        if cache.exists():
            log.info("Using cached %s polygons %s", kind, cache)
            return gpd.read_parquet(cache).to_crs("EPSG:4326")
        if sub:
            gdf = subnational_units(aoi, cfg, settings) if kind == "region" else None
        else:
            gdf = fetch_geoboundaries(iso3, adm)
        if (gdf is None or gdf.empty) and country is not None and not sub:
            try:
                gdf = overture.fetch_regions(country, settings, subtype=subtype)
            except Exception as e:  # noqa: BLE001 - Overture S3 timeouts must not kill the run
                log.warning("Overture %s fetch failed (%s)", kind, e)
                gdf = None
        if gdf is None or gdf.empty:
            log.warning("No %s polygons available; layer skipped. Pass --regions-file to supply "
                        "them.", kind)
            return None
        Path(labels_dir).mkdir(parents=True, exist_ok=True)
        gdf.to_parquet(cache)
        return gdf.to_crs("EPSG:4326")

    regions = drop_nested_duplicates(_load("region", "region", "ADM1"), "region")
    dist = _load("district", "county", "ADM2") if districts and not sub else None
    return regions, drop_nested_duplicates(dist, "district")


# --------------------------------------------------------------------------------------
# Recall-corrected candidate estimator + posterior uncertainty
# --------------------------------------------------------------------------------------
def _candidate_uncertainty(
    cands: gpd.GeoDataFrame,
    table: dict,
    origin: tuple[float, float],
    manifest_cells: set[str],
    recall_floor: float,
    kwp_module: float = DEFAULT_KWP_PER_M2_MODULE,
    kwp_land: float = DEFAULT_KWP_PER_M2_LAND,
    n_draws: int = 1000,
) -> dict | None:
    """Per-cell recall-corrected (Horvitz-Thompson) candidate area with posterior draws.

    Each surviving candidate of size bin b stands in for 1/recall(b) real
    installations of that class (recall measured against a pipeline-independent
    mapped OSM reference, see capacity_calibration), so

        pv_area_rc = sum(area * p_real / max(recall, recall_floor))

    estimates the *whole* >= detection-floor population, not just the detected part.
    It lives on the candidate population - comparable to the `*_total` cell columns
    (`*_roofcand` for the rooftop-placed subset), NOT to the footprint-intersected
    `*_roof` columns; per-building recall inflation would be meaningless (the missed
    installations sit on other, unknown buildings).

    Uncertainty: bin-level posterior draws over every calibration count
    (capacity_calibration.posterior_draws) are pushed through the same weights.
    Draws are shared across cells within a bin (fully correlated), so summing a
    cell's draw rows gives the correct interval at any aggregation level. Returns
    per-cell draw matrices (m^2) for the calibrated and recall-corrected sums, for
    the full and rooftop-placed candidate populations.

    Also returns matching draws for the two area->capacity constants (`kwp`), drawn at the
    same `n_draws` so `_composed_mwp_draws` can turn any (all, rooftop) pair of area
    matrices into MWp draws that carry the conversion uncertainty as well.
    """
    from earthpv import capacity_calibration as cc

    if cands.empty:
        return None
    area = cands["area_m2"].to_numpy(float)
    bins = cc.bin_index(area)
    reps = cands.geometry.representative_point()
    minx, miny = origin
    ix = np.floor((reps.x.to_numpy() - minx) / CELL_DEG).astype(int)
    iy = np.floor((reps.y.to_numpy() - miny) / CELL_DEG).astype(int)
    cell = np.array([f"{i:04d}_{j:04d}" for i, j in zip(ix, iy)])

    glint = (
        cands["glint_consistent"].to_numpy() if "glint_consistent" in cands.columns else None
    )
    validated = np.zeros(len(cands), bool) if glint is None else np.asarray(glint) >= 2
    placement_col = (
        cands["placement"].astype(str).to_numpy() if "placement" in cands.columns else None
    )
    rooftop = (
        placement_col == "rooftop" if placement_col is not None else np.zeros(len(cands), bool)
    )
    confidence = cands["confidence"].to_numpy(float) if "confidence" in cands.columns else None
    # The pricing group, which with a table's confidence_split is not just rooftop/ground
    # (capacity_calibration.LOWCONF_GROUP); `rooftop` above still picks the kWp constant.
    grp = (cc._placement_group(placement_col, confidence, table.get("confidence_split"))
           if placement_col is not None and "placement_bins" in table
           else np.where(rooftop, "rooftop", "ground"))
    # Outlines above the merge cap admitted by a review (`capacity_relevant_candidates`)
    # are priced by their stratum's posterior below, not by a size bin.
    fixed = cands["p_real_fixed"].to_numpy(float) if "p_real_fixed" in cands.columns else None
    stratum = (cands["oversize_stratum"].to_numpy(object) if fixed is not None
               else np.full(len(cands), None, dtype=object))
    is_fixed = ~np.isnan(fixed) if fixed is not None else np.zeros(len(cands), bool)
    # Leads below the cap a person judged (`lead_review`): the verdict replaces the bin's
    # P(real) draws (a constant: 0, 1, or 1/2.5 on a roof), the bin's recall draws still apply.
    judged = judged_of(cands)
    jp = judged if judged is not None else np.full(len(cands), np.nan)
    is_judged = ~np.isnan(jp) & ~is_fixed
    p_pt = cc.candidate_p_real(area, table, glint_consistent=glint, placement=placement_col,
                               fixed=fixed, confidence=confidence, judged=judged)
    r_pt = cc.candidate_recall(area, table, floor=recall_floor, placement=placement_col,
                               fixed=fixed, confidence=confidence)

    # Same population process_cell counts into the cell totals: assigned by
    # representative point to a manifest cell.
    keep = np.isin(cell, list(manifest_cells))
    if not keep.all():
        log.info("Uncertainty: %d candidates outside manifest cells ignored", (~keep).sum())
    df = pd.DataFrame({
        "cell": cell[keep], "b": bins[keep], "v": validated[keep],
        "roof": rooftop[keep], "grp": grp[keep], "area": area[keep],
        "rc_pt": (area * p_pt / r_pt)[keep],
        "fixed": is_fixed[keep], "stratum": stratum[keep],
        "judged": is_judged[keep], "jarea": np.where(is_judged, area * np.nan_to_num(jp), 0.0)[keep],
    })
    if df.empty:
        return None

    # Placement-aware draws mirror the point estimate above (candidate_p_real/
    # candidate_recall): each group's credible interval is drawn from its OWN
    # placement subtable when one exists (derive_placement_tables), rather than one
    # pooled draw applied to every candidate regardless of placement.
    def _group_weights(bins_table: dict) -> tuple[np.ndarray, np.ndarray]:
        d = cc.posterior_draws(bins_table, n_draws=n_draws)
        prior_g = np.clip(d["p_real"], 1e-6, 1 - 1e-6)
        odds_g = prior_g / (1.0 - prior_g) * d["lr"]
        return np.stack([d["p_real"], odds_g / (1.0 + odds_g)]), np.maximum(d["recall"], recall_floor)

    if "placement_bins" in table:
        w_by_group = {
            g: _group_weights({**table, "bins": table["placement_bins"][g]})
            for g in cc.table_groups(table)
        }
    else:
        w_pooled = _group_weights(table)
        w_by_group = {g: w_pooled for g in cc.PLACEMENT_GROUPS}

    cells = np.unique(df["cell"].to_numpy())
    pos = {c: i for i, c in enumerate(cells)}
    mats = {k: np.zeros((len(cells), n_draws)) for k in ("cal_all", "rc_all", "cal_roof", "rc_roof")}
    for roof_only, cal_key, rc_key in ((False, "cal_all", "rc_all"), (True, "cal_roof", "rc_roof")):
        sub = df[df.roof] if roof_only else df
        priced = sub[~sub.fixed & ~sub.judged]
        for (c, b, v, g), a in priced.groupby(["cell", "b", "v", "grp"])["area"].sum().items():
            w, r_dr = w_by_group[g]
            wa = a * w[int(v), b]
            mats[cal_key][pos[c]] += wa
            mats[rc_key][pos[c]] += wa / r_dr[b]
        for (c, b, g), a in sub[sub.judged].groupby(["cell", "b", "grp"])["jarea"].sum().items():
            if a > 0:  # a lead judged not solar adds nothing
                mats[cal_key][pos[c]] += a
                mats[rc_key][pos[c]] += a / w_by_group[g][1][b]
    if df.fixed.any():
        # Admitted outlines are ground by construction, so only the all-placement matrices
        # carry them; each stratum shares one draw vector across cells (fully correlated,
        # like a size bin), and recall is 1 (the review measured precision only).
        sdraws = cc.oversize_review_draws(table[cc.OVERSIZE_REVIEW_KEY], n_draws)
        for (c, st), a in df[df.fixed].groupby(["cell", "stratum"])["area"].sum().items():
            mats["cal_all"][pos[c]] += a * sdraws[st]
            mats["rc_all"][pos[c]] += a * sdraws[st]

    points = (
        df.assign(rc_roof_pt=np.where(df.roof, df.rc_pt, 0.0))
        .groupby("cell", as_index=False)[["rc_pt", "rc_roof_pt"]].sum()
        .rename(columns={"rc_pt": "pv_area_rc_total_m2", "rc_roof_pt": "pv_area_rc_roofcand_m2"})
    )
    return {
        "cells": cells, "pos": pos, "mats": mats, "points": points,
        "n_draws": n_draws, "recall_floor": recall_floor,
        "kwp": cc.kwp_draws(n_draws=n_draws, module=kwp_module, land=kwp_land),
    }


def _composed_mwp_draws(
    unc: dict, all_key: str, roof_key: str, rows: list[int] | None = None
) -> np.ndarray:
    """Per-draw MWp for an area draw matrix, split by placement before conversion.

    `all_key` is the whole candidate population, `roof_key` its rooftop-placed subset;
    the remainder is ground-mount and converts at the land constant. Pass `rows` to sum a
    cell subset first (region/country totals), or None to keep the per-cell axis (the
    grid layer's own intervals). Shapes: (n_draws,) with rows, (n_cells, n_draws) without.
    """
    tot_m2 = unc["mats"][all_key]
    roof_m2 = unc["mats"][roof_key]
    if rows is not None:
        n = unc["n_draws"]
        tot_m2 = tot_m2[rows].sum(axis=0) if rows else np.zeros(n)
        roof_m2 = roof_m2[rows].sum(axis=0) if rows else np.zeros(n)
    ground_m2 = np.clip(tot_m2 - roof_m2, 0.0, None)
    kwp = unc["kwp"]
    return (roof_m2 * kwp["module"] + ground_m2 * kwp["land"]) / 1000.0


def _unc_mwp_ci(unc: dict, cell_list: list[str]) -> dict:
    """Credible intervals (MWp) over the summed draws of a set of cells.

    Each estimator is composed from its rooftop-placed and ground-mount parts at the two
    per-draw kWp/m2 constants, so the interval carries the area->capacity uncertainty as
    well as the calibration counts. `est_mwp_rc_roof` is rooftop-only, hence the same key
    on both sides (zero ground-mount area).
    """
    from earthpv.capacity_calibration import CI_PCT

    rows = [unc["pos"][c] for c in cell_list if c in unc["pos"]]
    out = {}
    draws = {}
    for all_key, roof_key, name in (
        ("rc_all", "rc_roof", "est_mwp_rc"),
        ("rc_roof", "rc_roof", "est_mwp_rc_roof"),
        ("cal_all", "cal_roof", "est_mwp_cal_total"),
    ):
        tot = _composed_mwp_draws(unc, all_key, roof_key, rows)
        draws[name] = tot
        lo, hi = np.percentile(tot, CI_PCT)
        out[f"{name}_lo"], out[f"{name}_hi"] = round(float(lo), 4), round(float(hi), 4)
    # Ground-mount as its own interval, differenced per draw rather than from the two
    # summary intervals (which cannot be subtracted -- the roof and total draws are the
    # same draws, so their difference is exact here and would be nonsense from quantiles).
    # It needs its own entry because it converts at the LAND constant, whose prior is by far
    # the widest in the pipeline (0.035-0.075 kWp/m2, +-43% against the module constant's
    # +-17%): a consumer that finds no `est_mwp_rc_ground_lo/hi` and falls back to "no
    # uncertainty" silently drops the largest single term in its own total. That is exactly
    # what `atlas.build_evidence_atlas` was doing before this was added.
    ground = draws["est_mwp_rc"] - draws["est_mwp_rc_roof"]
    lo, hi = np.percentile(ground, CI_PCT)
    out["est_mwp_rc_ground_lo"] = round(float(lo), 4)
    out["est_mwp_rc_ground_hi"] = round(float(hi), 4)
    return out


# --------------------------------------------------------------------------------------
# Aggregation
# --------------------------------------------------------------------------------------
def _ratios(
    df: pd.DataFrame, area_km2: pd.Series, kwp_module: float, kwp_land: float
) -> pd.DataFrame:
    """Ratios and MWp estimates for a cell/region frame.

    Conversion is split by what the area physically is. The roof-scope estimators
    (`est_mwp_det`/`_cal`/`_exp`) come from candidate-footprint *intersections*, so they
    are module area whatever the candidate's placement, and convert at `kwp_module`. The
    candidate-population estimators (`est_mwp_cal_total`, `est_mwp_rc`) mix rooftop-placed
    candidates with ground-mount ones whose polygon is site area, so each is summed as
    rooftop-placed at `kwp_module` plus the remainder at `kwp_land`. `*_ground` is exported
    alongside because the ground/roof balance is the plausibility signal that catches
    false-positive sheets (see plausibility.py).
    """
    df = df.copy()
    roof = df["roof_area_m2"].clip(lower=1e-6)
    df["pv_ratio_det"] = (df.pv_area_det_roof_m2 / roof).clip(upper=1.0).round(4)
    df["pv_ratio_exp"] = (df.pv_area_exp_roof_m2 / roof).clip(upper=1.0).round(4)
    df["pv_det_m2_per_km2"] = (df.pv_area_det_roof_m2 / area_km2.clip(lower=1e-9)).round(2)
    df["pv_exp_m2_per_km2"] = (df.pv_area_exp_roof_m2 / area_km2.clip(lower=1e-9)).round(2)
    df["est_mwp_det"] = (df.pv_area_det_roof_m2 * kwp_module / 1000.0).round(4)
    df["est_mwp_cal"] = (df.pv_area_cal_roof_m2 * kwp_module / 1000.0).round(4)
    df["est_mwp_exp"] = (df.pv_area_exp_roof_m2 * kwp_module / 1000.0).round(4)

    def _split(total_col: str, roof_col: str, prefix: str) -> None:
        roof_mwp = df[roof_col] * kwp_module / 1000.0
        ground_mwp = (df[total_col] - df[roof_col]).clip(lower=0.0) * kwp_land / 1000.0
        df[f"{prefix}_roofcand"] = roof_mwp.round(4)
        df[f"{prefix}_ground"] = ground_mwp.round(4)
        df[prefix] = (roof_mwp + ground_mwp).round(4)

    _split("pv_area_cal_total_m2", "pv_area_cal_roofcand_m2", "est_mwp_cal_total")
    if {"pv_area_rc_total_m2", "pv_area_rc_roofcand_m2"} <= set(df.columns):
        _split("pv_area_rc_total_m2", "pv_area_rc_roofcand_m2", "est_mwp_rc")
        # est_mwp_rc_roof is the established name for the rooftop-placed recall-corrected
        # estimator (atlas metric 3); est_mwp_rc_roofcand is its _split alias.
        df["est_mwp_rc_roof"] = df["est_mwp_rc_roofcand"]
    return df


def _backfill_cal(df: pd.DataFrame) -> pd.DataFrame:
    """Cell partials written before the calibrated estimator lack the cal columns;
    treat them as uncalibrated (cal == det) so mixed-vintage runs stay additive.

    Only the building/footprint columns need this. The candidate-population columns
    (`_CAND_COLS`) are recomputed from the candidate frame every run by
    `candidate_cell_totals`, so a stale copy in a partial is dropped rather than patched.
    """
    for cal_col, det_col in (
        ("pv_area_cal_m2", "pv_area_det_m2"),
        ("pv_area_cal_roof_m2", "pv_area_det_roof_m2"),
    ):
        if det_col in df.columns:
            if cal_col not in df.columns:
                df[cal_col] = df[det_col]
            else:
                df[cal_col] = df[cal_col].fillna(df[det_col])
    return df


def aggregate(
    out_dir: Path, manifest: gpd.GeoDataFrame, regions: gpd.GeoDataFrame | None,
    districts: gpd.GeoDataFrame | None, kwp_module: float, kwp_land: float,
    cand_totals: pd.DataFrame, unc: dict | None = None, exp_source: str = "segmentation",
    aoi: str | None = None,
) -> dict:
    """`aoi` selects the density-calibration domain (`calibrated_density_range`). Left
    None it falls back to Pakistan's band, which is what every pre-2026-09-04 caller got."""
    cells_dir = out_dir / "cells"
    rc_cols = ["pv_area_rc_total_m2", "pv_area_rc_roofcand_m2"] if unc is not None else []
    sum_cols = _SUM_COLS + rc_cols

    # Per-building layer -------------------------------------------------------------
    parts = [gpd.read_parquet(p) for p in sorted(cells_dir.glob("*.parquet"))
             if not p.name.endswith(".summary.parquet")]
    buildings = gpd.GeoDataFrame(
        pd.concat(parts, ignore_index=True), geometry="geometry", crs="EPSG:4326"
    ) if parts else gpd.GeoDataFrame(geometry=[], crs="EPSG:4326")
    if not buildings.empty:
        buildings = _backfill_cal(buildings)
        # Per-building areas are all candidate-footprint intersections, i.e. module area
        # on a roof, so they convert at the module constant regardless of placement.
        buildings["est_kwp_det"] = (buildings.pv_area_det_m2 * kwp_module).round(3)
        buildings["est_kwp_cal"] = (buildings.pv_area_cal_m2 * kwp_module).round(3)
        buildings["est_kwp_exp"] = (buildings.pv_area_exp_m2 * kwp_module).round(3)
        pts = gpd.GeoDataFrame(
            geometry=gpd.points_from_xy(buildings.lon, buildings.lat), crs="EPSG:4326"
        )
        for gdf, col in ((regions, "region"), (districts, "district")):
            if gdf is not None and not gdf.empty:
                # Reduce per input row before assigning: a point landing in two polygons
                # (overlapping admin claims) makes sjoin return more rows than it got, and
                # positional assignment would then shift every later building's label.
                j = gpd.sjoin(pts, gdf[["name", "geometry"]], how="left", predicate="within")
                buildings[col] = (
                    j["name"].groupby(level=0).first().reindex(pts.index).to_numpy()
                )
            else:
                buildings[col] = None
    buildings.to_parquet(out_dir / "buildings.geoparquet")

    # 0.1 deg grid layer -------------------------------------------------------------
    summ = pd.concat(
        [pd.read_parquet(p) for p in sorted(cells_dir.glob("*.summary.parquet"))],
        ignore_index=True,
    )
    # Drop any candidate-population columns cached in the partials and take them from
    # `cand_totals`, which was derived from the candidate frame this run actually used.
    summ = _backfill_cal(summ.drop(columns=_CAND_COLS, errors="ignore"))
    grid = manifest[["cell", "ix", "iy", "lon0", "lat0", "geometry"]].merge(
        summ.drop(columns=["ix", "iy", "lon0", "lat0"]), on="cell", how="left"
    )
    grid = gpd.GeoDataFrame(grid, geometry="geometry", crs="EPSG:4326")
    grid = grid.merge(cand_totals, on="cell", how="left")
    if unc is not None:
        grid = grid.merge(unc["points"], on="cell", how="left")
    grid[sum_cols] = grid[sum_cols].fillna(0.0)
    grid["lon_center"] = grid.lon0 + CELL_DEG / 2
    grid["lat_center"] = grid.lat0 + CELL_DEG / 2
    # The global cell name (earthpv.global_grid), where this AOI's grid is on the global
    # lattice; empty otherwise, since an off-lattice cell straddles four global ones.
    from earthpv import global_grid

    if len(grid) and global_grid.on_lattice((float(grid.lon0.iloc[0]), float(grid.lat0.iloc[0]))):
        grid["gcell"] = global_grid.names_for_corners(grid.lon0, grid.lat0)
    else:
        grid["gcell"] = None
    grid["cell_area_km2"] = [geodesic_area_m2(g) / 1e6 for g in grid.geometry]
    grid = _ratios(grid, grid["cell_area_km2"], kwp_module, kwp_land)
    if exp_source == "segmentation":
        grid["bldg_density_km2"] = (
            grid.n_buildings / grid.cell_area_km2.clip(lower=1e-9)
        ).round(2)
        grid["density_confidence"] = _completeness_flag(grid["bldg_density_km2"], aoi)
    if unc is not None:
        from earthpv.capacity_calibration import CI_PCT

        lohi = np.percentile(_composed_mwp_draws(unc, "rc_all", "rc_roof"), CI_PCT, axis=1)
        ci = pd.DataFrame({
            "cell": unc["cells"],
            "est_mwp_rc_lo": lohi[0].round(4), "est_mwp_rc_hi": lohi[1].round(4),
        })
        grid = grid.merge(ci, on="cell", how="left")
        grid[["est_mwp_rc_lo", "est_mwp_rc_hi"]] = (
            grid[["est_mwp_rc_lo", "est_mwp_rc_hi"]].fillna(0.0)
        )
        # National draw VECTORS (1000 floats per estimator), not the (n_cells x n_draws)
        # matrix. Bin-level calibration draws are fully correlated across cells, so a
        # consumer that needs to combine this run's >= 400 m2 estimate with another
        # instrument's uncertainty needs the national vector -- and cannot reconstruct it
        # from the per-cell `est_mwp_rc_lo/hi` columns above, because summing per-cell
        # quantiles is precisely the error `_unc_mwp_ci`'s docstring warns about (it gave
        # [4854, 8465] against the correct [5034, 8239] on the Pakistan run). Written so
        # `atlas.build_evidence_atlas` can compose tier intervals exactly instead of
        # falling back to a lognormal matched to meta's lo/hi.
        all_rows = list(range(len(unc["cells"])))
        draws = pd.DataFrame({
            "est_mwp_rc": _composed_mwp_draws(unc, "rc_all", "rc_roof", all_rows),
            "est_mwp_rc_roof": _composed_mwp_draws(unc, "rc_roof", "rc_roof", all_rows),
            "est_mwp_cal_total": _composed_mwp_draws(unc, "cal_all", "cal_roof", all_rows),
        })
        draws["est_mwp_rc_ground"] = draws.est_mwp_rc - draws.est_mwp_rc_roof
        draws.to_parquet(out_dir / "total_draws.parquet")
    grid.to_parquet(out_dir / "grid.geoparquet")
    grid.drop(columns="geometry").to_csv(out_dir / "grid.csv", index=False)

    # Admin-region layer -------------------------------------------------------------
    n_regions = 0
    if regions is not None and not regions.empty:
        centroids = gpd.GeoDataFrame(
            grid[["cell"] + sum_cols],
            geometry=gpd.points_from_xy(grid.lon_center, grid.lat_center), crs="EPSG:4326",
        )
        frames = []
        for gdf, level in ((regions, "region"), (districts, "county")):
            if gdf is None or gdf.empty:
                continue
            j = gpd.sjoin(centroids, gdf[["id", "name", "geometry"]], how="inner",
                          predicate="within")
            agg = j.groupby(["id", "name"], as_index=False).agg(
                {**{c: "sum" for c in sum_cols}, "cell": "count"}
            ).rename(columns={"cell": "n_cells"})
            agg = agg.merge(gdf[["id", "name", "country", "geometry"]], on=["id", "name"])
            agg = gpd.GeoDataFrame(agg, geometry="geometry", crs="EPSG:4326")
            agg["level"] = level
            agg["area_km2"] = [geodesic_area_m2(g) / 1e6 for g in agg.geometry]
            agg = _ratios(agg, agg["area_km2"], kwp_module, kwp_land)
            if exp_source == "segmentation":
                agg["bldg_density_km2"] = (
                    agg.n_buildings / agg.area_km2.clip(lower=1e-9)
                ).round(2)
                agg["density_confidence"] = _completeness_flag(agg["bldg_density_km2"], aoi)
            if unc is not None:
                ci_rows = [
                    {"id": rid, "name": name, **_unc_mwp_ci(unc, cell_list)}
                    for (rid, name), cell_list in j.groupby(["id", "name"])["cell"].agg(list).items()
                ]
                agg = agg.merge(pd.DataFrame(ci_rows), on=["id", "name"], how="left")
            frames.append(agg.rename(columns={"id": "region_id"}))
        if frames:
            reg = gpd.GeoDataFrame(pd.concat(frames, ignore_index=True), crs="EPSG:4326")
            reg.to_parquet(out_dir / "regions.geoparquet")
            reg.drop(columns="geometry").to_csv(out_dir / "regions.csv", index=False)
            reg.to_file(out_dir / "regions.geojson", driver="GeoJSON")
            n_regions = int((reg.level == "region").sum())

    stats = {
        "n_cells": int(len(grid)),
        "n_signal_buildings": int(len(buildings)),
        "n_regions": n_regions,
        "kwp_per_m2_module": float(kwp_module),
        "kwp_per_m2_land": float(kwp_land),
        **(
            {
                "density_confidence_calibrated_range_km2": list(calibrated_density_range(aoi)),
                "n_cells_below_calibrated_density": int(
                    (grid.density_confidence == "below_calibrated_range").sum()
                ),
                "n_cells_in_calibrated_density": int(
                    (grid.density_confidence == "in_calibrated_range").sum()
                ),
                "n_cells_above_calibrated_density": int(
                    (grid.density_confidence == "above_calibrated_range").sum()
                ),
            }
            if "density_confidence" in grid.columns else {}
        ),
        "total_pv_area_det_total_m2": float(grid.pv_area_det_total_m2.sum()),
        "total_pv_area_det_roofcand_m2": float(grid.pv_area_det_roofcand_m2.sum()),
        "total_pv_area_det_roof_m2": float(grid.pv_area_det_roof_m2.sum()),
        "total_pv_area_cal_roof_m2": float(grid.pv_area_cal_roof_m2.sum()),
        "total_pv_area_cal_roofcand_m2": float(grid.pv_area_cal_roofcand_m2.sum()),
        "total_pv_area_exp_roof_m2": float(grid.pv_area_exp_roof_m2.sum()),
        # Expected-area coverage. Below 1.0 the exp totals describe only part of the AOI
        # (a fraction-head run covering fewer cells than the segmentation run), so they
        # are NOT comparable to the det/cal/rc totals, which cover every manifest cell.
        "n_cells_exp_covered": int(grid.exp_covered.sum()),
        "exp_coverage_frac": round(float(grid.exp_covered.sum()) / max(len(grid), 1), 4),
        "total_est_mwp_det": float(grid.est_mwp_det.sum()),
        "total_est_mwp_cal": float(grid.est_mwp_cal.sum()),
        "total_est_mwp_cal_total": float(grid.est_mwp_cal_total.sum()),
        "total_est_mwp_cal_total_roofcand": float(grid.est_mwp_cal_total_roofcand.sum()),
        "total_est_mwp_cal_total_ground": float(grid.est_mwp_cal_total_ground.sum()),
        "total_est_mwp_exp": float(grid.est_mwp_exp.sum()),
    }
    if unc is not None:
        stats.update({
            "recall_floor": unc["recall_floor"],
            "n_draws": unc["n_draws"],
            "total_pv_area_rc_total_m2": float(grid.pv_area_rc_total_m2.sum()),
            "total_pv_area_rc_roofcand_m2": float(grid.pv_area_rc_roofcand_m2.sum()),
            "total_est_mwp_rc": float(grid.est_mwp_rc.sum()),
            "total_est_mwp_rc_roof": float(grid.est_mwp_rc_roof.sum()),
            "total_est_mwp_rc_ground": float(grid.est_mwp_rc_ground.sum()),
            **{f"total_{k}": v for k, v in _unc_mwp_ci(unc, list(unc["cells"])).items()},
        })
    return stats


# --------------------------------------------------------------------------------------
# Orchestration
# --------------------------------------------------------------------------------------
def run_density(
    aoi: str,
    pred_dir: Path = Path("data/predictions"),
    threshold: float = 0.3,
    kwp_per_m2_module: float = DEFAULT_KWP_PER_M2_MODULE,
    kwp_per_m2_land: float = DEFAULT_KWP_PER_M2_LAND,
    min_prob: float = 0.05,
    min_building_exp_m2: float = 10.0,
    limit: int = 0,
    districts: bool = False,
    regions_file: Path | None = None,
    labels_dir: Path = Path("data/labels"),
    force: bool = False,
    calibration: Path | None = None,
    recall_floor: float | None = None,
    max_candidate_m2: float = MAX_CANDIDATE_M2,
    fraction_prob_dir: Path | None = None,
    exp_scale: float = 1.0,
    plausibility_note: str | None = None,
) -> Path:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    settings = Settings.load()
    _, cfg = resolve_aoi(aoi, settings)
    iso3 = _iso3_for(cfg)
    if iso3 is None:
        raise ValueError(f"AOI '{aoi}' has no division.country -> cannot locate VIDA buildings")

    prob_dir = Path(pred_dir) / aoi / "prob"
    cand_path = Path(pred_dir) / aoi / "candidates.parquet"
    if not cand_path.exists():
        raise FileNotFoundError(f"{cand_path} missing - run `earthpv postprocess --aoi {aoi}` first")
    cands = gpd.read_parquet(cand_path)
    cand_fp = _candidates_fingerprint(cand_path, len(cands))
    if plausibility_note:
        log.warning(
            "plausibility_note set: %s -- this run's meta.json records that note, but "
            "`earthpv check-density` is unaffected (it still evaluates the actual numbers "
            "and reports pass/fail); it is a documentation field for a run being published "
            "before, or without waiting for, that gate.",
            plausibility_note,
        )

    # Drop blobs before anything consumes them (see capacity_relevant_candidates), except
    # the outlines above the cap that this AOI's calibration table admits by review.
    from earthpv import capacity_calibration as cc

    cal_path = Path(calibration) if calibration else cc.default_table_path(aoi)
    table = cc.load_table(cal_path) if cal_path.exists() else None
    cands, oversize_stats = capacity_relevant_candidates(
        cands, max_candidate_m2, osm_screen=load_osm_screen(aoi),
        oversize_admission=load_oversize_admission(aoi, cands, table, max_candidate_m2))
    # Admitted outlines are a population-level estimate (cell totals and their draws), never
    # per-building: a park outline's overlap with VIDA "buildings" (its own panel rows) says
    # nothing about a roof. Keeping them out of `process_cell` also keeps every cached
    # partial valid, since the per-building candidate set is the one they were built from.
    admitted = (
        cands["p_real_fixed"].notna().to_numpy()
        if "p_real_fixed" in cands.columns else np.zeros(len(cands), bool)
    )
    bldg_cands = cands[~admitted].reset_index(drop=True) if admitted.any() else cands
    n_oversize = oversize_stats["n_oversize_excluded"]
    oversize_area_m2 = oversize_stats["oversize_area_m2"]
    n_osm_oversize_exempted = oversize_stats["n_osm_oversize_exempted"]
    osm_oversize_exempted_area_m2 = oversize_stats["osm_oversize_exempted_area_m2"]
    n_osm_oversize_dedup_dropped = oversize_stats["n_osm_oversize_dedup_dropped"]
    osm_oversize_dedup_dropped_area_m2 = oversize_stats["osm_oversize_dedup_dropped_area_m2"]
    # Cached partials carry the per-building/footprint columns from whatever candidate set
    # was in force when they were written; only the candidate-population columns
    # (`_CAND_COLS`) are rederived from `cands` every run, force or not. If `candidates.
    # parquet` changed since the partials were last force-built, the two now permanently
    # disagree -- this is exactly what broke `check-density` on 2026-07-30 (a plain,
    # non-`--force` segmentation-only re-run after an OSM-geometry-replace collapsed
    # `total_est_mwp_rc_roof` by 74% while the region-level ground/total columns moved
    # independently, an entirely mechanical inconsistency, not an instrument or aggregation
    # bug). A stale_partials warning used to be the only signal, and it was silently
    # bypassable (only fired when oversize count changed). This is now a hard error: no run
    # should ever again produce numbers from two different candidate snapshots at once.
    out_dir = Path(pred_dir) / aoi / "density"
    out_dir.mkdir(parents=True, exist_ok=True)
    cells_dir = out_dir / "cells"
    fp_path = out_dir / "candidates_fingerprint.json"
    has_cached_partials = cells_dir.exists() and any(cells_dir.glob("*.summary.parquet"))
    if has_cached_partials and not force:
        if not fp_path.exists():
            raise RuntimeError(
                f"{cells_dir} has cached partials but no {fp_path.name} to verify they "
                f"match the current {cand_path.name} -- consistency cannot be confirmed. "
                "Re-run once with --force to rebuild the partials and record a fingerprint."
            )
        prior_fp = json.loads(fp_path.read_text())
        if prior_fp != cand_fp:
            raise RuntimeError(
                f"{cand_path} has changed since the cached partials in {cells_dir} were "
                f"built (fingerprint mismatch: {prior_fp} -> {cand_fp}). Their per-building/"
                "*_roof columns still reflect the OLD candidate set while region-level "
                "totals would be recomputed from the NEW one, silently producing "
                "internally-inconsistent numbers. Re-run with --force to rebuild the "
                "partials (re-fetches VIDA footprints per cell)."
            )
    if not has_cached_partials and not force:
        # A FIRST run builds every partial from this one `cands` snapshot, so the fingerprint
        # is already true before the first cell is written. Recording it now lets a run that
        # is killed partway (India, 2026-10-10: a host reboot at cell 22,890 of 25,576, 28 h
        # in) resume without --force, which would have redone every cell. A --force run over
        # existing partials still records it only at the end, below: interrupted, that one
        # really does leave old and new partials mixed.
        fp_path.write_text(json.dumps(cand_fp, indent=2))

    if not bldg_cands.empty:
        _ = bldg_cands.sindex  # build once, reused per cell

    # Capacity-atlas calibration: weight each candidate by P(real | size, glint).
    # This is the split from the leads product - rank_score is never consumed here,
    # and the leads path never consumes p_real. Without a table, p_real = 1 and
    # est_mwp_cal degenerates to est_mwp_det.
    cal_status = "uncalibrated"
    if table is not None:
        cal_status = table["status"]
        glint_cons = cands.get("glint_consistent") if not cands.empty else None
        if not cands.empty:
            cands["p_real"] = cc.candidate_p_real(
                cands["area_m2"].to_numpy(), table,
                glint_consistent=None if glint_cons is None else glint_cons.to_numpy(),
                placement=cands["placement"].astype(str).to_numpy()
                if "placement" in cands.columns else None,
                fixed=cands["p_real_fixed"].to_numpy() if "p_real_fixed" in cands.columns else None,
                confidence=cands["confidence"].to_numpy(float)
                if "confidence" in cands.columns else None,
                judged=judged_of(cands),
            )
        log.info("Calibration table %s (%s): est_mwp_cal is precision-weighted", cal_path, cal_status)
        # A table with no `placement_bins` prices ground-mount off rooftop's much higher
        # OSM corroboration in the same area bin -- the exact pooling the 2026-08-10
        # placement split exists to undo, and the single largest error ever found in this
        # stage (ground-mount was overstated 60%). `calibrate-candidates --by-placement`
        # was opt-in until 2026-08-15, so a table regenerated in between looks fine and
        # silently reverts the fix. Warn rather than refuse: an AOI whose candidates are
        # all one placement (or whose reference carries no placement column) legitimately
        # has no split to make.
        if "placement_bins" not in table and not cands.empty and "placement" in cands.columns:
            groups = set(cc._placement_group(cands["placement"].astype(str).to_numpy()))
            if len(groups) > 1:
                log.warning(
                    "Calibration table %s has no placement_bins, but this AOI's candidates "
                    "span %s -- ground-mount will borrow rooftop's mapped fraction in every "
                    "shared area bin. Re-run `earthpv calibrate-candidates --aoi %s "
                    "--by-placement` (the default since 2026-08-15) before publishing.",
                    cal_path, sorted(groups), aoi,
                )
    else:
        log.warning(
            "No calibration table at %s - est_mwp_cal will equal est_mwp_det; "
            "run `earthpv calibrate-candidates --aoi %s` first for a calibrated atlas",
            cal_path, aoi,
        )
    if recall_floor is None:
        recall_floor = cc.DEFAULT_RECALL_FLOOR

    origin = _grid_origin(aoi, cfg, settings)
    manifest = cell_manifest(prob_dir, origin)
    manifest = clip_manifest_to_boundary(manifest, aoi, cfg, settings)
    if limit:
        manifest = manifest.head(limit)
    log.info("Processing %d cells for %s (iso3=%s)", len(manifest), aoi, iso3)

    con = overture.connect()
    # Expected-area instrument. Default is the segmentation raster (`prob_dir`), which by
    # construction cannot see below chips.MIN_PV_AREA -- those arrays are burned as ignore
    # in training. A fraction-head run supplies per-pixel PV *coverage* instead, which is
    # the only instrument here with sub-400 m2 sensitivity. Its cells are keyed by the same
    # canonical grid, so a fraction run covering fewer cells simply leaves those uncovered.
    exp_source = "segmentation"
    exp_paths: dict[str, str] = {}
    if fraction_prob_dir is not None:
        exp_source = "fraction"
        frac_man = cell_manifest(Path(fraction_prob_dir), origin)
        exp_paths = dict(zip(frac_man.cell, frac_man.path))
        n_cov = sum(1 for c in manifest.cell if c in exp_paths)
        log.info(
            "Expected-area instrument: fraction head %s - %d/%d manifest cells covered "
            "(%.1f%%), exp_scale=%.3f",
            fraction_prob_dir, n_cov, len(manifest), 100.0 * n_cov / max(len(manifest), 1),
            exp_scale,
        )
        if n_cov < len(manifest):
            log.warning(
                "%d cells have no fraction raster: their pv_area_exp_* is ABSENT, not zero "
                "(exp_covered=0). Country exp totals from this run cover only the %.1f%% of "
                "cells listed above - do not read them as national.",
                len(manifest) - n_cov, 100.0 * n_cov / max(len(manifest), 1),
            )
        if exp_scale == 1.0:
            log.warning(
                "exp_scale=1.0: the fraction head's absolute scale is NOT established. The "
                "German MaStR bench puts it 2.5x high on all Gemeinden (slope 0.394) and "
                "8-13x high on the well-mapped subset (0.077-0.129). Treat these areas as a "
                "ranking layer until anchored - see `earthpv roof-classifier` for a "
                "quadrat-based absolute anchor."
            )
    n_cell_failures = 0
    for row in tqdm([r for _, r in manifest.iterrows()], desc="density"):
        try:
            process_cell(
                row, bldg_cands, con, iso3, min_prob, min_building_exp_m2, cells_dir, force,
                exp_source=exp_source, exp_path=exp_paths.get(row.cell), exp_scale=exp_scale,
            )
        except Exception as e:  # noqa: BLE001 - one bad cell must not kill the run
            log.warning("cell %s failed: %s", row.cell, e)
            n_cell_failures += 1

    # A full, force-rebuilt (or first-ever) run with no cell failures is guaranteed
    # consistent with `cands` -- record that so the NEXT run can verify it's still true
    # instead of silently trusting stale partials (see the RuntimeErrors above).
    did_full_rebuild = force or not has_cached_partials
    if did_full_rebuild and n_cell_failures == 0:
        fp_path.write_text(json.dumps(cand_fp, indent=2))
    elif did_full_rebuild:
        log.warning(
            "%d/%d cells failed during a full rebuild -- not writing %s, since the "
            "partials cannot be guaranteed consistent with %s. Re-run with --force again "
            "to retry the failed cells before trusting a non-force run.",
            n_cell_failures, len(manifest), fp_path.name, cand_path.name,
        )

    regions, dist = load_admin(aoi, cfg, settings, iso3, labels_dir, districts, regions_file)
    manifest_cells = set(manifest.cell)
    cand_totals = candidate_cell_totals(cands, origin, manifest_cells)
    unc = None
    if table is not None and not cands.empty:
        unc = _candidate_uncertainty(
            cands, table, origin, manifest_cells, recall_floor=recall_floor,
            kwp_module=kwp_per_m2_module, kwp_land=kwp_per_m2_land,
        )
    stats = aggregate(
        out_dir, manifest, regions, dist, kwp_per_m2_module, kwp_per_m2_land,
        cand_totals, unc=unc, exp_source=exp_source, aoi=aoi,
    )
    # Per-detection record for combining this run with a neighbour's (earthpv.combine):
    # global cell and border side of every priced candidate.
    from earthpv import global_grid

    boundary = _aoi_boundary(aoi, cfg, settings)
    est = candidate_estimates(
        cands, table, origin, manifest_cells, recall_floor, kwp_per_m2_module,
        kwp_per_m2_land, country=boundary.union_all() if boundary is not None else None)
    if not est.empty:
        est.to_parquet(out_dir / "candidate_estimates.parquet")
    outside = (est["in_manifest"] & (est["in_country"] == False)  # noqa: E712 - object dtype
               if not est.empty and boundary is not None else None)
    lattice = {
        "grid_origin": [float(origin[0]), float(origin[1])],
        "grid_on_global_lattice": global_grid.on_lattice(origin),
        "grid_lattice_offset_deg": [round(v, 6) + 0.0 for v in global_grid.lattice_offset(*origin)],
        "n_candidates_outside_border": None if outside is None else int(outside.sum()),
        "est_mwp_rc_outside_border": None if outside is None or table is None else round(
            float(est.loc[outside, "est_kwp_rc"].sum()) / 1000.0, 1),
    }
    if not lattice["grid_on_global_lattice"]:
        log.warning(
            "%s's cell grid is off the global 0.1 degree lattice by %s deg: its cells carry no "
            "global name, and combining its atlas needs `earthpv combine-atlas` to re-bin it.",
            aoi, lattice["grid_lattice_offset_deg"])
    if lattice["n_candidates_outside_border"]:
        log.info(
            "%d priced candidates (%.1f MWp recall-corrected) lie beyond %s's border in "
            "border cells it keeps whole; its total counts them, a combined atlas does not.",
            lattice["n_candidates_outside_border"], lattice["est_mwp_rc_outside_border"] or 0.0,
            aoi)

    meta = {
        "aoi": aoi, "threshold": threshold,
        "kwp_per_m2_module": kwp_per_m2_module, "kwp_per_m2_land": kwp_per_m2_land,
        "min_prob": min_prob, "min_building_exp_m2": min_building_exp_m2,
        "limit": limit, "districts": districts,
        "max_candidate_m2": max_candidate_m2,
        "n_oversize_excluded": n_oversize,
        "oversize_area_m2": oversize_area_m2,
        "n_osm_oversize_exempted": n_osm_oversize_exempted,
        "osm_oversize_exempted_area_m2": osm_oversize_exempted_area_m2,
        "n_osm_oversize_dedup_dropped": n_osm_oversize_dedup_dropped,
        "osm_oversize_dedup_dropped_area_m2": osm_oversize_dedup_dropped_area_m2,
        **{k: oversize_stats[k] for k in (
            "n_osm_oversize_roof_to_ground", "osm_oversize_roof_to_ground_area_m2",
            "osm_screen_applied", "n_osm_oversize_screen_limited",
            "osm_oversize_screen_outline_area_m2", "osm_oversize_screen_credited_area_m2")},
        **{k: v for k, v in oversize_stats.items() if k.startswith(("n_oversize_admitted",
                                                                    "oversize_admitted",
                                                                    "n_lead_judged",
                                                                    "lead_judged"))},
        "did_full_rebuild": did_full_rebuild,
        "n_cell_failures": n_cell_failures,
        "candidates_fingerprint_written": did_full_rebuild and n_cell_failures == 0,
        "exp_source": exp_source,
        "fraction_prob_dir": str(fraction_prob_dir) if fraction_prob_dir else None,
        "exp_scale": exp_scale,
        "calibration": str(cal_path) if cal_path.exists() else None,
        "calibration_status": cal_status,
        "plausibility_note": plausibility_note, **lattice, **stats,
    }
    (out_dir / "meta.json").write_text(json.dumps(meta, indent=2))

    # No atlas is built here. `density` used to call `atlas.build_atlas` automatically,
    # which produced the deprecated six-estimator page alongside the real product -- for
    # Germany that published a 114 GWp hero figure against a 74.8 GWp complete register.
    # Both that builder and its template were removed 2026-09-02.
    #
    # The project's capacity atlas is the evidence atlas, and `density` cannot build it:
    # it needs a national OSM solar pull and this AOI's candidates.parquet, plus (where
    # the country has mapped calibration quadrats) roofclf/SPPI sub-400 m2 building
    # parquets from separate later stages with no fixed path convention across AOIs.
    # Guessing those paths would either silently do nothing or pick up a stale file.
    # Build it explicitly:
    #   earthpv atlas --aoi <aoi> --osm-solar <national OSM solar parquet> \
    #     [--sub400-low-cells <...> --sub400-central-cells <...>]
    # Omit the --sub400-* pair for a country with no quadrats (segmentation-only).

    log.info("Wrote density outputs -> %s", out_dir)
    log.info("Summary: %s", json.dumps(stats, indent=2))
    return out_dir
