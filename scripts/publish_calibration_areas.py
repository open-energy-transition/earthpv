#!/usr/bin/env python
"""Publish every calibration area's boundary as a small static GeoJSON, for the atlas's
"Open in JOSM / iD" buttons.

The boundaries live in `data/labels/`, which is gitignored, so an outside mapper could not
get one without a clone, the data folder and Python. The atlas embeds its areas too, but
rounded to 3 decimals (about 100 m, `atlas._rings`): a map marker, not a line anyone can
map to. This writes, under `docs/assets/labels/calibration_areas/` (committed, served by
Pages with `Access-Control-Allow-Origin: *`):

- `<aoi>/<stem>.geojson`: one area, one feature, coordinates to 7 decimals (OSM's own
  precision). JOSM's Remote Control `import` and iD's `#gpx=` load it from its URL, and
  both pick the format from the `.geojson` extension, so the name must keep it.
- `<aoi>.geojson`: every area of that AOI, which the atlas fetches at runtime by its AOI
  key. Runtime rather than embedded, because `scripts/retemplate_atlas.py` moves a page
  onto a new template without touching its data: a new candidate reaches every atlas the
  next time this runs, with no rebuild. Every configured or published AOI gets one, empty
  if it has no areas, so the page's fetch never 404s.

Three kinds of area:

- `calibration`: a box listed in `configs/atlas/<aoi>.yaml` (`calibration_boxes`), with that
  config's name and status. Drawn and clickable on the atlas.
- `candidate`: `candidate_quadrats/*_candidate.geojson`, minus any already registered and
  any screened out (the rejection register, plus Box 18's three stale-imagery rejects,
  which predate it). Proposed, never mapped; drawn hollow.
- `unlisted`: a registered quadrat the config does not list. Not drawn, since its status
  is a human decision the config has not recorded; published so the atlas's "Propose
  area" overlap check sees every existing quadrat, as `new_calibration_quadrat.py`'s does.

On an atlas where either small-installation instrument is unmeasured the candidates are
also ranked, `priority` 1..N, and the first carries `start_here`, which the atlas draws as a
star. That is every Bronze atlas (no calibration yet, read from the page's own badge as
`build_atlas_pages.tier_of` does), and a Gold or Silver one whose own totals say `roofclf`
(rooftop PV below 400 m2) or `groundclf` (farm ground PV) has not run, read as the page
reads them (`unmeasured_instruments`). The order: the purposive start-here boxes
(`propose_calibration_candidates.py --priority`: dense, most roof in large buildings) by
large-roof area, then the sampled ones from the densest down, farm boxes last; where only
farm ground PV is unmeasured (Pakistan), the farm boxes first, since they are what would
measure it. Ranked here rather than when drawn, so once the starred box is registered the
star moves on to the next one by itself.
A country config's `start_here` (`configs/atlas/<aoi>.yaml`) puts that candidate first and
ranks the country's candidates on any atlas, Bronze or not: which box to map first is then
a judgement the config records (Yemen: the PV-rich town box with the most panels on Esri
imagery, 2026-10-29). `start_here: none` keeps the order and stars nothing (Yemen from
2026-10-31 to 2026-12-03). A config's `mapping_order` lists the candidates that lead the
order (after `start_here`), in its order, each with an optional `why`, the sentence its popup
gives for its place: Yemen's second wave of random boxes, sparsest first (2026-12-03).

Every feature carries `do_not_upload`, and only whitelisted properties: a boundary's own
properties include local paths (`source_geojson`, `labels_file`) that do not belong on a
public site. No timestamps, so a re-run with nothing new produces no diff.

    pixi run calib-publish
    python scripts/publish_calibration_areas.py --dry-run
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from shapely.geometry import mapping  # noqa: E402

from earthpv import atlas, atlas_config, roofclf  # noqa: E402
from earthpv.labels import geodesic_area_m2  # noqa: E402

LABELS = Path("data/labels")
CONFIGS = Path("configs/atlas")
OUT = Path("docs/assets/labels/calibration_areas")
PAGES = Path("docs/assets/interactive")
PAGE_AOI = re.compile(r"(.+?)_(?:pv_)?evidence_atlas\.html$")   # as retemplate_atlas.aoi_of
# The flat `data/labels/` directory is Pakistan's (see `atlas.calib_boundary_path`); every
# other AOI keeps its quadrats, and its candidates, under `data/labels/<aoi>/`.
FLAT_AOI = "pakistan"
# Offered in every popup; outside Pakistan with `--aoi`, which points it at that AOI's
# own labels directory, admin files and country.
REGISTER_SCRIPT = "scripts/new_calibration_quadrat.py"
REJECT_REGISTER = Path("results/calibration_rejected_regions.csv")
# Box 18 (docs/issues/pakistan-calibration-boxes.md): screened and dropped for stale imagery
# before the rejection register existed. Their files stay in candidate_quadrats/ as a record
# of what was screened out, not as pending work.
SCREENED_OUT = {"mardan_periurban_calib_2km", "shikarpur_periurban_calib_2km",
                "sialkot_periurban_calib_2km"}
# Same text as scripts/export_calibration_quadrats_geojson.py, so a mapper sees one warning.
DO_NOT_UPLOAD = "earthpv calibration reference layer - do not upload to OSM"
DECIMALS = 7
BOUNDARY = "_boundary.geojson"
CANDIDATE = "_candidate.geojson"
# propose_calibration_candidates.PRIORITY_SELECTION starts with this.
PURPOSIVE = "purposive"
# propose_calibration_candidates.py --bright (BRIGHT_SELECTION there)
BRIGHT = "purposive: roofs brighter in NIR/SWIR"
# propose_calibration_candidates.TOWN_SELECTION starts with this; `_t<k>` is the draw order.
TOWNS = "random town boxes"
TOWN_K = re.compile(r"_t(\d+)[a-h]?_calib_")
BRONZE_BADGE = 'class="vscore-tier">Bronze<'
DATA_BLOCK = re.compile(r'<script id="pv" type="application/json">(.*?)</script>', re.S)


def _round(coords):
    if isinstance(coords[0], (int, float)):
        return [round(float(c), DECIMALS) for c in coords[:2]]
    return [_round(c) for c in coords]


def _props(path: Path) -> dict:
    """The first feature's own properties, or none (a JOSM-drawn file may carry none)."""
    feats = json.loads(path.read_text()).get("features") or [{}]
    return feats[0].get("properties") or {}


def _feature(path: Path, stem: str, name: str, kind: str, status: str, extra: dict) -> dict:
    geom = roofclf.load_boundary(path)
    g = mapping(geom)
    props = {"id": stem, "name": name, "kind": kind, "status": status,
             "area_km2": round(geodesic_area_m2(geom) / 1e6, 3)}
    props.update({k: v for k, v in extra.items() if v not in (None, "")})
    props["do_not_upload"] = DO_NOT_UPLOAD
    return {"type": "Feature", "id": stem, "properties": props,
            "geometry": {"type": g["type"], "coordinates": _round(g["coordinates"])}}


def _rejected() -> set[str]:
    """Names recorded by `new_calibration_quadrat.py --reject` (its `--name`, no size tag)."""
    if not REJECT_REGISTER.exists():
        return set()
    with REJECT_REGISTER.open(newline="") as fh:
        return {r["name"] for r in csv.DictReader(fh) if r.get("name")}


def _label(stem: str) -> str:
    return roofclf.quadrat_label(stem).replace("_", " ").title()


def _priority_key(f: dict, farm_first: bool = False) -> tuple:
    """Town boxes drawn at random (`--towns`) first, in draw order, so that whichever of them
    get mapped first are still a random sample of towns; then start-here boxes, by roof area
    in large buildings (`--pv-rich` boxes, which carry none, by their count of likely-PV
    roofs); then the rest densest first; then bright-roof boxes (`--bright`), by the
    classifier's score mass on their bright roofs; farm boxes
    (`propose_calibration_candidates.py --farmland`) last, by cropland share. A 9 km2 farm
    box is a longer job for a different instrument, and ranking it among the building boxes
    would reorder those every time farm candidates are drawn. `farm_first` puts the farm
    boxes ahead instead, for an atlas whose rooftop half is measured and farm half is not."""
    p = f["properties"]
    if str(p.get("selection", "")).startswith(TOWNS) and (m := TOWN_K.search(p["id"])):
        return (-0.5, int(m.group(1)), p["id"])
    if str(p.get("selection", "")).startswith(BRIGHT):
        # After the sampled building boxes, so they never take the star by default: they
        # measure one known bias, and the popup has no wording for them yet. Biggest
        # exposure first.
        return (1.5, -(p.get("screen_bright_score_mass_m2") or 0), p["id"])
    if str(p.get("selection", "")).startswith(PURPOSIVE):
        return (0, -(p.get("own_large_roof_m2") or 0), -(p.get("own_likely_pv_roofs") or 0),
                p["id"])
    if roofclf.FARM_QUADRAT_INFIX in p["id"]:
        return (-1 if farm_first else 2, -(p.get("own_crop_frac") or 0), p["id"])
    return (1, -(p.get("own_density_bldg_km2") or p.get("density_bldg_km2") or 0), p["id"])


def rank_candidates(feats: list[dict], first: str = "", farm_first: bool = False,
                    star: bool = True, order: tuple = ()) -> list[dict]:
    """`priority` 1..N on the candidates, `start_here` on the first unless `star` is off,
    candidates in that order; `first` (a candidate's id) leads whatever the ranking says,
    then the ids in `order` (a config's `mapping_order`), in that order, then the ranking."""
    pos = {stem: i for i, stem in enumerate(order)}
    cands = sorted((f for f in feats if f["properties"]["kind"] == "candidate"),
                   key=lambda f: (f["id"] != first, pos.get(f["id"], len(pos)),
                                  _priority_key(f, farm_first)))
    for i, f in enumerate(cands, 1):
        p = f["properties"]
        tail = {k: p.pop(k) for k in ("note", "do_not_upload") if k in p}
        p["priority"] = i
        if i == 1 and star:
            p["start_here"] = True
        p.update(tail)
    return [f for f in feats if f["properties"]["kind"] != "candidate"] + cands


def bronze_aois(pages: Path = PAGES) -> set[str]:
    """AOIs whose published atlas carries the Bronze badge: no calibration yet."""
    return {m.group(1) for p in Path(pages).glob("*evidence_atlas.html")
            if (m := PAGE_AOI.match(p.name)) and BRONZE_BADGE in p.read_text()}


def unmeasured_instruments(pages: Path = PAGES) -> dict[str, set[str]]:
    """Per published AOI, which of `rooftop` (roofclf, PV below 400 m2) and `ground`
    (groundclf, farm ground PV) its page reports as not measured, decided as the page's own
    template decides it: `totals.small_rooftop_status`, or on a page built before that was
    written, rooftop counts as measured when any `small_*` part is non-zero; ground only
    where `totals.small_ground_status.measured` says so."""
    out = {}
    for p in Path(pages).glob("*evidence_atlas.html"):
        if not (m := PAGE_AOI.match(p.name)) or not (block := DATA_BLOCK.search(p.read_text())):
            continue
        t = json.loads(block.group(1)).get("totals") or {}
        roof = ((t.get("small_rooftop_status") or {}).get("measured")
                if "small_rooftop_status" in t else
                sum(t.get(k) or 0 for k in ("small_central", "small_low", "small_outdomain")) > 0)
        ground = bool((t.get("small_ground_status") or {}).get("measured"))
        out[m.group(1)] = {k for k, ok in (("rooftop", roof), ("ground", ground)) if not ok}
    return out


def areas_for(aoi: str, labels_dir: Path = LABELS, configs_dir: Path = CONFIGS,
              rank: bool = False, farm_first: bool = False) -> list[dict]:
    """Every published area of `aoi`; `rank` adds the start-here priority to candidates,
    `farm_first` ranks the farm boxes ahead of the building boxes."""
    cfg = atlas_config.load(aoi, configs_dir)
    feats, listed = [], set()
    for box in cfg.calibration_boxes:
        path = atlas.calib_boundary_path(aoi, box["stem"], labels_dir)
        if not path.exists():
            raise SystemExit(f"{aoi}: configured box {box['stem']!r} has no boundary at {path}")
        p = _props(path)
        feats.append(_feature(path, box["stem"], box["name"], "calibration", box["status"], {
            "location": p.get("location"), "side_m": p.get("side_m"),
            "imagery_layer": p.get("imagery_layer"), "imagery_date": p.get("imagery_date")}))
        listed.add(box["stem"])

    scoped = Path(labels_dir) / aoi
    home = scoped if scoped.is_dir() else (Path(labels_dir) if aoi == FLAT_AOI else None)
    if home is None:
        return feats
    registered = {p.name[: -len(BOUNDARY)]: p for p in sorted(home.glob(f"*_calib_*{BOUNDARY}"))}
    for stem, path in registered.items():
        if stem not in listed:
            p = _props(path)
            feats.append(_feature(path, stem, _label(stem), "unlisted", "unlisted",
                                  {"location": p.get("location")}))

    rejected = _rejected()
    why = dict(cfg.mapping_order)
    for path in sorted((home / "candidate_quadrats").glob(f"*{CANDIDATE}")):
        stem = path.name[: -len(CANDIDATE)]
        if stem in registered or stem in SCREENED_OUT or roofclf.quadrat_label(stem) in rejected:
            continue
        p = _props(path)
        loc = p.get("location") or ""
        feats.append(_feature(path, stem, loc.split(",")[0] or _label(stem), "candidate",
                              "candidate", {
                                  "location": loc, "side_m": p.get("side_m"),
                                  "density_bldg_km2": p.get("source_grid_density_bldg_km2"),
                                  # Written by scripts/propose_calibration_candidates.py; a
                                  # hand-picked candidate has none of these.
                                  "own_density_bldg_km2": p.get("own_density_bldg_km2"),
                                  # --farmland boxes only.
                                  "own_crop_frac": p.get("own_crop_frac"),
                                  "stratum": p.get("stratum") if p.get("selection") else None,
                                  # --priority boxes only.
                                  "own_large_buildings": p.get("own_large_buildings"),
                                  "own_large_roof_m2": p.get("own_large_roof_m2"),
                                  # --pv-rich boxes only.
                                  "own_likely_pv_roofs": p.get("own_likely_pv_roofs"),
                                  # --bright boxes only (their mapping order reads the mass).
                                  "screen_share_beyond_cal_p99": p.get("screen_share_beyond_cal_p99"),
                                  "screen_bright_score_mass_m2": p.get("screen_bright_score_mass_m2"),
                                  "imagery_layer": p.get("imagery_layer"),
                                  "imagery_date": p.get("imagery_date"),
                                  "selection": p.get("selection"),
                                  # The config's `mapping_order` sentence for this box.
                                  "why": why.get(stem),
                                  "note": p.get("note")}))
    star = cfg.start_here != atlas_config.NO_STAR
    first = cfg.start_here if star else ""
    if first and not any(f["id"] == first for f in feats):
        # Registered since: the star moves on. Anything else is a typo in the config.
        raise SystemExit(f"{aoi}: start_here {first!r} is neither a candidate nor a "
                         f"registered area under {home}")
    order = tuple(stem for stem, _ in cfg.mapping_order)
    ids = {f["id"] for f in feats}
    if missing := [stem for stem in order if stem not in ids]:
        # Same rule: a registered box drops out of the order by itself.
        raise SystemExit(f"{aoi}: mapping_order {missing[0]!r} is neither a candidate nor a "
                         f"registered area under {home}")
    return (rank_candidates(feats, first, farm_first, star, order)
            if rank or first or order else feats)


def _collection(feats: list[dict], meta: dict) -> str:
    """One feature per line, so a changed area is a one-line diff."""
    head = json.dumps({"type": "FeatureCollection", "earthpv": meta}, separators=(",", ":"))
    body = ",\n".join(json.dumps(f, separators=(",", ":"), ensure_ascii=False) for f in feats)
    return head[:-1] + ',"features":[\n' + body + "\n]}\n"


def publish(labels_dir: Path = LABELS, configs_dir: Path = CONFIGS, out: Path = OUT,
            dry_run: bool = False, pages: Path = PAGES) -> dict[str, list[dict]]:
    # A published page without a config (Nigeria) still fetches its index.
    aois = sorted({p.stem for p in Path(configs_dir).glob("*.yaml")}
                  | {m.group(1) for p in Path(pages).glob("*evidence_atlas.html")
                     if (m := PAGE_AOI.match(p.name))})
    plan: dict[Path, str] = {}
    result = {}
    bronze = bronze_aois(pages)
    gaps = unmeasured_instruments(pages)
    for aoi in aois:
        if atlas_config.load(aoi).publish_cells_only:
            # Owner rule (2026-12-17, Ukraine): no calibration areas are published for
            # this country; the stale-file sweep below removes any file left from
            # before the rule.
            continue
        gap = gaps.get(aoi, set())
        feats = areas_for(aoi, labels_dir, configs_dir, rank=aoi in bronze or bool(gap),
                          farm_first=gap == {"ground"})
        result[aoi] = feats
        meta = {"aoi": aoi, "warning": DO_NOT_UPLOAD,
                "register_cmd": f"python {REGISTER_SCRIPT}" + ("" if aoi == FLAT_AOI else f" --aoi {aoi}")}
        plan[out / f"{aoi}.geojson"] = _collection(feats, meta)
        for f in feats:
            plan[out / aoi / f"{f['id']}.geojson"] = _collection([f], meta)

    stale = [p for p in Path(out).rglob("*.geojson") if p not in plan] if Path(out).is_dir() else []
    if dry_run:
        return result
    for path, text in plan.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists() or path.read_text() != text:
            path.write_text(text)
    for p in stale:
        p.unlink()
    for d in sorted((d for d in Path(out).glob("*") if d.is_dir()), reverse=True):
        if not any(d.iterdir()):
            d.rmdir()
    return result


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--dry-run", action="store_true", help="report, write nothing")
    args = ap.parse_args()
    os.chdir(ROOT)  # configs/atlas/ and data/labels/ are repository-relative
    result = publish(dry_run=args.dry_run)
    gaps = unmeasured_instruments()
    for aoi, feats in result.items():
        if not feats:
            continue
        kinds = {}
        for f in feats:
            kinds[f["properties"]["kind"]] = kinds.get(f["properties"]["kind"], 0) + 1
        star = next((f["id"] for f in feats if f["properties"].get("start_here")), None)
        print(f"  {aoi}: " + ", ".join(f"{n} {k}" for k, n in sorted(kinds.items()))
              + (f", start here: {star}" if star else "")
              + (f" (not measured: {', '.join(sorted(gaps[aoi]))})" if gaps.get(aoi) else ""))
    if not args.dry_run:
        size = sum(p.stat().st_size for p in OUT.rglob("*.geojson"))
        print(f"wrote {OUT}/ ({size / 1024:.0f} KB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
