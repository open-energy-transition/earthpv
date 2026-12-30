"""The quality checklist on every evidence atlas (owner, 2026-11-19): which of the pipeline's
checks a country has passed, which are under way and which are still open, so a reader sees
what stands behind the figures and what the badge is waiting for.

Sixteen checks in five stages, in the order a country goes through them: detection from
space, ground truth from the map, checks by people, the installations below 400 m2, and
checks independent of the model. Each carries the quality level that needs it
(`docs/atlas-quality-levels.md`, `scripts/build_atlas_pages.CRITERIA`), or none where it is a
step towards one (the two reviews) or context (official figures).

Every status is read from something on record, never typed: the page's own data block
(`totals`), the country's atlas config (`validation` declarations), its calibration table,
the reviews' records (`results/<aoi>_{oversize,large}_review/review.csv`: verdicts given on
Sentinel-2, outcomes recorded in JOSM, outlines mapped in OpenStreetMap since), the
checkpoint decision (`results/<aoi>_checkpoint_decision.json`), the plausibility check
(`<density>/plausibility.csv`), the rooftop classifier's random-cell log and the glint
coverage (`results/glint_coverage/<aoi>.json`, scripts/glint_coverage.py). Where no file
holds the answer (how the five countries run before the held-out rule got their model), the
country's config says it under `quality: {<check>: {status, note}}`, which replaces the
derived row. The section opens with the mapping wheel's turn count and the state of the models
(`earthpv.turns`). Because verdicts and declarations change without a rebuild,
scripts/patch_atlas_leads.py and scripts/retemplate_atlas.py recompute the checklist every
time they touch a page.

Statuses: `done`; `warn` (done, with flags a reader should know about); `partial` (under
way); `todo` (not yet); `na` (does not apply, left out of the count).
"""

from __future__ import annotations

import csv
import datetime as dt
import html
import json
import re
from pathlib import Path

from earthpv import atlas_config, turns

TIERS = ("bronze", "silver", "gold")
TIER_NAME = {"bronze": "Bronze", "silver": "Silver", "gold": "Gold"}
STATUS_TEXT = {"done": "Done", "warn": "Done, with flags", "partial": "In progress",
               "todo": "Not yet", "na": "Does not apply"}
STAGES = (
    ("detection", "Detection from space"),
    ("map", "Ground truth from the map"),
    ("people", "Checked by people"),
    ("small", "Installations below 400 m&sup2;"),
    ("independent", "Independent checks"),
)
# id: (stage, label, the level that needs it). The ids are the keys of a config's `quality`
# block (atlas_config.QUALITY_CHECKS lists the same ids).
CHECKS = {
    "model": ("detection", "Model trained on the local map", "bronze"),
    "imagery": ("detection", "Imagery over every populated cell", "bronze"),
    "precision": ("detection", "Model outlines priced by measured precision", "bronze"),
    "plausibility": ("detection", "Plausibility check on every region", "bronze"),
    "osm": ("map", "Hand-mapped solar counted once", "bronze"),
    "ground_truth": ("map", "Local ground truth", "silver"),
    "leads": ("map", "Mapping leads drawn up", "bronze"),
    "blobs": ("people", "Very large outlines judged (solar farm review)", None),
    "large_review": ("people", "Large installations reviewed and mapped in JOSM", None),
    "leads_mapped": ("people", "A third of the large leads checked", "silver"),
    "retrained": ("people", "Model retrained on the checked leads", "silver"),
    "small": ("small", "Installations below 400 m&sup2; estimated", "gold"),
    "small_holds": ("small", "That estimate holds up against ground truth", "gold"),
    "roofclf_checked": ("small", "Rooftop estimate checked by people", "gold"),
    "glint": ("independent", "Solar glint measured on the large installations", "gold"),
    "official": ("independent", "Set beside official figures", None),
}
assert set(CHECKS) == set(atlas_config.QUALITY_CHECKS)

LEVELS_URL = "https://open-energy-transition.github.io/earthpv/atlas-quality-levels/"
HELP_URL = "https://open-energy-transition.github.io/earthpv/contribute/"
# The random-cell log of the rooftop classifier (docs/methods/roofclf-national-validation.md);
# Pakistan's predates the per-country name.
ROOFCLF_LOG = {"pakistan": Path("results/roofclf_random_validation_log.csv")}
BADGE = re.compile(r'class="vscore vscore--([a-z]+)"[^>]*?(?:data-earned="([a-z]+)")?>')


def _n(x) -> str:
    return f"{int(x):,}"


def _plural(n: int, one: str, many: str | None = None) -> str:
    return f"{_n(n)} {one if n == 1 else (many or one + 's')}"


def _date(iso: str | None) -> str:
    """'2026-10-25' -> '25 October 2026'; anything else unchanged."""
    try:
        d = dt.date.fromisoformat(str(iso)[:10])
    except (TypeError, ValueError):
        return html.escape(str(iso or ""))
    return f"{d.day} {d:%B %Y}"


def _strip_tags(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<br\s*/?>", " ", s)).strip()


# How the two reviews are done (owner, 2026-11-20): the very large outlines judged on the
# Sentinel-2 imagery the model saw, the large ones reviewed in JOSM while mapping, so that no
# verdict rests on imagery the project may not use.
BLOB_HOW = ("They are judged on the Sentinel-2 imagery the model saw, or mapped; one not yet "
            "judged counts only once it is mapped.")
LARGE_HOW = ("They are reviewed in JOSM and the real ones mapped in OpenStreetMap, which then "
             "counts them; one not yet mapped is priced by the measured share of real outlines "
             "of its size.")


def leads_need(min_m2: float) -> str:
    """What the Silver lead rule asks for, as the checklist says it."""
    return (f"Not recorded yet. Needed: a third of the leads of {min_m2 / 1e4:g} ha and up "
            "reviewed in JOSM, the real ones mapped in OpenStreetMap, and a third of the very "
            "large outlines judged on Sentinel-2 or mapped.")


def _review(aoi: str, kind: str) -> dict | None:
    """What a review has settled: `kind` oversize (solar farm review, above the merge cap) or
    large (10,000 m2 up to the cap). Each outline counts once, in this order: `mapped` (in
    OpenStreetMap since the draw, by the pull `apply` last read, or marked mapped in JOSM);
    a verdict on a Sentinel-2 page (`s2_pv`, `s2_not`; review.csv's `imagery` says so) or on a
    review page before 2026-11-20 (`page_pv`, `page_not`); `josm_not`, found not solar in
    JOSM; `unsure`. `checked` is all but the last. None when the country has no review."""
    p = Path("results") / f"{aoi}_{kind}_review" / "review.csv"
    if not p.exists():
        return None
    keys = ("mapped", "s2_pv", "s2_not", "page_pv", "page_not", "josm_not", "unsure")
    n = dict.fromkeys(("queue", *keys), 0)
    with p.open(newline="") as f:
        for r in csv.DictReader(f):
            v, j = (r.get("verdict") or "").strip(), (r.get("josm") or "").strip()
            src = "s2" if (r.get("imagery") or "").startswith("Sentinel-2") else "page"
            n["queue"] += 1
            if (r.get("osm") or "").strip() == "mapped" or j == "mapped":
                n["mapped"] += 1
            elif v in ("pv", "not_pv"):
                n[f"{src}_{'pv' if v == 'pv' else 'not'}"] += 1
            elif j in ("not_pv", "bright_roof"):
                n["josm_not"] += 1
            elif "unsure" in (v, j):
                n["unsure"] += 1
    n["checked"] = sum(n[k] for k in keys[:-1])
    return n


def _review_row(r: dict | None, how: str) -> tuple[str, str]:
    if r is None:
        return "todo", "No review on record for this run yet."
    q, done = r["queue"], r["checked"]
    if q == 0:
        return "na", "The model drew no outline of this size."

    def pair(pv, no, where):  # both counts whenever either is there, as pages always showed
        return f"{_n(pv)} judged solar and {_n(no)} not solar {where}" if pv or no else ""

    parts = [f"{_n(r['mapped'])} mapped in OpenStreetMap" if r["mapped"] else "",
             pair(r["s2_pv"], r["s2_not"], "on Sentinel-2"),
             pair(r["page_pv"], r["page_not"], "on the earlier review page"),
             f"{_n(r['josm_not'])} found not solar in JOSM" if r["josm_not"] else "",
             f"{_n(r['unsure'])} unsure" if r["unsure"] else ""]
    split = "; ".join(x for x in parts if x)
    if done == q:
        return "done", f"All {_n(q)} checked: {split}."
    if done:
        return "partial", f"{_n(done)} of {_n(q)} checked: {split}. {how}"
    return "todo", f"None of the {_n(q)} checked yet. {how}"


def _model(aoi: str) -> tuple[str, str]:
    p = Path("results") / f"{aoi}_checkpoint_decision.json"
    if not p.exists():
        return "todo", "No record of how this page's model was chosen."
    d = json.loads(p.read_text())
    s, reason, winner = d.get("scores") or {}, d.get("reason") or "", d.get("winner")

    def found(key):
        m = s.get(key) or {}
        m = m.get("matched") or m
        return m.get("detected_ge500"), m.get("installations_ge500")

    (dl, n), (dv, _) = found("local"), found("v5")
    if winner in ("local", "v5") and None not in (dl, dv, n):
        counts = (f"in a region held out from training it found {_n(dl if winner == 'local' else dv)} "
                  f"of {_n(n)} mapped installations of 500 m&sup2; and up, against "
                  f"{_n(dv if winner == 'local' else dl)} for the "
                  f"{'general' if winner == 'local' else 'localized'} model")
        if winner == "v5":
            return "done", (f"A general model, kept over one trained on the solar mapped here: "
                            f"{counts}.")
        if "pixel IoU differs" in reason:
            return "done", (f"Trained on the solar mapped here: {counts}, a tie it won on how "
                            "closely its outlines match the mapped ones.")
        if "tie goes to the localized" in reason:
            return "done", f"Trained on the solar mapped here: {counts}, a tie, which goes to it."
        return "done", f"Trained on the solar mapped here and kept: {counts}."
    return "done", "Trained on the solar mapped here, and chosen on its mapped installations."


def _calibration_table(aoi: str) -> dict:
    p = Path("configs/calibration") / f"{aoi}_candidate_precision.yaml"
    if not p.exists():
        return {}
    import yaml

    try:
        return yaml.safe_load(p.read_text()) or {}
    except Exception:  # noqa: BLE001 - a malformed table must not break the page
        return {}


def _plausibility(density_dir: Path | None, rooftop: bool) -> tuple[str, str]:
    p = Path(density_dir) / "plausibility.csv" if density_dir else None
    if p is None or not p.exists():
        return "todo", "No record of the check for this page's run."
    with p.open(newline="") as f:
        status = [(r.get("status") or "").strip() for r in csv.DictReader(f)]
    n, fail, sus = len(status), status.count("fail"), status.count("suspect")
    if n == 0:
        return "todo", "The run has no regions to check."
    if not fail and not sus:
        return "done", (f"All {_n(n)} regions pass: no implausible share of ground-mounted "
                        "capacity, no single cell carrying a region.")
    flagged = " and ".join(x for x in (f"{_n(fail)} fail" if fail else "",
                                       f"{_n(sus)} look suspect" if sus else "") if x)
    return "warn", (f"{_n(n - fail - sus)} of {_n(n)} regions pass; {flagged}, on a high share "
                    "of ground-mounted capacity or one cell carrying a region"
                    + ("" if rooftop else ": with no rooftop estimate below 400 m&sup2;, "
                       "most rooftop capacity is missing from the share") + ".")


def _roofclf_log(aoi: str) -> tuple[int, int] | None:
    p = ROOFCLF_LOG.get(aoi, Path("results") / f"{aoi}_roofclf_random_validation_log.csv")
    if not p.exists():
        return None
    with p.open(newline="") as f:
        rows = list(csv.DictReader(f))
    return len(rows), sum(1 for r in rows if (r.get("n_real") or "").strip())


def register_fit(aoi: str, rooftop: bool) -> dict:
    """The register fit behind a roof-area half (scripts/sub400_band.py fit), only when it is
    the fit the page prices with: its constant must be the config's (Germany's page keeps
    0.03493 from another building list while its newer VIDA refit reads 0.03208)."""
    acfg = atlas_config.load(aoi)
    band_fit = Path("results") / "sub400_band" / f"{aoi}_fit.json"
    band = (json.loads(band_fit.read_text()) if rooftop and band_fit.exists()
            and acfg.small_rooftop_method == "roof_area" else {})
    page_k = acfg.small_rooftop_kwp_per_m2
    if isinstance(page_k, dict):
        # One constant per region: every region's constant must be the fit's.
        fit_k = band.get("kwp_per_m2_by") or {}
        if set(fit_k) != set(page_k) or any(abs(float(fit_k[r]) - float(page_k[r])) > 5e-6
                                            for r in page_k):
            return {}
    elif band and abs(float(band.get("kwp_per_m2") or 0.0) - float(page_k or 0.0)) > 5e-6:
        return {}
    return band


def checklist(aoi: str, totals: dict, shown: str, earned: str,
              density_dir: Path | None = None, farm_areas: bool = False) -> list[dict]:
    """The checks for one page: dicts of id, stage, label, tier, status, detail (HTML).
    `farm_areas`: the page carries farm calibration areas (`calibBoxes[].farm`), which makes
    farm ground PV relevant there even before its detector runs."""
    from earthpv import atlas

    cfg = atlas_config.load(aoi)
    T = totals or {}
    table = _calibration_table(aoi)
    leads = T.get("leads") or {}
    blob_r, large_r = _review(aoi, "oversize"), _review(aoi, "large")
    rooftop = bool((T.get("small_rooftop_status") or {}).get("measured"))
    ground = bool((T.get("small_ground_status") or {}).get("measured"))
    rows = {}

    rows["model"] = _model(aoi)

    proc, country = T.get("n_cells_processed"), T.get("n_cells_country")
    med = (T.get("imagery_dates") or {}).get("median")
    if proc:
        rows["imagery"] = ("done", (
            f"{_n(proc)} of the {_n(country or proc)} cells of 0.1&deg; inside the border imaged"
            + (f", the median scene taken on {_date(med)}" if med else "")
            + ". The cells left out, hatched on the map, hold too few buildings and no "
              "mapped solar."))
    else:
        rows["imagery"] = ("todo", "No record of the imaged cells.")

    rn = int(table.get("recall_reference_n") or 0)
    if not table:
        rows["precision"] = ("todo", "No calibration table for this run.")
    elif rn:
        rows["precision"] = ("done", (
            "Each size and placement class is priced by the share of the model's outlines "
            f"that turned out real, with recall measured on {_n(rn)} mapped installations."))
    else:
        rows["precision"] = ("warn", (
            "Each size and placement class is priced by the share of the model's outlines "
            "that turned out real, but with no recall reference, so the model's figure is a "
            "floor."))

    rows["plausibility"] = _plausibility(density_dir, rooftop)

    osm_n = T.get("osm_n")
    as_of = (T.get("polygons") or {}).get("osm_as_of") or leads.get("osm_as_of")
    rows["osm"] = (("done", f"{_n(osm_n)} solar installations from OpenStreetMap"
                    + (f", as of {_date(as_of)}" if as_of else "")
                    + ", dissolved so a plant and the panels mapped inside it count once.")
                   if osm_n is not None else ("todo", "No hand-mapped solar on record."))

    # Areas in use where the config lists them (India's two are registered, not used), else
    # the page's own count.
    rule1 = (sum(1 for b in cfg.calibration_boxes if b["status"] == "rule1" and b["used"])
             if cfg.calibration_boxes else int(T.get("n_calib_rule1") or 0))
    boxes = len(cfg.calibration_boxes) or int(T.get("n_calib_boxes") or 0)
    gt = []
    if rn:
        gt.append(f"{_n(rn)} mapped installations as the model's recall reference")
    if rule1:
        gt.append(f"{_plural(rule1, 'calibration area')} mapped completely and in use")
    if gt:
        rows["ground_truth"] = ("done", "; ".join(gt).capitalize() + ".")
    elif earned in ("silver", "gold") and cfg.validation_note:
        rows["ground_truth"] = ("done", _strip_tags(cfg.validation_note))
    elif boxes:
        rows["ground_truth"] = ("partial", (
            f"{_plural(boxes, 'calibration area')} registered; none is declared complete and "
            "in use yet."))
    else:
        rows["ground_truth"] = ("todo", (
            "No calibration area mapped completely, and no recall reference yet."))

    # Every lead file is offered to mappers (owner, 2026-12-11).
    if leads:
        rows["leads"] = ("done", leads_detail(leads))
    else:
        rows["leads"] = ("todo", "No leads drawn up yet.")

    # Verdicts are given on Sentinel-2 alone, and the large leads are reviewed in JOSM while
    # mapping (owner, 2026-11-20): no verdict rests on imagery the project may not use.
    rows["blobs"] = _review_row(blob_r, BLOB_HOW)
    rows["large_review"] = _review_row(large_r, LARGE_HOW)

    lr = atlas.leads_retrained(aoi)
    if lr["mapped"]:
        bs = lr["blobs_share"]
        rows["leads_mapped"] = ("done", (
            f"Recorded on {_date(lr['date'])}: {lr['share']:.0%} of the leads"
            + (f" and {bs:.0%} of the very large outlines" if bs != lr["share"]
               else " and of the very large outlines")
            + f" of the {_date(lr['leads'])} lead file."))
    else:
        # The share counts the leads of 1 ha and up and the blobs (owner, 2026-11-19): exactly
        # the outlines of the two reviews, so what they have settled is the progress.
        seen = [f"{_n(r['checked'])} of {_n(r['queue'])} {what} "
                f"({100 * r['checked'] // r['queue']}%)"   # down: 99%, not 100%
                for r, what in ((blob_r, "very large outlines"), (large_r, "large installations"))
                if r and r["queue"] and r["checked"]]
        need = leads_need(atlas.LEAD_RULE_MIN_M2)
        rows["leads_mapped"] = (("partial", f"{need} Checked so far: {' and '.join(seen)}.")
                                if seen else ("todo", need))
    if lr["retrained"]:
        rows["retrained"] = ("done", f"{html.escape(lr['model'])}, recorded on {_date(lr['date'])}.")
    elif lr["mapped"]:
        rows["retrained"] = ("todo", "The leads are checked; the retrain on them is still to come.")
    else:
        rows["retrained"] = ("todo", "Comes once the leads are checked.")

    # roofclf's size floor (`sub400-capacity`, scripts/roofclf_size_floor_test.py): rooftop
    # PV on roofs under it is not measured, so the rooftop half is not whole.
    floors = [float(f) for f in (T.get("small_rooftop_status") or {}).get("size_floor_m2") or []]
    floor_note = ("" if not rooftop or not any(floors) else
                  f" Rooftop PV on roofs under {max(floors):,.0f} m&sup2; is not measured: the "
                  "building score prices it no better than roof area alone."
                  if len(set(floors)) == 1 else
                  f" Rooftop PV on roofs under {max(floors):,.0f} m&sup2; is not measured in "
                  "the denser cells.")
    # Farm arrays count only where they are relevant (owner, 2026-12-17): where the farm
    # detector ran, where farm calibration areas are mapped, or where the config says they
    # matter and are not measured yet. As the template's GROUND_RELEVANT.
    ground_relevant = ground or farm_areas or cfg.farm_ground_relevant or bool(
        (T.get("small_ground_status") or {}).get("relevant"))
    if rooftop and ground:
        rows["small"] = ("partial" if floor_note else "done",
                         "Rooftop and farm arrays below 400 m&sup2; are estimated." + floor_note)
    elif rooftop and not ground_relevant:
        rows["small"] = ("partial" if floor_note else "done",
                         "Rooftops below 400 m&sup2; are estimated." + floor_note)
    elif rooftop or ground:
        have, lack = (("Rooftops", "farm arrays") if rooftop else ("Farm arrays", "rooftops"))
        rows["small"] = ("partial", f"{have} below 400 m&sup2; are estimated; {lack} below "
                                    "400 m&sup2; are not measured." + floor_note)
    else:
        rows["small"] = ("todo", (
            "Not measured: nothing below 400 m&sup2; is estimated yet. Calibration areas "
            "mapped panel by panel, or a register, are what would price it."))

    acfg = atlas_config.load(aoi)
    band = register_fit(aoi, rooftop)
    if earned == "gold":
        rows["small_holds"] = ("done", "Judged to hold up, by the owner.")
    elif band.get("loo_median_ape") is not None:
        # Roof area priced against a register (scripts/sub400_band.py fit): every
        # municipality left out in turn and predicted from the others is the measured check.
        within = (f" in its {acfg.small_rooftop_constant_per}"
                  if acfg.small_rooftop_constant_per else "")
        rows["small_holds"] = ("partial", (
            f"Measured against the register: each of {_n(band['n_municipalities'])} areas "
            f"predicted from all the others{within} is off by "
            f"{100 * band['loo_median_ape']:.0f}% at the median "
            f"({100 * band['loo_weighted_ape']:.0f}% weighted by capacity). Not yet judged "
            "by the owner."))
    elif rooftop or ground:
        rows["small_holds"] = ("todo", (
            "Not yet judged against its own ground truth: each mapped area left out in turn, "
            "or a register's local totals."))
    else:
        rows["small_holds"] = ("todo", "Needs an estimate below 400 m&sup2; first.")

    log = _roofclf_log(aoi)
    if rooftop and acfg.small_rooftop_method == "roof_area":
        # Roofband, roof area priced against a register (`small_rooftop: roof_area`): no
        # classifier scored
        # any roof, so there are no flagged roofs for people to review; its check is the
        # register's local totals (`small_holds`).
        rows["roofclf_checked"] = ("na", (
            "The rooftop estimate below 400 m&sup2; is roofband, roof area priced against a "
            "register, "
            "not a classifier, so there are no flagged roofs to review."))
    elif earned == "gold":
        rows["roofclf_checked"] = ("done", "Random cells and point data checked by people.")
    elif not rooftop:
        rows["roofclf_checked"] = ("todo", "Needs a rooftop estimate below 400 m&sup2; first.")
    elif log and log[1]:
        # Reviewed cells only: the log also lists draws for models that were never published.
        rows["roofclf_checked"] = ("partial", (
            f"{_plural(log[1], 'cell')} drawn at random reviewed on imagery; the inspection of "
            "every building's score as points is not recorded yet."))
    else:
        rows["roofclf_checked"] = ("todo", (
            "No cell drawn at random has been reviewed on imagery yet, and the inspection of "
            "every building's score as points is not recorded either."))

    g = atlas.glint_surveyed(aoi)
    cov_p = Path("results") / "glint_coverage" / f"{aoi}.json"
    cov = json.loads(cov_p.read_text()) if cov_p.exists() else None
    if g["met"]:
        rows["glint"] = ("done", (
            f"{_n(g['measured'])} of the {_n(g['eligible'])} installations of 1 ha and up "
            f"mapped in OpenStreetMap measured ({_n(g['required'])} needed), recorded on "
            f"{_date(g['date'])}."))
    elif cov:
        m, e, r = cov["measured"], cov["eligible"], cov["required"]
        rows["glint"] = ("partial", (
            f"{_n(m)} of the {_n(e)} installations of 1 ha and up mapped in OpenStreetMap "
            f"measured, {_n(r)} needed: "
            + ("enough, not yet recorded." if cov.get("met") else "more to measure.")))
    else:
        rows["glint"] = ("todo", "No glint survey of the large installations yet.")

    refs = T.get("references") or []
    if isinstance(refs, list) and refs:
        names = []
        for r in refs:
            nm = html.escape(str(r.get("name") or r.get("publisher") or ""))
            if nm and nm not in names:
                names.append(nm)
        regional = any(r.get("regions") for r in refs)
        listed = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
        rows["official"] = ("done", (
            f"Drawn beside {listed}" + (", nationally and by region" if regional else "")
            + "; never used to tune or score the estimate."))
    else:
        rows["official"] = ("todo", "No official or published figure found to set beside it.")

    # What no file records, the country's config says (`quality` in configs/atlas/<aoi>.yaml).
    for cid, status, note in cfg.quality:
        rows[cid] = (status, note)

    return [{"id": cid, "stage": stage, "label": label, "tier": tier,
             "status": rows[cid][0], "detail": rows[cid][1]}
            for cid, (stage, label, tier) in CHECKS.items()]


def summary(items: list[dict], shown: str) -> str:
    """One sentence: the level shown, how many checks are done, what the next level needs."""
    counted = [c for c in items if c["status"] != "na"]
    done = sum(c["status"] in ("done", "warn") for c in counted)
    under = sum(c["status"] == "partial" for c in counted)
    out = (f"<b>This atlas shows {TIER_NAME.get(shown, shown.title())}.</b> "
           f"{_n(done)} of {_n(len(counted))} checks done"
           + (f", {_n(under)} under way" if under else "") + ".")
    for tier in TIERS[TIERS.index(shown) + 1:] if shown in TIERS else ():
        open_ = [c["label"] for c in items if c["tier"] == tier
                 and c["status"] not in ("done", "warn", "na")]
        if open_:
            first = open_[0][0].lower() + open_[0][1:]
            rest = [s[0].lower() + s[1:] for s in open_[1:]]
            listed = first if not rest else ", ".join([first, *rest[:-1]]) + " and " + rest[-1]
            out += f" {TIER_NAME[tier]} still needs: {listed}."
            break
    return out


def leads_detail(leads: dict) -> str:
    """The "Mapping leads drawn up" row's text, from the page's `totals.leads`: every lead
    file is offered to mappers (owner, 2026-12-11), the confirmed file first, then the
    model's unchecked leads and very large outlines. scripts/patch_atlas_all_leads.py
    rewrites this row alone on a published page."""
    nb = (leads.get("blobs") or {}).get("n", 0)
    nc = (leads.get("confirmed") or {}).get("n", 0)
    as_of = f" as of {_date(leads.get('osm_as_of'))}" if leads.get("osm_as_of") else ""
    if "n" not in leads:
        return (f"{_n(nc)} very large outlines a person judged solar that OpenStreetMap does "
                f"not have{as_of}, in the downloads below. The model's other leads are not "
                "drawn up yet.")
    return (f"{_n(leads['n'])} leads" + (f" and {_n(nb)} very large outlines" if nb else "")
            + f" that OpenStreetMap does not have{as_of}, in the downloads below"
            + (f", after the {_n(nc)} a person has judged solar." if nc else "."))


def checklist_html(aoi: str, totals: dict, badge_html: str,
                   density_dir: Path | None = None, today: str | None = None,
                   farm_areas: bool = False) -> str:
    """The checklist section's body, from the page's `totals` and its badge (the tier shown,
    and the tier earned where the badge shows a lower one)."""
    m = BADGE.search(badge_html or "")
    shown = m.group(1) if m else "bronze"
    earned = (m.group(2) or m.group(1)) if m else shown
    items = checklist(aoi, totals, shown, earned, density_dir, farm_areas)
    today = today or dt.date.today().isoformat()
    rooftop = bool(((totals or {}).get("small_rooftop_status") or {}).get("measured"))
    parts = [turns.section_html(aoi, totals, farm_areas, register_fit(aoi, rooftop)),
             f'<p class="qa-sum">{summary(items, shown)}</p>', '<div class="qa-grid">']
    for stage, title in STAGES:
        rows = [c for c in items if c["stage"] == stage]
        parts.append(f'<div class="qa-stage"><div class="qa-h">{title}</div><ul class="qa-list">')
        for c in rows:
            tier = (f'<span class="qa-tier qa-tier--{c["tier"]}" title="Needed for '
                    f'{TIER_NAME[c["tier"]]}">{TIER_NAME[c["tier"]]}</span>'
                    if c["tier"] else "")
            parts.append(
                f'<li class="qa-row qa--{c["status"]}" data-check="{c["id"]}">'
                '<span class="qa-ic" aria-hidden="true"></span>'
                f'<div class="qa-main"><div class="qa-lb">{c["label"]}{tier}</div>'
                f'<div class="qa-dt">{c["detail"]}</div></div>'
                f'<span class="qa-st">{STATUS_TEXT[c["status"]]}</span></li>')
        parts.append("</ul></div>")
    parts.append("</div>")
    parts.append(
        f'<p class="qa-foot">As of {_date(today)}. A tag names the level that needs a check; '
        f'<a href="{LEVELS_URL}" target="_blank" rel="noopener">what the levels mean</a> &middot; '
        f'<a href="{HELP_URL}" target="_blank" rel="noopener">how to help</a>.</p>')
    return "\n".join(parts)
