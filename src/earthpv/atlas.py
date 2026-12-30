"""Self-contained HTML capacity atlas from `density` outputs.

**The evidence atlas (`templates/pv_evidence_atlas.html`, `build_evidence_atlas`) is the
project's capacity atlas.** It tiers by STANDARD OF PROOF rather than by point estimate:

- **Verified**: every PV installation hand-mapped in OpenStreetMap (and solar thermal power
  plants at their rating). No model detection enters this tier. Until 2026-11-13 it also
  carried sub-400 m2 buildings where roofclf and the SPPI spectral index agreed (the
  AND-gate floor, Pakistan only); the owner took SPPI out of the atlases that day.
- **Best**: the hand-mapped population the model did not already find, plus its own
  recall-corrected >= 400 m2 detections, plus the roofclf-alone small-PV density where
  that half exists. The project's own pick, the highest figure it defends.

A country with no mapped quadrats (and no register to stand in for them) has no roofclf
half, so `central_buildings_path` is omitted and the atlas is segmentation-only: Best has no
roofclf-alone density below 400 m2, and the page says "not measured" there.

**Removed 2026-09-02: the six-estimator and simple atlases** (`build_atlas`,
`_build_estimator_atlas`, `_build_simple_atlas`, `templates/pv_estimator_atlas.html`).
`density` used to call `build_atlas` automatically at the end of every run, which is how a
deprecated six-exposure page kept being produced alongside the real product -- for Germany
it published a hero figure of 114 GWp against a 74.8 GWp complete register. Neither
template was embedded in any published page. `earthpv atlas` now builds the evidence atlas
and requires `--osm-solar`. Nothing can regenerate a six-estimator page any more, so the
artifacts derived from one were removed with it rather than left to drift: the unpublished
`docs/assets/interactive/pakistan_capacity_atlas.html`, the `capacity_estimators` docs
figure and its `read_estimator_totals` reader, and the README screenshot entry. That keeps
the "every figure is generated from a tracked source" invariant true. `build_combined_atlas`
still uses `templates/pv_atlas.html`. **Removed 2026-11-13: the sub-400 m2 bracket atlas**
(`build_sub400_bracket_atlas`, `templates/pv_sub400_bracket_atlas.html`), whose Low view was
the roofclf+SPPI AND-gate population, when the owner took SPPI out of the atlases.
"""

from __future__ import annotations

import datetime
import re
import json
import logging
import os
import subprocess
import sys
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd

from earthpv import atlas_config, turns
from earthpv import potential as potential_mod

log = logging.getLogger(__name__)

TEMPLATE = Path(__file__).parent / "templates" / "pv_atlas.html"
EVIDENCE_TEMPLATE = Path(__file__).parent / "templates" / "pv_evidence_atlas.html"

# --------------------------------------------------------------------------------------
# EarthPV calibration score
# --------------------------------------------------------------------------------------
# One badge at the top of every atlas saying what evidence is actually under the page,
# because "an atlas exists for this country" says nothing about whether its small-PV half
# was ever calibrated. The tiers are about EVIDENCE, not about model quality: a Bronze
# country can have a perfectly good segmentation run and simply no local ground truth to
# check it against.
# Gold and Silver also need the mapping leads mapped in OpenStreetMap to localize the model
# (owner, 2026-11-01): a third of a lead file's leads of 1 ha and up and a third of its blobs
# with a human verdict (owner, 2026-11-19: the two review pages' populations), and the
# segmentation model retrained on that mapping at least once
# (`leads_retrained`, `LEAD_SHARE_MIN`), applied by `resolve_validation_badge`. It replaced
# "every lead in the current file checked" (2026-10-31 to 2026-11-01; `leads_checked` is now
# a record the Downloads card states).
# Gold also needs the rooftop classifier checked by people, by random validation and point
# data inspection (owner, 2026-11-02), which no file on disk can show: `validation.score: gold`
# in the country's config declares it, and `derive_validation_score` stops at Silver. And it
# needs solar glint measured on a share of the country's large installations (owner,
# 2026-11-19; `glint_surveyed`, `GLINT_SHARE_MIN`): a declared Gold shows Silver until then.
# The full list of criteria is docs/atlas-quality-levels.md (scripts/build_atlas_pages.py
# writes it).
VALIDATION_TIERS = {
    "gold": (
        "Gold",
        "Fully validated and trained using OpenStreetMap imagery and labels. Covers "
        "installations above and below the 400 m² satellite floor, with the rooftop "
        "classifier checked by people on random cells and point data, and solar glint "
        "measured on a share of the large installations. Enough mapping leads mapped in "
        "OpenStreetMap to localize the model.",
    ),
    "silver": (
        "Silver",
        "Segmentation localized and validated against OpenStreetMap ground truth above "
        "400 m². Any estimate below the floor is not yet checked. Enough mapping leads "
        "mapped in OpenStreetMap to localize the model.",
    ),
    "bronze": (
        "Bronze",
        "Above 400 m² only. Segmentation with insufficient local training and "
        "validation data. Read the figures as a floor, not an estimate.",
    ),
}


EMBER_IMPORTS = Path(__file__).resolve().parents[2] / "configs" / "external" / "ember_china_panel_imports.yaml"
LEADS_MANIFEST = Path(__file__).resolve().parents[2] / "configs" / "atlas_leads.json"
POLYGONS_MANIFEST = Path(__file__).resolve().parents[2] / "configs" / "atlas_polygons.json"
GROUND_PV_MANIFEST = Path(__file__).resolve().parents[2] / "configs" / "atlas_ground_pv.json"
UNCHECKED_LEADS_MANIFEST = (Path(__file__).resolve().parents[2] / "configs"
                            / "atlas_unchecked_leads.json")


def generation_totals(data: dict, probes: pd.DataFrame) -> dict | None:
    """The electricity a page's installed PV generates in a year: each 0.1 degree cell's Best
    estimate times its modelled specific yield (`probes`, PVGIS, interpolated to the cell
    centre), so the national yield is weighted by where the capacity sits. The interval is
    Best's scaled by that mean yield: it carries no yield uncertainty. Read from the page's own
    data block, the same way `scripts/patch_atlas_generation.py` patches a published page.
    """
    from earthpv.pv_capacity import GENERATION_SOURCE, interpolate_yield

    cols = data["cell_cols"]
    ix, iy, ib = cols.index("lon0"), cols.index("lat0"), cols.index("mwp_best")
    cells = np.asarray([[c[ix], c[iy], c[ib]] for c in data["cells"]], dtype=float)
    cells = cells[cells[:, 2] > 0]
    if not len(cells) or probes.empty:
        return None
    kwh = interpolate_yield(probes, cells[:, 0] + 0.05, cells[:, 1] + 0.05)
    mean = float((cells[:, 2] * kwh).sum() / cells[:, 2].sum())
    totals = data["totals"]
    out = {
        "gwh": round(totals["mwp_best"] * mean / 1000.0, 1),
        "kwh_per_kwp": round(mean),
        "kwh_range": [round(float(kwh.min())), round(float(kwh.max()))],
        "n_probes": int(len(probes)),
        "source": GENERATION_SOURCE,
    }
    ci = totals.get("mwp_best_ci")
    if isinstance(ci, list) and len(ci) == 2:
        out["gwh_ci"] = [round(ci[0] * mean / 1000.0, 1), round(ci[1] * mean / 1000.0, 1)]
    return out


def import_ceiling(aoi: str, path: Path = EMBER_IMPORTS) -> dict | None:
    """Panels imported from China into the AOI up to the end of its imagery window, from
    Ember's customs-based export data (scripts/ember_import_ceiling.py writes the table).

    An upper ceiling on capacity built since 2017 where nearly all panels come from China;
    the entry says when it is not one (`ceiling: false` with `why_not`), and the template
    words it accordingly. None when the AOI has no entry.
    """
    if not path.exists():
        return None
    import yaml

    doc = yaml.safe_load(path.read_text()) or {}
    e = (doc.get("aois") or {}).get(aoi)
    if not e:
        return None
    out = {k: e[k] for k in ("mwp", "from", "to", "ceiling") if k in e}
    out["from"], out["to"] = str(out["from"]), str(out["to"])
    if e.get("why_not"):
        out["why_not"] = e["why_not"]
    out["source"] = "Ember"
    out["url"] = doc.get("url")
    return out


OFFICIAL_CAPACITY = EMBER_IMPORTS.with_name("official_capacity.yaml")
REFERENCE_KINDS = ("register", "statistics", "estimate")


def official_capacity(
    aoi: str, region_names=None, path: Path = OFFICIAL_CAPACITY
) -> list[dict] | None:
    """Official and published capacity figures the atlas draws beside its own
    (scripts/official_capacity.py writes the table): each a national `mw`, optionally a
    `range` and per-province `regions` keyed by the atlas's own province names.

    `region_names`, when given, are the page's provinces: a key outside them is an error
    rather than a silently missing bar. None when the AOI has no entry.
    """
    if not path.exists():
        return None
    import yaml

    doc = yaml.safe_load(path.read_text()) or {}
    entries = (doc.get("aois") or {}).get(aoi)
    if not entries:
        return None
    out = []
    for e in entries:
        if e.get("kind") not in REFERENCE_KINDS:
            raise ValueError(
                f"{path.name}: {aoi}/{e.get('id')}: kind must be one of {REFERENCE_KINDS}")
        ref = {k: e[k] for k in ("id", "name", "title", "publisher", "kind", "url", "as_of",
                                 "mw", "range", "scope", "regions", "regions_scope") if k in e}
        ref["as_of"] = str(ref["as_of"])
        if region_names is not None and ref.get("regions"):
            unknown = sorted(set(ref["regions"]) - set(region_names))
            if unknown:
                raise ValueError(
                    f"{path.name}: {aoi}/{ref['id']}: regions not on the page: {unknown}")
        out.append(ref)
    return out


IMAGERY_DATES = LEADS_MANIFEST.with_name("atlas_imagery_dates.yaml")


def imagery_dates(aoi: str, path: Path = IMAGERY_DATES) -> dict | None:
    """When the AOI's imagery was taken: the median acquisition date of the Sentinel-2
    scenes behind its composites, the middle half of those dates (`p25`, `p75`) and the
    sample of cells they were reconstructed from (scripts/imagery_median_date.py). The
    comparison with official figures dates the atlas by it. None when the AOI has no entry.
    """
    if not path.exists():
        return None
    import yaml

    entry = ((yaml.safe_load(path.read_text()) or {}).get("aois") or {}).get(aoi)
    if not entry:
        return None
    return {k: entry[k] for k in ("median", "p25", "p75", "first", "last", "windows",
                                  "n_cells", "n_cells_sampled", "n_scene_days") if k in entry}


def reconstruct_imagery_dates(aoi: str, timeout_s: int = 1800) -> dict | None:
    """Write the AOI's entry in `IMAGERY_DATES` and return it: scripts/imagery_median_date.py, a
    STAC search for 120 of its cells, a few minutes, once per AOI. None, with a warning, when
    that fails (offline, no composites): the page then shows its compose window. A subprocess
    because the script sets process-wide network options (socket timeout, IPv4) that must not
    outlive it here.
    """
    script = Path(__file__).resolve().parents[2] / "scripts" / "imagery_median_date.py"
    env = {"EARTHPV_FORCE_IPV4": "1", **os.environ}
    try:
        subprocess.run([sys.executable, str(script), "--aoi", aoi], check=True, env=env,
                       timeout=timeout_s, capture_output=True, text=True)
    except subprocess.CalledProcessError as err:
        log.warning("No median imagery date for %s: %s", aoi, (err.stderr or "").strip()[-300:])
        return None
    except (OSError, subprocess.TimeoutExpired) as err:
        log.warning("No median imagery date for %s: %s", aoi, err)
        return None
    dates = imagery_dates(aoi)
    if dates is None:
        log.warning("No median imagery date for %s: no scenes found in its sampled cells", aoi)
    return dates


def leads_release(aoi: str, path: Path = LEADS_MANIFEST) -> dict | None:
    """The AOI's mapping-lead file on GitHub: segmentation candidates more than
    `min_distance_m` from any OSM solar feature, from the run behind this atlas, with its blob
    file and, where a person has judged outlines on the review pages, its confirmed file
    (outlines judged solar) and the count of those judged not solar and left out.
    scripts/release_leads.py builds the files and writes the manifest; the page links the
    file rather than embedding it (India's is 91 MB). None when the AOI has no entry."""
    if not path.exists():
        return None
    e = (json.loads(path.read_text()).get("aois") or {}).get(aoi)
    if not e:
        return None
    return {k: e[k] for k in ("url", "file", "n", "size_bytes", "osm_as_of", "min_distance_m",
                              "made", "note", "steep", "lowconf", "water", "blobs", "confirmed",
                              "since_last", "all",
                              "judged_not_pv", "from_review") if k in e}


def leads_checked(aoi: str, path: Path = LEADS_MANIFEST) -> dict:
    """Whether every lead in the AOI's current mapping-lead file has been checked by a
    human: a record the Downloads card states. From 2026-10-31 to 2026-11-01 it was a
    requirement of Silver and Gold; the owner replaced it with a share mapped to localize the
    model (`leads_retrained`), since checking every lead buys few labels per hour.

    The check is a declaration in `configs/atlas/<aoi>.yaml` (`validation.leads_checked`),
    like a quadrat's Rule-1 status, and it names the lead file it covers by the `made` date
    `scripts/release_leads.py` writes into the manifest. It holds only while that is still
    the file the atlas links: a rebuilt lead file holds leads nobody has looked at. An AOI
    with no lead file has nothing a reader could check, so it is not checked either.
    Returns `checked` plus who, when and which file, for the page."""
    cfg = atlas_config.load(aoi)
    release = leads_release(aoi, path) or {}
    out = {"checked": False, "file_made": release.get("made", ""),
           "made": cfg.leads_checked_made, "by": cfg.leads_checked_by,
           "date": cfg.leads_checked_date, "note": cfg.leads_checked_note}
    out["checked"] = bool(release and cfg.leads_checked_made
                          and cfg.leads_checked_made == str(release.get("made")))
    return out


# The share of a lead file's leads, and of its blobs (outlines above the merge cap), that
# must have a human verdict before the model's retraining on them counts (owner,
# 2026-11-01: "mapping all leads does not make sense"). A third, because that is where the
# real installations are: in the ranked file the top third held 69% of the leads people
# later mapped in Pakistan (v3's 2026-07-16 file, 385 of 4,435 mapped by the 2026-10-25
# pull) and 87% in Yemen (2026-10-28 file, 246 of 2,259 mapped by 2026-10-31), and 46% of
# the leads holding a registered unit in Germany; below it 4% of Pakistan's and 2% of
# Yemen's leads were real. scripts/lead_share.py, results/lead_share/.
# Since 2026-11-19 (owner) the share counts only the leads of `LEAD_RULE_MIN_M2` and up, and
# the blobs: the populations of the large installation and solar farm review pages
# (scripts/oversize_review.py). Smaller leads reach no review page and, unchecked, are no
# longer offered to mappers, so nobody could give them a verdict.
LEAD_SHARE_MIN = 1 / 3
# The smallest lead the share counts: scripts/oversize_review.py's LARGE_MIN_M2 (1 ha).
LEAD_RULE_MIN_M2 = 10_000.0


def leads_retrained(aoi: str) -> dict:
    """Whether the country's leads have been mapped in OpenStreetMap to localize the model,
    the lead requirement Silver and Gold share (owner, 2026-11-01).

    One turn of the mapping flywheel: at least `LEAD_SHARE_MIN` of a lead file's leads of
    `LEAD_RULE_MIN_M2` and up, and of its blobs, have a human verdict (the real installations
    mapped in OpenStreetMap, the rest judged not solar), and the localized model was trained
    again on the OSM solar that holds that mapping. A declaration in
    `configs/atlas/<aoi>.yaml` (`validation.retrained_on_leads`) naming the lead file, the
    shares and the new model. It does not lapse with a rebuilt lead file, since "at least
    once" stays true; a declaration made before 2026-11-19 counted leads of every size, and
    stands.
    `blobs_share` defaults to `share`: a declaration made before the blob file existed
    counted the blobs among the leads. Returns `mapped` (the shares are met), `retrained`
    (that and a model named) plus the declaration's fields."""
    cfg = atlas_config.load(aoi)
    share = cfg.retrained_share
    blobs = cfg.retrained_blobs_share if cfg.retrained_blobs_share is not None else share
    out = {"leads": cfg.retrained_leads, "model": cfg.retrained_model,
           "share": share, "blobs_share": blobs,
           "by": cfg.retrained_by, "date": cfg.retrained_date, "note": cfg.retrained_note}
    eps = 1e-9
    out["mapped"] = bool(cfg.retrained_leads and share is not None
                         and share >= LEAD_SHARE_MIN - eps and blobs >= LEAD_SHARE_MIN - eps)
    out["retrained"] = bool(out["mapped"] and cfg.retrained_model)
    return out


# What a Silver or Gold page still lacks. Keys are stable: scripts/build_atlas_pages.py picks
# its banner sentences by them.
LEAD_RULE_GAPS = {
    "leads_mapped": "Needs more leads mapped",
    "leads_retrained": "Model not yet retrained on them",
}
# The badge's sub-line under a page shown below its earned tier: one plain sentence for the
# first gap `lead_rule_gaps` names (a page whose leads are mapped lacks only the retrain).
LEAD_RULE_SUB = {
    "leads_mapped": "Needs more leads mapped in<br>OpenStreetMap to localize the model.",
    "leads_retrained": "Leads checked; the model is not<br>yet retrained on them.",
}

# Gold also needs solar glint measured from space on a share of the country's large
# installations (owner, 2026-11-19): an instrument independent of the segmentation model and
# of the mappers, which corroborates the installations that carry most of the capacity and
# fits their panel pose. The population is the installations of `GLINT_MIN_AREA_M2` (1 ha, the
# review pages' "large") and up mapped in OpenStreetMap, dissolved as the atlas counts them;
# one is MEASURED when a glint survey (scripts/glint_pose_survey.py) read at least
# `GLINT_MIN_CLEAR` clear Sentinel-2 scenes over it. Whether a pose then fits is physics
# (latitude, season, tilt), so it is reported, never required. Enough: a third of them (as the
# lead rule asks), never fewer than `GLINT_MIN_N` (100, a detection share to about +-0.08) or
# all of them where a country has fewer, and `GLINT_ENOUGH_N` (1,000, about a day of
# Planetary Computer reads) where a third would be more, drawn as a census or at random. A
# declaration in configs/atlas/<aoi>.yaml (`validation.glint_survey`), whose numbers
# scripts/glint_coverage.py computes; like `retrained_on_leads` it does not lapse.
GLINT_MIN_AREA_M2 = 10_000.0
GLINT_MIN_CLEAR = 10
GLINT_SHARE_MIN = 1 / 3
GLINT_MIN_N = 100
GLINT_ENOUGH_N = 1_000
GLINT_RULE_SUB = "Solar glint not yet measured on<br>enough of its large installations."


def glint_required(eligible: int) -> int:
    """How many of `eligible` large installations a Gold country must have measured."""
    if eligible <= 0:
        return 0
    third = -(-eligible // 3)  # ceil(eligible * GLINT_SHARE_MIN)
    return min(eligible, max(min(GLINT_MIN_N, eligible), min(third, GLINT_ENOUGH_N)))


def glint_surveyed(aoi: str) -> dict:
    """The country's glint declaration (`validation.glint_survey`) and whether it meets the
    Gold rule (`met`): measured >= `glint_required(eligible)` on the `GLINT_MIN_AREA_M2`
    population."""
    cfg = atlas_config.load(aoi)
    out = {"survey": cfg.glint_survey, "eligible": cfg.glint_eligible,
           "measured": cfg.glint_measured, "min_area_m2": cfg.glint_min_area_m2,
           "by": cfg.glint_by, "date": cfg.glint_date, "note": cfg.glint_note}
    out["required"] = (glint_required(cfg.glint_eligible)
                       if cfg.glint_eligible is not None else None)
    out["met"] = bool(cfg.glint_survey and cfg.glint_eligible is not None
                      and cfg.glint_measured is not None
                      and (cfg.glint_min_area_m2 or GLINT_MIN_AREA_M2) == GLINT_MIN_AREA_M2
                      and cfg.glint_measured >= out["required"])
    return out


def lead_rule_gaps(aoi: str) -> list[str]:
    """The keys of `LEAD_RULE_GAPS` the AOI has not met: empty when a page may show the tier
    its calibration earns."""
    r = leads_retrained(aoi)
    if not r["mapped"]:
        return ["leads_mapped", "leads_retrained"]
    return [] if r["retrained"] else ["leads_retrained"]


def lead_rule_sub(aoi: str, earned: str) -> str:
    """The badge's sub-line for a page shown below the tier its calibration earns: the
    earned tier, then what is missing (the lead rule first, then Gold's glint rule)."""
    gaps = lead_rule_gaps(aoi)
    if not gaps and earned == "gold" and not glint_surveyed(aoi)["met"]:
        return f"{VALIDATION_TIERS[earned][0]} otherwise.<br>{GLINT_RULE_SUB}"
    gaps = gaps or ["leads_mapped"]
    return f"{VALIDATION_TIERS[earned][0]} otherwise.<br>{LEAD_RULE_SUB[gaps[0]]}"


def leads_for_page(aoi: str, path: Path = LEADS_MANIFEST) -> dict | None:
    """`totals.leads`: the country's mapping-lead files, every one linked (owner,
    2026-12-11): the confirmed file (outlines a person judged solar on the review pages)
    first, then the model's unchecked lead and blob files with the screens applied to them
    (`leads_release`), so every atlas ends with the files a mapper works from. From
    2026-11-19 to 2026-12-11 only the confirmed file was linked. Plus whether every lead has
    been checked (`leads_checked`). A country whose run is not on this machine (Sweden) has
    a confirmed file only, from its solar farm review (`from_review`)."""
    release = leads_release(aoi, path)
    if not release:
        return None
    page = dict(release)
    c = leads_checked(aoi, path)
    page["checked"] = ({k: c[k] for k in ("by", "date", "note") if c[k]} | {"all": True}
                       if c["checked"] else {"all": False})
    return page


def unchecked_leads_release(aoi: str, path: Path = UNCHECKED_LEADS_MANIFEST) -> dict | None:
    """`totals.unchecked_leads`: the country's unchecked mapping leads in one GeoJSON on a
    release of its own, linked in a card marked unchecked beside the confirmed leads' slot.
    An exception to the confirmed-only rule (owner, 2026-11-19) that the owner decides per
    country in `configs/atlas_unchecked_leads.json`: Bulgaria (2026-12-11), whose leads no
    person had reviewed. Every lead more than `min_distance_m` from OpenStreetMap's solar,
    the blob file's `oversize` outlines included. None for every other AOI. Since every
    atlas links its lead and blob files again (owner, 2026-12-11), the page shows this card
    only where `totals.leads` links no lead file of its own."""
    if not path.exists():
        return None
    e = (json.loads(path.read_text()).get("aois") or {}).get(aoi)
    if not e:
        return None
    return {k: e[k] for k in ("url", "file", "release_url", "size_bytes", "format", "made",
                              "n", "n_oversize", "oversize_min_m2", "osm_as_of",
                              "min_distance_m") if k in e}


def polygons_release(aoi: str, path: Path = POLYGONS_MANIFEST) -> dict | None:
    """`totals.polygons`: the AOI's solar polygon file on GitHub, every outline the model
    drew behind this atlas and every OpenStreetMap solar feature it counts, in one
    GeoParquet (scripts/release_polygons.py, which writes the manifest; owner, 2026-11-11).
    The Downloads section links it after the lead files. None when the AOI has none."""
    if not path.exists():
        return None
    e = (json.loads(path.read_text()).get("aois") or {}).get(aoi)
    if not e:
        return None
    return {k: e[k] for k in ("url", "file", "size_bytes", "format", "made", "n_model",
                              "n_model_leads", "n_model_reviewed", "n_osm", "n_osm_csp",
                              "osm_as_of", "min_distance_m") if k in e}


def ground_pv_release(aoi: str, path: Path = GROUND_PV_MANIFEST) -> dict | None:
    """`totals.ground_pv`: the AOI's ground-mounted PV installations on their own, one
    GeoParquet with OpenStreetMap's ground-mount outlines, the model outlines a person judged
    solar and the unchecked model outlines on the ground, each with an SPPI check
    (scripts/release_ground_pv.py, which writes the manifest; owner, 2026-12-09). The
    Downloads section links it after the polygon file (owner, 2026-12-10). None when the AOI
    has none."""
    if not path.exists():
        return None
    e = (json.loads(path.read_text()).get("aois") or {}).get(aoi)
    if not e:
        return None
    return {k: e[k] for k in ("url", "file", "release_url", "size_bytes", "format", "made",
                              "level", "n_osm", "n_judged", "n_detected",
                              "n_unjudged_above_cap", "n_sppi_pass", "n_sppi_flagged",
                              "n_sppi_unscored", "sppi_sensitivity", "osm_as_of") if k in e}


def derive_validation_score(aoi: str, has_sub400: bool,
                            labels_dir: Path = Path("data/labels")) -> str:
    """Default tier from what the atlas actually has, overridable by the caller.

    **Gold** is never returned here. It needs the sub-400 m² half, which in this pipeline
    exists only where exhaustively mapped calibration regions (or a complete national
    register) support a coverage ratio, and people having checked the rooftop classifier by
    random validation and point data inspection (owner, 2026-11-02), which no file shows.
    **Silver** is that half unchecked, or no sub-400 half but local ground truth the
    candidate-precision table was fitted on. **Bronze** is everything else.

    This is a default, not a verdict. Gold, and cases where the evidence is real but of a
    different kind -- Germany's half is calibrated from its register rather than from mapped
    quadrats, and its Best estimate still fails its own register check -- are a judgement
    recorded in `configs/atlas/<aoi>.yaml` (`validation`, see `resolve_validation_badge`)
    or passed with `--validation-score`, not something to infer from file existence.

    The tier returned here is the one EARNED by the calibration evidence. Gold and Silver
    also need a share of the mapping leads mapped and the model retrained on them once, which
    `resolve_validation_badge` applies on top (`lead_rule_gaps`), so a country can earn
    Silver and still show Bronze.
    """
    if has_sub400:
        return "silver"
    # Silver wants LOCAL GROUND TRUTH the model was checked against, in either of the two
    # forms this pipeline produces it: a candidate-precision table fitted against a real
    # recall reference, or exhaustively mapped calibration regions for the AOI. France has
    # the second and not the first -- its table carries `recall_reference: none` on
    # purpose -- and its segmentation was still retrained in domain and scored against
    # 2,622 hand-mapped installations, which is what Silver is describing.
    table = Path("configs/calibration") / f"{aoi}_candidate_precision.yaml"
    if table.exists():
        try:
            import yaml

            if int(yaml.safe_load(table.read_text()).get("recall_reference_n") or 0) > 0:
                return "silver"
        except Exception:  # noqa: BLE001 - a malformed table must not break the atlas
            pass
    # ONLY an AOI-scoped directory. `data/labels/` itself holds Pakistan's 31 boundaries
    # in the legacy flat layout, so globbing it would hand every AOI on the machine a
    # Silver it did not earn -- the same AOI-agnostic globbing that once pooled 318,611
    # French features into Pakistan's mapped reference. An AOI whose quadrats live flat
    # is covered by the recall-reference branch above.
    scoped = Path(labels_dir) / aoi
    if scoped.is_dir() and any(scoped.glob("*_calib_*_boundary.geojson")):
        return "silver"
    return "bronze"


# Self-contained: style, logo and markup, so a template adopts the badge by dropping in one
# `__VALIDATION_BADGE__` placeholder and never a copy of the CSS or an image path. The mark
# is the EarthPV logo carried as a data URI and drawn through a CSS mask, so it takes the
# tier colour and needs no file next to the page -- these atlases are standalone HTML that
# also get embedded in iframes and screenshotted from a staging directory, where a relative
# image path would break in at least one of the three.
_VSCORE_LOGO = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAEgAAABICAYAAABV7bNHAAAWUklEQVR42t1ceZRdRZn/qu6973X36+4sxLBkVaOQiIAIkwGPuEAUHRAE5DgqI4KOiqPjMMqMo06ijo77chAVZ9ThAKKN24BERWaaRRYxLEpCtE1M0tDdSS9vv/fW8lV980eqMpWbl6YDScDUOffk5b1av/qW37fcZvA0t9WrV/M1a9YAY8wCAOzYsaO3t7d3BWPsGM754iRJuqy1wDm3QogaY2x8YmJi7ZIlS2pExBhjBIdqIyLuP2dZdprW+luIuBkRDe2laa0bzWZznhvPDmXiRAAAaZouVEr9MCSC2dlU8GhETI0xWin1zXD8Ic059Xr9xVrrYUcUZYzJrbVUIBYSEUkp79ZaqzzPVwEAeyoEIiL+jCWw2xzL83wpIm4nIkLE3BMEEXOt9VZE3Ky1nnBitV1KeRMiPk5EXU602AzWYqEYDg4Oxo5r/y7P8zWuT1wc84wgkFLqfxyH5O7fu7TWZ4+NjVX8xkdGRuZlWfayRqPxOq31iJTyk0/mEL6/J4ZSakBKeWcoqkViPq16RwhxliOKICJSSn14dHR0SZqmFyilLs/z/NXFsfV6/Ywsy/5ZCHF1u90+sajkO7WpqalFxYsZHByMEXFEay1HRkZ6ivPUarWl4RzxwaYRAADn/DIAIM55WSn1BWvtjsMPP/x3nPN+AIAkSUBKeUej0XhHT0/Ps0ul0ts45ycRkYrjeAUAbASABwGAA4DtcBExYwx7enreI6U8Kc/zCxljVSKKV6xY0WWt/Zm1limlSkQkGWNmy5YtXQsXLrzGGCMA4K1EFDHGzMHkHgYA0Gg0Dgt0yyNpmn480D/SGJN5xWyMIa31OCLe2G63zwQArrXeppT64XSWbPXq1RwAoN1uH2GMEYg4tn379uMAAMbGxuY3m82XTU5OnlGv15c5nbRAaz1ERNRoNI6eCXfu9zYwMODN+kpjjHWW6cda60kissYYExDKKqV+JqW8xGMe35RS39daj/kD7E1vBOL8YUS8eWJiok8I8a+IOBFYSKGU+s7IyMg8rfU1WZZ99WmDEH7RZrN5gdtcmuf5fZ4mRCS11o8IIa5ot9tHdhhfIqI4z/N3EhHleb50upt2Oif2eibP80+FeNM9xl3Uzx13VYgoOejcE1oQKeWlTrxaQohJIrJEhEqpDY1G46v1ev29Sql3t9vtS9rt9lnVavX4sbGx+V5stmzZMpuIUAhxbqfbdtZotwOmaboywFpojLGIaB0gzZ2heM8TzXNQCISIb3ciJay15DdK0zREbGqtH1ZK3ZCm6WVa60khxFWdcExg9eakafq69evXz9Vaf9atqYwx1j+IaBFRE5HRWt89MTHRl6bp6ycnJxc8bRzUarX+2h/cWkt+s87D0M70a6XUH9vt9pla628jYr1INCnlQChi3oynaXqS1voOrbUhIhobG1uqlPq+4yAdEsg96C5h26ZNm+ZrrVuOwx9oNpvn84Nt4pMkaVprpZTyBmPMFOc7z2etZQAQAUBijGFJkiyLokgkSXJJnudHa62vBwCNiI08zy+q1+uXOG/em3lijIExZqtS6koA+IrW+sFWq4WMsSm3/h6ev18fAPKenh6y1t6llLpKa/1ZrfX9B93Mp2m6sNlsLnfi9pj3t9xtGvevcnrhR55Dsix7q9cjzWZzxUyszcDAQDQ4OBhLKS9yY2XAsZ6DJBGREOJ7RBR5a/t0IWkWfO7WWu9GoOCzIiKLiM1qtbqYiHie56ucQichxNVOicZ78b8iIorD9bTWjwToXbt1pI8eNJvNYzzR3diIiBg/mMQJg1uPP/74YQ4Je3QNiCg55xHnPAEAE0VRpaen53zGmFVKbbPWGkSsI+LdjDFas2bNHiiaMUYOAZMz769ot9uXKKVeY4z5E+e8DACxW6dkjJFCiDdwzpe12+1L/VjGmDkowbjQXBLRbES8UCn1A0Tcjoje7KLjjLvq9foblVI3IqJwyvJhAIDh4eFuRKwppR5yhJhRSEUp9Qsiona7/ap6vT5XKfURpdSPpZRrpZRXtlqtF05OTi4wxhAi7hgcHOw6oI7r3li8Xq+fJKX8ASI2ihbJEUm7gNjPhRAX1Ov1v1BK/QsijrVarVVOTB7VWv/6icBcgKLPd4Rf3Ww2n+V/Hx8ff1Gj0VgZinuaphcYYzIp5RcPCJr2hCl+v27duqRarc5qt9tHPPTQQ7OHhobK4+PjR+Z5vkpr/TlE/H0YSQxCqw9mWfam8fHx542Oji5x3LBWSvnTAFnz6dyaPM8vSdP09eEet23bNkdrXdday1ardbiHB853O15KuWa/c0+40XXr1vUIIc7SWn9Ja32HUmozItYQsaqU2oqIDyilrsnz/NJGo/H89evX92ZZdqrHKmEYxOGTjXmev2tgYCASQnwAETdJKU/oEB1k03FUKOqIeKfW+qFCrCg6UCIV+WidUuoyRPxDBxFqE1HNGFNDxFYBJW/NsuyjExMTxzQajVMQ8U7/kzf3jqPuF0Jc5wGfEOKGRqNxShGMFizlbqFVb/WEEFcKIa4tIvH9Hor1kzUajedrre8KDv07KeWnW63W6WNjY/OvvvrqpFqtzsqybHG9Xn+xEOK1aZq+RwjxbUTc6sYYrfUN7Xb7zDzPv0xEwhiDiCidY+mJrb25d4r1lna7fVaIXxzHREVR8f+v1+vLAizFDijnZFl2ijGm6Q75M631K3yfPM+fg4jvUEpdq7W+X2s9bIypGWMmtdZbtdYPCCHuVUpt94d2APG7Usqbw/BH6G54l6QQInlQCPG+NE0XFvc5ODgYH2zHkwMATE5OrkBEg4ib0zQ9OyDM2xHxftqH5g6dh4TSWle11telafqX1Wp1sZTyY1rrraEv5+CADAhVV0oNpGl6bq1Wm93JJ3RWMD4g5txPOjEx0SelHNVaf3doaKjsCHMxIm4ODm2JSLnDo3MljIv/KAf9ZUEnaUS8Qyn1/iI3AABs3LixL8uyixDxNueJU6CzdiMwIo4opa6XUl5Ur9efOwNowvabaAkhviml/JQPYyqlbipwwy6CBDhHOR1SDGe0EPF2pdQ/tVqtYztYIN7JtWi1Wi9QSn0EEe9HRCxyZGGNTGu9Tkr5jTzPL03T9KSxsbH5PhW0t7av6RPOGLMTExMnd3d3r+jt7b0my7JTS6XSDVEULbbW6sLcnDt3OWyImDHGhojoPq317UKIe+fOnTtcUKYRAOwB991vHABs+Fur1To2SZJXMsbO4JyfGMfxtDEdYwwBwCQRVa21o1EU1YUQ/9bb2/ugP+c+E8i3TZs2zV+2bNl4nucvL5VKN3POex1xYs45KxCjxhgbttb+0Vr7WwB4iIg2dHd3b+1w8Mgd3O6DLuSMMQy/37x586x58+YtL5VKJ0VRdCJjbDkALGSMPSuKovLe5lNKvaVcLl/vsyJPKu3jqDvebrdPKJVKP3HEQQCIGGPMidrtxpjHAGBLs9l87MgjjxyfJohGzjm0AID7shc3xobEcgRuAMB97gEAgImJib5SqXRUqVRaZIxZFMfxfMbYojiO/8Y5sJEQorxfHM96vT5Ha/3HQpTOy/yZ06BZH0bgB9jKsoGBAb9ePJ3yVUptC+DF5UXwuK8cxBljRin1H3EcLwvEKlxwtlsgAgDtuIMOZhLO6SbTQYT9wwGAarVahXMeBdHFPVA03xfrxRgzWZa9KUmS893hYwAAa+2ukKq1do6TX8MYs8+UAid3SdZdFHodwxiLiXZu0Z0D9jn17KhPtVptdpIkn9s5l/UxHmCMgasCA8bY7JlGFac7zEz7PRV3Yc6cOWCMYdPFluJ9ES2t9T/GcXxUyD3FyRljR8zkUDM9/P7uGyh0mpqa6p01a1YPEVnGWCdE8sQEcpPZiYmJoxhj73XcE/nJArZkbrNLwixGkXM2bNiQLF26dC4RWT8mTVOoVCrkxvNKpVIDAErT1PcLIUnYrwoAJk3TZwX99obxCACYs7g1AIDe3t4K57zLWUKOiPLJcBBnjKGU8v1RFM0CAM05j51IEQAwzjm4tA0wxha7cXbPi2ZWKfW1KIreSETSKXLW3d0NgbmO8jw/Noqif+ju7n4HAMgg3kNEBG4922g0lpXL5fO6u7u/RETKzQewswJtF3e7z4YxlhhjfsgYu9iBxVmlUikmIu0ue3KfMQ8RsXa7fSQi1nz54E4/cZfLY91jHKSfrNfrcwvBKO58taVF36tDkeavBwcHuxBxxxNkWzf6KGOwj2n9YWfKP+RDI0KI1/g8pAvNnlc08/yJxZtRkiQfiKJotrXWcs4ZETGfYXCfPUsTY2wuADy7MD8HAIjj+G2c8xIAKMcx1lpLducE2iHvq1euXPmiKIrmW2vR/WatteT+1QBAiHjbwMBAxDlf6cTHzuABY8y9p59++kp3uCMLmGi8qB74E+meWq327CiK3unl1FpLjDEgoq3W2ocdG1vHooZzzsrl8nEBqzMAMCMjIz2c87cSEVhrY2st82Lp9FlsjNHVavWmKIougp0FVsQ5Z9Za5vow58owAFi7atWqF0ZRNNcRmbv5fGg1xD1+/la9Xn+0p6fnXLev57h9c2utLpVKEzMmkNM9VKlUPh9FUcVaaxljPLiJX3LOd7FiiIWiKHppsFDEGKN58+adxTlf4uU9SAWTtda4OW9fsGDBVBRF5wQb95sl9zkyxug8z++tVCpnujkwnM+rgOCx7vuNQogmY+yMDRs2VDjny9zcERE1p6ampjoZmL2GNNI0vaCY9HcpW91sNs9BxJEgIbGrEEBr/Yd169Ylof7xseZimW+oP7Ise2OWZS95ouCa1voRN+evZhiPs27cVyYnJxdorXWj0XgeIv4mmHN9Jxco3ptotdvtI8rl8lVetByLG3eDd8VxPBFF0VFeL7Gd6I5ba4lzvmz58uXHAcADjDHbbDZXGGOOI6JmaF2CogNOROnQ0NDNRx999CcQsQ0AKkS5TlQMAJQQ8Zbh4eFua+1ziajl9sgKJj7kAgMAXVLKWyuVygvjne0FALAgOPdmxpgt1iZ2qhHmjDFUSv2XV5TeR3GmnSmlvpgkyXK/uLU25pyTQ9TIOU9KpdI5APAAEfEbb7xxeMGCBccrpUwxHFIul0lrzefNm4cnnHBCes8993zBGPPlQLR2NQcHklKptKNWq+nR0dFTpZTY3d0NeZ6DtZYqlQrL8zys3mAAAH19fV3HH3/8ZkT8uDvrSxljh7n9xsaYhzrhp7gYj3GY57NJkrzaO6NOv1jOeWSMGe7t7f2pUuqW4oSun2fT8wYHBz8+NTXVc/bZZ9/irKBxipYCBW0ZY6U8zy9rt9vzS6XSdQCgHBgl71g6zuTGmHTDhg2nrVy58oOlUunN1lrp9+hxmesLQe6fE9FjjLHXIuKJrgzntb4GwFm0dXvVP2E4M8uyy73376q/bBjOkFJePDIy0oOIqU/XdChKskRE1Wp1cZZlb5iJknAZz8/PQP884NLQv92XpAAi/mL16tUcEceC4i3j5my2Wq3Di0nQPZzHLMuuCJSyKVRhWRcD4lLKt4XKOwCLYd/fuYPc40CadIH18JHGGOPTye69DRPUEmJQ3CCMMUYp9dEdO3b0ugC9CeLfezzu8gQRGSHE+6rV6mJnJHzZn7/0/+1IHG/KG43GYUqpb3V3d3/Gx3A8uHJYhACAGWMuZ4xZVwi+RwtMPbPWfqnRaDw/juNT3G9JEKPe9Tixub7dbh8fx/EiNz4O+7nP/rtf9vf3rwx8qKg4r/8cRREDgAQAuDHm7q6urlOcgfC60Pt1P90r7Fm/fv0yIcS1iNjQWjc7VV74ai8AgGazeVpQU1gUK+MKnxpEVJZSft2La4fKLuM+py6F9JlOhZbBvISI6dDQUNkVZZIvtOrQvzguGx4e7pZSXhVUu/r9y/Hx8eftjYNg7dq15S1btnStW7eup1arLc2y7LQ8z9+llPomIv4Gd7aqz1EppX7u8+ZhtajPgTmWvWpwcDDWWleD/JcqPJkr1rzJzfsHItKIKIp9XXJQI+KvnCje7arE8g7zKrfmrnG+1hARHwxUgyYiK6W8da/EmUlrtVov8C+PtFqtVQXuUgUlbYiIms3mMUKIK2aiPNM0PS/LslNn0ldr/e/1en0O7WOTUl41NjZWcZdCBf3zhqKDOp2Z381/YYxhX1/fBk/hRqPxgBDiVXEcv4kxdk4URXOcfkHnOyVa61v7+/t/32g0TrbWfhQRqRg/cmaec85Nf3//j0ZHR08ioo85yxl7nRcCvSiKkjRNr67X6yaKok84l4Xt9IAYC6OLPiLpQqxlRPzP/v7+Yznn3d6tAYAIETeNjo7e7P3FJ5U49KxXzFVNTk4u7O/vfwtj7G/jOPbeOyqlvsY5/yUApFprEccxICJz3jwgIgAAxbEPSLI5ACC11ikAMPe9BQDSWkOSJKFB6QWASGvd3HXD/99/V2ANEXkcx/5sEWOsi4jekiTJRd4v45zHWut3l0qlb4R5sP1VXrcr+j80NNSvlPp7RNxCz/BWhCwjIyM9YYXZU049d8qEesrXarXZvb29l3PO388577PWKh96cOzPwopWH+R3LE8+Ssg5j5RSXy2VSrdJKctCiO6urq6jyuXyagCoOBdkFwp3Hv92xtg6RJwdx3EZABYxxo7wv3voQUQ8iiIEgEQpdWG5XL7xgL8XViwqaDabyxHxJ4VChr2Z4Y4tz/NLCmuUiGgieCN6N6uZ5/n1YW2i1vrTRXgR9ldK/WKmZXdP+Y1Dxx0YcNRGADg3y7I3J0ny+TiOj/Cp6QBQktMVNc75dxCRjDETpVKpIYQQeZ7fWtxnEDTbDZi6VJMAALjwwguN4yzTIc9FDjC2jDHv9qmsA06gDoTySv36qampO/v6+q5MkuQcD/FdaIM5RN5nrVXlcvlDADvfFLzssst6KpXKMiHEqZzzRYyxRVrrxZzzPi8qwbIRAFAURa9079OPIOLvrbXP9RHIQsgjUUq9t6en508H/ZXLvRQmgAuOX+5qDT2KteFrUEqp7xJR0m63/0oppacLfIW+X+gYd1LIgY8oPR6aDvM8HUTiwcsoL/E10QWor5w7sHZkZKQnTdPXuWIoQ0R5iHpDooSvUoV/qcEhbBPoOj//Ta6gYf9Ukh0IbhoeHp6rlPpeoGwxJJLW+tFarbY0TdOTfdGm97eKBJrJ4zlHa33fww8/XCEi5t9cfMa10GK4gnAMRS646bYQ4vVTU1OLEPHR6ZzSoi9Y+M4T/Z5t27bNeUr+1kEk0q7XFVqt1ss9uHQEMGFdoQ+wK6UGAv/JzJB7vDm/bXJysv/PgjidRK7Vah2ulPpvr1cRUTukqx03rW+1WquklJ/02ZBCIK/IRbvGKqWu89W3f1bE6SRyWZZd4UWiKHKOm77earU+Y4wZLbyZuAfXOGu1xlee/FkSx7fVq1eHVu4UH69xjIIu7uSDXsN5nt+OiO0CkdAjZEQcE0KcE9YVwKHQvMht2bKlS2v9qeBPU3g4oIPguwlNe1Bf+CP/x0wOyT++FL6M4jDTrwv+nClgJ+sI9nie5xd3Et1DroWOr3u96oOIWA1S1jpQ1kJK+eWxsbH5RVB6yLcCNy1RSn0rwEm5Uura8JWFQ5prZhpGyfP85VrrK9M0PTnUXQdaEf8fPZS1td8Iip0AAAAASUVORK5CYII="

CONTRIBUTE_URL = "https://open-energy-transition.github.io/earthpv/contribute/"

_VSCORE_CSS = """<style>
header { position: relative; }
.vscore { position: absolute; top: 2px; right: 0; display: inline-flex; align-items: center;
  gap: 10px; padding: 8px 14px 8px 9px; border-radius: 12px; text-decoration: none;
  background: var(--vs-bg); border: 1px solid var(--vs-rim); max-width: 246px; }
/* A filled medallion, not a masked outline. The logo was drawn in the tier colour as
   line art, which at 26 px made gold, silver and bronze nearly indistinguishable and
   barely visible on a dark panel. A solid disc carries the colour, the mark is knocked
   out of it in a dark ink, and a ring lifts it off whichever background it lands on. */
.vscore-mark { width: 34px; height: 34px; flex: none; border-radius: 50%;
  background: linear-gradient(145deg, var(--vs-hi), var(--vs) 58%, var(--vs-lo));
  display: grid; place-items: center;
  box-shadow: 0 0 0 1.5px var(--vs-ring), 0 1px 3px rgba(0,0,0,0.45); }
.vscore-mark::after { content: ""; width: 21px; height: 21px; background: var(--vs-ink);
  -webkit-mask: url(%LOGO%) center/contain no-repeat;
  mask: url(%LOGO%) center/contain no-repeat; }
.vscore-label { font-family: var(--font-mono, monospace); font-size: 8.5px;
  letter-spacing: 0.14em; text-transform: uppercase; color: var(--muted, #8b8b8b);
  display: block; }
.vscore-tier { font-size: 14.5px; font-weight: 800; color: var(--vs-text); display: block;
  line-height: 1.15; letter-spacing: 0.01em; }
.vscore-sub { font-size: 10.5px; line-height: 1.35; color: var(--ink-2); display: block;
  margin-top: 2px; }
.vscore-cta { font-size: 10.5px; color: var(--vs-text); display: block; margin-top: 3px;
  font-weight: 640; }
a.vscore:hover .vscore-cta { text-decoration: underline; }
/* Saturated and pulled apart on the colour wheel: warm yellow, cool blue-grey, red-copper,
   so the three read differently at a glance and not just side by side. */
.vscore--gold {
  --vs: #d99a10; --vs-hi: #f7cf62; --vs-lo: #9c6b06; --vs-ink: #241a03;
  --vs-text: #edb733; --vs-ring: rgba(217,154,16,0.60); --vs-bg: rgba(217,154,16,0.11);
  --vs-rim: rgba(217,154,16,0.46); }
.vscore--silver {
  --vs: #eef3fa; --vs-hi: #ffffff; --vs-lo: #a7b4c4; --vs-ink: #171c24;
  --vs-text: #dce4ef; --vs-ring: rgba(238,243,250,0.62); --vs-bg: rgba(238,243,250,0.10);
  --vs-rim: rgba(238,243,250,0.40); }
.vscore--bronze {
  --vs: #bd5f22; --vs-hi: #e89159; --vs-lo: #7d3a10; --vs-ink: #f7e6d8;
  --vs-text: #d97c3f; --vs-ring: rgba(189,95,34,0.62); --vs-bg: rgba(189,95,34,0.13);
  --vs-rim: rgba(189,95,34,0.50); }
/* LIGHT PALETTE. The metals above are tuned for the dark page and silver in particular is
   near-white: measured at 1.03 contrast against the light panel, i.e. invisible. These
   override under BOTH of the page's own light selectors -- the media query for the system
   default and the explicit attribute for the in-page toggle -- so the badge follows the
   theme in either direction. Measured on the light panel: disc contrast 3.7 gold, 4.8
   silver, 5.7 bronze; tier text 5.1, 6.5, 7.0. */
:root[data-theme="light"] .vscore--gold {
  --vs: #a9760a; --vs-hi: #d8a53c; --vs-lo: #7d5405; --vs-ink: #fff8e6;
  --vs-text: #8a6108; --vs-ring: rgba(169,118,10,0.45); --vs-bg: rgba(169,118,10,0.09);
  --vs-rim: rgba(169,118,10,0.38); }
:root[data-theme="light"] .vscore--silver {
  --vs: #5f6e82; --vs-hi: #93a2b5; --vs-lo: #414c5b; --vs-ink: #ffffff;
  --vs-text: #4d5a6b; --vs-ring: rgba(95,110,130,0.45); --vs-bg: rgba(95,110,130,0.09);
  --vs-rim: rgba(95,110,130,0.36); }
:root[data-theme="light"] .vscore--bronze {
  --vs: #9c4a14; --vs-hi: #cf7a3f; --vs-lo: #6f3209; --vs-ink: #fdeade;
  --vs-text: #8a3f10; --vs-ring: rgba(156,74,20,0.48); --vs-bg: rgba(156,74,20,0.10);
  --vs-rim: rgba(156,74,20,0.40); }
@media (prefers-color-scheme: light) {
  :root:not([data-theme="dark"]) .vscore--gold {
    --vs: #a9760a; --vs-hi: #d8a53c; --vs-lo: #7d5405; --vs-ink: #fff8e6;
    --vs-text: #8a6108; --vs-ring: rgba(169,118,10,0.45); --vs-bg: rgba(169,118,10,0.09);
    --vs-rim: rgba(169,118,10,0.38); }
  :root:not([data-theme="dark"]) .vscore--silver {
    --vs: #5f6e82; --vs-hi: #93a2b5; --vs-lo: #414c5b; --vs-ink: #ffffff;
    --vs-text: #4d5a6b; --vs-ring: rgba(95,110,130,0.45); --vs-bg: rgba(95,110,130,0.09);
    --vs-rim: rgba(95,110,130,0.36); }
  :root:not([data-theme="dark"]) .vscore--bronze {
    --vs: #9c4a14; --vs-hi: #cf7a3f; --vs-lo: #6f3209; --vs-ink: #fdeade;
    --vs-text: #8a3f10; --vs-ring: rgba(156,74,20,0.48); --vs-bg: rgba(156,74,20,0.10);
    --vs-rim: rgba(156,74,20,0.40); }
}
@media (max-width: 900px) {
  .vscore { position: static; margin-top: 12px; max-width: none; }
}
</style>""".replace("%LOGO%", _VSCORE_LOGO)

# Short enough to sit in a corner. The long form lives on the landing page.
# `&nbsp;` between the number and the unit so a wrap can never split "400 m2", and an
# explicit break after "below" so the Gold line reads as two clauses rather than wherever
# the box happens to run out.
# "Calibrated", not "validated". This repository keeps the two apart deliberately:
# CALIBRATION is fitting the coverage ratio and precision tables against exhaustively
# mapped areas, which is what the tiers describe; VALIDATION is the separate random-cell
# review afterwards. Saying "validated" here would claim the second on the strength of
# the first.
_VSCORE_SUB = {
    "gold": "Calibrated and checked above<br>and below the 400&nbsp;m\u00b2 floor",
    "silver": "Above 400&nbsp;m\u00b2 only.<br>Locally calibrated.",
    "bronze": "Above 400&nbsp;m\u00b2 only.<br>No local calibration.",
}


# Column names for the per-cell arrays each atlas embeds, emitted into the page as
# `cell_cols` so the CSV export is schema-driven instead of hardcoding positions in JS.
# Keep each list in step with the `cells = [...]` comprehension it names.
# The evidence template reads its cells by these names (2026-11-13), so a page built before
# the roofclf+SPPI floor left (with `small_low`, `small_outdomain` and `is_extended` still in
# its rows) and one built after both draw correctly.
CELL_COLS_EVIDENCE = [
    "lon0", "lat0", "mwp_verified", "mwp_best", "osm_mwp", "osm_n",
    "small_central", "mwp_large", "in_domain", "n_pv_buildings",
    "osm_mwp_unmatched", "best_floor_lift", "model_covered", "small_ground",
    "csp_mwp",
]
CELL_COLS_GROWTH_EVIDENCE = [
    "lon0", "lat0", "delta_mwp_total", "delta_mwp_sub400", "delta_mwp_roof",
    "delta_mwp_ground", "mwp_total_cur", "mwp_total_pre", "in_domain",
]
CELL_COLS_GROWTH = [
    "lon0", "lat0", "delta_est_mwp_rc", "delta_est_mwp_det", "delta_mwp_exp_fraction",
]


def write_cell_geoparquet(cells: list, cell_cols: list, out_html: Path) -> Path | None:
    """Write the per-cell table as GeoParquet BESIDE the atlas HTML, same stem.

    GeoParquet cannot be produced in the browser the way the CSV is, so unlike that export
    this is a real file. Written as a sibling of the page rather than into a fixed
    directory, so the relative link in the Downloads section resolves wherever the page is
    served from: the docs site, a standalone copy, or a local file.

    Geometry is the cell itself, a 0.1 degree box whose south-west corner is
    `lon0`/`lat0`, in EPSG:4326 -- so it drops straight into QGIS or GeoPandas without the
    reader having to reconstruct the grid.
    """
    if not cells or not cell_cols:
        return None
    import geopandas as gpd
    import pandas as pd
    from shapely.geometry import box

    df = pd.DataFrame(cells, columns=cell_cols)
    if not {"lon0", "lat0"} <= set(df.columns):
        return None
    step = 0.1
    geom = [box(x, y, x + step, y + step) for x, y in zip(df.lon0, df.lat0)]
    gdf = gpd.GeoDataFrame(df, geometry=geom, crs="EPSG:4326")
    dst = Path(out_html).with_name(Path(out_html).stem + "_capacity_by_cell.parquet")
    gdf.to_parquet(dst)
    return dst


def download_section_html(aoi: str, parquet_name: str = "", card: bool = False) -> str:
    """A Downloads section that hands the reader the exact per-cell table the map draws.

    Built in the browser from the data already embedded in the page, rather than from a
    file the page links to. That means it is always the numbers on screen, it needs no
    hosting, no release and no build step, and it cannot go stale relative to the map. The
    grid cell is 0.1 degree and `lon0`/`lat0` are its south-west corner.

    With `card`, the evidence atlas's form: one card at the top of its single Data section
    (owner, 2026-12-17, which joined the atlas's data sections into one), not a section of
    its own. The older templates (pv_atlas, the growth atlas) keep the section.
    """
    slug = re.sub(r"[^a-z0-9]+", "_", aoi.lower()).strip("_") or "atlas"
    if card:
        body = f'''<div class="dl-item dl-cell" id="cellCsvSection">
  <div class="dl-main">
    <div class="dl-name">Capacity per 0.1&deg; cell, the numbers on the map</div>
    <div class="dl-note">One row per 0.1&deg; cell, exactly the figures this page draws: the
      CSV is written in your browser from them, and the GeoParquet carries each cell's polygon
      in EPSG:4326, so it opens directly in QGIS or GeoPandas. <code>lon0</code>/<code>lat0</code>
      are the south-west corner of the cell.</div>
  </div>
  <div class="dl-link">
    <button id="dlCells" type="button" class="dl-btn">Download CSV</button>
    <a id="dlParquet" class="dl-btn dl-btn--alt" href="{parquet_name}" download>Download GeoParquet</a>
    <span id="dlNote" class="dl-size"></span>
  </div>
</div>'''
    else:
        body = f'''<section class="sec" id="cellCsvSection">
  <div class="sec-head"><div class="sec-label">Capacity data</div></div>
  <div class="card" style="padding:18px 20px;">
    <p style="margin:0 0 10px;font-size:13.5px;">
      <b>The capacity per grid cell shown on the map, as CSV.</b> One row per 0.1&deg;
      cell, generated in your browser from the data this page is drawing, so it is exactly
      the numbers above. <code>lon0</code>/<code>lat0</code> are the south-west corner of
      the cell. The GeoParquet carries the cell polygon in EPSG:4326, so it opens directly
      in QGIS or GeoPandas.
    </p>
    <button id="dlCells" type="button" class="dl-btn">Download CSV</button>
    <a id="dlParquet" class="dl-btn dl-btn--alt" href="{parquet_name}" download>Download GeoParquet</a>
    <span id="dlNote" style="font-size:11.5px;color:var(--muted);margin-left:10px;"></span>
  </div>
</section>'''
    return f'''<!-- earthpv:cellcsv:start -->
{body}
<style>
.dl-btn {{ font: inherit; font-size: 13px; font-weight: 640; padding: 9px 16px;
  border-radius: 8px; cursor: pointer; color: #12100d;
  background: var(--accent); border: 1px solid var(--accent); }}
.dl-btn:hover {{ filter: brightness(1.08); }}
.dl-btn--alt {{ background: transparent; color: var(--accent); margin-left: 8px;
  text-decoration: none; display: inline-block; }}
</style>
<script>
(function () {{
  var btn = document.getElementById("dlCells");
  var node = document.getElementById("pv");
  if (!btn || !node) return;
  var D = JSON.parse(node.textContent);
  var rows = D.cells || [];
  var cols = D.cell_cols
    || (rows.length ? rows[0].map(function (_, i) {{ return "c" + i; }}) : []);
  var note = document.getElementById("dlNote");
  if (note) note.textContent = rows.length.toLocaleString() + " cells";
  btn.addEventListener("click", function () {{
    var out = [cols.join(",")];
    for (var i = 0; i < rows.length; i++) out.push(rows[i].join(","));
    var blob = new Blob([out.join("\\n") + "\\n"], {{type: "text/csv;charset=utf-8"}});
    var url = URL.createObjectURL(blob);
    var a = document.createElement("a");
    a.href = url; a.download = "{slug}_capacity_by_cell.csv";
    document.body.appendChild(a); a.click(); document.body.removeChild(a);
    setTimeout(function () {{ URL.revokeObjectURL(url); }}, 1000);
  }});
}})();
</script>
<!-- earthpv:cellcsv:end -->
'''


# The fine-data blocks of the downloads section a `publish_cells_only` page must not carry
# even hidden in its source (owner, 2026-12-17): the lead, unchecked-lead, outline and
# ground-PV cards (`.dl-pair`) and the "Download the underlying data" disclosure with the
# release-file list and the live-OSM Overpass query (`#dlDetails`). One regex spans both:
# no `</details>` occurs between `<div class="dl-pair">` and `#dlDetails`'s own close.
_CELLS_ONLY_STRIP = re.compile(
    r'\s*<div class="dl-pair">.*?<details class="xdetails dl-files" id="dlDetails">.*?</details>',
    re.S)
# Static prose that names surfaces a cells-only page does not have.
_CELLS_ONLY_PROSE = [
    ("Download the raw data and new OpenStreetMap hints behind this atlas",
     "Download the capacity per 0.1&deg; cell behind this atlas"),
    (" The live OpenStreetMap overlay queries the public\n"
     "        Overpass API for the area in view when you zoom in, so it shows mapping done after\n"
     "        this page was built.", ""),
]


def strip_cells_only_html(html: str, aoi: str, *, strict: bool = True) -> str:
    """Remove the fine-data blocks from a `publish_cells_only` page's HTML.

    The template's script already hides every card whose data the builder did not emit;
    this removes the blocks outright, so a cells-only page does not carry the lead cards
    or the live-OSM Overpass query in its source at all, and rewrites the two prose
    passages that name the missing surfaces. Shared with scripts/retemplate_atlas.py,
    which applies the same gate when it moves such a page onto a new template (there
    `strict=False`: an older template may predate the blocks, and there is nothing to
    remove). The builder keeps `strict=True`, so a template edit fails loud here rather
    than silently shipping a query on a cells-only page.
    """
    if not atlas_config.load(aoi).publish_cells_only:
        return html
    html, n = _CELLS_ONLY_STRIP.subn("", html)
    if strict and n != 1:
        raise ValueError(f"{aoi}: publish_cells_only page: expected exactly one fine-data "
                         f"block in the downloads section, found {n} -- the template changed; "
                         f"update _CELLS_ONLY_STRIP in earthpv.atlas")
    for old, new in _CELLS_ONLY_PROSE:
        if old not in html:
            if strict:
                raise ValueError(f"{aoi}: publish_cells_only page: prose passage not found -- "
                                 f"the template changed; update _CELLS_ONLY_PROSE in "
                                 f"earthpv.atlas: {old[:60]!r}")
            continue
        html = html.replace(old, new)
    return html


# A layer file is embedded in every copy of the page, so it is capped: past this, simplify
# it (or serve it and give the config a `url`) rather than ship a multi-megabyte atlas.
MAX_EMBEDDED_LAYER_BYTES = 5_000_000


def small_rooftop_json(aoi: str) -> str:
    """How `aoi`'s rooftop estimate below 400 m2 is made, as the page's `pv-smallroof` block.

    From `small_rooftop` in configs/atlas/<aoi>.yaml (roofclf when absent), so the page names
    the method it shows: Germany's half is roof area priced against its register, not
    roofclf. Shared by `build_evidence_atlas` and `scripts/retemplate_atlas.py`.
    """
    cfg = atlas_config.load(aoi)
    out = {"method": cfg.small_rooftop_method}
    if cfg.small_rooftop_method == "roof_area":
        out.update(roof_m2=list(cfg.small_rooftop_roof_m2),
                   kwp_per_m2=cfg.small_rooftop_kwp_per_m2,
                   register=cfg.small_rooftop_register)
        if cfg.small_rooftop_constant_per:
            # kwp_per_m2 is then {region: constant}; the page lists them.
            out["constant_per"] = cfg.small_rooftop_constant_per
    return json.dumps(out).replace("</", "<\\/")


def map_layers_json(aoi: str) -> str:
    """The `layers:` of `configs/atlas/<aoi>.yaml` as the page's `pv-layers` JSON block.

    A `path` layer is read and embedded here, so the published page needs no file beside
    it; a `url` layer is passed through for the reader's browser to fetch. Escaped for a
    `<script>` block: a GeoJSON property containing `</script>` must not end it early.
    Shared by `build_evidence_atlas` and `scripts/retemplate_atlas.py`, so a re-templated
    page and a rebuilt one carry the same layers.
    """
    out = []
    for layer in atlas_config.load(aoi).layers:
        entry = {k: v for k, v in layer.items() if k != "path"}
        if layer.get("path"):
            path = Path(layer["path"])
            size = path.stat().st_size
            if size > MAX_EMBEDDED_LAYER_BYTES:
                raise ValueError(
                    f"configs/atlas/{aoi}.yaml: layer {layer['name']!r} is {size:,} bytes, over "
                    f"the {MAX_EMBEDDED_LAYER_BYTES:,}-byte embedding cap. Simplify it, or host "
                    "it and use `url` instead of `path`.")
            data = json.loads(path.read_text())
            if data.get("type") == "Feature":
                data = {"type": "FeatureCollection", "features": [data]}
            if data.get("type") != "FeatureCollection":
                raise ValueError(f"{path}: expected a GeoJSON FeatureCollection")
            entry["data"] = data
        out.append(entry)
    return json.dumps(out, separators=(",", ":")).replace("</", "<\\/")


def header_logo_html() -> str:
    """The EarthPV mark for the top of an atlas, replacing the eyebrow text line.

    Same masked data URI as the corner stamp, so it takes the page's accent colour and
    works in both the light and dark palettes without shipping two images or a file path.
    """
    return ('<style>'
            '.brandmark { width: 30px; height: 30px; background: var(--accent); '
            '-webkit-mask: url(' + _VSCORE_LOGO + ') center/contain no-repeat; '
            'mask: url(' + _VSCORE_LOGO + ') center/contain no-repeat; '
            'margin-bottom: 6px; }'
            '</style>'
            '<div class="brandmark" role="img" aria-label="EarthPV"></div>')


def validation_badge_html(score: str, sub: str | None = None, earned: str | None = None,
                          wheel: str | None = None) -> str:
    """The corner stamp: style, logo and markup in one self-contained block.

    Silver and Bronze carry a link to the contribution guide, because for those two the
    missing piece is local ground truth and a reader who cares about the score is exactly
    the person who could supply it. `sub` replaces the tier's one-line description, for a
    country whose reason for its tier is not the generic one (`atlas_config` validation).
    `earned` is the tier the calibration evidence earned when the badge shows a lower one
    (`lead_rule_gaps`); it is kept on the badge as `data-earned` so a page can be
    re-badged without a rebuild once enough leads are mapped
    (scripts/patch_atlas_leads.py, scripts/build_atlas_pages.py).
    """
    key = (score or "bronze").strip().lower()
    if key not in VALIDATION_TIERS:
        raise ValueError(f"unknown validation score {score!r}; "
                         f"expected one of {sorted(VALIDATION_TIERS)}")
    name = VALIDATION_TIERS[key][0]
    cta = ("" if key == "gold" else
           '<span class="vscore-cta">Add local training data &rarr;</span>')
    tag, href = ("a", f' href="{CONTRIBUTE_URL}" target="_blank" rel="noopener"') \
        if key != "gold" else ("div", "")
    if earned and earned != key:
        href += f' data-earned="{earned}"'
    return (f'{_VSCORE_CSS}<{tag} class="vscore vscore--{key}"{href}>'
            f'<span class="vscore-mark" aria-hidden="true"></span>'
            f'<span class="vscore-text">'
            f'<span class="vscore-label">EarthPV Calibration</span>'
            f'<span class="vscore-tier">{name}</span>'
            f'<span class="vscore-sub">{sub or _VSCORE_SUB[key]}</span>'
            f'{wheel or ""}{cta}'
            f'</span></{tag}>')


def earned_validation_score(aoi: str, derived: str, override: str | None = None) -> str:
    """The tier the calibration evidence earns: an explicit override, else the AOI config's
    judgement, else the tier derived from what is on disk."""
    return (override or atlas_config.load(aoi).validation_score or derived).strip().lower()


def shown_validation_score(aoi: str, earned: str) -> str:
    """The tier a page shows: the earned one; Bronze for a Gold or Silver whose leads have not
    yet been mapped to localize the model (`leads_retrained`); Silver for a Gold whose large
    installations have not had glint measured on enough of them (`glint_surveyed`)."""
    if earned != "bronze" and lead_rule_gaps(aoi):
        return "bronze"
    if earned == "gold" and not glint_surveyed(aoi)["met"]:
        return "silver"
    return earned


def resolve_validation_badge(aoi: str, derived: str, override: str | None = None) -> str:
    """The badge an atlas carries: the earned tier (`earned_validation_score`), shown as
    Bronze until a share of the leads is mapped and the model has been retrained on them, and
    a Gold as Silver until glint is measured on enough of its large installations
    (`shown_validation_score`; an explicit override is capped too, since those are
    requirements, not judgements). The config's sub-line is used only when its own tier is
    the one shown."""
    cfg = atlas_config.load(aoi)
    earned = earned_validation_score(aoi, derived, override)
    score = shown_validation_score(aoi, earned)
    if score != earned:
        sub = lead_rule_sub(aoi, earned)
    else:
        sub = cfg.validation_note if cfg.validation_score and score == cfg.validation_score else None
    return validation_badge_html(score, sub, earned, wheel=turns.badge_html(aoi))


def aoi_has_sub400(aoi: str) -> bool:
    """Whether a calibrated sub-400 m2 half exists for this AOI on disk.

    Used by the secondary atlases, which do not receive the sub-400 paths as arguments the
    way `build_evidence_atlas` does, so they cannot tell from their inputs alone.
    """
    return (Path("data/roofclf_national_with_sppi") / aoi / "density"
            / "sub400_central_incremental_buildings.parquet").exists()



POTENTIAL_TEMPLATE = Path(__file__).parent / "templates" / "pv_potential_atlas.html"
SIZE_TEMPLATE = Path(__file__).parent / "templates" / "pv_size_atlas.html"

# Map annotations and the exhaustively-mapped ground-truth quadrats both used to live
# here as Pakistan-only dicts, which is why every other country's atlas drew an unlabelled
# map. They are per-AOI content, so they live in `configs/atlas/<aoi>.yaml` now -- see
# `atlas_config` for the schema and for what else moved out of this module.



def calib_boundary_path(aoi: str, stem: str, labels_dir: Path = Path("data/labels")) -> Path:
    """Where a calibration area's `<stem>_boundary.geojson` lives (the flat path if it is
    nowhere, so a caller can name the file it looked for).

    Two layouts are in use: Pakistan's quadrats sit flat in `data/labels/`, every AOI
    added since is scoped to `data/labels/<aoi>/` (France's are, deliberately -- a flat
    French quadrat would silently join the next Pakistani roofclf refit). Look in the
    scoped directory first so a country does not have to move its ground truth to get
    it drawn on its own map. Shared with `scripts/publish_calibration_areas.py`, so the
    atlas and the published boundary files cannot disagree about which file a box is."""
    scoped = Path(labels_dir) / aoi
    search = [scoped, Path(labels_dir)] if scoped.is_dir() else [Path(labels_dir)]
    name = f"{stem}_boundary.geojson"
    return next((d / name for d in search if (d / name).exists()), Path(labels_dir) / name)


def _load_calib_boxes(aoi: str, labels_dir: Path = Path("data/labels")) -> list[dict]:
    """Ring geometry + live-pulled installation count for each defined calibration
    quadrat. A box with no `<stem>_overpass_solar*.parquet` had zero solar features on its
    last live Overpass pull, not a missing fetch. The newest dated pull wins, because a
    quadrat gets re-pulled after a completeness pass and the stale one would silently
    become ground truth."""
    import pandas as pd

    from earthpv.roofclf import FARM_QUADRAT_INFIX

    out = []
    for box in atlas_config.load(aoi).calibration_boxes:
        boundary = calib_boundary_path(aoi, box["stem"], labels_dir)
        if not boundary.exists():
            log.warning(
                "Calibration box %r (stem %r) has no boundary file at %s -- skipped, "
                "will not appear on the map. If this quadrat is Rule-1 complete and in "
                "use elsewhere (e.g. sub400_capacity's precision fit), this is a real "
                "gap, not just a missing map marker.",
                box["name"], box["stem"], boundary,
            )
            continue
        geom = gpd.read_file(boundary)
        centroid = geom.union_all().centroid
        pulls = sorted(boundary.parent.glob(f"{box['stem']}_overpass_solar*.parquet"))
        n = len(pd.read_parquet(pulls[-1])) if pulls else 0
        out.append({
            "name": box["name"], "status": box["status"],
            "lon": round(float(centroid.x), 4), "lat": round(float(centroid.y), 4),
            "n": n, "rings": _rings(geom.union_all(), tolerance=0.0),
            # A farm area calibrates the farm ground-PV detector, a building area roofclf;
            # the page draws them apart and says whether a figure uses each.
            "farm": FARM_QUADRAT_INFIX in box["stem"], "used": bool(box.get("used", True)),
        })
    return out


def _rings(geom, tolerance: float = 0.03, min_part_km2: float | None = None) -> list:
    """Exterior rings of a (Multi)Polygon, simplified and rounded for embedding.

    `min_part_km2` (an atlas config's `region_min_part_km2`) leaves out the parts smaller
    than that, geodesic, keeping at least the largest: drawing only.
    """
    if min_part_km2 and geom.geom_type == "MultiPolygon":
        from shapely.geometry import MultiPolygon

        from earthpv.labels import geodesic_area_m2
        parts = sorted(geom.geoms, key=geodesic_area_m2, reverse=True)
        kept = [g for g in parts if geodesic_area_m2(g) >= min_part_km2 * 1e6] or parts[:1]
        geom = MultiPolygon(kept)
    simple = geom.simplify(tolerance, preserve_topology=True)
    # A region geometry may be a collection with stray lines or points (Myanmar): only
    # polygons have a ring to draw. Two rounds of get_parts reach a nested MultiPolygon.
    from shapely import get_parts

    return [
        [[round(x, 3), round(y, 3)] for x, y in p.exterior.coords]
        for p in get_parts(get_parts(simple)) if p.geom_type == "Polygon" and not p.is_empty
    ]


_SMALL_BIN_EDGES = [0, 25, 50, 100, 200, 400]
_LARGE_BIN_EDGES = [400, 1000, 2500, 5000, 10000, 25000, 100000]


def _bin_counts(values: np.ndarray, edges: list[float]) -> list[int]:
    values = values[np.isfinite(values)]
    idx = np.digitize(values, edges[1:-1], right=False)
    return [int((idx == i).sum()) for i in range(len(edges) - 1)]


def _bin_label(lo: float, hi: float) -> str:
    def fmt(v: float) -> str:
        return f"{v / 1000:g}k" if v >= 1000 else f"{v:g}"
    return f"{fmt(lo)}–{fmt(hi)} m²"


def _size_distribution(density_dir: Path, sub400_cells_path: Path | None) -> dict:
    """Installation-count histogram spanning both instruments this atlas combines:
    detected candidate polygons (>= 400 m2, from `postprocess`) and checked buildings
    (< 400 m2, from the domain-restricted sub400 population). Counts only, not area or
    capacity, so it answers "how many installations of each size" -- the long tail of
    small installations the 400 m2 floor otherwise hides entirely from view.
    """
    import pyarrow.parquet as pq

    bins: list[dict] = []
    if (sub400_cells_path is not None and Path(sub400_cells_path).exists()
            and "sum_p" in pq.read_schema(sub400_cells_path).names):
        # A probability-weighted component is one row per (cell, size bin); its rows carry
        # no building sizes finer than those bins, so this histogram cannot be drawn.
        log.warning("Size histogram: %s is probability-weighted, small bins omitted",
                    sub400_cells_path)
    elif sub400_cells_path is not None and Path(sub400_cells_path).exists():
        small = pd.read_parquet(sub400_cells_path, columns=["roof_area_m2"])
        counts = _bin_counts(small["roof_area_m2"].to_numpy(float), _SMALL_BIN_EDGES)
        for lo, hi, n in zip(_SMALL_BIN_EDGES[:-1], _SMALL_BIN_EDGES[1:], counts):
            bins.append({"label": _bin_label(lo, hi), "n": n, "series": "small"})

    cand_path = Path(density_dir).parent / "candidates.parquet"
    if cand_path.exists():
        cands = pd.read_parquet(cand_path, columns=["area_m2", "oversize"])
        areas = cands.loc[~cands["oversize"].astype(bool), "area_m2"].to_numpy(float)
        counts = _bin_counts(areas, _LARGE_BIN_EDGES)
        for lo, hi, n in zip(_LARGE_BIN_EDGES[:-1], _LARGE_BIN_EDGES[1:], counts):
            bins.append({"label": _bin_label(lo, hi), "n": n, "series": "large"})

    return {"bins": bins}


def _region_rows(reg: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """The province-level rows of a written regions layer, deduplicated.

    A density run before 2026-09-13 could write a coastal division twice (Overture
    publishes a land outline and a land-plus-territorial-waters one, perfectly
    nested). Germany's atlas listed four Bundeslaender twice in "Provinces, ranked by
    capacity" and its cell-centroid province join matched 1,152 of 4,656 cells to both
    rows. `density.load_admin` now drops the maritime outline at the source; this
    repeats the check on read so an already-written regions.geoparquet cannot bring it
    back.
    """
    from earthpv.density import drop_nested_duplicates  # local: density imports atlas

    return drop_nested_duplicates(reg[reg.level == "region"], "region")


def build_combined_atlas(
    aoi: str, density_dir: Path, sub400_cells_path: Path,
    out: Path | None = None, zoom_out_frac: float = 0.0,
    labels_dir: Path = Path("data/labels"),
) -> Path:
    """Large-PV (>= 400 m2, national, recall-corrected) + small-PV (sub-400 m2,
    density-domain-restricted -- see `sub400_capacity.domain_restricted_capacity`) in ONE
    per-cell map, reusing `templates/pv_atlas.html` (the same template `_build_simple_atlas`
    uses) rather than a bespoke page.

    The two instruments have wildly different national coverage -- large-PV covers every
    cell, small-PV only the ~93 cells whose building density matches the calibration
    quadrats' range -- so a cell outside that domain shows large-PV alone, not "zero
    small-PV" (the small-PV contribution there is simply unmeasured). The map draws a
    dashed teal outline on every in-domain cell regardless of its value, so that
    distinction survives the color scale: a color alone cannot show "this number includes
    a second, differently-calibrated instrument" the way an outline can.

    `sub400_cells_path` is the building-level domain-restricted parquet
    `sub400_capacity.domain_restricted_capacity` writes (columns: `cell`, `roof_area_m2`,
    `p_roofclf`, `est_kwp_sub400`) -- summing `est_kwp_sub400` per `cell` gives that cell's
    small-PV MWp exactly as the 6,628 MWp national (domain-only) figure sums it.
    """
    density_dir = Path(density_dir)
    grid = gpd.read_parquet(density_dir / "grid.geoparquet")
    meta = json.loads((density_dir / "meta.json").read_text())
    if "est_mwp_rc" not in grid.columns:
        raise ValueError(
            f"{density_dir}/grid.geoparquet has no est_mwp_rc column -- run "
            "`earthpv calibrate-candidates` before `density` so recall-correction exists; "
            "the combined atlas needs a large-PV instrument to add the small-PV figure to."
        )
    title = atlas_config.load(aoi).title

    # Reassign buildings to cells by spatial join against THIS grid's own cell polygons
    # (grid.geometry is exactly the [lon0,lon0+0.1) x [lat0,lat0+0.1) box), rather than
    # trusting the `cell` id already baked into sub400_cells_path: that id was computed
    # against whatever manifest was current when roofclf's national scoring ran, and even
    # reconstructing ix/iy from "this grid's observed min lon0/lat0" is unsafe -- that min
    # is just the smallest POPULATED cell, not the true compose-grid origin, so a run with
    # a slightly different populated extent shatters cells that should be one. Measured on
    # the pinned pre-OSM-replace snapshot: the naive string-id join silently dropped 3
    # cells (746.7 MWp); the origin-guessing rebuild fragmented the 93 cells into 245 and
    # still dropped 39. A spatial join against the grid's actual polygons is the only
    # version of this that cannot silently misplace a building.
    sub400 = gpd.read_parquet(sub400_cells_path, columns=["est_kwp_sub400", "geometry"])
    sub400 = sub400.set_geometry(sub400.geometry.representative_point())
    joined = gpd.sjoin(sub400, grid[["cell", "geometry"]], predicate="within", how="left")
    n_unmatched = int(joined["cell"].isna().sum())
    if n_unmatched:
        unmatched_mwp = float(joined.loc[joined["cell"].isna(), "est_kwp_sub400"].sum()) / 1000.0
        log.warning(
            "Combined atlas: %d of %d domain-restricted buildings (%.1f MWp) fall outside "
            "every cell of this %d-cell grid -- likely outside this run's AOI/manifest "
            "bounds entirely (a different density run's coverage), not a join bug. Their "
            "capacity is excluded from the map/totals below.",
            n_unmatched, len(joined), unmatched_mwp, len(grid),
        )
    by_cell = joined.dropna(subset=["cell"]).groupby("cell")["est_kwp_sub400"].sum() / 1000.0
    n_domain_cells = int(by_cell.size)

    grid = grid.copy()
    grid["est_mwp_sub400"] = grid["cell"].map(by_cell).fillna(0.0)
    grid["in_domain"] = grid["cell"].isin(by_cell.index)
    grid["est_mwp_combined"] = grid["est_mwp_rc"] + grid["est_mwp_sub400"]

    cells = [
        [round(float(r.lon0), 3), round(float(r.lat0), 3),
         round(float(r.est_mwp_combined), 3), round(float(r.est_mwp_rc), 3),
         int(r.n_pv_buildings), round(float(r.roof_area_m2) / 1e6, 3), int(r.in_domain)]
        for r in grid.itertuples()
    ]
    bounds = [
        round(float(grid.lon0.min()), 3), round(float(grid.lat0.min()), 3),
        round(float(grid.lon0.max()) + 0.1, 3), round(float(grid.lat0.max()) + 0.1, 3),
    ]
    if zoom_out_frac:
        lon_pad = (bounds[2] - bounds[0]) * zoom_out_frac / 2
        lat_pad = (bounds[3] - bounds[1]) * zoom_out_frac / 2
        bounds = [
            round(bounds[0] - lon_pad, 3), round(bounds[1] - lat_pad, 3),
            round(bounds[2] + lon_pad, 3), round(bounds[3] + lat_pad, 3),
        ]

    provinces = []
    regions_path = density_dir / "regions.geoparquet"
    if regions_path.exists():
        reg = gpd.read_parquet(regions_path)
        reg_regions = _region_rows(reg)
        # Sum the two new per-cell columns into each province by point-in-polygon --
        # regions.geoparquet's own precomputed sums predate est_mwp_sub400/combined and
        # don't have them, so this is a join, not a lookup.
        pts = gpd.GeoDataFrame(
            grid[["est_mwp_rc", "est_mwp_sub400", "est_mwp_combined"]],
            geometry=gpd.points_from_xy(grid.lon_center, grid.lat_center), crs=grid.crs,
        )
        joined = gpd.sjoin(pts, reg_regions[["region_id", "geometry"]], predicate="within", how="left")
        by_region = joined.groupby("region_id")[["est_mwp_sub400", "est_mwp_combined"]].sum()
        for r in reg_regions.itertuples():
            area_km2 = max(float(r.area_km2), 1e-9)
            region_sub400 = float(by_region["est_mwp_sub400"].get(r.region_id, 0.0))
            region_combined = float(by_region["est_mwp_combined"].get(r.region_id, r.est_mwp_rc))
            provinces.append({
                "name": str(r.name),
                # "mwp_det"/"mwp_exp" are the template's field names; here "det" is the
                # combined (primary, colours the map) figure and "exp" is large-PV alone
                # (the secondary/bracket column), NOT literally detected/expected.
                "mwp_det": round(region_combined, 1),
                "mwp_exp": round(float(r.est_mwp_rc), 1),
                "mwp_sub400": round(region_sub400, 1),
                "nb": int(r.n_pv_buildings),
                "dens": round(float(r.pv_area_rc_total_m2) / area_km2, 1),
                "rings": _rings(r.geometry),
            })
        provinces.sort(key=lambda p: -p["mwp_det"])

    total_rc = float(grid.est_mwp_rc.sum())
    total_sub400 = float(grid.est_mwp_sub400.sum())
    total_combined = float(grid.est_mwp_combined.sum())

    data = {
        "bounds": bounds,
        "cells": cells,
        "provinces": provinces,
        "cities": [list(c) for c in atlas_config.load(aoi).cities],
        "calibBoxes": _load_calib_boxes(aoi, labels_dir),
        "totals": {
            "mwp_det": round(total_combined),
            "mwp_exp": round(total_rc),
            "mwp_large": round(total_rc),
            "mwp_small": round(total_sub400),
            "pv_buildings": int(grid.n_pv_buildings.sum()),
            "det_km2": round(float(grid.pv_area_rc_total_m2.sum()) / 1e6, 1),
            "n_cells": int(len(grid)),
            "kwp_per_m2": meta.get("kwp_per_m2_module", 0.18),
            "threshold": meta.get("threshold", 0.3),
        },
        "sizeDist": _size_distribution(density_dir, sub400_cells_path),
    }

    lede = (
        f"This map estimates solar power capacity across {title}, combining two methods "
        "so both large solar sites and small rooftop installations show up in one place. "
        "A satellite based model scans Sentinel-2 imagery to find installations of "
        "400 square metres or larger everywhere in the country. A second, building by "
        "building model adds smaller installations, but only in areas that have been "
        "checked against real, hand mapped locations in OpenStreetMap. Colour shows the "
        "combined total wherever both estimates apply. A dashed outline marks exactly "
        "which areas that is."
    )
    bracket = (
        'Large installations alone (400 square metres and larger, nationwide): '
        f'<b id="expNum">0</b> MWp. Including smaller installations inside the '
        f"{n_domain_cells} outlined cells brings the total shown to "
        f"<b>{round(total_combined):,}</b> MWp. This is <b>not</b> a nationwide estimate "
        "for small installations: outside the outlined cells, the map shows large "
        "installations only, because there is not yet enough checked ground data there, "
        "not because small scale solar is known to be absent. The checked area is "
        f"measured elsewhere as 93 locations; {n_domain_cells} is that same area, redrawn "
        "on this map's own grid, not a larger coverage claim."
    )
    howto = (
        "<b>How to read this map.</b> Colour shows <b>combined</b> capacity: large "
        "installations everywhere, plus small installations inside the "
        f"{n_domain_cells} dashed outline cells. Outside the outline, colour reflects "
        "large installations only, since the small-installation estimate is unmeasured "
        "there, not zero. Teal dots mark calibration areas, small locations checked by "
        "hand against real installations, which is how the small-installation estimate "
        "was validated. Hover any cell or marker for details."
    )
    method_lede = (
        "Large scale solar capacity comes from a satellite image model trained to "
        "recognise solar panels in Sentinel-2 imagery, corrected for installations the "
        "model is known to miss. Small scale solar capacity comes from a separate model "
        "that scores each building individually, calibrated against a set of small areas "
        "mapped by hand in OpenStreetMap and checked against real installations (the "
        "calibration areas marked on the map). That calibration currently covers a small "
        f"share of the country, {n_domain_cells} of this map's {len(grid):,} cells "
        f"({100 * n_domain_cells / len(grid):.1f} percent), based on a national survey of "
        "building density computed separately from this map's own grid. Because the two "
        f"surveys use slightly different cell boundaries, the same checked area appears as "
        f"{n_domain_cells} cells here even though it is reported as 93 locations "
        "elsewhere; the total shown is exact either way, since buildings were matched by "
        "location rather than by cell name. Extending the small-installation estimate "
        "beyond the checked areas is left for future work rather than assumed here."
    )
    formula_note = (
        f"Large installations shown: <b>{round(total_rc):,} MWp</b> (corrected for "
        f"detection misses, all placements, nationwide). Small installations shown: "
        f"<b>{round(total_sub400):,} MWp</b> (limited to the checked area only). "
        f"Combined: <b>{round(total_combined):,} MWp</b>. This combined figure is shown "
        "on request; it is not treated as a single validated estimate in this project's "
        "own methodology, since the two figures cover very different shares of the "
        "country and rest on different levels of confidence. See the dashed outline "
        "cells above for exactly where the small-installation figure is greater than zero."
    )

    _pq_name = ""
    html = TEMPLATE.read_text()
    for key, value in {
        "__HEADER_LOGO__": header_logo_html(),
        "__DOWNLOAD_SECTION__": download_section_html(aoi, _pq_name),
        "__VALIDATION_BADGE__": resolve_validation_badge(
            aoi, derive_validation_score(aoi, aoi_has_sub400(aoi))),
        "__PV_DATA_JSON__": json.dumps(data, separators=(",", ":")),
        "__PAGE_TITLE__": f"{title} Solar Capacity: Large and Small Installations",
        "__H1__": f"Every scale of solar power in {title}, on one map",
        "__LEDE_HTML__": lede,
        "__PRIMARY_WORD__": "combined",
        "__PRIMARY_LABEL__": "Combined",
        "__PRIMARY_COL__": "Combined",
        "__SECONDARY_LABEL__": "Large only",
        "__SECONDARY_COL__": "Large only",
        "__TILE_LARGE_LABEL__": "Large capacity MWp",
        "__TILE_SMALL_LABEL__": "Small capacity MWp",
        "__BRACKET_HTML__": bracket,
        "__N_CELLS_TOTAL__": f"{len(grid):,}",
        "__FOOT_MODEL__": (
            "Large-scale detector: TerraMind satellite image model. Small-scale detector: "
            "a per-building classifier calibrated against OpenStreetMap-mapped areas "
            f"({n_domain_cells}-cell checked area)"
        ),
        "__AOI_TITLE__": title,
        "__HOWTO_HTML__": howto,
        "__METHOD_LEDE__": method_lede,
        "__FORMULA_NOTE_HTML__": formula_note,
    }.items():
        html = html.replace(key, value)

    out = Path(out) if out else density_dir / f"{aoi}_pv_combined_atlas.html"
    out.write_text(_assert_no_placeholders(html, out.name))
    log.info(
        "Wrote combined atlas (large %.0f + small %.0f = %.0f MWp, %d/%d domain cells) -> %s",
        total_rc, total_sub400, total_combined, n_domain_cells, len(grid), out,
    )
    return out


# Cell/province/total field order shared with templates/pv_estimator_atlas.html's
# METRICS registry -- keep the two in sync if either changes.
_EST_COLS = [
    "est_mwp_det", "est_mwp_cal", "est_mwp_exp", "est_mwp_rc_roof",
    "est_mwp_cal_total", "est_mwp_rc",
]


def _join_buildings_to_grid_cells(
    buildings: gpd.GeoDataFrame, value_col: str, grid: gpd.GeoDataFrame,
) -> pd.Series:
    """Aggregate a building-level per-cell estimate onto the density grid's OWN cell
    polygons via a representative-point spatial join, rather than trusting the `cell`
    id string already on `buildings` to match `grid`'s.

    This is the same safe pattern `build_combined_atlas` already established: those ids
    come from whatever manifest was current when `roofclf.score_buildings_national` ran,
    and even reconstructing them from this grid's own observed bounds is unsafe (a run
    with a slightly different populated extent shatters/misaligns cells). Measured there:
    a naive string-id join silently dropped cells; the origin-guessing rebuild fragmented
    and dropped more. A spatial join against the grid's actual polygons cannot misplace a
    building.
    """
    pts = buildings[[value_col, "geometry"]].copy()
    pts = pts.set_geometry(pts.geometry.representative_point())
    joined = gpd.sjoin(pts, grid[["cell", "geometry"]], predicate="within", how="left")
    n_unmatched = int(joined["cell"].isna().sum())
    if n_unmatched:
        unmatched_val = float(joined.loc[joined["cell"].isna(), value_col].sum())
        log.warning(
            "%d of %d buildings (%.1f in %s) fall outside every cell of this %d-cell "
            "grid -- excluded from the map/totals below, not a join bug (likely outside "
            "this run's AOI/manifest bounds entirely).",
            n_unmatched, len(joined), unmatched_val, value_col, len(grid),
        )
    return joined.dropna(subset=["cell"]).groupby("cell")[value_col].sum()


GROWTH_TEMPLATE = Path(__file__).parent / "templates" / "pv_growth_atlas.html"


def build_growth_atlas(
    aoi: str, growth_dir: Path, out: Path | None = None,
    zoom_out_frac: float = 0.0,
) -> Path:
    """Two-tab atlas from `scripts/pv_growth_map.py` (segmentation, current vs.
    pre-boom epoch -- called once with segmentation density dirs, growth_dir, and once
    more with fraction-sourced density dirs into the sibling `growth_fraction/` dir),
    reading from `growth_dir` (default `<density_dir>/growth`) and its `growth_fraction`
    sibling. Its third tab, `scripts/sppi_growth_map.py`'s SPPI onset, left 2026-11-13
    (owner: SPPI out of the atlases).

    Deliberately does not attempt to visualize the boom-window stacked-model retrain
    (`docs/issues/boom-window-stacking-experiment.md`) as a map layer -- that experiment
    produced no usable per-cell output (a training collapse, not a spatial result) --
    it is summarized in this page's background section as text instead.
    """
    growth_dir = Path(growth_dir)
    grid = gpd.read_parquet(growth_dir / "growth_grid.geoparquet")

    # Fraction-sourced growth: scripts/pv_growth_map.py run a second time against
    # density runs built with --fraction-prob-dir, in a sibling directory (not a
    # subdirectory of growth_dir, since it comes from an entirely separate pair of
    # density runs, current + pre-boom, both fraction-sourced).
    frac_dir = growth_dir.parent / "growth_fraction"
    frac_cols = ["delta_mwp_exp_fraction", "mwp_exp_fraction_current", "mwp_exp_fraction_preboom"]
    frac_path = frac_dir / "growth_grid.geoparquet"
    if frac_path.exists():
        frac = gpd.read_parquet(frac_path).drop(columns="geometry")
        frac = frac.rename(columns={
            "delta_est_mwp_exp": "delta_mwp_exp_fraction",
            "est_mwp_exp": "mwp_exp_fraction_current",
            "est_mwp_exp_preboom": "mwp_exp_fraction_preboom",
        })
        grid = grid.merge(frac[["cell", *frac_cols]], on="cell", how="left")
    else:
        for c in frac_cols:
            grid[c] = 0.0
    grid[frac_cols] = grid[frac_cols].fillna(0.0)

    title = atlas_config.load(aoi).title

    cells = [
        [round(float(r.lon0), 3), round(float(r.lat0), 3),
         round(float(r.delta_est_mwp_rc), 3), round(float(r.delta_est_mwp_det), 3),
         round(float(r.delta_mwp_exp_fraction), 3)]
        for r in grid.itertuples()
    ]
    cell_cols = CELL_COLS_GROWTH
    bounds = [
        round(float(grid.lon0.min()), 3), round(float(grid.lat0.min()), 3),
        round(float(grid.lon0.max()) + 0.1, 3), round(float(grid.lat0.max()) + 0.1, 3),
    ]
    if zoom_out_frac:
        lon_pad = (bounds[2] - bounds[0]) * zoom_out_frac / 2
        lat_pad = (bounds[3] - bounds[1]) * zoom_out_frac / 2
        bounds = [
            round(bounds[0] - lon_pad, 3), round(bounds[1] - lat_pad, 3),
            round(bounds[2] + lon_pad, 3), round(bounds[3] + lat_pad, 3),
        ]

    provinces = []
    regions_path = growth_dir / "growth_regions.geoparquet"
    frac_regions_path = frac_dir / "growth_regions.geoparquet"
    frac_by_name = {}
    if frac_regions_path.exists():
        fr = gpd.read_parquet(frac_regions_path)
        frac_by_name = {str(row["name"]): row for _, row in fr.iterrows()}
    if regions_path.exists():
        reg = gpd.read_parquet(regions_path)
        for r in _region_rows(reg).itertuples():
            fr = frac_by_name.get(str(r.name))
            provinces.append({
                "name": str(r.name),
                "delta_mwp_rc": round(float(r.delta_est_mwp_rc), 1),
                "delta_mwp_det": round(float(r.delta_est_mwp_det), 1),
                "mwp_rc": round(float(r.est_mwp_rc), 1),
                "mwp_rc_preboom": round(float(r.est_mwp_rc_preboom), 1),
                "delta_mwp_exp_fraction": (
                    round(float(fr["delta_est_mwp_exp"]), 1) if fr is not None else 0.0
                ),
                "mwp_exp_fraction_current": (
                    round(float(fr["est_mwp_exp"]), 1) if fr is not None else 0.0
                ),
                "mwp_exp_fraction_preboom": (
                    round(float(fr["est_mwp_exp_preboom"]), 1) if fr is not None else 0.0
                ),
                "rings": _rings(r.geometry),
            })
        provinces.sort(key=lambda p: -p["delta_mwp_rc"])

    data = {
        "bounds": bounds,
        "cells": cells,
        "cell_cols": cell_cols,
        "provinces": provinces,
        "cities": [list(c) for c in atlas_config.load(aoi).cities],
        "totals": {
            "delta_mwp_rc": round(float(grid.delta_est_mwp_rc.sum()), 1),
            "delta_mwp_det": round(float(grid.delta_est_mwp_det.sum()), 1),
            "mwp_rc_current": round(float(grid.est_mwp_rc.sum()), 1),
            "mwp_rc_preboom": round(float(grid.est_mwp_rc_preboom.sum()), 1),
            "delta_mwp_exp_fraction": round(float(grid.delta_mwp_exp_fraction.sum()), 1),
            "mwp_exp_fraction_current": round(float(grid.mwp_exp_fraction_current.sum()), 1),
            "mwp_exp_fraction_preboom": round(float(grid.mwp_exp_fraction_preboom.sum()), 1),
            "n_cells": int(len(grid)),
        },
    }

    html = GROWTH_TEMPLATE.read_text()
    for key, value in {
        "__PV_DATA_JSON__": json.dumps(data, separators=(",", ":")),
        "__PAGE_TITLE__": f"{title} PV Growth Atlas",
        "__H1__": f"Where {title}'s rooftop solar appeared since before the boom",
        "__AOI_TITLE__": title,
        "__LEDE_HTML__": (
            "Pakistan's rooftop PV stock is dominated by a post-2022 import boom. Two "
            "instruments diff the same pre-boom (2021/22) and current Sentinel-2 imagery "
            "to show where that growth actually landed: a trained segmentation model's own "
            "recall-corrected capacity estimate, and that same checkpoint's fraction head "
            "reaching below its 400 m² floor. Switch between them below."
        ),
    }.items():
        html = html.replace(key, value)

    out = Path(out) if out else growth_dir / f"{aoi}_pv_growth_atlas.html"
    out.write_text(_assert_no_placeholders(html, out.name))
    log.info(
        "Wrote growth atlas (Δ %.1f MWp recall-corrected, "
        "Δ %.1f MWp fraction-sourced expected area) -> %s",
        data["totals"]["delta_mwp_rc"], data["totals"]["delta_mwp_exp_fraction"], out,
    )
    return out


GROWTH_EVIDENCE_TEMPLATE = Path(__file__).parent / "templates" / "pv_growth_evidence_atlas.html"


def build_growth_evidence_atlas(
    aoi: str, growth_dir: Path, out: Path | None = None, zoom_out_frac: float = 0.0,
) -> Path:
    """Night-lights atlas for `earthpv growth`'s output (growth.build_growth): the
    two-epoch, same-instrument growth grid composed the way the evidence atlas composes
    capacity. Four views: total / sub-400 (roofclf) / rooftop >= 400 (roofclf-or-seg by
    domain) / ground-mount (seg); a fifth, SPPI onset, left 2026-11-13 (owner: SPPI out of
    the atlases).
    Supersedes `build_growth_atlas`, which renders the old cross-checkpoint
    segmentation-only diff."""
    growth_dir = Path(growth_dir)
    grid = gpd.read_parquet(growth_dir / "growth_grid.geoparquet")
    summary = json.loads((growth_dir / "summary.json").read_text())

    delta_cols = ["delta_mwp_total", "delta_mwp_sub400", "delta_mwp_roof", "delta_mwp_ground"]
    grid[delta_cols] = grid[delta_cols].fillna(0.0)  # uncovered cells render dark, not lit

    cells = [
        [round(float(r.lon0), 3), round(float(r.lat0), 3),
         round(float(r.delta_mwp_total), 3), round(float(r.delta_mwp_sub400), 3),
         round(float(r.delta_mwp_roof), 3), round(float(r.delta_mwp_ground), 3),
         round(float(r.mwp_total_cur), 3), round(float(r.mwp_total_pre), 3),
         int(bool(r.in_domain))]
        for r in grid.itertuples()
    ]
    cell_cols = CELL_COLS_GROWTH_EVIDENCE
    bounds = [
        round(float(grid.lon0.min()), 3), round(float(grid.lat0.min()), 3),
        round(float(grid.lon0.max()) + 0.1, 3), round(float(grid.lat0.max()) + 0.1, 3),
    ]
    if zoom_out_frac:
        lon_pad = (bounds[2] - bounds[0]) * zoom_out_frac / 2
        lat_pad = (bounds[3] - bounds[1]) * zoom_out_frac / 2
        bounds = [
            round(bounds[0] - lon_pad, 3), round(bounds[1] - lat_pad, 3),
            round(bounds[2] + lon_pad, 3), round(bounds[3] + lat_pad, 3),
        ]

    provinces = []
    regions_path = growth_dir / "growth_regions.geoparquet"
    if regions_path.exists():
        reg = gpd.read_parquet(regions_path)
        for r in _region_rows(reg).itertuples():
            provinces.append({
                "name": str(r.name),
                "d_total": round(float(r.delta_mwp_total), 1),
                "d_sub400": round(float(r.delta_mwp_sub400), 1),
                "d_roof": round(float(r.delta_mwp_roof), 1),
                "d_ground": round(float(r.delta_mwp_ground), 1),
                "cur_total": round(float(r.mwp_total_cur), 1),
                "pre_total": round(float(r.mwp_total_pre), 1),
                "rings": _rings(r.geometry),
            })
        provinces.sort(key=lambda p: -p["d_total"])

    d, cur, pre = summary["delta_mwp"], summary["mwp_current"], summary["mwp_preboom"]
    data = {
        "bounds": bounds,
        "cells": cells,
        "cell_cols": cell_cols,
        "provinces": provinces,
        "cities": [list(c) for c in atlas_config.load(aoi).cities],
        "epochs": summary["epochs"],
        "totals": {
            "d_total": d["total"], "d_sub400": d["sub400"], "d_roof": d["roof"],
            "d_ground": d["ground"],
            "cur": cur, "pre": pre,
            "n_cells": summary["n_cells"],
            "n_covered": summary["n_cells_preboom_covered"],
            "n_domain": summary["n_domain_cells"],
            "neg_mass": summary["delta_mwp_negative_cell_mass"],
            "seg_only_delta": summary["delta_est_mwp_rc_segmentation_only"],
        },
    }

    title = atlas_config.load(aoi).title
    _pq = write_cell_geoparquet(cells, cell_cols, out)
    _pq_name = _pq.name if _pq else ""
    html = GROWTH_EVIDENCE_TEMPLATE.read_text()
    for key, value in {
        "__HEADER_LOGO__": header_logo_html(),
        "__DOWNLOAD_SECTION__": download_section_html(aoi, _pq_name),
        "__VALIDATION_BADGE__": resolve_validation_badge(
            aoi, derive_validation_score(aoi, aoi_has_sub400(aoi))),
        "__PV_DATA_JSON__": json.dumps(data, separators=(",", ":")),
        "__PAGE_TITLE__": f"{title} PV Growth Atlas",
        "__H1__": f"How much solar {title} added since before the boom",
        "__AOI_TITLE__": title,
        "__LEDE_HTML__": (
            f"The evidence atlas's own instruments &mdash; the TerraMind segmentation "
            f"fine-tune and the per-building roofclf classifier &mdash; applied "
            f"identically to a pre-boom (2021/22) and a current Sentinel-2 composite, "
            f"then differenced per cell. One checkpoint, one calibration, both epochs: "
            f"what changed between the maps is the country, not the instrument."
        ),
    }.items():
        html = html.replace(key, value)

    out = Path(out) if out else growth_dir / f"{aoi}_pv_growth_evidence_atlas.html"
    out.write_text(_assert_no_placeholders(html, out.name))
    log.info(
        "Wrote growth evidence atlas (Δ total %.1f MWp = ground %.1f + roof %.1f + "
        "sub400 %.1f; current %.1f vs pre-boom %.1f) -> %s",
        d["total"], d["ground"], d["roof"], d["sub400"], cur["total"], pre["total"], out,
    )
    return out


# --------------------------------------------------------------------------------------
# Evidence-atlas uncertainty
# --------------------------------------------------------------------------------------
EVIDENCE_N_DRAWS = 1000
EVIDENCE_DRAWS_SEED = 20260811

# Farm ground PV (`groundclf`, in Best since 2026-10-24): the error of its ratio of
# mapped PV area to detected blob area is measured by a bootstrap over completely mapped
# farm areas once a country has `GROUND_MIN_AREAS` of them. Below that there is nothing to
# resample, and dropping the term would report the narrowest interval exactly where the
# calibration is thinnest, so the component carries a stated judgement instead: a
# lognormal factor whose 90% range is x/÷2 around the point. An owner decision, labelled as
# a judgement on the page; it disappears by itself once the third farm area is mapped.
# Since the per-region domain (2026-10-24) `groundclf-capacity` applies the same two
# rules per region itself (`groundclf.BOOT_MIN_AREAS`, `JUDGEMENT_CI90`) and names
# them in its summary's `interval`; these apply only to a summary written before that.
GROUND_MIN_AREAS = 3
GROUND_JUDGEMENT_CI90 = (0.5, 2.0)

# Which atlas component each `density` estimator backs, so a missing interval can be checked
# against whether that component actually carries any capacity in this run.
_SEG_COMPONENT = {
    "est_mwp_rc_roof": "seg_roof_outdomain",
    "est_mwp_rc_ground": "seg_ground",
}


def _segmentation_total_factors(
    density_dir: Path, meta: dict, keys: tuple[str, ...], n_draws: int, seed: int
) -> tuple[dict[str, np.ndarray], str, list[str]]:
    """Relative (draw / point) factors for `density`'s own >= 400 m2 estimators.

    Prefers `density/total_draws.parquet`, the exact national draw vectors `aggregate`
    writes (each already carries both the bin-level calibration posterior AND the
    area->capacity constant, since `_composed_mwp_draws` applies the kWp draws itself --
    so a caller must NOT multiply these by a kWp factor a second time). Falls back to a
    lognormal matched to `meta`'s `*_lo`/`*_hi` for density runs that predate that file,
    which is an approximation in one specific way worth knowing: it reproduces the
    published 90% interval and the published point estimate, but assumes the shape between
    them is lognormal and drops the correlation between the roof and ground estimators
    (they are drawn independently in the fallback, which slightly narrows their sum).

    Returns `(factors, method, unresolved)`. `unresolved` lists estimators for which neither
    source carried an interval -- their factor is all-ones, which is NOT "no uncertainty" but
    "uncertainty this function could not find", and the caller must substitute something
    rather than accept a zero-width interval. Density runs before 2026-08-11 have no
    `est_mwp_rc_ground_lo/hi` pair in `meta`, and ground-mount converts at the widest prior
    in the pipeline, so that case is real and was silently dropping the largest single term
    from the Best tier's interval before this was returned explicitly.
    """
    from earthpv.capacity_calibration import CI_PCT, _lognormal_draws

    draws_path = Path(density_dir) / "total_draws.parquet"
    out: dict[str, np.ndarray] = {}
    if draws_path.exists():
        d = pd.read_parquet(draws_path)
        absent = [k for k in keys if k not in d.columns]
        if not absent:
            idx = np.arange(n_draws) % len(d)
            for k in keys:
                v = d[k].to_numpy(float)[idx]
                point = float(meta.get(f"total_{k}", 0.0))
                out[k] = v / point if point else np.ones(n_draws)
            return out, f"exact draws from {draws_path.name} ({len(d)} replicates)", []
        log.warning(
            "%s exists but lacks %s -- falling back to a lognormal matched to meta's "
            "credible intervals", draws_path, absent,
        )

    rng = np.random.default_rng(seed)
    unresolved: list[str] = []
    for k in keys:
        point = float(meta.get(f"total_{k}", 0.0))
        lo = meta.get(f"total_{k}_lo")
        hi = meta.get(f"total_{k}_hi")
        if not point or lo is None or hi is None or not 0 < float(lo) < float(hi):
            out[k] = np.ones(n_draws)
            unresolved.append(k)
            continue
        out[k] = _lognormal_draws(rng, 1.0, (float(lo) / point, float(hi) / point), n_draws)
    return out, (
        f"lognormal matched to meta's {CI_PCT[0]:.0f}/{CI_PCT[1]:.0f} intervals "
        f"({draws_path.name} absent -- re-run `earthpv density` for exact draws)"
    ), unresolved


def _aligned_coverage_factors(
    boot: dict, n_draws: int, label: str
) -> tuple[np.ndarray, dict | None]:
    """Coverage-ratio bootstrap factors from a capacity summary, stretched to `n_draws`.

    Indexing is `arange(n_draws) % n_boot`, the SAME index for every component, which is
    the whole point: all four capacity functions resample the same quadrat list under the
    same fixed seed (`sub400_capacity.COVERAGE_BOOTSTRAP_SEED`), so replicate b means the
    same resampled quadrat set everywhere, and reusing one index vector keeps those
    components' errors correlated when they are added. Drawing each component's factors
    independently would treat four estimates built from ONE calibration set as
    independent and report a Best interval narrower than the evidence supports.

    Returns ones (and None) when a summary carries no bootstrap -- an older artifact, or
    `--coverage-boot 0`. That is a silently NARROWER interval, so the caller records which
    components were missing in `totals.uncertainty.coverage_bootstrap_missing`.
    """
    factors = (boot or {}).get("factors") or []
    if not factors:
        log.warning(
            "Evidence atlas: %s has no coverage-ratio bootstrap -- its interval will omit "
            "quadrat-resampling uncertainty (re-run its capacity function to add it)", label,
        )
        return np.ones(n_draws), None
    arr = np.asarray(factors, dtype=float)
    return arr[np.arange(n_draws) % len(arr)], {
        "n_boot": int(len(arr)),
        "factor_ci90": (boot or {}).get("factor_ci90"),
        # Reported because it is NOT always ~1.0, and the direction is a finding rather than
        # a defect: the point fit uses every calibrated quadrat, while a resample often omits
        # whichever ones carry the highest coverage in the largest size bins, so a mean below
        # 1 says the published point sits at the high end of what equally plausible quadrat
        # sets produce (measured 2026-08-11: 0.99 for both sub-400 m2 components, 0.93 for
        # the >= 400 m2 rooftop one). Deliberately NOT bias-corrected away -- the factor of
        # 1.0 still falls inside every component's own interval, so the published number
        # stays inside its reported range while the skew remains visible.
        "factor_mean": (boot or {}).get("factor_mean"),
        "seed": (boot or {}).get("seed"),
    }


def _capacity_summary_for(buildings_path: Path | None, method: str) -> dict:
    """The `*_summary.json` a capacity function wrote next to its building parquet, found by
    its own `method` field rather than by filename.

    Filenames are not derivable from each other here (`sub400_outdomain_and_gate_
    incremental_buildings.parquet` sits beside `sub400_outdomain_summary.json`), and
    hard-coding the pairs would break silently the next time one is renamed -- picking the
    sidecar whose recorded `method` matches cannot mismatch. Returns `{}` when the parquet
    path is None or no sidecar matches, which downstream reads as "no bootstrap for this
    component" (a warning, not an error, since older artifacts predate it).
    """
    if buildings_path is None:
        return {}
    for path in sorted(Path(buildings_path).parent.glob("*_summary.json")):
        try:
            d = json.loads(path.read_text())
        except (OSError, json.JSONDecodeError) as e:  # noqa: PERF203
            log.warning("Evidence atlas: could not read %s (%s)", path, e)
            continue
        if d.get("method") == method:
            return d
    log.warning(
        "Evidence atlas: no *_summary.json with method=%s beside %s -- that component's "
        "coverage-ratio uncertainty will be omitted from the tier intervals",
        method, buildings_path,
    )
    return {}


def _ci(draws: np.ndarray) -> list[float]:
    from earthpv.capacity_calibration import CI_PCT

    return [round(float(v), 1) for v in np.percentile(draws, CI_PCT)]


def _page_regions(aoi: str, regions_path: Path) -> gpd.GeoDataFrame:
    """The province rows the evidence atlas draws, each clipped to the AOI's own box.

    geoBoundaries' MAR layer carries Western Sahara inside two Moroccan regions, while the
    Morocco AOI stops at 27.7N, the internationally recognised line; the map must not draw
    past it either. Every cell lies inside the box, so no region total can change."""
    from earthpv.config import Settings

    reg_regions = _region_rows(gpd.read_parquet(regions_path))
    aoi_bbox = (Settings.load().aois.get(aoi) or {}).get("bbox")
    if aoi_bbox:
        from shapely.geometry import box as _box

        reg_regions = reg_regions.copy()
        reg_regions["geometry"] = reg_regions.geometry.intersection(_box(*aoi_bbox))
        reg_regions = reg_regions[~reg_regions.geometry.is_empty]
    return reg_regions


def _cell_coverage(aoi: str, country, processed: pd.DataFrame) -> dict:
    """`n_cells_country`, the AOI grid's 0.1-degree cells whose centre lies inside
    `country` (plus any processed cell just outside it), and `n_cells_processed`, the cells
    imaged and run through the detectors (`processed`, columns `lon_center`, `lat_center`). Compose selects cells by
    buildings and mapped solar, so the rest of a country was never looked at: on the page
    only hand-mapped OpenStreetMap counts there.

    `unimaged` lists those cells, as runs `[lon0, lat0, n]` of n cells eastward from
    (lon0, lat0), for the map to hatch; it holds exactly n_cells_country - n_cells_processed
    cells. Not a total: `build_evidence_atlas` moves it out of `totals`."""
    import shapely

    from earthpv.compose import CELL_DEG
    from earthpv.config import Settings
    from earthpv.density import _grid_origin
    from earthpv.labels import resolve_aoi

    settings = Settings.load()
    _, cfg = resolve_aoi(aoi, settings)
    x0, y0 = _grid_origin(aoi, cfg, settings)
    w, s, e, n = country.bounds
    xs = x0 + (np.arange(np.floor((w - x0) / CELL_DEG), np.ceil((e - x0) / CELL_DEG)) + 0.5) * CELL_DEG
    ys = y0 + (np.arange(np.floor((s - y0) / CELL_DEG), np.ceil((n - y0) / CELL_DEG)) + 0.5) * CELL_DEG
    gx, gy = np.meshgrid(xs, ys)
    inside = shapely.contains_xy(country, gx.ravel(), gy.ravel()).reshape(gx.shape)
    # A processed cell whose centre is just offshore of the drawn outline still counts as
    # the country's, so the processed count matches the cell count the page reports.
    plon = processed["lon_center"].to_numpy(float)
    plat = processed["lat_center"].to_numpy(float)
    p_out = ~shapely.contains_xy(country, plon, plat)
    todo = inside.copy()
    fx, fy = (plon - xs[0]) / CELL_DEG, (plat - ys[0]) / CELL_DEG
    if len(plon) and max(np.abs(fx - np.rint(fx)).max(), np.abs(fy - np.rint(fy)).max()) > 0.05:
        log.warning("%s: processed cells are off the grid origin %s; the unimaged cells "
                    "will be wrong", aoi, (x0, y0))
    col = np.rint(fx).astype(int)
    rw = np.rint(fy).astype(int)
    ok = (~p_out) & (col >= 0) & (col < len(xs)) & (rw >= 0) & (rw < len(ys))
    todo[rw[ok], col[ok]] = False
    runs = []
    for j in range(len(ys)):
        edges = np.flatnonzero(np.diff(np.r_[0, todo[j].astype(np.int8), 0]))
        lat0 = round(float(ys[j] - CELL_DEG / 2), 4)
        runs += [[round(float(xs[a] - CELL_DEG / 2), 4), lat0, int(b - a)]
                 for a, b in zip(edges[0::2], edges[1::2])]
    return {"n_cells_country": int(inside.sum() + p_out.sum()), "n_cells_processed": int(len(processed)),
            "unimaged": runs}


def _bounds_with_runs(bounds: list, runs: list) -> list:
    """`bounds` [w, s, e, n] widened to take in `_cell_coverage`'s unimaged runs."""
    if not runs:
        return bounds
    return [round(min(bounds[0], min(r[0] for r in runs)), 3),
            round(min(bounds[1], min(r[1] for r in runs)), 3),
            round(max(bounds[2], max(r[0] + 0.1 * r[2] for r in runs)), 3),
            round(max(bounds[3], max(r[1] + 0.1 for r in runs)), 3)]


def _osm_traced_ground(osm: pd.DataFrame) -> np.ndarray:
    """Ground features `prepare_national_osm_solar.py` marked `panel_traced`: polygons a
    named mapper traced around the panels, so module area rather than a site. All False for
    a file without the column, which is every country but Yemen (2026-10-24)."""
    if "panel_traced" not in osm.columns:
        return np.zeros(len(osm), dtype=bool)
    return osm["panel_traced"].fillna(False).to_numpy(bool) & (osm["placement"] != "rooftop").to_numpy()


def _osm_lifecycle_summary(aoi: str, osm_solar_path: Path, labels_dir: Path) -> dict:
    """What the OSM file did with parks OpenStreetMap tags as not built
    (`prepare_national_osm_solar.py`, `earthpv.osm_lifecycle`): planned and disused ones
    left out (their outlines' capacity at the land constant, had they been built), and
    under-construction ones counted at the share of the outline with panels. `applied`
    False for a file built before the rule (no `lifecycle` column); `pulled` False for an
    AOI whose OSM was never searched for them. The map draws the parks from
    docs/assets/labels/osm_lifecycle/<aoi>.geojson, not from here."""
    import pyarrow.parquet as pq

    from earthpv import osm_lifecycle as lc

    if "lifecycle" not in pq.read_schema(osm_solar_path).names:
        return {"applied": False}
    g = lc.load(aoi, labels_dir)
    if g is None:
        return {"applied": True, "pulled": False}
    nat = pd.read_parquet(osm_solar_path, columns=["lifecycle", "area_m2"])
    poly = g[g.geometry.geom_type.isin(("Polygon", "MultiPolygon"))]
    mwp = lambda a: round(float(a) * lc.KWP_PER_M2_LAND / 1e3, 1)  # noqa: E731
    out = {"applied": True, "pulled": True,
           "osm_as_of": str(g["osm_as_of"].iloc[0])[:10] if len(g) else None}
    for st in ("planned", "disused"):
        s = poly[poly["status"] == st]
        out[st] = {"n": int(len(s)), "mwp_if_built": mwp(s["area_m2"].sum())}
    c = poly[poly["status"] == "construction"]
    out["construction"] = {
        "n": int(len(c)), "mwp_outline": mwp(c["area_m2"].sum()),
        "mwp_counted": mwp(nat.loc[nat["lifecycle"] == "construction", "area_m2"].sum())}
    return out


def _apply_screen_credit(osm: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Credit a ground outline above the 5 km2 cap at the share `prepare_national_osm_solar.py`
    measured for it (`screen_credit`), after this page's own dissolve.

    The column is written only for outlines that fail the ground screen (2026-10-28): they
    used to be dropped from Verified and came back into Best only as the model's estimate,
    which the size bin's p_real halved a second time (India's Khavda outlines). The file's
    own `area_m2` is already credited, but `dissolve_overlapping` recomputes a merged
    cluster's area from its union (keeping the largest member's columns), so a credited row's
    area is rederived here as its outline's geodesic area x `screen_credit`: the same figure
    for a singleton, and the credit survives a re-merge. A file without the column (every
    OSM file built before then, or without a screen) is returned unchanged."""
    from earthpv.labels import geodesic_area_m2

    osm = osm.copy()
    if "screen_credit" in osm.columns:
        credit = osm["screen_credit"].fillna(1.0).to_numpy(float)
        area = osm["area_m2"].to_numpy(float).copy()
        for i in np.flatnonzero(credit < 1.0):
            area[i] = geodesic_area_m2(osm.geometry.iat[i]) * credit[i]
        osm["area_m2"] = area
    return osm


def _append_csp(osm: gpd.GeoDataFrame, aoi: str,
                labels_dir: Path = Path("data/labels")) -> tuple[gpd.GeoDataFrame, dict]:
    """Add the country's solar thermal power plants (`earthpv.solar_thermal`) to the
    hand-mapped population, after the dissolve and the screen credit (owner, 2026-11-07:
    CSP counts in Best).

    A plant is a ground row with `csp` True and `csp_mw` its electric rating; the callers
    price it at that rating instead of an area constant, never let a satellite detection
    "match" it (no PV detection stands in for a mirror field), and keep it out of the
    OSM-misses absorption. Every PV row is `csp` False. A PV outline lying at least half
    inside a plant is dropped here too, so a pull that still holds the plant's own outline
    cannot count it twice. Returns the frame and `csp_status` for the page: `checked` False
    when the country has no CSP table (the page then says solar thermal was not checked)."""
    from earthpv import solar_thermal as st

    osm = osm.copy()
    osm["csp"] = False
    osm["csp_mw"] = np.nan
    osm["csp_mw_source"] = None
    osm["csp_name"] = None
    plants = st.load_plants(aoi, labels_dir)
    if plants is None:
        return osm, {"checked": False}
    status = {"checked": True, "n_plants": int(len(plants)), "mw": 0.0,
              "mw_per_km2": st.CSP_MW_PER_KM2, "plants": []}
    if plants.empty:
        return osm, status
    p = plants.to_crs(osm.crs) if osm.crs is not None else plants
    utm = p.estimate_utm_crs()
    zone = p.to_crs(utm).geometry.buffer(0).union_all()
    pv = osm.to_crs(utm).geometry
    with np.errstate(invalid="ignore", divide="ignore"):
        inside = (pv.intersection(zone).area / pv.area).fillna(0.0).to_numpy() >= 0.5
    if inside.any():
        log.warning("Evidence atlas: %d OSM PV features (%.3f km2) lie inside solar thermal plants "
                    "and are dropped -- the OSM file was not filtered "
                    "(scripts/solar_thermal_plants.py)", int(inside.sum()),
                    float(osm.loc[inside, "area_m2"].sum()) / 1e6)
        osm = osm[~inside]
    rows = gpd.GeoDataFrame({
        "id": p["id"].to_numpy(), "placement": "ground",
        "area_m2": p["area_m2"].to_numpy(float), "csp": True,
        "csp_mw": p["mw"].to_numpy(float), "csp_mw_source": p["mw_source"].to_numpy(),
        "csp_name": p["name"].to_numpy(),
    }, geometry=p.geometry.to_numpy(), crs=osm.crs)
    out = gpd.GeoDataFrame(pd.concat([osm, rows], ignore_index=True), geometry="geometry", crs=osm.crs)
    rp = plants.geometry.representative_point()
    status["mw"] = round(float(plants["mw"].sum()), 1)
    status["plants"] = [
        {"name": (None if pd.isna(n) else str(n)), "id": str(i), "mw": round(float(m), 1),
         "mw_source": str(s), "area_km2": round(float(a) / 1e6, 2),
         "lon": round(float(x), 4), "lat": round(float(y), 4)}
        for n, i, m, s, a, x, y in zip(plants["name"], plants["id"], plants["mw"],
                                       plants["mw_source"], plants["area_m2"], rp.x, rp.y)
    ]
    return out, status


def _csp_kwp(osm: gpd.GeoDataFrame, kwp: np.ndarray) -> np.ndarray:
    """`kwp` with every CSP row replaced by its rating (kW), so the same column carries both."""
    if "csp" not in osm.columns:
        return kwp
    csp = osm["csp"].fillna(False).to_numpy(bool)
    return np.where(csp, osm["csp_mw"].fillna(0.0).to_numpy(float) * 1000.0, kwp)


def _evidence_uncertainty(
    *,
    density_dir: Path,
    meta: dict,
    kwp_mod: float,
    kwp_land: float,
    components: dict[str, float],
    boots: dict[str, dict],
    total_verified: float,
    total_best: float,
    n_draws: int = EVIDENCE_N_DRAWS,
    seed: int = EVIDENCE_DRAWS_SEED,
    ground: dict | None = None,
    roofclf_probability: bool = False,
    perm_seed: int | None = None,
    return_draws: bool = False,
) -> dict:
    """90% intervals for the evidence atlas's two tier totals, composed from every
    uncertainty this pipeline actually measures.

    Until 2026-08-11 the evidence atlas -- the project's documented primary output --
    reported Verified and Best as bare point estimates, while the older
    `build_atlas`/`_build_estimator_atlas` path had carried credible intervals all along.
    That was the wrong way round: the two headline figures moved by 20-35% five times in
    the week before this was written, purely from recalibration (placement-split
    precision, dissolved OSM, a widened density domain, one added quadrat), and a reader
    had no way to see that from the page.

    Each tier is built as a sum of components, each multiplied by its own relative-error
    factor, sharing draws where the underlying errors are shared:

    - **The two area->capacity constants** (`capacity_calibration.kwp_draws`, lognormal on
      the published `KWP_MODULE_CI90`/`KWP_LAND_CI90`). ONE module draw vector multiplies
      every module-area component and one land vector every site-area component, because
      it is the same physical constant in all of them -- drawing per component would
      cancel out most of its effect, which is exactly wrong for a constant that applies
      to the whole country at once.
    - **Segmentation's >= 400 m2 recall/precision posterior** (`_segmentation_total_
      factors`). Already includes its own kWp uncertainty, so those components are NOT
      multiplied by the kWp factors again.
    - **The coverage ratio's quadrat-resampling error** (`_aligned_coverage_factors`), on
      both roofclf-based components, correlated across them.
    - **Farm ground PV** (`small_ground`, `ground` = its ratio, bootstrap replicates and
      number of mapped farm areas): the module-constant draw, times the bootstrap over farm
      areas when there are `GROUND_MIN_AREAS` or more, else `GROUND_JUDGEMENT_CI90`.
    - **Solar thermal power plants** (`osm_csp`, `osm_unmatched_csp`, 2026-11-07): a tagged
      plant is its nameplate rating, exact; a plant priced from site area (`osm_csp_area`)
      takes one shared lognormal draw of `solar_thermal.CSP_LOG_SD`, the measured spread of
      MW per km2 among tagged plants. Like the kWp constants it is the same constant
      everywhere, so it is never permuted between countries.

    Two things this interval does NOT cover, and no arithmetic here can fix: the
    calibration quadrats are purposive rather than a probability sample, so this is not a
    design-based national margin of error; and Rule-1 completeness is relative to the
    mapping imagery's epoch, not the composite's, which biases measured precision and
    `base_rate` low in a direction this says nothing about. Both are stated on the page.

    `components` are the point MWp values, keyed as in the returned breakdown. The invariant
    the caller can rely on: the component points sum to each published tier total, up to an
    explicit `best_floor_offset` carrying `mwp_best`'s per-cell floor at `mwp_verified`
    (a deterministic correction, applied to every draw rather than given an error of its
    own). This is asserted, not assumed -- a mismatch means a component was added to the
    atlas and not to this function, and would silently report an interval for a different
    quantity than the number beside it.

    **Combining countries** (`earthpv.combine`). The kWp draws come from one fixed seed,
    so draw i is the same constant in every country and summing two countries' draw
    vectors keeps that term fully shared, as it should be. The country's OWN terms (its
    coverage bootstrap and farm-ground ratio) must not be: `perm_seed`
    shuffles those vectors with a country-specific permutation, so they pair with another
    country's at random. None (every country page) leaves them exactly as before.
    `return_draws` adds the two tier draw vectors under `_draws` for the caller to pop.
    """
    from earthpv import capacity_calibration as cc

    kwp = cc.kwp_draws(n_draws=n_draws, module=kwp_mod, land=kwp_land, seed=seed)
    f_mod = kwp["module"] / kwp_mod
    f_land = kwp["land"] / kwp_land

    seg_keys = ("est_mwp_rc_roof", "est_mwp_rc_ground")
    f_seg, seg_method, seg_unresolved = _segmentation_total_factors(
        density_dir, meta, seg_keys, n_draws, seed + 1
    )
    # An estimator whose interval could not be found must not silently contribute a
    # zero-width one. Substitute the area->capacity prior for its own placement -- the
    # single largest term in it -- using the SAME draw vector the hand-mapped components
    # use, since it is literally the same constant. This still omits that estimator's
    # calibration posterior (precision/recall), so the substitution is recorded as a
    # degradation, not treated as equivalent.
    seg_degraded: list[str] = []
    for key, fallback in (
        ("est_mwp_rc_roof", f_mod), ("est_mwp_rc_ground", f_land),
    ):
        if key in seg_unresolved and components.get(_SEG_COMPONENT[key], 0.0):
            f_seg[key] = fallback
            seg_degraded.append(key)
            log.warning(
                "Evidence atlas: %s has no interval in meta (older density run) -- "
                "substituting the kWp/m2 prior alone for it, which omits its "
                "precision/recall posterior. Re-run `earthpv density` to fix properly.",
                key,
            )

    cov: dict[str, np.ndarray] = {}
    cov_meta: dict[str, dict] = {}
    missing: list[str] = []
    for key in ("small_central", "ge400_roof"):
        # A component the atlas was never given (no roofclf half, say)
        # contributes exactly zero MWp, so its coverage-ratio bootstrap cannot move the
        # published interval -- asking for it would only warn about a calibration nothing
        # in the number depends on.
        if not components.get(key):
            cov[key] = np.ones(n_draws)
            continue
        f, info = _aligned_coverage_factors(boots.get(key, {}), n_draws, key)
        cov[key] = f
        if info is None:
            missing.append(key)
        else:
            cov_meta[key] = info

    if perm_seed is not None:
        # ONE permutation for every coverage component: within a country they resample the
        # same quadrats and must stay aligned (see `_aligned_coverage_factors`).
        prng = np.random.default_rng(perm_seed)
        perm = prng.permutation(n_draws)
        cov = {k: v[perm] for k, v in cov.items()}

    f_ground, ground_interval = np.ones(n_draws), ""
    if components.get("small_ground"):
        g = ground or {}
        reps = np.asarray(g.get("boots") or [], dtype=float)
        ratio, n_areas = float(g.get("ratio") or 0.0), int(g.get("n_areas") or 0)
        rng_g = np.random.default_rng(seed + 3)
        if g.get("interval") and len(reps) and ratio > 0:
            # Since 2026-10-24 `groundclf-capacity` composes the interval itself, per
            # calibration region (bootstrap where a region has the areas, the stated
            # judgement where it does not) and says which in `interval`.
            f_ground = rng_g.choice(reps / ratio, n_draws, replace=True)
            ground_interval = g["interval"]
        elif n_areas >= GROUND_MIN_AREAS and len(reps) and ratio > 0:
            f_ground = rng_g.choice(reps / ratio, n_draws, replace=True)
            ground_interval = f"bootstrap over {n_areas} mapped farm areas"
        else:
            sigma = np.log(GROUND_JUDGEMENT_CI90[1]) / 1.6448536
            f_ground = np.exp(rng_g.normal(0.0, sigma, n_draws))
            ground_interval = (f"stated judgement, x/÷{GROUND_JUDGEMENT_CI90[1]:g} at 90% "
                               f"({n_areas} mapped farm area{'' if n_areas == 1 else 's'}, "
                               f"fewer than {GROUND_MIN_AREAS})")
        if perm_seed is not None:
            f_ground = f_ground[np.random.default_rng(perm_seed + 1).permutation(n_draws)]

    from earthpv import solar_thermal as st

    f_csp = np.exp(np.random.default_rng(seed + 4).normal(0.0, st.CSP_LOG_SD, n_draws))

    c = components
    # Verified: hand-mapped OSM (exact areas, so only the conversion constant moves).
    # A panel-traced ground polygon is module area (`osm_ground_traced`, part of the ground
    # figure): it takes the module draw.
    g_tr, gu_tr = c.get("osm_ground_traced", 0.0), c.get("osm_unmatched_ground_traced", 0.0)
    verified_parts = {
        "osm_roof": c["osm_roof"] * f_mod,
        "osm_ground": (c["osm_ground"] - g_tr) * f_land + g_tr * f_mod,
    }
    if c.get("osm_csp"):
        verified_parts["osm_csp"] = (c["osm_csp"] - c.get("osm_csp_area", 0.0)
                                     + c.get("osm_csp_area", 0.0) * f_csp)
    # Best: the OSM the model did not already find, its own >= 400 m2 estimate (roofclf
    # in-domain, segmentation outside it, segmentation ground everywhere) and roofclf's
    # small-PV density.
    best_parts = {
        "osm_unmatched_roof": c["osm_unmatched_roof"] * f_mod,
        "osm_unmatched_ground": (c["osm_unmatched_ground"] - gu_tr) * f_land + gu_tr * f_mod,
        "ge400_roof": c["ge400_roof"] * cov["ge400_roof"] * f_mod,
        "seg_roof_outdomain": c["seg_roof_outdomain"] * f_seg["est_mwp_rc_roof"],
        "seg_ground": c["seg_ground"] * f_seg["est_mwp_rc_ground"],
        "small_central": c["small_central"] * cov["small_central"] * f_mod,
    }
    # Farm ground PV is traced around its panels, so it is module area and shares the
    # module draw with every other module-area component.
    if c.get("small_ground"):
        best_parts["small_ground"] = c["small_ground"] * f_mod * f_ground
    if c.get("osm_unmatched_csp"):
        best_parts["osm_unmatched_csp"] = (c["osm_unmatched_csp"] - c.get("osm_unmatched_csp_area", 0.0)
                                           + c.get("osm_unmatched_csp_area", 0.0) * f_csp)

    v_point = sum(components.get(k, 0.0) for k in ("osm_roof", "osm_ground", "osm_csp"))
    b_point = sum(components[k] for k in best_parts)
    floor_offset = total_best - b_point
    for name, point, target in (
        ("mwp_verified", v_point, total_verified), ("mwp_best", b_point + floor_offset, total_best),
    ):
        if abs(point - target) > 0.5:
            raise AssertionError(
                f"Evidence-atlas uncertainty: {name} components sum to {point:.1f} MWp but "
                f"the published total is {target:.1f} MWp. A component was added to the "
                "atlas without being added to _evidence_uncertainty, so the interval would "
                "describe a different quantity than the number next to it."
            )

    v_draws = sum(verified_parts.values())
    b_draws = sum(best_parts.values()) + floor_offset
    # Best is defined as "the highest defensible figure", so it cannot read below Verified
    # in a draw any more than it can in a cell (`n_cells_best_floored`). Rarely binds --
    # nationally the two are far apart -- but reported rather than applied silently.
    n_below = int((b_draws < v_draws).sum())
    b_draws = np.maximum(b_draws, v_draws)

    drawn = ({"_draws": {"mwp_verified": v_draws, "mwp_best": b_draws}}
             if return_draws else {})
    return {
        **drawn,
        "n_draws": n_draws,
        "ci_pct": list(cc.CI_PCT),
        "mwp_verified_ci": _ci(v_draws),
        "mwp_best_ci": _ci(b_draws),
        "best_floor_offset_mwp": round(float(floor_offset), 1),
        "n_draws_best_below_verified": n_below,
        "components": {
            k: {"mwp": round(float(components[k]), 1), "ci": _ci(v)}
            for parts in (verified_parts, best_parts) for k, v in parts.items()
        },
        "segmentation_factor_method": seg_method,
        "segmentation_estimators_without_interval": seg_unresolved,
        "segmentation_estimators_using_kwp_prior_only": seg_degraded,
        "coverage_bootstrap": cov_meta,
        "coverage_bootstrap_missing": missing,
        "kwp_module_ci90": list(cc.KWP_MODULE_CI90),
        "kwp_land_ci90": list(cc.KWP_LAND_CI90),
        "small_ground_interval": ground_interval,
        "ground_judgement_ci90": list(GROUND_JUDGEMENT_CI90),
        "csp_log_sd": st.CSP_LOG_SD,
        "not_covered": [
            "purposive (not probability-sampled) calibration quadrats -- this is not a "
            "design-based national margin of error",
            "Rule-1 completeness is relative to the mapping imagery's epoch, not the "
            "Sentinel-2 composite's, which biases measured precision and base_rate low",
            "whether roofclf's score level transfers between density regimes (its "
            "components sum scores)" if roofclf_probability else
            "roofclf's own threshold transfer between density regimes",
        ],
    }


def _extend_grid_with_offgrid_osm(
    grid: gpd.GeoDataFrame, osm: gpd.GeoDataFrame, cell_deg: float = 0.1,
) -> tuple[gpd.GeoDataFrame, int]:
    """Add zero-model cells so hand-mapped OSM outside the density grid is not dropped.

    The density grid only holds cells `compose` actually built, i.e. cells that cleared
    the `--min-buildings` threshold. `build_evidence_atlas` then joins OSM to that grid
    and discards whatever falls outside it, which quietly removes real, hand-mapped
    capacity from both the map and the Verified tier. Measured 2026-09-13: Germany loses
    36,760 of 183,111 installations (20.1%), France 281,269 of 353,011 (79.7%) -- France's
    atlas was excluding MORE mapped capacity than it showed.

    The cells added here sit on the same 0.1 degree lattice (the origin is recovered from
    the existing grid's own `ix`/`lon0`, so names stay congruent with `compose`) and carry
    ZERO for every model column, because there is genuinely no imagery and no inference
    there. Their Verified and Best both come out at the cell's OSM value, which is the
    honest reading: somebody mapped an installation, and this pipeline has nothing to say
    about it beyond that. `model_covered` marks them so the map and tooltip can say so.
    """
    if grid.empty or osm.empty:
        grid = grid.copy()
        grid["model_covered"] = True
        return grid, 0
    # Recover the lattice origin from the grid itself rather than re-deriving it from the
    # AOI config: the grid is what the cell NAMES were minted against, and `_grid_origin`
    # depends on a boundary lookup that can differ between runs.
    origin_lon = float(np.median(grid["lon0"].to_numpy() - grid["ix"].to_numpy() * cell_deg))
    origin_lat = float(np.median(grid["lat0"].to_numpy() - grid["iy"].to_numpy() * cell_deg))

    pts = osm.geometry.representative_point()
    ix = np.floor((pts.x.to_numpy() - origin_lon) / cell_deg).astype(int)
    iy = np.floor((pts.y.to_numpy() - origin_lat) / cell_deg).astype(int)
    names = np.array([f"{a:04d}_{b:04d}" for a, b in zip(ix, iy)])
    have = set(grid["cell"].astype(str))
    new = sorted({(n, int(a), int(b)) for n, a, b in zip(names, ix, iy) if n not in have})
    grid = grid.copy()
    grid["model_covered"] = True
    if not new:
        return grid, 0

    from shapely.geometry import box

    lon0 = np.array([origin_lon + a * cell_deg for _, a, _ in new])
    lat0 = np.array([origin_lat + b * cell_deg for _, _, b in new])
    add = gpd.GeoDataFrame(
        {"cell": [n for n, _, _ in new],
         "ix": [a for _, a, _ in new], "iy": [b for _, _, b in new],
         "lon0": lon0, "lat0": lat0,
         "lon_center": lon0 + cell_deg / 2, "lat_center": lat0 + cell_deg / 2},
        geometry=[box(x, y, x + cell_deg, y + cell_deg) for x, y in zip(lon0, lat0)],
        crs=grid.crs,
    )
    add["model_covered"] = False
    for col in grid.columns:
        if col in add.columns:
            continue
        if col == "density_confidence":
            add[col] = "no_model_coverage"
        elif pd.api.types.is_numeric_dtype(grid[col]):
            add[col] = 0.0
        else:
            add[col] = None
    add = add[grid.columns]
    out = gpd.GeoDataFrame(pd.concat([grid, add], ignore_index=True), crs=grid.crs)
    return out, len(add)


def _assert_no_placeholders(html: str, template: str) -> str:
    """Fail loudly if a template placeholder was never substituted.

    A template can gain a placeholder (a validation badge, a header logo) without its
    substitution dict gaining the key, and the failure is silent: the literal `__NAME__`
    ships to readers. This turns that into an exception at build time.
    """
    # A placeholder stands alone: `__NAME__` inside a longer word is data, such as a PxWeb
    # table path in a statistics URL (Latvia's CSP: .../START__NOZ__EN__ENA/ENA040/).
    left = sorted(set(re.findall(r"(?<![A-Za-z0-9])__[A-Z0-9_]+__(?![A-Za-z0-9])", html)))
    if left:
        raise ValueError(f"{template}: unsubstituted placeholder(s) {left}. Add them to "
                         f"the substitution dict, or remove them from the template.")
    return html


def _composition_note(cfg, components: dict, best_floor_offset: float,
                      total_best: float, roof_floor_m2: list[float] | None = None) -> str:
    """The sentence that opens the capacity chart, derived from the chart's own numbers.

    It used to be typed into the template: "roofclf alone ... supplies most of Best by
    itself; direct OSM mapping and segmentation split roughly the rest", followed by a
    link to Pakistan's composition page. Zambia has no roofclf half at all and published
    that sentence anyway. Deriving it costs nothing -- the components are already embedded
    in the page for the chart -- and it cannot go stale the way a typed claim about which
    method dominates does.

    The grouping mirrors `compRows()` in the template exactly, so the sentence and the chart
    it introduces can never disagree about what a method contributed.
    """
    def total(*keys):
        return sum(float((components.get(k) or {}).get("mwp", 0.0)) for k in keys)

    # (name, MWp, plural). No model name for the segmentation: published atlases run a
    # TerraMind or a ResNet-50 checkpoint, and the page records neither. Where the config
    # says the rooftop half below 400 m2 is roofband, roof area priced against a register
    # (Germany),
    # it is not called roofclf: no classifier is involved.
    # roofclf's size floor (`roof_floor_m2`, one per density band, from `sub400-capacity`):
    # roofs under it are not measured, so the estimate does not cover rooftops of every size.
    floors = [float(f) for f in (roof_floor_m2 or [])]
    sizes = ("rooftops of every size" if not any(floors) else
             f"rooftops of {max(floors):,.0f} m&sup2; and up" if len(set(floors)) == 1 else
             "rooftops of every size but the smallest")
    small_roof = (
        f"roofband (roof area priced against {cfg.small_rooftop_register}; rooftop PV below "
        "400 m&sup2;, no classifier)" if cfg.small_rooftop_method == "roof_area" else
        f"roofclf's building-by-building estimate ({sizes}, in cells inside "
        "its calibrated density range)")
    methods = [
        (small_roof, total("ge400_roof", "small_central"), False),
        ("installations mapped in OpenStreetMap"
         + (" (solar thermal power plants among them)" if total("osm_unmatched_csp") > 0 else ""),
         total("osm_unmatched_roof", "osm_unmatched_ground", "osm_unmatched_csp")
         + float(best_floor_offset or 0.0), True),
        ("large arrays outlined from Sentinel-2", total("seg_roof_outdomain", "seg_ground"),
         True),
        ("the farm ground-PV detector (arrays beside fields, below 400 m&sup2;)",
         total("small_ground"), False),
    ]
    methods = sorted([m for m in methods if m[1] > 0], key=lambda m: -m[1])
    link = ("" if not cfg.composition_page else
            " Full breakdown with credible intervals: "
            f'<a href="{cfg.composition_page}" target="_blank" rel="noopener">capacity '
            "composition</a>.")
    if not methods or total_best <= 0:
        return ("The methods behind this page's Best estimate are broken out in the chart "
                "below." + link)

    def pct(mwp):
        return f"{100.0 * mwp / total_best:.0f}%"

    head, rest = methods[0], methods[1:]
    verb = "supply" if head[2] else "supplies"
    if not rest:
        sentence = f"{head[0]} {verb} all of Best."
    elif len(rest) == 1:
        sentence = (f"{head[0]} {verb} {pct(head[1])} of Best; "
                    f"{rest[0][0]} the remaining {pct(rest[0][1])}.")
    else:
        tail = [f"{name} ({pct(mwp)})" for name, mwp, _ in rest]
        sentence = (f"{head[0]} {verb} {pct(head[1])} of Best; "
                    f"{', '.join(tail[:-1])} and {tail[-1]} split the rest.")
    # Sentence case, except where it opens with `roofclf`, a module name that is lowercase
    # everywhere else on the page and in the codebase.
    if not sentence.startswith("roofclf"):
        sentence = sentence[0].upper() + sentence[1:]
    return sentence + link


def _confidence_html(
    cfg, *, total_best: float, best_ci: list,
    has_quadrat_bootstrap: bool, n_calib_boxes: int, n_calib_rule1: int,
    ground_interval: str = "", roofclf_probability: bool = False,
    kwp_module_ci90: list | None = None, kwp_land_ci90: list | None = None,
    n_coverage_boot: int | None = None,
) -> str:
    """The "How confident should you be in this?" section, for ANY country.

    Every paragraph here used to be one Python string literal written for Pakistan and
    substituted into every atlas, so Germany's and Zambia's pages told their readers that
    Pakistan's NEPRA register corroborated THEIR headline figure and that "All **0**
    quadrats" behind the small-panel instruments had been hand-picked by a researcher.
    The split now is: what the builder can see from this run's own numbers is written
    here, and what needs local evidence comes from `configs/atlas/<aoi>.yaml` or is left
    out entirely.

    Each claim is therefore gated on the thing that makes it true:

    - the quadrat-resampling bullet on `has_quadrat_bootstrap`, because a country whose
      coverage ratio was fitted some other way (Germany, against its register) has no
      quadrat composition to resample and the bullet would describe nothing;
    - the purposive-sampling and Rule-1-epoch bullets, and the ground-truth paragraph, on
      actually having quadrats the page's figures USE (`used: false` in the config marks a
      registered area nothing draws on yet, which gets its own, weaker sentence);
    - `cfg.caveats` and `cfg.corroboration` on the AOI having supplied them;
    - the wording of the roofclf corrections, and the score-level caveat, on
      `roofclf_probability` (its components priced by score, `sub400_capacity.WEIGHTINGS`).

    `cfg.ground_truth` replaces the ground-truth paragraph AND suppresses the default
    no-quadrats bullet: a country that explains its own evidence base (again, Germany)
    should not also be told it has none.
    """
    lo, hi = best_ci
    unused = [b for b in cfg.calibration_boxes if not b.get("used", True)]
    n_unused = min(len(unused), n_calib_boxes)
    n_calib_rule1 = max(n_calib_rule1 - sum(b["status"] == "rule1" for b in unused), 0)
    n_calib_boxes -= n_unused
    n_word = {1: "one", 2: "two", 3: "three", 4: "four", 5: "five"}
    def rng(ci):
        return f"{ci[0]:g}&ndash;{ci[1]:g}" if ci and len(ci) == 2 else None

    ranges = (f" Each is varied over its own range (90%: {rng(kwp_module_ci90)} and "
              f"{rng(kwp_land_ci90)} kWp per m&sup2;)."
              if rng(kwp_module_ci90) and rng(kwp_land_ci90) else
              " Each is varied over its own range.")
    inside = [
        "<b>The two area-to-power constants.</b> Panel area on a roof converts at about "
        "0.18 kWp per m&sup2;, the rating of a typical module; the outline of a "
        "ground-mounted park converts at about 0.05 kWp per m&sup2;, measured on parks "
        "whose capacity is known." + ranges,
        "<b>How reliable the segmentation model's detections are.</b> How often its "
        "detections turn out to be real, and how many mapped arrays it misses, were "
        "measured size class by size class against mapped installations. Those "
        "measurements have their own sampling error, which is drawn into the range.",
    ]
    if has_quadrat_bootstrap:
        conversion = ("the conversion from score to panel area" if roofclf_probability
                      else "the conversion from flagged roofs to panel area")
        times = f"{n_coverage_boot:,} times" if n_coverage_boot else "many times"
        inside.append(
            "<b>Which calibration areas roofclf was fitted on.</b> "
            + conversion[0].upper() + conversion[1:]
            + ", and the correction for panel area the scores miss, are refitted "
            + times + " on random re-draws of the calibration areas (some left out, some "
            "counted twice), and how far the answer moves goes into the range.")
    if ground_interval.startswith("bootstrap"):
        inside.append(
            "<b>Which farm areas the farm ground-PV estimate was fitted on.</b> Its ratio "
            "of mapped panel area to detected area is refitted on random re-draws of the "
            "completely mapped farm areas (" + ground_interval + ").")
    elif ground_interval:
        inside.append(
            "<b>A stated allowance for the farm ground-PV estimate.</b> It rests on fewer "
            "than three completely mapped farm areas, too few to measure how much it would "
            "shift with other areas. It carries a judgement instead, a factor of two either "
            "way at 90%, which widens the range rather than leaving its least-tested part "
            "out.")

    outside = []
    if n_calib_boxes > 0:
        # WHY the areas were hand-picked differs by country -- Pakistan's quadrats were
        # placed where recent-enough reference imagery exists, France's are a mapping
        # campaign's own communes -- so the reason is a `confidence.caveats` entry and
        # only the consequence, which is the same everywhere, is written here.
        outside.append(
            "<b>The calibration areas were chosen by hand, not drawn at random, so the "
            "range is not a statistical margin of error for the country.</b> Re-drawing "
            "them shows how much the areas disagree with each other, not how far the places "
            "the estimate is applied to differ from all of them. Only a random sample of "
            "areas can measure that.")
        outside.append(
            "<b>\"Every panel mapped\" holds as of the mapping imagery, which is older "
            "than the satellite imagery.</b> Panels installed in between are missing from "
            "the reference: the model's detections of them count as false alarms and its "
            "misses of them go uncounted"
            + (", and roofclf's conversion to panel area comes out low"
               if has_quadrat_bootstrap else "")
            + ". Each of these makes this figure more likely too low than too high.")
    elif n_unused and not cfg.ground_truth:
        outside.append(
            "<b>The hand-mapped areas here do not check these numbers yet.</b> "
            f"{n_word.get(n_unused, n_unused).capitalize()} "
            + ("area of this country has" if n_unused == 1 else "areas of this country have")
            + " been mapped panel by panel and declared complete, but no figure on this "
            "page uses " + ("it" if n_unused == 1 else "them") + " yet. The detectors' "
            "measured accuracy is still carried over from the countries where it was "
            "measured, and how well it transfers here has not itself been measured.")
    elif not cfg.ground_truth:
        outside.append(
            "<b>No area of this country has been exhaustively mapped by hand to "
            "check these numbers against.</b> The detectors' measured accuracy is "
            "carried over from the countries where it was measured, and how well it "
            "transfers here has not itself been measured. That is a different kind of "
            "uncertainty from the range above, and no amount of arithmetic converts "
            "one into the other.")
    if roofclf_probability:
        outside.append(
            "<b>Every roof counts in proportion to its score, and the score is not only "
            "about panels.</b> In the calibration areas this came far closer to the mapped "
            "panel area than counting only the roofs above a cut-off, above all in sparse, "
            "rural ones, where the cut-off found about an eighth of the panels. But the "
            "score also responds to the kinds of roofs and neighbourhoods where panels are "
            "common, and summed over millions of village roofs even a small lean in it adds "
            "up. The calibration areas cannot yet rule that out.")
    outside.extend(cfg.caveats)

    ground_truth = cfg.ground_truth
    if not ground_truth and n_calib_boxes > 0:
        checked = ("All of them have" if n_calib_rule1 >= n_calib_boxes else
                   f"<b>{n_calib_rule1}</b> of them have")
        ground_truth = (
            "<p><b>The calibration areas: hand-picked to cover a mix of places, not a "
            f"random sample.</b> The <b>{n_calib_boxes}</b> calibration areas this page's "
            + ("small-rooftop figures" if has_quadrat_bootstrap else "accuracy checks")
            + " use are drawn on the map as diamonds, a few square kilometres each in which "
            "volunteers mapped every panel. A researcher chose them to span different kinds "
            "of places, from planned housing and dense urban blocks to industrial estates "
            "and bare land, rather than drawing them at random. " + checked + " been "
            "checked thoroughly enough to trust their \"no panel here\". Hand-picked areas, "
            "however many, cannot give a national margin of error; randomly drawn ones can, "
            "and where randomly drawn candidates exist the map shows them as hollow diamonds. "
            "More areas of either kind help: each one added so far has turned up a new way "
            "the method can go wrong.</p>")
    elif not ground_truth and n_unused:
        names = ", ".join(b["name"] for b in unused)
        ground_truth = (
            "<p><b>Nothing on this page rests on hand-mapped ground truth from this "
            f"country yet.</b> {n_word.get(n_unused, n_unused).capitalize()} "
            + ("area has" if n_unused == 1 else "areas have")
            + f" been mapped panel by panel ({names}): every panel in it drawn by hand, "
            "the ground truth that turns a detection into a capacity estimate by measuring "
            "how much of a flagged roof is actually covered in panels and how many real "
            "installations the detectors miss. Once a classifier is fitted to "
            + ("it" if n_unused == 1 else "them") + ", these figures will rest on "
            + ("it" if n_unused == 1 else "them")
            + f". <a href=\"{CONTRIBUTE_URL}\" target=\"_blank\" rel=\"noopener\">More "
            "such areas are the most useful thing anyone can contribute</a>.</p>")
    elif not ground_truth:
        ground_truth = (
            "<p><b>Nothing on this page rests on hand-mapped ground truth from this "
            "country.</b> Exhaustively mapped areas -- every panel in a few square "
            "kilometres, drawn by hand -- are what turns a detection into a capacity "
            "estimate: they measure how much of a flagged roof is actually covered in "
            "panels, and how many real installations the detectors miss entirely. "
            f"Until some exist here, read these figures accordingly. <a href=\"{CONTRIBUTE_URL}\" "
            "target=\"_blank\" rel=\"noopener\">Mapping one is the most useful thing "
            "anyone can contribute</a>.</p>")

    # Both counts were written into the prose as words ("three specific ... sources",
    # "two unrelated data sources") and were only ever right for the Pakistan build they
    # were written against -- the first is already wrong for a Pakistan run WITH the
    # out-of-domain extrapolation, which adds a fourth bullet.
    preview = ["what is inside the range", "what is not"]
    if n_calib_boxes > 0:
        preview.append("what calibration areas it rests on")
    if cfg.corroboration:
        preview.append("how it compares with other sources")
    return (
        "<p><b>Best estimate: "
        f"{total_best:,.0f} MWp, with a 90% range of "
        f"{lo:,.0f}&ndash;{hi:,.0f} MWp.</b> The range covers "
        f"{n_word.get(len(inside), len(inside))} "
        "measured sources of uncertainty, not everything that could move this number. "
        f"Below: {', '.join(preview[:-1])}, and {preview[-1]}.</p>"
        "<p><b>Inside the range:</b></p>"
        "<ul>" + "".join(f"<li>{b}</li>" for b in inside) + "</ul>"
        "<p><b>Outside the range, and not something more arithmetic can add back:</b></p>"
        "<ul>" + "".join(f"<li>{b}</li>" for b in outside) + "</ul>"
        "<p><b>Treat this as an early estimate from an active research pipeline, not a "
        "census.</b> What it offers is a reproducible way to estimate distributed solar "
        "from free satellite imagery and open-source models where official statistics "
        "are thin or missing. Expect the figures to move as the evidence behind them "
        "grows.</p>"
        + ground_truth + cfg.corroboration
    )


# --------------------------------------------------------------------------------------
# Combining hand-mapped OSM with a recall-corrected satellite total (fixed 2026-10-20)
# --------------------------------------------------------------------------------------
# Segmentation's `est_mwp_rc` is a Horvitz-Thompson total: every detection is divided by
# the measured recall of its size class, so it stands in for the installations the model
# MISSED as well as the one it found (`density._candidate_uncertainty`). That recall is
# measured as the share of OSM-mapped installations some candidate matches. Best used to
# add the OSM-mapped installations no candidate matched on top of that total -- which are
# exactly the misses the division already accounts for, so in expectation they were counted
# twice. Measured on the published atlases (Pakistan's ground-mount half, Germany's rooftop
# and ground-mount): 257-342 MWp in Pakistan and 3,624-4,596 MWp in Germany, after the
# per-cell floor; Germany's Best was then ~13.9 GW above its ~74.8 GW register. Only AOIs
# whose calibration table carries a recall correction are affected; the rest
# (`--recall-reference none`) add OSM to an uncorrected, detected-only figure, which is
# right as it stands.
#
# The consistent combination, per placement and size bin b, is
#     max(HT_b, D_b + U_b)
# HT the recall-corrected total, D the precision-weighted detected part, U the OSM-mapped
# installations counted from the map: OSM-mapped misses fill in the satellite's estimated
# misses instead of stacking on them, and win outright where they exceed the estimate. It
# is applied by shrinking each candidate's inflation (HT - D) by the stratum's absorbed
# share, so the known installations stay in their own cells and only the satellite's
# unlocated scale-up is moved. U is in OSM's conversion and the inflation in segmentation's,
# so where the two constants differ (Germany's size-dependent rooftop table) the absorbed
# MWp is an approximation of the same physical installations, not an identity.
#
# The OSM match uses the recall table's own `min_distance_m` (100 m) wherever a recall
# correction applies, not the atlas's 30 m: the table counts an installation with a
# detection within 100 m as FOUND, so the satellite total already holds it through that
# detection, and counting it again from the map was the second half of the same double
# count. `legacy_osm_addition` reproduces the pre-2026-10-20 figures exactly.


def table_has_recall(table: dict | None) -> bool:
    """Whether a calibration table carries a recall correction (est_mwp_rc != est_mwp_cal)."""
    return bool(table) and any(b.get("recall") is not None for b in table.get("bins", []))


def osm_match_distance_m(table: dict | None, legacy: bool = False) -> float:
    """How close a candidate must be for an OSM installation to count as detected."""
    from earthpv.postprocess import NEAR_BUILDING_M

    if legacy or not table_has_recall(table):
        return float(NEAR_BUILDING_M)
    return max(float(NEAR_BUILDING_M), float(table.get("min_distance_m") or NEAR_BUILDING_M))


def judged_of(cands: pd.DataFrame) -> np.ndarray | None:
    """`density.judged_of`: a frame's `p_real_judged` (a person's verdict on a lead below the
    cap, `lead_review`), or None."""
    from earthpv.density import judged_of as _judged_of

    return _judged_of(cands)


def judged_floor_kwp(cands: pd.DataFrame, kwp_mod: float, kwp_land: float) -> np.ndarray:
    """kWp per candidate that Best's per-cell floor adds to Verified: what a person judged
    solar. An admitted blob (`p_real_fixed`) counts whole at the land constant, as since
    2026-11-02; a lead below the cap judged solar (`p_real_judged` > 0, 2026-11-10) at its
    verdict's share of the outline (1 on the ground, 1/2.5 on a roof) and its own placement's
    constant. Everything else 0. `build_evidence_atlas` and `_size_distribution_data` both
    take the floor from here, so they cannot disagree."""
    area = cands["area_m2"].to_numpy(float)
    out = np.zeros(len(cands))
    if "p_real_fixed" in cands.columns:
        out = np.where(cands["p_real_fixed"].notna().to_numpy(), area * kwp_land, out)
    judged = judged_of(cands)
    if judged is not None:
        roof = (cands["placement"].astype(str).to_numpy() == "rooftop"
                if "placement" in cands.columns else np.zeros(len(cands), bool))
        share = np.nan_to_num(judged)
        out = np.where((share > 0) & (out == 0),
                       area * share * np.where(roof, kwp_mod, kwp_land), out)
    return out


def osm_absorbed_inflation(
    cand_area: np.ndarray, cand_placement: np.ndarray, cand_glint: np.ndarray | None,
    miss_area: np.ndarray, miss_rooftop: np.ndarray, miss_mwp: np.ndarray,
    table: dict, recall_floor: float, kwp_mod: float, kwp_land: float,
    cand_fixed: np.ndarray | None = None,
    cand_confidence: np.ndarray | None = None,
    cand_judged: np.ndarray | None = None,
) -> tuple[np.ndarray, np.ndarray, list[dict]]:
    """Share of each candidate's recall inflation that OSM-mapped misses already account for.

    Candidates and misses must be the ones whose satellite figure Best actually uses (a
    stratum replaced by roofclf pairs its OSM with roofclf, not with segmentation). Returns
    `(retain, inflation_mwp, rows)`: a candidate's corrected MWp is
    `detected + inflation * retain`; `rows` is the per placement x size-bin audit.
    `cand_judged` is `p_real_judged` (a person's verdict on a lead below the cap).
    """
    from earthpv import capacity_calibration as cc

    cand_area = np.asarray(cand_area, float)
    roof = np.asarray(cand_placement).astype(str) == "rooftop"
    p = cc.candidate_p_real(cand_area, table, glint_consistent=cand_glint, placement=cand_placement,
                            fixed=cand_fixed, confidence=cand_confidence, judged=cand_judged)
    r = np.maximum(cc.candidate_recall(cand_area, table, floor=recall_floor,
                                       placement=cand_placement, fixed=cand_fixed,
                                       confidence=cand_confidence), recall_floor)
    k = np.where(roof, kwp_mod, kwp_land) / 1000.0
    inflation = cand_area * p * k * (1.0 / r - 1.0)
    cb = cc.bin_index(cand_area)
    mb = cc.bin_index(np.asarray(miss_area, float))
    miss_rooftop = np.asarray(miss_rooftop, bool)
    miss_mwp = np.asarray(miss_mwp, float)
    retain = np.ones(len(cand_area))
    rows = []
    for g_roof, name in ((True, "rooftop"), (False, "ground")):
        for b in range(len(cc.BIN_EDGES_M2) + 1):
            sel = (roof == g_roof) & (cb == b)
            infl = float(inflation[sel].sum())
            misses = float(miss_mwp[(miss_rooftop == g_roof) & (mb == b)].sum())
            absorbed = min(misses, max(infl, 0.0))
            if infl > 0:
                retain[sel] = 1.0 - absorbed / infl
            rows.append({"placement": name, "bin": b, "inflation_mwp": round(infl, 3),
                         "osm_misses_mwp": round(misses, 3), "absorbed_mwp": round(absorbed, 3)})
    return retain, inflation, rows


def atlas_name(country: str) -> str:
    """A country map's name, its heading and browser tab: "Spain's PV Atlas", and
    "Netherlands' PV Atlas" for a name ending in s (owner, 2026-11-11)."""
    return f"{country}'{'' if country.endswith('s') else 's'} PV Atlas"


def build_evidence_atlas(
    aoi: str, density_dir: Path,
    osm_solar_path: Path, candidates_path: Path,
    central_buildings_path: Path | None = None,
    out: Path | None = None, zoom_out_frac: float = 0.0, labels_dir: Path = Path("data/labels"),
    ge400_roof_buildings_path: Path | None = None,
    pose_summary_csv: Path | None = None,
    pose_history_note: str = "", pose_data_note: str = "",
    imagery_date_range: str | None = None,
    downloads: list[dict] | None = None,
    data_release_url: str | None = None,
    include_offgrid_osm: bool = False,
    validation_score: str | None = None,
    legacy_osm_addition: bool = False,
    ground_cells_path: Path | None = None,
    fetch_imagery_dates: bool = True,
    fetch_irradiance: bool = True,
    partition=None,
    cells_only: bool = False,
    draws_seed: int | None = None,
) -> Path | dict:
    """Two-tier evidence atlas -- promoted 2026-08-01 to the project's default capacity
    atlas, superseding the sub-400 m2 bracket atlas's Low/Central/High/All-PV framing
    (removed 2026-11-13). A third tier, Ceiling
    (roofclf flagged nationwide at a flat 0.5 precision weight, restricted only to
    buildings with no existing large detection nearby, plus every large installation
    already known), was removed 2026-08-06 at the owner's request: a lower deployment
    threshold from a later roofclf refit roughly doubled it (37,173 -> 79,221 MWp small-PV
    component) with no accompanying validation, so it had stopped being a meaningful
    bound and the owner judged it not worth carrying forward. Each remaining tier is a
    different STANDARD OF PROOF, not a different point estimate on the same scale:

    - **Verified**: every PV installation hand-mapped in OpenStreetMap (`osm_solar_path`,
      any placement, converted at the module constant for rooftop and the land constant
      for everything else). No model detection enters this tier. (Until 2026-11-13 it
      also took sub-400 m2 buildings where roofclf and SPPI agreed; owner, removed.)
    - **Best**: the hand-mapped population minus what the model already found -- so the
      two don't double count, `candidates_path`'s `osm_matched_id` marks the overlap --
      plus the model's own recall-corrected >= 400 m2 detections (`grid.est_mwp_rc`,
      every placement), plus the roofclf-alone density estimate
      (`central_buildings_path`). This project's own pick, the highest figure it
      defends.

    **`ge400_roof_buildings_path` (added 2026-08-07): roofclf replaces segmentation's own
    rooftop estimate for >= 400 m2 buildings, inside the density-matched domain only.**
    Measured on the same buildings (13 quadrats, LOQO): roofclf AUC 0.896 vs
    segmentation's own raster AUC 0.726-0.775 (`seg_mean`/`seg_mean_main`, both the
    undocumented `pk16085` checkpoint and the actual production `v3_combined_india` one),
    and at matched ~54% precision, recall 94.2% (roofclf) vs 19-25% (segmentation) --
    segmentation is a known weak instrument for small PV, including small PV *on large
    buildings*, which is exactly the >= 400 m2 rooftop population this replaces.
    `roofclf_ge400_capacity.domain_restricted_ge400_roof_capacity` produces this path's
    buildings (`est_kwp_ge400_roof` per building); `grid.est_mwp_rc_roof` (segmentation)
    stays authoritative outside the ~92-cell domain, where roofclf has no calibration
    evidence. Ground-mount (`grid.est_mwp_rc_ground`) is untouched either way -- roofclf
    has no footprint to score there. Optional: omitting it falls back to the pre-2026-08-07
    behavior (segmentation's own `est_mwp_rc`, roof+ground combined, unchanged) for AOIs
    with no roofclf national scoring yet.

    **SPPI left the atlas 2026-11-13 (owner).** The roofclf-AND-SPPI floor that Verified
    carried (Pakistan's 3,500.7 MWp) and its never-published out-of-domain extrapolation
    (`--sub400-outdomain-cells`) are no longer inputs; `sub400-capacity` still writes them.

    Ported from `scripts/build_pakistan_pv_evidence_overview.py` (see that file's git
    history for the full derivation and the 2026-08-01 redefinition of Ceiling) with two
    correctness fixes:

    - The building-level parquets are now aggregated to cells via
      `_join_buildings_to_grid_cells` -- a spatial join against THIS run's own grid
      polygons -- rather than a plain string `cell`-id match. The id-matching join the
      standalone script used silently drops any building whose id came from a manifest
      that numbered cells differently than this run's grid (the same failure mode
      `build_combined_atlas`'s docstring measured directly: a naive id join lost cells a
      spatial join does not). Buildings that fall outside every cell of this run's grid
      are excluded from the map and totals with a warning, the same as every other atlas
      builder here -- not reconstructed from a guessed cell origin, which
      `_join_buildings_to_grid_cells`'s own docstring explains is unsafe.
    - **OSM-matched dedup is now geometric, not an id lookup (2026-08-06 fix).**
      `postprocess.replace_with_osm_geometry` assigns `osm_matched_id` as a one-to-one
      nearest match: one candidate polygon can only ever carry a single OSM id, even
      when it overlaps many mapped installations (a common shape in dense residential
      quadrats). Using that id set to mark OSM features as "found by the model" left
      2,007 ids covering only 1,674 of 16,085 OSM installations, so `osm_mwp_unmatched`
      counted the model's own detections as if they were still missing -- measured
      2026-08-06 at ~1,900 MWp of double-counting. Replaced with
      `~export.new_lead_mask(osm, cand, min_distance_m=NEAR_BUILDING_M)`, the same
      proximity test the rest of the pipeline uses for "is this a genuinely new lead."
    - **`mwp_best` is now floored at `mwp_verified` per cell (2026-08-06 fix).** Best
      subtracts a cell's matched OSM value and substitutes the model's own recall- and
      density-based estimate, which can be smaller than the mapped value it replaced --
      e.g. Quaid-e-Azam Solar Park scored Verified 866 MWp against Best 243 MWp before
      this fix, since `est_mwp_rc` for that cell was ~0. Best is defined as "the highest
      defensible figure," so it can never legitimately read below Verified in the same
      cell; `np.maximum(mwp_best, mwp_verified)` enforces that ordering after both are
      computed, and `n_cells_best_floored` records how often it had to. Since 2026-11-02
      the floor also holds every park a person judged solar in that cell, which lies apart
      from the mapped features and so adds to them.

    **Two more sections, both optional and both re-using data this call already has
    (added 2026-08-13):**

    - **A "Capacity per size bin, rooftop vs ground-mount" chart**, the same one
      `build_size_distribution_atlas` publishes as its own page, embedded natively
      (same SVG/CSS, no iframe) since it already shares this template's colour tokens.
      Computed via `_size_distribution_data` with the exact same six inputs this
      function itself takes, so the two numbers are the same calculation, not two
      independent ones re-verified against each other -- unlike the standalone page,
      which is built from a separate CLI invocation and can drift by the residual
      `docs/results/capacity-by-size.md` documents (candidates that fall just outside
      every grid cell's polygon). Rendered on every page since 2026-10-30 (before, only
      with `ge400_roof_buildings_path`): where a detector below 400 m2 is missing, the
      template marks those bins "not measured" from `totals.small_rooftop_status` /
      `small_ground_status`, so a short bar there never reads as a measured small market.
    - **The panel-pose survey** (`pose.py`, glint-derived tilt/azimuth), embedded
      NATIVELY (2026-08-13, superseding an earlier iframe version -- an iframe forced a
      second internal scrollbar on a sub-page, which read as a worse experience than
      the extra CSS-scoping work needed to inline it properly). It keeps its own serif
      "voice", distinct from this page's night-lights palette, exactly as the
      standalone page does -- but every one of its CSS custom properties and classes is
      declared under the `.pose-native` container (`--pose-*`, `.pose-*`) rather than on
      `:root`/bare tag selectors, so nothing it defines leaks onto the rest of this
      page (its original standalone-page CSS styled bare `body`/`h1`/`header`/`footer`/
      `svg text`, which would otherwise repaint this atlas's own map and KPI strip).
      `pose_summary_csv` is the same glint-validation summary CSV
      `build_pose_survey_page` takes; `pose.compute_pose_survey_data` (shared with that
      function) computes chart data and every stat once. Omit it and no pose section is
      written at all. Each fitted point carries its OSM id, coordinates, OSM name where
      `glint_pose_survey.py osm-tags` cached one, and the province it falls in, so the
      tooltip and the CSV download say which installation a pose belongs to (2026-10-26).

    **`imagery_date_range` (added 2026-08-14): a free-text label for the Sentinel-2
    scene window the composites were built from** (e.g. "Oct 2025 - Jun 2026"), shown
    in the page footer next to a `generated_at` timestamp (always stamped, this
    function's own run date) -- so a reader can tell how stale the underlying imagery
    and the atlas build itself are without having to ask. There is no single
    pipeline-tracked source for this yet: composites for one AOI can mix cells built by
    `earthpv compose` (whatever `--window` that run used, `imagery.annual_composite`'s
    own default otherwise) with cells reused from a `source_region` cache built by a
    different project on its own schedule, so this is passed in by the caller rather
    than derived here. Omit it and the footer shows the generation date alone.

    **`downloads` / `data_release_url` (added 2026-08-14): a Downloads section linking to a
    point-in-time data release** (parquets, calibration boundaries, the pose survey, raw
    detections, model checkpoint) hosted as GitHub Release assets, since `data/` itself is
    gitignored and several of these files are well over what git handles comfortably.
    `downloads` is a list of `{"file", "label", "note", "size_bytes"}` dicts (see
    `configs/pakistan_atlas_downloads.json` for the Pakistan manifest); `data_release_url` is
    the release's asset base URL (`.../releases/download/<tag>`), joined with each `file` to
    build the actual link. Omit either and no Downloads section is written -- this is a frozen
    snapshot the atlas does not regenerate on its own, so an AOI with no release yet should not
    show a section pointing at nothing.

    **OSM and a recall-corrected satellite total are combined, not added (2026-10-20).**
    See the comment block above `table_has_recall`: per placement and size bin, Best takes
    `max(satellite total, satellite-detected + OSM-mapped misses)`, and an OSM installation
    counts as detected at the recall table's own matching distance. Inside the >= 400 m2
    roofclf domain every OSM-mapped rooftop installation is counted from the map: the
    segmentation figure that would have "matched" it is not used there, and roofclf is
    deduped against OSM, so a mapped array segmentation also found was counted nowhere
    (Pakistan: 687 installations, 466 MWp, of which the per-cell floor restored 36).
    `legacy_osm_addition=True` reproduces the earlier figures exactly.

    **Farm ground PV, `ground_cells_path` (2026-10-24).** `groundclf-capacity`'s
    `ground_cells.parquet`: arrays beside fields that neither roofclf (no roof) nor
    segmentation (below its floor) sees, already deduplicated against OSM, segmentation
    and roofclf's priced buildings. Only cells inside the detector's own calibration domain
    enter Best, as `small_ground`, a component of its own beside roofclf's rooftop
    `small_central`; its interval is `GROUND_JUDGEMENT_CI90` until the country has
    `GROUND_MIN_AREAS` mapped farm areas. `totals.small_ground_status` is written on every
    page, `measured: false` without this path, so each atlas states whether the field was
    measured rather than showing a zero.
    """
    density_dir = Path(density_dir)
    out = Path(out) if out else density_dir / f"{aoi}_pv_evidence_atlas.html"
    grid = gpd.read_parquet(density_dir / "grid.geoparquet")
    meta = json.loads((density_dir / "meta.json").read_text())
    if "est_mwp_rc" not in grid.columns:
        raise ValueError(
            f"{density_dir}/grid.geoparquet has no est_mwp_rc column -- run "
            "`earthpv calibrate-candidates` before `density` so recall-correction "
            "exists; the evidence atlas needs the large-PV instrument for the Best "
            "tier."
        )
    from earthpv import capacity_calibration as cc
    from earthpv.config import Settings

    _cfg = atlas_config.load(aoi)
    # `publish_cells_only` (owner, 2026-12-17, Ukraine): the page publishes the 0.1 degree
    # cell capacity and nothing finer -- no leads, outlines or installation locations, no
    # calibration areas, Propose control, pose survey, data release, live OSM overlay or
    # Overpass query. Every fine-data surface below is gated on this flag.
    _cells_only_pub = _cfg.publish_cells_only
    title = _cfg.title
    division = (Settings.load().aois.get(aoi) or {}).get("division") or {}
    if division.get("subtype") == "region" and division.get("name"):
        # OSM's `ISO3166-1` tag is country-only; a province/state-level AOI (e.g.
        # Punjab, Gujarat) has to be matched by boundary name instead, at
        # admin_level=4 (the level used for provinces/states/Länder in every
        # country this project currently targets).
        overpass_area_tags = (
            '["boundary"="administrative"]\n'
            '  ["admin_level"="4"]\n'
            f'  ["name"="{division["name"]}"]'
        )
    else:
        overpass_area_tags = (
            '["boundary"="administrative"]\n'
            '  ["admin_level"="2"]\n'
            f'  ["ISO3166-1"="{division.get("country", "")}"]'
        )
    if _cells_only_pub:
        # No live-OSM Overpass query anywhere on a cells-only page (owner, 2026-12-17).
        overpass_area_tags = ""
    kwp_mod = meta.get("kwp_per_m2_module", cc.DEFAULT_KWP_PER_M2_MODULE)
    kwp_land = meta.get("kwp_per_m2_land", cc.DEFAULT_KWP_PER_M2_LAND)

    # --- hand-mapped OSM PV, per cell, split by whether the model already found it.
    #     Geometric proximity, not `osm_matched_id`: that id is assigned one-to-one by
    #     `postprocess.replace_with_osm_geometry`, so one candidate blob overlapping many
    #     mapped installations only ever "claims" one of them -- see this function's
    #     docstring for the ~1,900 MWp of double-counting that undercounted matches.
    from earthpv.density import (
        capacity_relevant_candidates,
        load_osm_screen,
        load_oversize_admission,
    )
    from earthpv.export import new_lead_mask
    from earthpv.labels import dissolve_overlapping

    osm = gpd.read_parquet(osm_solar_path)
    # Two OSM features (a `plant` perimeter and a nested `generator` way, or two
    # overlapping mapping passes) can describe one real installation -- summing their
    # individual areas double-counts it (measured 2026-08-10: ground-mount OSM area
    # shrinks 24.4% once dissolved; see labels.dissolve_overlapping's docstring).
    osm = dissolve_overlapping(osm, group_col="placement")
    osm = _apply_screen_credit(osm)
    # Solar thermal power plants join the hand-mapped population at their electric rating
    # (2026-11-07, `_append_csp`); a country without a CSP table gets `checked: False`.
    osm, csp_status = _append_csp(osm, aoi, labels_dir)
    if partition is not None:
        osm = _within_partition(osm, partition, "OSM installations")
    cand = gpd.read_parquet(candidates_path)
    # The table `density` priced the candidates with (recorded in its meta.json), so the
    # recall the satellite total was divided by is the one OSM is reconciled against.
    _table_path = Path(meta.get("calibration") or cc.default_table_path(aoi))
    seg_table = cc.load_table(_table_path) if _table_path.exists() else None
    # Match against the SAME population that actually earns capacity, not the raw
    # candidate file: an OSM installation matched only by a candidate this run
    # excludes from capacity (a non-exempt oversize blob) is not "already found by
    # the model" in any sense `mwp_large` reflects -- counting it as matched would
    # double-subtract it from `osm_mwp_unmatched` for nothing (measured 2026-08-10 at
    # 1,704 MWp nationally, see capacity_relevant_candidates's docstring).
    cand, _ = capacity_relevant_candidates(
        cand, osm_screen=load_osm_screen(aoi),
        oversize_admission=load_oversize_admission(aoi, cand, seg_table))
    if partition is not None:
        # After admission, which matches review verdicts by candidate index and area.
        cand = _within_partition(cand, partition, "candidates")
    match_m = osm_match_distance_m(seg_table, legacy_osm_addition)
    osm = osm.copy()
    osm["matched"] = ~new_lead_mask(osm, cand, min_distance_m=match_m)
    # No PV detection stands in for a solar thermal plant: it is always counted from the map.
    osm.loc[osm["csp"].to_numpy(bool), "matched"] = False
    # Rooftop conversion is size-dependent where it has been measured against a register
    # (Germany only so far): a 30 m2 OSM feature is an array and converts near full module
    # coverage, a 5,000 m2 one is a roof or site outline and converts at about a quarter of
    # that. Every other AOI gets the flat `kwp_mod` back, so no published figure moves.
    rooftop_k = cc.osm_rooftop_kwp_per_m2(osm["area_m2"].to_numpy(), aoi)
    if not np.allclose(rooftop_k, kwp_mod):
        log.info(
            "Evidence atlas: size-dependent OSM rooftop conversion for %r -- %.4f to %.4f "
            "kWp/m2 across the population, against the flat %.3f",
            aoi, float(rooftop_k.min()), float(rooftop_k.max()), kwp_mod,
        )
    # A ground polygon is a site (land constant) unless the country names its mapper as one
    # who traces around the panels (`panel_traced`, from `osm_panel_tracers`): module area.
    osm["traced_ground"] = _osm_traced_ground(osm)
    osm["kwp"] = np.where(
        osm["placement"] == "rooftop", osm["area_m2"] * rooftop_k,
        osm["area_m2"] * np.where(osm["traced_ground"], kwp_mod, kwp_land),
    )
    osm["kwp"] = _csp_kwp(osm, osm["kwp"].to_numpy(float))
    if include_offgrid_osm:
        grid, n_added = _extend_grid_with_offgrid_osm(grid, osm)
        if n_added:
            log.info(
                "Evidence atlas: added %d OSM-only cells (no imagery, no inference) so "
                "hand-mapped installations outside the density grid are kept rather than "
                "dropped -- grid is now %d cells",
                n_added, len(grid),
            )
    else:
        grid = grid.copy()
        grid["model_covered"] = True
    pts = osm.copy()
    pts["geometry"] = pts.geometry.representative_point()
    joined_osm = gpd.sjoin(pts, grid[["cell", "geometry"]], predicate="within", how="left")
    n_unmatched_osm = int(joined_osm["cell"].isna().sum())
    if n_unmatched_osm:
        log.warning(
            "Evidence atlas: %d of %d OSM-mapped installations fall outside every cell "
            "of this %d-cell grid -- excluded from the map/totals below.%s",
            n_unmatched_osm, len(joined_osm), len(grid),
            "" if include_offgrid_osm else
            " Pass include_offgrid_osm/--include-offgrid-osm to keep them.",
        )
    in_grid_osm = joined_osm.dropna(subset=["cell"]).copy()
    # roofclf's >= 400 m2 rooftop replacement domain (see below), needed here because it
    # decides which OSM rooftop installations are counted from the map.
    by_ge400_roof = (
        _join_buildings_to_grid_cells(
            gpd.read_parquet(ge400_roof_buildings_path), "est_kwp_ge400_roof", grid
        ) / 1000.0
        if ge400_roof_buildings_path is not None else None
    )
    ge400_domain_cells: set[str] = set(by_ge400_roof.index) if by_ge400_roof is not None else set()
    # Counted from the map = enters Best as OSM. An installation a candidate matched enters
    # through the satellite figure instead -- except a rooftop one inside roofclf's domain,
    # where the satellite rooftop figure is discarded and roofclf skips OSM-mapped buildings.
    in_grid_osm["counted"] = ~in_grid_osm["matched"]
    if ge400_domain_cells and not legacy_osm_addition:
        in_grid_osm["counted"] |= (
            (in_grid_osm["placement"] == "rooftop") & in_grid_osm["cell"].isin(ge400_domain_cells)
        )
    # PV installations only: the solar thermal plants are no PV training data.
    _pv_osm = in_grid_osm[~in_grid_osm["csp"].astype(bool)]
    n_osm_ge400 = int((_pv_osm["area_m2"] >= 400.0).sum())
    n_osm_lt400 = int((_pv_osm["area_m2"] < 400.0).sum())
    # Capacity of the same two classes, solar thermal plants included as in `osm_mwp`. The
    # globe's hover card shows these (scripts/atlas_osm_by_size.py for older pages).
    _osm_lt400 = in_grid_osm["area_m2"] < 400.0
    osm_mwp_lt400 = float(in_grid_osm.loc[_osm_lt400, "kwp"].sum()) / 1000
    osm_mwp_ge400 = float(in_grid_osm.loc[~_osm_lt400, "kwp"].sum()) / 1000
    osm_by_cell = in_grid_osm.groupby("cell").apply(
        lambda d: pd.Series({
            "osm_mwp": d["kwp"].sum() / 1000,
            "osm_mwp_unmatched": d.loc[d["counted"], "kwp"].sum() / 1000,
            "osm_n": float(len(d)),
        }),
        include_groups=False,
    )
    # Same population, split by which kWp/m2 constant converted it, for the uncertainty
    # composition below: rooftop is module area, everything else is site area, and the two
    # constants have their own (very different) priors. Derived from `in_grid_osm` rather
    # than `osm` so these parts sum to the cell-aggregated totals exactly, excluding the
    # features that fell outside the grid.
    _osm_roof_m = in_grid_osm["placement"] == "rooftop"
    # Solar thermal plants are rated, not converted from area: their own parts, apart from
    # ground-mount PV and its land-constant prior. `_area` is the share priced from site area
    # (no usable tag), the only part with an error of its own.
    _csp_m = in_grid_osm["csp"].astype(bool)
    _csp_area_m = _csp_m & (in_grid_osm["csp_mw_source"].fillna("tag") != "tag")
    osm_parts = {
        "osm_roof": float(in_grid_osm.loc[_osm_roof_m, "kwp"].sum()) / 1000,
        "osm_ground": float(in_grid_osm.loc[~_osm_roof_m & ~_csp_m, "kwp"].sum()) / 1000,
        "osm_unmatched_roof": float(
            in_grid_osm.loc[_osm_roof_m & in_grid_osm["counted"], "kwp"].sum()
        ) / 1000,
        "osm_unmatched_ground": float(
            in_grid_osm.loc[~_osm_roof_m & ~_csp_m & in_grid_osm["counted"], "kwp"].sum()
        ) / 1000,
        "osm_csp": float(in_grid_osm.loc[_csp_m, "kwp"].sum()) / 1000,
        "osm_unmatched_csp": float(in_grid_osm.loc[_csp_m & in_grid_osm["counted"], "kwp"].sum()) / 1000,
        "osm_csp_area": float(in_grid_osm.loc[_csp_area_m, "kwp"].sum()) / 1000,
        "osm_unmatched_csp_area": float(
            in_grid_osm.loc[_csp_area_m & in_grid_osm["counted"], "kwp"].sum()) / 1000,
        # The module-priced share of the ground parts (panel-traced polygons), which takes
        # the module draw rather than the land one.
        "osm_ground_traced": float(in_grid_osm.loc[in_grid_osm["traced_ground"], "kwp"].sum()) / 1000,
        "osm_unmatched_ground_traced": float(
            in_grid_osm.loc[in_grid_osm["traced_ground"] & in_grid_osm["counted"], "kwp"].sum()
        ) / 1000,
    }

    # Absent = a country with no `roofclf` half: the atlas is then segmentation-only, Best
    # the hand-mapped OSM plus the >= 400 m2 detections. `_evidence_uncertainty`'s `cov`
    # loop skips the bootstrap for any component contributing 0 MWp.
    by_central = (
        _join_buildings_to_grid_cells(
            gpd.read_parquet(central_buildings_path), "est_kwp_sub400", grid
        ) / 1000.0
        if central_buildings_path is not None
        else pd.Series(dtype=float)
    )

    # Farm ground PV (see docstring): in-domain cells only, by the cell names both this grid
    # and `groundclf-score-national` take from the AOI's own grid origin.
    by_ground = pd.Series(dtype=float)
    ground_status: dict = {"measured": False}
    ground_unc = None
    if ground_cells_path is not None:
        gcells = pd.read_parquet(ground_cells_path)
        gsum_path = Path(ground_cells_path).parent / "summary.json"
        gsum = json.loads(gsum_path.read_text()) if gsum_path.exists() else {}
        gin = gcells[gcells["in_domain"].astype(bool)]
        by_ground = gin.groupby("cell")["est_mwp"].sum()
        lost = sorted(set(by_ground.index) - set(grid["cell"].astype(str)))
        if lost:
            log.warning("Evidence atlas: %d farm ground-PV cells (%.1f MWp) are not in this grid "
                        "and are dropped: %s", len(lost), float(by_ground[lost].sum()), lost[:5])
        ground_unc = {"ratio": gsum.get("ratio_true_per_detected_m2"),
                      "boots": gsum.get("ratio_bootstrap") or [],
                      "n_areas": int(gsum.get("n_calibration_areas") or 0),
                      "interval": gsum.get("interval")}
        ground_status = {
            "measured": True,
            "estimand": gsum.get("estimand"),
            "n_calibration_areas": ground_unc["n_areas"],
            "n_domain_cells": int(len(by_ground)),
            "n_cells_with_blobs": int(gsum.get("cells_with_blobs") or len(gcells)),
            "domain": gsum.get("domain"),
            "all_cells_extrapolated_mwp": gsum.get("est_mwp_all_cells_extrapolated"),
            "fingerprint": gsum.get("fingerprint"),
        }

    grid = grid.copy()
    grid["osm_mwp"] = grid["cell"].map(osm_by_cell.get("osm_mwp", pd.Series(dtype=float))).fillna(0.0)
    grid["osm_mwp_unmatched"] = grid["cell"].map(
        osm_by_cell.get("osm_mwp_unmatched", pd.Series(dtype=float))
    ).fillna(0.0)
    grid["osm_n"] = grid["cell"].map(osm_by_cell.get("osm_n", pd.Series(dtype=float))).fillna(0.0)
    grid["small_central"] = grid["cell"].map(by_central).fillna(0.0)
    grid["small_ground"] = grid["cell"].map(by_ground).fillna(0.0)
    # Solar thermal power plants, already inside `osm_mwp`/`osm_mwp_unmatched`: carried apart
    # for the map layer, the hover and the tile.
    grid["csp_mwp"] = grid["cell"].map(
        in_grid_osm[in_grid_osm["csp"].astype(bool)].groupby("cell")["kwp"].sum() / 1000.0
    ).fillna(0.0)
    grid["in_domain"] = grid["cell"].isin(by_central.index)
    n_domain_cells = int(grid["in_domain"].sum())

    # roofclf replaces segmentation's rooftop estimate inside the density-matched domain
    # (see docstring); outside it, segmentation's own est_mwp_rc_roof is the only
    # evidence-backed number, so it stays. Falls back to the pre-2026-08-07 combined
    # est_mwp_rc when no ge400 rooftop path is given (e.g. an AOI with no roofclf yet).
    if by_ge400_roof is not None:
        grid["mwp_large_roof"] = np.where(
            grid["cell"].isin(ge400_domain_cells),
            grid["cell"].map(by_ge400_roof).fillna(0.0),
            grid["est_mwp_rc_roof"],
        )
        grid["in_domain"] = grid["in_domain"] | grid["cell"].isin(ge400_domain_cells)
        n_domain_cells = int(grid["in_domain"].sum())
    else:
        grid["mwp_large_roof"] = grid["est_mwp_rc_roof"]

    # OSM-mapped misses absorbed into the satellite's own estimate of its misses (see the
    # comment above `table_has_recall`). Only where that estimate exists, and only for the
    # satellite figures Best uses: ground-mount everywhere, rooftop outside roofclf's domain.
    grid["seg_ground_mwp"] = grid["est_mwp_rc_ground"]
    absorption_rows: list[dict] = []
    absorbed = {"rooftop": 0.0, "ground": 0.0}
    if not legacy_osm_addition and table_has_recall(seg_table):
        roof_cells = set(grid["cell"]) - ge400_domain_cells
        cp = cand.copy()
        cp["geometry"] = cp.geometry.representative_point()
        cp = gpd.sjoin(cp, grid[["cell", "geometry"]], predicate="within", how="inner")
        c_place = cp["placement"].astype(str).to_numpy()
        used = (c_place != "rooftop") | cp["cell"].isin(roof_cells).to_numpy()
        cp, c_place = cp[used], c_place[used]
        miss = in_grid_osm[in_grid_osm["counted"] & ~in_grid_osm["csp"].astype(bool) & (
            (in_grid_osm["placement"] != "rooftop") | in_grid_osm["cell"].isin(roof_cells))]
        retain, inflation, absorption_rows = osm_absorbed_inflation(
            cp["area_m2"].to_numpy(float), c_place,
            cp["glint_consistent"].to_numpy() if "glint_consistent" in cp.columns else None,
            miss["area_m2"].to_numpy(float), (miss["placement"] == "rooftop").to_numpy(),
            miss["kwp"].to_numpy(float) / 1000.0, seg_table,
            float(meta.get("recall_floor", cc.DEFAULT_RECALL_FLOOR)), kwp_mod, kwp_land,
            cand_fixed=cp["p_real_fixed"].to_numpy(float) if "p_real_fixed" in cp.columns else None,
            cand_confidence=cp["confidence"].to_numpy(float) if "confidence" in cp.columns else None,
            cand_judged=judged_of(cp),
        )
        cut = pd.DataFrame({"cell": cp["cell"].to_numpy(), "roof": c_place == "rooftop",
                            "mwp": inflation * (1.0 - retain)})
        for name, is_roof, col, cal_col in (
            ("rooftop", True, "mwp_large_roof", "est_mwp_cal_total_roofcand"),
            ("ground", False, "seg_ground_mwp", "est_mwp_cal_total_ground"),
        ):
            by_cell = grid["cell"].map(cut[cut.roof == is_roof].groupby("cell")["mwp"].sum()).fillna(0.0)
            if cal_col in grid.columns:
                # Never below the cell's own precision-weighted detected figure: the
                # candidate-to-cell join here and density's can disagree at a cell edge.
                rc_col = "est_mwp_rc_roof" if is_roof else "est_mwp_rc_ground"
                by_cell = np.minimum(by_cell, (grid[rc_col] - grid[cal_col]).clip(lower=0.0))
            grid[col] = grid[col] - by_cell
            absorbed[name] = float(by_cell.sum())
        log.info(
            "Evidence atlas: OSM-mapped misses absorbed into the recall-corrected satellite "
            "total (match %.0f m): rooftop %.1f MWp, ground-mount %.1f MWp",
            match_m, absorbed["rooftop"], absorbed["ground"],
        )
    grid["mwp_large"] = grid["mwp_large_roof"] + grid["seg_ground_mwp"]

    grid["mwp_verified"] = grid["osm_mwp"]
    grid["mwp_best"] = (
        grid["osm_mwp_unmatched"] + grid["mwp_large"] + grid["small_central"] + grid["small_ground"]
    )
    # Best is "the highest defensible figure" -- it must never read below Verified in the
    # same cell. It can, before this floor: Best drops a cell's matched-OSM value in favor
    # of the model's own est_mwp_rc/small_central, which is sometimes smaller (e.g.
    # Quaid-e-Azam Solar Park: Verified 866 MWp vs Best 243 MWp pre-fix, since est_mwp_rc
    # there was ~0). See this function's docstring, 2026-08-06 fix.
    # A park a person judged solar (a blob with a `pv` verdict) is as real as a mapped one and
    # lies apart from every mapped feature, so the floor is the mapped figure PLUS it. Floored
    # at Verified alone, a cell the model underrates swallowed it (owner, 2026-11-02; India:
    # 2,274 of 19,609 MWp). No review, no change. A lead below the cap judged solar
    # (`lead_review`, 2026-11-10) is as real, so it joins the floor too, at its own placement's
    # constant (it may be a roof); `judged_floor_kwp` is shared with `_size_distribution_data`.
    judged_mwp = 0.0
    jk = judged_floor_kwp(cand, kwp_mod, kwp_land)
    if (jk > 0).any():
        judged = cand[jk > 0]
        jp = gpd.GeoDataFrame(
            {"mwp": jk[jk > 0] / 1000.0},
            geometry=judged.geometry.representative_point().to_numpy(), crs=cand.crs)
        jp = gpd.sjoin(jp, grid[["cell", "geometry"]], predicate="within", how="inner")
        judged_mwp = grid["cell"].map(jp.groupby("cell")["mwp"].sum()).fillna(0.0)
    best_floor = grid["mwp_verified"] + judged_mwp
    n_cells_best_floored = int((grid["mwp_best"] < best_floor).sum())
    if n_cells_best_floored:
        log.info(
            "Evidence atlas: flooring mwp_best at mwp_verified plus judged parks in %d/%d "
            "cells (model estimate below the mapped value it was meant to supersede)",
            n_cells_best_floored, len(grid),
        )
    # Carried per cell so the map's hover can account for Best in full. The two
    # size-domain rows it used to show (`mwp_large`, `small_central`)
    # are only the MODEL's share: Best also folds in hand-mapped OSM the model never
    # found, plus this floor lift. The national KPI tiles gained a third tile for exactly
    # this on 2026-08-14 (now "Added from OpenStreetMap", 2026-11-02); the per-cell hover
    # did not, so it under-summed. Measured on the published German atlas 2026-09-13:
    # 3,043 of 4,656 cells did not add up, by 10,847 MWp = 12.4% of Best nationally.
    grid["best_floor_lift"] = np.maximum(best_floor - grid["mwp_best"], 0.0)
    grid["mwp_best"] = np.maximum(grid["mwp_best"], best_floor)

    cells = [
        [round(float(r.lon0), 3), round(float(r.lat0), 3),
         round(float(r.mwp_verified), 3), round(float(r.mwp_best), 3),
         round(float(r.osm_mwp), 3), int(r.osm_n), round(float(r.small_central), 3),
         round(float(r.mwp_large), 3), int(r.in_domain), int(r.n_pv_buildings),
         round(float(r.osm_mwp_unmatched), 3), round(float(r.best_floor_lift), 3),
         int(bool(r.model_covered)), round(float(r.small_ground), 3), round(float(r.csp_mwp), 3)]
        for r in grid.itertuples()
    ]
    cell_cols = CELL_COLS_EVIDENCE
    # The rooftop potential map layer, wherever `earthpv roof-potential` has run. Not installed
    # PV: nothing below adds it to any total, and a page without it offers no such layer.
    potential_totals = None
    potential_path = density_dir.parent / potential_mod.POTENTIAL_CELLS_RELPATH
    if potential_path.exists():
        pot = potential_mod.load_potential(potential_path, grid["cell"], aoi, kwp_mod)
        potential_totals = potential_mod.potential_totals(pot)
        cells = [
            [*row, round(float(g), 2), round(float(m), 2)]
            for row, g, m in zip(cells, pot["gwh"].sum(axis=1), pot["mwp"].sum(axis=1))
        ]
        cell_cols = [*cell_cols, *potential_mod.POTENTIAL_CELL_COLS]
    bounds = [
        round(float(grid.lon0.min()), 3), round(float(grid.lat0.min()), 3),
        round(float(grid.lon0.max()) + 0.1, 3), round(float(grid.lat0.max()) + 0.1, 3),
    ]
    if zoom_out_frac:
        lon_pad = (bounds[2] - bounds[0]) * zoom_out_frac / 2
        lat_pad = (bounds[3] - bounds[1]) * zoom_out_frac / 2
        bounds = [
            round(bounds[0] - lon_pad, 3), round(bounds[1] - lat_pad, 3),
            round(bounds[2] + lon_pad, 3), round(bounds[3] + lat_pad, 3),
        ]

    provinces = []
    cell_cover: dict = {}
    reg_regions = None
    regions_path = density_dir / "regions.geoparquet"
    if regions_path.exists() and not cells_only:
        reg_regions = _page_regions(aoi, regions_path)
        keep = [
            "mwp_verified", "mwp_best", "osm_mwp", "mwp_large",
            "small_central", "small_ground", "csp_mwp",
        ]
        pts2 = gpd.GeoDataFrame(
            grid[keep], geometry=gpd.points_from_xy(grid.lon_center, grid.lat_center), crs=grid.crs,
        )
        joined = gpd.sjoin(pts2, reg_regions[["region_id", "geometry"]], predicate="within", how="left")
        by_region = joined.groupby("region_id")[keep].sum()
        min_part_km2 = atlas_config.load(aoi).region_min_part_km2
        for r in reg_regions.itertuples():
            row = by_region.reindex([r.region_id]).fillna(0.0).iloc[0]
            provinces.append({
                "name": str(r.name),
                "mwp_verified": round(float(row["mwp_verified"]), 1),
                "mwp_best": round(float(row["mwp_best"]), 1),
                "osm_mwp": round(float(row["osm_mwp"]), 1),
                "mwp_large": round(float(row["mwp_large"]), 1),
                "small_central": round(float(row["small_central"]), 1),
                "small_ground": round(float(row["small_ground"]), 1),
                "csp_mwp": round(float(row["csp_mwp"]), 1),
                "nb": int(r.n_pv_buildings),
                "rings": _rings(r.geometry, min_part_km2=min_part_km2),
            })
        provinces.sort(key=lambda p: -p["mwp_best"])
        processed = grid[grid["model_covered"].astype(bool)] if "model_covered" in grid else grid
        cell_cover = _cell_coverage(aoi, reg_regions.geometry.union_all(), processed)
    unimaged = cell_cover.pop("unimaged", [])
    # The map frames the whole country, so the hatched cells nobody looked at are in view,
    # unless the country's config names the view it opens on (`map_view`: the mainland of a
    # country with distant islands).
    bounds = _bounds_with_runs(bounds, unimaged)
    view = atlas_config.load(aoi).map_view
    if view:
        bounds = [round(v, 3) for v in view]

    total_verified = float(grid.mwp_verified.sum())
    total_best = float(grid.mwp_best.sum())
    total_large = float(grid.mwp_large.sum())

    # --- 90% intervals on both tiers. The point estimates above have moved 20-35% several
    #     times purely from recalibration; reporting them bare was the atlas's single
    #     largest presentational gap. See `_evidence_uncertainty` for what is and is not
    #     inside these numbers.
    _in_ge400 = grid["cell"].isin(ge400_domain_cells)
    unc_components = {
        **osm_parts,
        # `mwp_large_roof` is roofclf inside the ge400 domain and segmentation outside it
        # (see above); the two carry completely different uncertainty, so they are split
        # here on exactly the same mask that built the column.
        "ge400_roof": float(grid.loc[_in_ge400, "mwp_large_roof"].sum()),
        "seg_roof_outdomain": float(grid.loc[~_in_ge400, "mwp_large_roof"].sum()),
        "seg_ground": float(grid.seg_ground_mwp.sum()),
        "small_central": float(grid.small_central.sum()),
        "small_ground": float(grid.small_ground.sum()),
    }
    central_summary = _capacity_summary_for(
        central_buildings_path, "domain_restricted_sub400_capacity")
    ge400_summary = _capacity_summary_for(
        ge400_roof_buildings_path, "domain_restricted_ge400_roof_capacity")
    # How roofclf's scores were summed into its two Best components
    # (`sub400_capacity.WEIGHTINGS`); a summary without the key predates 2026-10-25's
    # switch to probability weighting and was thresholded.
    roofclf_weighting = {
        k: d.get("weighting", "threshold")
        for k, d in (("small_central", central_summary), ("ge400_roof", ge400_summary)) if d
    }
    uncertainty = _evidence_uncertainty(
        density_dir=density_dir, meta=meta, kwp_mod=kwp_mod, kwp_land=kwp_land,
        components=unc_components,
        boots={
            "small_central": central_summary.get("coverage_ratio_bootstrap", {}),
            "ge400_roof": ge400_summary.get("coverage_ratio_bootstrap", {}),
        },
        total_verified=total_verified, total_best=total_best,
        ground=ground_unc,
        roofclf_probability="probability" in roofclf_weighting.values(),
        perm_seed=draws_seed, return_draws=cells_only,
    )
    if ground_status["measured"]:
        ground_status["interval"] = uncertainty["small_ground_interval"]
    elif atlas_config.load(aoi).farm_ground_relevant:
        # Small farm arrays matter here and are not measured yet: the page says so. Without
        # it the page names farm ground PV nowhere (owner, 2026-12-17).
        ground_status["relevant"] = True
    log.info(
        "Evidence atlas: Verified %.1f MWp (90%% %.0f-%.0f), Best %.1f MWp (90%% %.0f-%.0f)",
        total_verified, *uncertainty["mwp_verified_ci"], total_best, *uncertainty["mwp_best_ci"],
    )
    if cells_only:
        # For `earthpv.combine`: the per-cell components and the draw vectors behind both
        # tiers, before any page is rendered.
        keep = [c for c in (
            "cell", "gcell", "lon0", "lat0", "lon_center", "lat_center", "model_covered",
            "osm_mwp", "osm_mwp_unmatched", "osm_n", "small_central",
            "small_ground", "csp_mwp", "mwp_large_roof", "seg_ground_mwp", "mwp_large",
            "in_domain", "n_pv_buildings", "mwp_verified", "mwp_best", "best_floor_lift",
            "geometry") if c in grid.columns]
        judged = (judged_mwp if isinstance(judged_mwp, pd.Series)
                  else pd.Series(0.0, index=grid.index))
        cells_df = grid[keep].assign(judged_park_mwp=judged.to_numpy(float))
        return {
            "cells": cells_df, "components": unc_components, "uncertainty": uncertainty,
            "total_verified": total_verified, "total_best": total_best,
            "total_large": total_large, "absorbed": absorbed,
            "n_cells_best_floored": n_cells_best_floored,
            "n_osm_ge400": n_osm_ge400, "n_osm_lt400": n_osm_lt400,
        }

    calib_boxes = ([] if _cells_only_pub
                   else _load_calib_boxes(aoi, labels_dir))
    n_calib_rule1 = sum(1 for b in calib_boxes if b["status"] == "rule1")

    data = {
        **({"publish_cells_only": True} if _cells_only_pub else {}),
        "bounds": bounds,
        "cells": cells,
        "cell_cols": cell_cols,
        # The country's cells no detector looked at, hatched on the map (`_cell_coverage`).
        "unimaged": unimaged,
        "provinces": provinces,
        "cities": [list(c) for c in atlas_config.load(aoi).cities],
        "calibBoxes": calib_boxes,
        "totals": {
            "mwp_verified": round(total_verified, 1),
            "mwp_best": round(total_best, 1),
            "mwp_large": round(total_large, 1),
            "osm_mwp": round(float(grid.osm_mwp.sum()), 1),
            "osm_mwp_unmatched": round(float(grid.osm_mwp_unmatched.sum()), 1),
            "osm_n": int(grid.osm_n.sum()),
            "osm_n_ge400": n_osm_ge400,
            "osm_n_lt400": n_osm_lt400,
            "osm_mwp_lt400": round(osm_mwp_lt400, 1),
            "osm_mwp_ge400": round(osm_mwp_ge400, 1),
            "n_osm_matched": int(osm["matched"].sum()),
            "small_central": round(float(grid.small_central.sum()), 1),
            # Standard on every page: the value where the farm ground-PV detector ran,
            # None (shown as "not measured", never as 0) where it did not.
            "small_ground": (round(float(grid.small_ground.sum()), 1)
                             if ground_status["measured"] else None),
            "small_ground_status": ground_status,
            # Solar thermal power plants (CSP) from OpenStreetMap, at their electric rating, inside
            # osm_mwp, Verified and Best (2026-11-07). `csp_status.checked` False: the country's
            # OSM was never checked for them; no page reports that (owner, 2026-12-17).
            "csp_mwp": round(float(grid.csp_mwp.sum()), 1),
            "csp_n": int(in_grid_osm["csp"].astype(bool).sum()),
            "csp_status": csp_status,
            # Parks OSM tags as not built (earthpv.osm_lifecycle, owner 2026-12-17): what the
            # OSM file left out or credited in part. Absent for a file built before the rule,
            # so a page built from one equals a page published before it, key for key
            # (scripts/patch_atlas_figures.py needs that of its control).
            **({"osm_lifecycle": lcs} if (lcs := _osm_lifecycle_summary(
                aoi, osm_solar_path, labels_dir)).get("applied") else {}),
            # Rooftop PV below 400 m2 exists only where a roofclf half ran; without one
            # small_central above is 0.0 by construction, and the page says "not measured".
            # `size_floor_m2` (one per density band, split at `size_floor_density_breaks`
            # bldg/km2) is the roof size below which roofclf's half prices nothing: not
            # measured there either (2026-12-02). Only `sub400-capacity` writes it; a
            # register-priced half (`sub400_band.py`, method "size_band") never does, since
            # its band's lower edge is a proxy whose constant carries the roofs below it.
            # Only the finite breaks: the band edges carry +-inf.
            "small_rooftop_status": {
                "measured": central_buildings_path is not None,
                **({"size_floor_m2": [float(f) for f in central_summary["size_floor_m2"]],
                    "size_floor_density_breaks": [
                        round(float(e), 1) for e in central_summary["size_floor_band_edges"]
                        if np.isfinite(e)]}
                   if central_summary.get("size_floor_applied") else {}),
            },
            "pv_buildings": int(grid.n_pv_buildings.sum()),
            "n_cells": int(len(grid)),
            # How much of the country was imaged and run, both counted by cell centre inside
            # the outlines the page draws (absent when the AOI has no region layer).
            **cell_cover,
            "n_domain_cells": n_domain_cells,
            "n_cells_best_floored": n_cells_best_floored,
            # How OSM was reconciled with the satellite figures (2026-10-20 fix); a page
            # built with `legacy_osm_addition` says so here rather than looking current.
            "osm_combination": {
                "method": ("legacy: OSM-mapped misses added to the recall-corrected total"
                           if legacy_osm_addition else
                           "max(satellite total, satellite-detected + OSM-mapped misses) "
                           "per placement and size bin"),
                "match_distance_m": match_m,
                "absorbed_mwp": {k: round(v, 1) for k, v in absorbed.items()},
                "bins": absorption_rows,
            },
            "kwp_per_m2": kwp_mod,
            "roofclf_weighting": roofclf_weighting,
            "n_calib_boxes": len(calib_boxes),
            "n_calib_rule1": n_calib_rule1,
            "mwp_verified_ci": uncertainty["mwp_verified_ci"],
            "mwp_best_ci": uncertainty["mwp_best_ci"],
            "uncertainty": uncertainty,
            "generated_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d"),
            "imagery_date_range": imagery_date_range,
        },
    }
    ceiling = import_ceiling(aoi)
    if ceiling:
        data["totals"]["import_ceiling"] = ceiling
    references = official_capacity(aoi, [p["name"] for p in data["provinces"]])
    if references:
        data["totals"]["references"] = references
    dates = imagery_dates(aoi)
    if dates is None and fetch_imagery_dates:
        dates = reconstruct_imagery_dates(aoi)
    if dates:
        data["totals"]["imagery_dates"] = dates
    leads = None if _cells_only_pub else leads_for_page(aoi)
    if potential_totals:
        data["totals"]["potential"] = potential_totals
    # What the installed PV generates per year, on every page: from the AOI's cached PVGIS probe
    # grid (`pv_capacity.irradiance_probes_path`), fetched and cached on a first build unless
    # `fetch_irradiance` is off. Without one (offline) the page shows cell coverage instead.
    from earthpv.pv_capacity import fetch_irradiance_probes, irradiance_probes_path

    probes_path = irradiance_probes_path(aoi, density_dir)
    if probes_path is None and fetch_irradiance:
        cols = data["cell_cols"]
        probes_path = fetch_irradiance_probes(
            aoi, [c[cols.index("lon0")] for c in data["cells"]],
            [c[cols.index("lat0")] for c in data["cells"]])
    generation = generation_totals(data, pd.read_csv(probes_path)) if probes_path else None
    if generation:
        data["totals"]["generation"] = generation
    if leads:
        data["totals"]["leads"] = leads
    unchecked_leads = (None if _cells_only_pub else unchecked_leads_release(aoi))
    if unchecked_leads:
        data["totals"]["unchecked_leads"] = unchecked_leads
    polygons = None if _cells_only_pub else polygons_release(aoi)
    if polygons:
        data["totals"]["polygons"] = polygons
    ground_pv = None if _cells_only_pub else ground_pv_release(aoi)
    if ground_pv:
        data["totals"]["ground_pv"] = ground_pv

    if downloads and data_release_url and not _cells_only_pub:
        base = data_release_url.rstrip("/")
        data["totals"]["downloads"] = [
            {**d, "url": f"{base}/{d['file']}"} for d in downloads
        ]

    # Second lens on the same Best-estimate total: by installation size and placement
    # instead of by cell. Same computation `build_size_distribution_atlas` publishes as
    # its own page (see `_size_distribution_data`'s docstring). On every page since
    # 2026-10-30, roofclf half or not: where a detector below 400 m2 is missing
    # (`small_rooftop_status`, `small_ground_status`), the chart marks those bins as
    # not measured rather than letting a short bar read as a small market.
    size_data = _size_distribution_data(
        aoi, density_dir, osm_solar_path, candidates_path,
        central_buildings_path, ge400_roof_buildings_path,
        legacy_osm_addition=legacy_osm_addition,
        include_offgrid_osm=include_offgrid_osm, labels_dir=labels_dir,
    )
    # Farm ground PV is a ratio estimate on blob area: it has a total but no
    # per-installation size, so it joins the chart's ground-mount total unbinned and the
    # page says so, rather than being spread across bins it cannot be assigned to.
    ground_total = float(grid.small_ground.sum())
    size_best = size_data["totals"]["mwp_best"] + ground_total
    if abs(size_best - total_best) > max(1.0, total_best * 0.02):
        log.warning(
            "Evidence atlas: size-bin re-binning totals %.1f MWp vs this page's own "
            "%.1f MWp (%.1f%% apart) -- investigate before trusting the embedded "
            "chart; see _size_distribution_data's docstring for the residual this is "
            "normally expected to stay within.",
            size_best, total_best, abs(size_best - total_best) / max(total_best, 1) * 100,
        )
    data["bins"] = size_data["bins"]
    data["totals"].update(size_totals(size_data["totals"], ground_total))

    # The panel-pose survey (glint-derived tilt/azimuth, `pose.py`) is embedded
    # natively -- see this function's docstring for why its CSS is namespaced under
    # `.pose-native` rather than living on `:root`/bare tag selectors like the
    # standalone page's own copy. Optional; an AOI with no glint-validation summary
    # yet gets no section at all rather than an empty one.
    if pose_summary_csv is not None and not _cells_only_pub:
        from earthpv import pose as pose_mod

        data["pose"] = pose_mod.compute_pose_survey_data(
            pose_summary_csv, title, pose_history_note, pose_data_note, regions=reg_regions,
        )

    _pq = write_cell_geoparquet(cells, cell_cols, out)
    _pq_name = _pq.name if _pq else ""
    html = EVIDENCE_TEMPLATE.read_text()
    badge = resolve_validation_badge(
        aoi, derive_validation_score(aoi, central_buildings_path is not None, labels_dir),
        validation_score)
    from earthpv import quality

    for key, value in {
        "__PV_DATA_JSON__": json.dumps(data, separators=(",", ":")),
        "__PAGE_TITLE__": atlas_name(title),
        "__H1__": atlas_name(title),
        "__HEADER_LOGO__": header_logo_html(),
        "__DOWNLOAD_SECTION__": download_section_html(aoi, _pq_name, card=True),
        "__VALIDATION_BADGE__": badge,
        # What has been checked and what is open (`earthpv.quality`); the patch scripts
        # recompute it whenever they touch the page.
        "__QUALITY_HTML__": quality.checklist_html(
            aoi, data["totals"], badge, density_dir,
            farm_areas=any(b.get("farm") for b in data.get("calibBoxes") or [])),
        "__AOI_TITLE__": title,
        # The page fetches docs/assets/labels/calibration_areas/<aoi>.geojson by this key
        # (scripts/publish_calibration_areas.py), so editor links work without a rebuild.
        "__AOI_KEY__": aoi,
        "__AOI_OVERPASS_AREA_TAGS__": overpass_area_tags,
        "__LAYERS_JSON__": map_layers_json(aoi),
        "__SMALL_ROOF_JSON__": small_rooftop_json(aoi),
        "__COMPOSITION_NOTE__": _composition_note(
            atlas_config.load(aoi), uncertainty["components"],
            uncertainty.get("best_floor_offset_mwp", 0.0), total_best,
            roof_floor_m2=(central_summary.get("size_floor_m2")
                           if central_summary.get("size_floor_applied") else None),
        ),
        "__CONFIDENCE_HTML__": _confidence_html(
            atlas_config.load(aoi),
            total_best=total_best, best_ci=uncertainty["mwp_best_ci"],
            has_quadrat_bootstrap=bool(uncertainty.get("coverage_bootstrap")),
            n_calib_boxes=data["totals"]["n_calib_boxes"],
            n_calib_rule1=data["totals"]["n_calib_rule1"],
            ground_interval=uncertainty.get("small_ground_interval", ""),
            roofclf_probability="probability" in roofclf_weighting.values(),
            kwp_module_ci90=uncertainty.get("kwp_module_ci90"),
            kwp_land_ci90=uncertainty.get("kwp_land_ci90"),
            n_coverage_boot=next((b.get("n_boot") for b in (
                uncertainty.get("coverage_bootstrap") or {}).values() if b.get("n_boot")), None),
        ),
    }.items():
        html = html.replace(key, value)

    out.write_text(_assert_no_placeholders(strip_cells_only_html(html, aoi), out.name))
    from earthpv import solar_thermal as _st
    _csp_table = _st.table_path(aoi, labels_dir)
    # What this page was built from, beside the density run it read, so a combined atlas
    # (`earthpv combine-atlas`) can rebuild the country's half without anyone retyping the
    # command. Local paths only ever live here, never on the page.
    _write_atlas_inputs(density_dir, {
        "aoi": aoi, "page": str(out), "made": datetime.date.today().isoformat(),
        "page_total_verified_mwp": round(total_verified, 1),
        "page_total_best_mwp": round(total_best, 1),
        "osm_solar": str(osm_solar_path), "candidates": str(candidates_path),
        "sub400_central_cells": _opt_str(central_buildings_path),
        "ge400_roof_cells": _opt_str(ge400_roof_buildings_path),
        "ground_cells": _opt_str(ground_cells_path),
        "csp_plants": _opt_str(_csp_table if _csp_table.exists() else None),
        "include_offgrid_osm": bool(include_offgrid_osm),
        "legacy_osm_addition": bool(legacy_osm_addition),
        "labels_dir": str(labels_dir),
    })
    log.info(
        "Wrote evidence atlas (verified %.0f / best %.0f MWp, %d/%d domain cells) -> %s",
        total_verified, total_best, n_domain_cells, len(grid), out,
    )
    return out


ATLAS_INPUTS_NAME = "evidence_atlas_inputs.json"


def _opt_str(p) -> str | None:
    return None if p is None else str(p)


def _write_atlas_inputs(density_dir: Path, record: dict) -> None:
    """Record an evidence atlas's inputs as `<density_dir>/evidence_atlas_inputs.json`.
    Never fails the build: the page is the deliverable, the record a convenience."""
    try:
        (Path(density_dir) / ATLAS_INPUTS_NAME).write_text(json.dumps(record, indent=2))
    except OSError as e:
        log.warning("Could not write %s in %s: %s", ATLAS_INPUTS_NAME, density_dir, e)


def _within_partition(gdf: gpd.GeoDataFrame, partition, what: str) -> gpd.GeoDataFrame:
    """Rows whose representative point lies inside `partition` (a country's border), for a
    combined atlas that counts each object in exactly one country. A country's own page
    keeps border cells whole, so its detections beyond the border count there."""
    import shapely

    if gdf.empty:
        return gdf
    pts = gdf.geometry.representative_point()
    inside = shapely.contains_xy(partition, pts.x.to_numpy(), pts.y.to_numpy())
    if (~inside).any():
        log.info("Partition: %d of %d %s lie outside the border and are dropped",
                 int((~inside).sum()), len(gdf), what)
    return gdf[inside]


# --------------------------------------------------------------------------------------
# Capacity-by-size atlas -- an alternate lens on the SAME Best-estimate total, sliced by
# installation size and placement instead of by geography. Added 2026-08-12.
# --------------------------------------------------------------------------------------

# Display bins only -- independent of `capacity_calibration.BIN_EDGES_M2`, which governs
# the p_real/recall LOOKUP for a candidate, not how this chart groups results for
# display. The top edge is open-ended so a utility-scale plant (e.g. Quaid-e-Azam Solar
# Park, ~8.9M m2) gets its own visible bin rather than silently sharing a bar with a
# 100,000 m2 site.
SIZE_BIN_EDGES_M2 = [0.0, 100.0, 400.0, 1000.0, 5000.0, 20000.0, 100000.0, float("inf")]


def _size_bin_sum(
    area_m2: np.ndarray, mwp: np.ndarray, edges: list[float] = SIZE_BIN_EDGES_M2,
    n_weight: np.ndarray | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    """Sum `mwp` and count objects into fixed-width `edges` bins by `area_m2`. `n_weight`
    replaces the count of rows with a per-row object count (`_roofclf_object_counts`)."""
    n_bins = len(edges) - 1
    idx = np.digitize(area_m2, edges[1:-1], right=False)
    sums = np.zeros(n_bins)
    counts = np.zeros(n_bins)
    for i in range(n_bins):
        m = idx == i
        sums[i] = mwp[m].sum()
        counts[i] = float(n_weight[m].sum()) if n_weight is not None else float(m.sum())
    return sums, counts


def _roofclf_object_counts(df: pd.DataFrame) -> np.ndarray | None:
    """How many PV roofs each row of a roofclf component stands for. A thresholded
    component has one row per flagged building (None: count rows). A probability-weighted
    one has one row per (cell, size bin), and the counterpart of "flagged buildings" is the
    sum of their scores, i.e. the expected number of PV-carrying roofs (`sum_p`)."""
    return df["sum_p"].to_numpy(float) if "sum_p" in df.columns else None


def _size_bin_display_labels(edges: list[float] = SIZE_BIN_EDGES_M2) -> list[str]:
    def fmt(v: float) -> str:
        return f"{v / 1000:g}k" if v >= 1000 else f"{v:g}"

    labels = []
    for lo, hi in zip(edges[:-1], edges[1:]):
        if hi == float("inf"):
            labels.append(f"≥{fmt(lo)} m²")
        elif lo == 0:
            labels.append(f"<{fmt(hi)} m²")
        else:
            labels.append(f"{fmt(lo)}–{fmt(hi)} m²")
    return labels


def size_totals(size: dict, ground_total: float) -> dict:
    """The size chart's keys in an evidence atlas's `totals`, from `_size_distribution_data`'s
    own totals plus the farm ground-PV total (`small_ground`), which has no per-installation
    size. Below 400 m2, `size_unbinned_*_mwp` is capacity the chart draws as one column,
    not split between the two bins (see `_size_distribution_data`'s docstring)."""
    return {
        "mwp_roof": size["mwp_roof"],
        "mwp_ground": round(size["mwp_ground"] + ground_total, 1),
        "size_unbinned_ground_mwp": round(size.get("mwp_unbinned_ground", 0.0) + ground_total, 1),
        "size_unbinned_roof_mwp": size.get("mwp_unbinned_roof", 0.0),
    }


def _size_distribution_data(
    aoi: str, density_dir: Path,
    osm_solar_path: Path, candidates_path: Path,
    central_buildings_path: Path | None = None,
    ge400_roof_buildings_path: Path | None = None,
    legacy_osm_addition: bool = False,
    include_offgrid_osm: bool = False,
    labels_dir: Path = Path("data/labels"),
) -> dict:
    """Re-bins `build_evidence_atlas`'s Best-estimate total by installation size and
    placement (rooftop / ground-mount) instead of by 0.1-degree cell. Shared by
    `build_size_distribution_atlas` (its own standalone page) and `build_evidence_atlas`
    (which embeds the same chart as a second lens on its own map).

    Does NOT recompute capacity by any new method -- every MWp here comes from the
    identical formula `build_evidence_atlas`/`density.py` already use, so the grand
    total should equal the published Best estimate for the same run (both callers log
    a comparison; the caller should treat a mismatch against a published atlas as a
    bug, not a footnote).

    Five populations carry every MWp shown, each with a real per-object size field --
    exactly `build_evidence_atlas`'s `best_parts`:

    - segmentation candidates, ground-mount placement, no domain restriction
      (`seg_ground`) and rooftop placement, cells OUTSIDE the ge400-roof domain
      (`seg_roof_outdomain`) -- roofclf replaces segmentation's own rooftop estimate
      INSIDE that domain, so counting both there would double it.
    - `ge400_roof_buildings_path` (roofclf's own >= 400 m2 rooftop replacement,
      in-domain). Under the parcel label, a flat quadrat-measured share of each
      building's MWp (`est_kwp_ge400_roof_ground`) is OSM `placement=ground` PV in the
      yard rather than on the roof and is split into `ground_mwp`, not `roof_mwp` --
      see `parcel_label_composition`. 0 under a roof-only calibration table.
    - `central_buildings_path` (roofclf alone, < 400 m2, in-domain). Same split, via
      `est_kwp_sub400_ground`.
    - hand-mapped OSM installations the model never detected
      (`osm_unmatched_roof`/`osm_unmatched_ground`).

    `build_evidence_atlas` floors Best at Verified (`osm_mwp`, plus judged parks) *per
    cell*, because a matched OSM installation's own bin-averaged
    precision/recall correction can undershoot its true mapped area (Quaid-e-Azam
    Solar Park read Verified 866 MWp against Best's pre-fix 243 MWp in exactly this
    way). Skipping that floor here would silently undercount this page's total
    against the published one -- measured 2026-08-12: omitting it understated the
    Pakistan total by ~736 MWp (4.5%), concentrated in a handful of cells holding the
    country's largest OSM-matched ground-mount plants. Wherever the floor applies,
    the shortfall is attributed to that cell's own OSM-matched installations (weighted
    by their share of the cell's matched capacity, sized by their own true geodesic
    area), so the top-up lands in the size bin it actually belongs to rather than a flat
    correction. (Until 2026-11-13 the floor also held the roofclf+SPPI AND-gate
    population, which took a cell's shortfall when it had no matched OSM.)

    Domain cells are derived from `ge400_roof_buildings_path` via
    `_join_buildings_to_grid_cells` (a fresh spatial join against THIS grid's own cell
    polygons), not a fresh `sub400_capacity.national_cell_domain` call or a trusted
    `cell` string column -- matching `build_evidence_atlas` line for line so domain
    membership can't drift between the two atlases.

    **Every roofclf input is optional (2026-10-30)**, as it is for `build_evidence_atlas`:
    a segmentation-only country has no ge400 domain, so every rooftop candidate is
    `seg_roof_outdomain`. Its bins below 400 m2
    then hold only OSM-mapped installations and the few small arrays segmentation
    outlines; `totals.small_rooftop_status` says so on the page, never this function.
    `include_offgrid_osm` adds the same OSM-only cells `build_evidence_atlas` adds, so
    their floor lands in the bins too.

    A component priced per cell rather than per roof (Germany's register-calibrated
    sub-400 half, `build_germany_sub400_atlas_inputs.py`, has no `roof_area_m2`) cannot be
    split between the two bins below 400 m2: it is returned whole as
    `totals.mwp_unbinned_roof` (and its parcel ground share as `mwp_unbinned_ground`),
    inside `mwp_roof`/`mwp_best` but outside `bins`, rather than spread by a guess.
    """
    from earthpv import capacity_calibration as cc
    from earthpv.density import (
        capacity_relevant_candidates,
        load_osm_screen,
        load_oversize_admission,
    )
    from earthpv.export import new_lead_mask
    from earthpv.labels import dissolve_overlapping

    density_dir = Path(density_dir)
    meta = json.loads((density_dir / "meta.json").read_text())
    kwp_mod = meta.get("kwp_per_m2_module", cc.DEFAULT_KWP_PER_M2_MODULE)
    kwp_land = meta.get("kwp_per_m2_land", cc.DEFAULT_KWP_PER_M2_LAND)
    edges = SIZE_BIN_EDGES_M2
    n_bins = len(edges) - 1
    roof_mwp = np.zeros(n_bins)
    ground_mwp = np.zeros(n_bins)
    roof_n = np.zeros(n_bins)
    ground_n = np.zeros(n_bins)

    def _size_bin_add(area_v: np.ndarray, mwp_v: np.ndarray, roof: bool,
                      n_weight: np.ndarray | None = None) -> None:
        s, n = _size_bin_sum(area_v, mwp_v, edges, n_weight)
        if roof:
            roof_mwp[:] += s; roof_n[:] += n
        else:
            ground_mwp[:] += s; ground_n[:] += n

    def _cell_sum(keys: np.ndarray, values: np.ndarray) -> pd.Series:
        return pd.Series(values).groupby(pd.Series(keys)).sum()

    grid = gpd.read_parquet(density_dir / "grid.geoparquet")
    osm = gpd.read_parquet(osm_solar_path)
    osm = _apply_screen_credit(dissolve_overlapping(osm, group_col="placement"))
    # Solar thermal plants, exactly as `build_evidence_atlas` adds them: ground rows at their
    # rating, in their site-area bin, always counted from the map.
    osm, _ = _append_csp(osm, aoi, labels_dir)
    if include_offgrid_osm:
        grid, _ = _extend_grid_with_offgrid_osm(grid, osm)
    unbinned_roof = 0.0    # priced below 400 m2 per cell, no per-roof size (see docstring)
    unbinned_ground = 0.0

    # --- segmentation candidates: seg_ground (everywhere) + seg_roof_outdomain -------
    cands = gpd.read_parquet(candidates_path)
    # The table density priced the candidates with, as `build_evidence_atlas` reads it.
    table = cc.load_table(Path(meta.get("calibration") or cc.default_table_path(aoi)))
    cands, _ = capacity_relevant_candidates(
        cands, osm_screen=load_osm_screen(aoi),
        oversize_admission=load_oversize_admission(aoi, cands, table))
    match_m = osm_match_distance_m(table, legacy_osm_addition)

    ge400 = (gpd.read_parquet(ge400_roof_buildings_path)
             if ge400_roof_buildings_path is not None else gpd.GeoDataFrame())
    # Domain membership by a fresh spatial join against THIS grid's own cell polygons,
    # not by trusting `ge400`'s own `cell` string column -- that id comes from whatever
    # manifest was current when roofclf's national scoring ran, which can silently
    # mismatch this grid's id scheme (see `_join_buildings_to_grid_cells`'s docstring;
    # `build_evidence_atlas` makes the identical call for the identical reason).
    ge400_by_cell = (
        _join_buildings_to_grid_cells(ge400, "est_kwp_ge400_roof", grid) / 1000.0
        if not ge400.empty else pd.Series(dtype=float)
    )
    ge400_cells = set(ge400_by_cell.index)

    pts = cands.copy()
    pts["geometry"] = pts.geometry.representative_point()
    joined = gpd.sjoin(pts, grid[["cell", "geometry"]], predicate="within", how="left")
    cell_of = joined["cell"].to_numpy()

    area = cands["area_m2"].to_numpy(float)
    placement = (
        cands["placement"].astype(str).to_numpy()
        if "placement" in cands.columns else np.full(len(cands), "", dtype=object)
    )
    glint = cands["glint_consistent"].to_numpy() if "glint_consistent" in cands.columns else None
    fixed = cands["p_real_fixed"].to_numpy(float) if "p_real_fixed" in cands.columns else None
    confidence = cands["confidence"].to_numpy(float) if "confidence" in cands.columns else None
    lead_judged = judged_of(cands)
    p_real = cc.candidate_p_real(area, table, glint_consistent=glint, placement=placement,
                                 fixed=fixed, confidence=confidence, judged=lead_judged)
    recall = cc.candidate_recall(area, table, floor=cc.DEFAULT_RECALL_FLOOR, placement=placement,
                                 fixed=fixed, confidence=confidence)
    rc_area = area * p_real / np.clip(recall, cc.DEFAULT_RECALL_FLOOR, None)
    is_roof = placement == "rooftop"
    in_domain = np.isin(cell_of, np.array(list(ge400_cells), dtype=object)) if ge400_cells else np.zeros(len(cands), bool)

    # Only what the published total counts: `density` prices a candidate in the grid cell
    # holding it, so one outside every cell (France's border-clipped cells keep theirs in
    # candidates.parquet: +2.8 GWp of Spanish, Belgian and German arrays) is in no total.
    in_grid = pd.notna(cell_of)
    ground_mask = ~is_roof & in_grid
    roof_outdomain_mask = is_roof & ~in_domain & in_grid

    # --- hand-mapped OSM, counted from the map exactly as `build_evidence_atlas` counts it
    osm["matched"] = ~new_lead_mask(osm, cands, min_distance_m=match_m)
    osm.loc[osm["csp"].to_numpy(bool), "matched"] = False
    # The SAME size-dependent rooftop conversion `build_evidence_atlas` uses, because this
    # function's contract is that it re-bins the published total rather than recomputing it.
    # Applying the table in one place and the flat constant in the other would make the size
    # chart disagree with the headline it sits beneath.
    osm["kwp"] = np.where(
        osm["placement"] == "rooftop",
        osm["area_m2"] * cc.osm_rooftop_kwp_per_m2(osm["area_m2"].to_numpy(), aoi),
        osm["area_m2"] * np.where(_osm_traced_ground(osm), kwp_mod, kwp_land),
    )
    osm["kwp"] = _csp_kwp(osm, osm["kwp"].to_numpy(float))
    osm_pts = osm.copy()
    osm_pts["geometry"] = osm_pts.geometry.representative_point()
    osm_all = gpd.sjoin(osm_pts, grid[["cell", "geometry"]], predicate="within", how="left")
    osm_all["counted"] = ~osm_all["matched"]
    if ge400_cells and not legacy_osm_addition:
        osm_all["counted"] |= (osm_all["placement"] == "rooftop") & osm_all["cell"].isin(ge400_cells)
    osm_joined = osm_all.dropna(subset=["cell"])

    # --- OSM-mapped misses absorbed into the satellite's estimate of its misses, with the
    # same strata and the same candidates `build_evidence_atlas` uses.
    if not legacy_osm_addition and table_has_recall(table):
        used = ground_mask | roof_outdomain_mask
        miss = osm_joined[osm_joined["counted"] & ~osm_joined["csp"].astype(bool) & (
            (osm_joined["placement"] != "rooftop") | ~osm_joined["cell"].isin(ge400_cells))]
        retain_used, _, _ = osm_absorbed_inflation(
            area[used], placement[used], None if glint is None else glint[used],
            miss["area_m2"].to_numpy(float), (miss["placement"] == "rooftop").to_numpy(),
            miss["kwp"].to_numpy(float) / 1000.0, table,
            float(meta.get("recall_floor", cc.DEFAULT_RECALL_FLOOR)), kwp_mod, kwp_land,
            cand_confidence=None if confidence is None else confidence[used],
            cand_judged=None if lead_judged is None else lead_judged[used],
        )
        retain = np.ones(len(cands))
        retain[used] = retain_used
        detected_area = area * p_real
        rc_area = detected_area + (rc_area - detected_area) * retain

    seg_ground_mwp_arr = rc_area * kwp_land / 1000.0
    seg_roof_mwp_arr = rc_area * kwp_mod / 1000.0
    _size_bin_add(area[ground_mask], seg_ground_mwp_arr[ground_mask], roof=False)
    _size_bin_add(area[roof_outdomain_mask], seg_roof_mwp_arr[roof_outdomain_mask], roof=True)

    seg_ground_by_cell = _cell_sum(cell_of[ground_mask], seg_ground_mwp_arr[ground_mask])
    seg_roof_all_by_cell = _cell_sum(cell_of[is_roof], seg_roof_mwp_arr[is_roof])

    # --- roofclf's own >= 400 m2 rooftop replacement, in-domain ----------------------
    # A flat, quadrat-measured share of each building's priced capacity is actually OSM
    # `placement=ground` PV in the yard, not on the roof (`parcel_label_composition`,
    # `est_kwp_ge400_roof_ground` -- 0 under a roof-only calibration table). Split the
    # MWp by that share; `roof_n`/`ground_n` stay whole-building counts under roof_n,
    # since this isn't a distinct ground-mount OBJECT the way a segmentation/OSM ground
    # candidate is -- one building's estimate is just partly ground-tagged area.
    if not ge400.empty:
        ge400_ground_kwp = (
            ge400["est_kwp_ge400_roof_ground"].to_numpy(float)
            if "est_kwp_ge400_roof_ground" in ge400.columns else np.zeros(len(ge400))
        )
        ge400_roof_kwp = ge400["est_kwp_ge400_roof"].to_numpy(float) - ge400_ground_kwp
        area_v = ge400["roof_area_m2"].to_numpy(float)
        _size_bin_add(area_v, ge400_roof_kwp / 1000.0, roof=True,
                      n_weight=_roofclf_object_counts(ge400))
        s, _ = _size_bin_sum(area_v, ge400_ground_kwp / 1000.0, edges)
        ground_mwp[:] += s

    # --- roofclf alone, < 400 m2, in-domain ------------------------------------------
    central = (gpd.read_parquet(central_buildings_path)
               if central_buildings_path is not None else gpd.GeoDataFrame())
    central_by_cell = pd.Series(dtype=float)
    if not central.empty:
        central_ground_kwp = (
            central["est_kwp_sub400_ground"].to_numpy(float)
            if "est_kwp_sub400_ground" in central.columns else np.zeros(len(central))
        )
        central_roof_kwp = central["est_kwp_sub400"].to_numpy(float) - central_ground_kwp
        if "roof_area_m2" in central.columns:
            area_v = central["roof_area_m2"].to_numpy(float)
            _size_bin_add(area_v, central_roof_kwp / 1000.0, roof=True,
                          n_weight=_roofclf_object_counts(central))
            s, _ = _size_bin_sum(area_v, central_ground_kwp / 1000.0, edges)
            ground_mwp[:] += s
        else:
            # Only the rows inside this grid, as the page's own totals count them: a
            # register-priced half also prices cells that were never imaged (Australia,
            # 3,311 MWp of them, put the chart 8.5% above the page; 2026-12-04).
            pts = gpd.GeoDataFrame(
                {"roof": central_roof_kwp, "ground": central_ground_kwp},
                geometry=central.geometry.representative_point(), crs=central.crs)
            inside = gpd.sjoin(pts, grid[["cell", "geometry"]], predicate="within", how="inner")
            inside = inside[~inside.index.duplicated()]
            unbinned_roof += float(inside["roof"].sum()) / 1000.0
            unbinned_ground += float(inside["ground"].sum()) / 1000.0
        central_by_cell = _join_buildings_to_grid_cells(central, "est_kwp_sub400", grid) / 1000.0

    # --- hand-mapped OSM: counted feeds Best directly; the rest feeds the floor --------
    # Off-grid OSM is in no total either, unless `include_offgrid_osm` gave it a cell.
    unmatched = osm_all.loc[osm_all["counted"] & osm_all["cell"].notna()]
    u_roof = (unmatched["placement"] == "rooftop").to_numpy()
    _size_bin_add(
        unmatched.loc[u_roof, "area_m2"].to_numpy(float), unmatched.loc[u_roof, "kwp"].to_numpy(float) / 1000.0,
        roof=True,
    )
    _size_bin_add(
        unmatched.loc[~u_roof, "area_m2"].to_numpy(float), unmatched.loc[~u_roof, "kwp"].to_numpy(float) / 1000.0,
        roof=False,
    )

    osm_all_by_cell = osm_joined.groupby("cell")["kwp"].sum() / 1000.0
    osm_unmatched_by_cell = (
        osm_joined.loc[osm_joined["counted"]].groupby("cell")["kwp"].sum() / 1000.0
    )

    # --- replicate build_evidence_atlas's per-cell "Best floored at Verified" -------
    def _get(s: pd.Series, c: str) -> float:
        v = s.get(c) if len(s) else None
        return float(v) if v is not None and pd.notna(v) else 0.0

    # A judged park is in `seg_ground_by_cell` and in the floor (see `build_evidence_atlas`), so
    # what a shortfall tops up is still the cell's mapped installations. So is a lead below
    # the cap judged solar, in the segmentation figure of its placement.
    jk = judged_floor_kwp(cands, kwp_mod, kwp_land)
    judged = (jk > 0) & in_grid
    judged_by_cell = _cell_sum(cell_of[judged], jk[judged] / 1000.0)
    all_cells = grid["cell"].to_numpy()
    shortfalls: dict[str, float] = {}
    for c in all_cells:
        large_roof = _get(ge400_by_cell, c) if c in ge400_cells else _get(seg_roof_all_by_cell, c)
        best_raw = (
            _get(osm_unmatched_by_cell, c) + large_roof + _get(seg_ground_by_cell, c)
            + _get(central_by_cell, c)
        )
        verified = _get(osm_all_by_cell, c) + _get(judged_by_cell, c)
        sf = verified - best_raw
        if sf > 1e-6:
            shortfalls[c] = sf

    matched_joined = osm_joined.loc[~osm_joined["counted"]]

    unattributed = 0.0
    for c, sf in shortfalls.items():
        sub = matched_joined.loc[matched_joined["cell"] == c]
        if not sub.empty:
            wsum = float(sub["kwp"].sum())
            for _, row in sub.iterrows():
                share = (row["kwp"] / wsum) if wsum > 0 else 1.0 / len(sub)
                amt = sf * share
                idx = int(np.digitize([row["area_m2"]], edges[1:-1])[0])
                if row["placement"] == "rooftop":
                    roof_mwp[idx] += amt
                else:
                    ground_mwp[idx] += amt
            continue
        unattributed += sf

    if unattributed:
        log.warning(
            "Size-distribution atlas: %.1f MWp of the Best-estimate floor could not be "
            "attributed to a specific installation (no matched OSM installation in the "
            "affected cell) -- added to the largest ground-mount bin instead.",
            unattributed,
        )
        ground_mwp[-1] += unattributed

    total_roof = float(roof_mwp.sum()) + unbinned_roof
    total_ground = float(ground_mwp.sum()) + unbinned_ground
    total = total_roof + total_ground
    labels = _size_bin_display_labels(edges)
    bins = [
        {
            "label": labels[i],
            "roof_mwp": round(float(roof_mwp[i]), 2),
            "ground_mwp": round(float(ground_mwp[i]), 2),
            "roof_n": int(round(roof_n[i])),
            "ground_n": int(round(ground_n[i])),
        }
        for i in range(n_bins)
    ]

    return {
        "bins": bins,
        "totals": {
            "mwp_best": round(total, 1),
            "mwp_roof": round(total_roof, 1),
            "mwp_ground": round(total_ground, 1),
            "mwp_unbinned_roof": round(unbinned_roof, 1),
            "mwp_unbinned_ground": round(unbinned_ground, 1),
            "n_bins": n_bins,
        },
        "n_cells_floored": len(shortfalls),
    }


def build_size_distribution_atlas(
    aoi: str, density_dir: Path,
    osm_solar_path: Path, candidates_path: Path,
    central_buildings_path: Path, ge400_roof_buildings_path: Path,
    out: Path | None = None,
) -> Path:
    """Standalone size-distribution page. See `_size_distribution_data` for what's
    actually computed -- this just templates it into its own HTML file."""
    title = atlas_config.load(aoi).title
    size_data = _size_distribution_data(
        aoi, density_dir, osm_solar_path, candidates_path,
        central_buildings_path, ge400_roof_buildings_path,
    )
    data = {"bins": size_data["bins"], "totals": size_data["totals"]}
    # roofclf's size floor: rooftop PV on roofs under it is not measured (the page says so)
    central_summary = _capacity_summary_for(central_buildings_path,
                                            "domain_restricted_sub400_capacity")
    if central_summary.get("size_floor_applied"):
        data["size_floor_m2"] = [float(f) for f in central_summary["size_floor_m2"]]

    html = SIZE_TEMPLATE.read_text()
    for key, value in {
        "__PV_DATA_JSON__": json.dumps(data, separators=(",", ":")),
        "__PAGE_TITLE__": f"{title} Solar PV - Capacity by Installation Size",
        "__H1__": f"{title}'s solar, by installation size",
    }.items():
        html = html.replace(key, value)

    out = Path(out) if out else density_dir / f"{aoi}_pv_size_atlas.html"
    out.write_text(_assert_no_placeholders(html, out.name))
    t = size_data["totals"]
    log.info(
        "Wrote size-distribution atlas (roof %.0f + ground %.0f = %.0f MWp across "
        "%d bins, %d cells floored at Verified) -> %s -- compare this total against "
        "the published evidence atlas's Best estimate for the same run; a mismatch is "
        "a bug, not a footnote.",
        t["mwp_roof"], t["mwp_ground"], t["mwp_best"], t["n_bins"], size_data["n_cells_floored"], out,
    )
    return out


def build_potential_atlas(
    aoi: str, density_dir: Path, potential_cells_path: Path,
    out: Path | None = None, zoom_out_frac: float = 0.0,
) -> Path:
    """The rooftop solar potential map: `potential.roof_potential_cells`' free roof area x the
    measured roof share x the module constant x PVGIS-modelled annual yield. A siting signal
    for FUTURE rooftop solar, not a capacity measurement of existing PV (the module docstring
    of `potential.py` has the definition).

    Three views of the same cells: Potential, Already in use, Sunshine. Already in use leans on
    the score's level, so it is left uncoloured outside the density band that level was
    calibrated over; Potential keeps those cells, where `1 - p` barely moves a number that is
    mostly roof area, and the page says so.
    """
    from earthpv.density import calibrated_density_range
    from earthpv.potential import load_potential

    density_dir = Path(density_dir)
    potential_cells_path = Path(potential_cells_path)
    grid = gpd.read_parquet(density_dir / "grid.geoparquet")
    meta = json.loads((density_dir / "meta.json").read_text())
    title = atlas_config.load(aoi).title
    kwp_module = meta.get("kwp_per_m2_module", 0.18)

    pot = load_potential(potential_cells_path, grid["cell"], aoi, kwp_module)
    edges, share, kwh = pot["edges"], pot["share"], pot["kwh"]
    roof_km2, free_km2, known_km2 = pot["roof_km2"], pot["free_km2"], pot["known_km2"]
    mwp, gwh, mwp_per_km2 = pot["mwp"], pot["gwh"], pot["mwp_per_km2"]

    lo, hi = calibrated_density_range(aoi)
    n_buildings = grid["n_buildings"].to_numpy(float)
    density = n_buildings / grid["cell_area_km2"].clip(lower=1e-9).to_numpy()
    in_domain = (density >= lo) & (density <= hi)

    def bands(values: np.ndarray, digits: int) -> list[float]:
        """Per-band sum over cells, rounded for the page."""
        return [round(float(v), digits) for v in values.sum(axis=0)]

    cells = [
        [round(float(lon), 3), round(float(lat), 3), round(float(y), 1), int(dom),
         [round(float(v), 5) for v in r], [round(float(v), 5) for v in f]]
        for lon, lat, y, dom, r, f in zip(
            grid["lon0"], grid["lat0"], kwh, in_domain, roof_km2, free_km2)
    ]
    bounds_out = [
        round(float(grid.lon0.min()), 3), round(float(grid.lat0.min()), 3),
        round(float(grid.lon0.max()) + 0.1, 3), round(float(grid.lat0.max()) + 0.1, 3),
    ]
    if zoom_out_frac:
        lon_pad = (bounds_out[2] - bounds_out[0]) * zoom_out_frac / 2
        lat_pad = (bounds_out[3] - bounds_out[1]) * zoom_out_frac / 2
        bounds_out = [
            round(bounds_out[0] - lon_pad, 3), round(bounds_out[1] - lat_pad, 3),
            round(bounds_out[2] + lon_pad, 3), round(bounds_out[3] + lat_pad, 3),
        ]

    provinces = []
    regions_path = density_dir / "regions.geoparquet"
    if regions_path.exists():
        reg_regions = _region_rows(gpd.read_parquet(regions_path))
        pts = gpd.GeoDataFrame(
            {"i": np.arange(len(grid))},
            geometry=gpd.points_from_xy(grid.lon_center, grid.lat_center), crs=grid.crs,
        )
        joined = gpd.sjoin(pts, reg_regions[["region_id", "geometry"]], predicate="within")
        n_off = len(grid) - joined["i"].nunique()
        if n_off:
            log.info("%d cells centred in no province: in the totals, not the ranking", n_off)
        for r in reg_regions.itertuples():
            i = joined.loc[joined["region_id"] == r.region_id, "i"].to_numpy()
            dom = i[in_domain[i]]
            provinces.append({
                "name": str(r.name),
                "gwh": bands(gwh[i], 1), "mwp": bands(mwp[i], 1),
                "roof_km2": bands(roof_km2[i], 3), "free_km2": bands(free_km2[i], 3),
                "roof_dom_km2": bands(roof_km2[dom], 3), "free_dom_km2": bands(free_km2[dom], 3),
                "rings": _rings(r.geometry),
            })

    data = {
        "bounds": bounds_out,
        "band_lo": edges,
        "cells": cells,
        "provinces": provinces,
        "cities": [list(c) for c in atlas_config.load(aoi).cities],
        "totals": {
            "gwh": bands(gwh, 1), "mwp": bands(mwp, 1),
            "roof_km2": bands(roof_km2, 3), "free_km2": bands(free_km2, 3),
            "roof_dom_km2": bands(roof_km2[in_domain], 3),
            "free_dom_km2": bands(free_km2[in_domain], 3),
            "known_km2": bands(known_km2, 3),
            "n_roofs": bands(pot["n_roofs"], 0), "n_known": bands(pot["n_known"], 0),
            "sum_p": bands(pot["sum_p"], 0),
            "roof_share": {k: round(share[k], 3) for k in ("central", "low", "high")},
            "n_pv_roofs_measured": share["n_pv_roofs"],
            "kwp_per_m2": kwp_module,
            "mwp_per_km2": round(mwp_per_km2, 4),
            "n_cells": int(len(grid)),
            "n_domain_cells": int(in_domain.sum()),
            "domain_building_share": round(
                float(n_buildings[in_domain].sum() / n_buildings.sum()), 4),
            "kwh_range": [round(float(kwh.min()), 0), round(float(kwh.max()), 0)],
            "n_probes": pot["n_probes"],
        },
    }

    html = POTENTIAL_TEMPLATE.read_text()
    for key, value in {
        "__PV_DATA_JSON__": json.dumps(data, separators=(",", ":")),
        "__PAGE_TITLE__": f"{title} Rooftop Solar Potential",
        "__H1__": f"Where {title} could add rooftop solar",
        "__AOI_TITLE__": title,
        "__LEDE_HTML__": (
            "A simple map from three inputs: <b>how much roof</b> each cell has, <b>how much "
            "of it shows no PV</b> yet, and <b>how much sun</b> it gets. It shows where free "
            "roofs and good irradiance overlap. It is a siting signal, not a forecast: cost, "
            "grid limits, demand, roof structure and shade are all outside it."
        ),
    }.items():
        html = html.replace(key, value)

    out = Path(out) if out else density_dir / f"{aoi}_pv_potential_atlas.html"
    out.write_text(_assert_no_placeholders(html, out.name))
    log.info(
        "Wrote potential map (%.0f GWh/yr, %.0f MWp at roof share %.3f; "
        "%.0f of %.0f km2 free) -> %s",
        gwh.sum(), mwp.sum(), share["central"], free_km2.sum(), roof_km2.sum(), out,
    )
    return out
