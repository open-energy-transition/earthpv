#!/usr/bin/env python
"""Recompute the tracked inputs for the Europe campaign banner's future scenario.

    pixi run python scripts/europepv_campaign_scenario.py
    # Reuse the generated per-country point caches on a repeated local check:
    pixi run python scripts/europepv_campaign_scenario.py --reuse-points

The scenario is illustrative, not a forecast or a new published Best. It starts with the
page's current Best and adds only unconfirmed lead outlines absent from the full priced
Best-candidate population at the same country/point. That population includes OSM-matched
candidates, which located model rows deliberately omit. Matched and person-confirmed leads
add zero. Yemen's relative recall gain applies only to the new increment, never to Best's
existing recall-corrected or register-priced components. Countries without a priced candidate
population are held fixed and named rather than silently treated as unmatched.

The script writes small, deterministic per-country point caches under data/europepv/campaign/
and tracks their hashes in configs/europepv_campaign.json. The banner checks the embedded page
fingerprint, release metadata and all locally present content hashes. Rerun after any atlas or
candidate change; --reuse-points is only for repeated checks of an unchanged cache.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import re
import sys
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
KWP_PER_M2_MODULE = 0.18
KWP_PER_M2_LAND = 0.05
RECALL_BEFORE = 0.128
RECALL_AFTER = 0.152
COORDINATE_DECIMALS = 6


def page_block(path: Path) -> str:
    text = path.read_text()
    match = re.search(r'<script id="pv" type="application/json">(.*?)</script>', text, re.S)
    if not match:
        raise ValueError(f"{path}: no embedded atlas data")
    return match.group(1)


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def source_name(path: Path) -> str:
    try:
        return str(path.relative_to(REPO))
    except ValueError:
        return str(path)


def resolve(path: Path) -> Path:
    return path if path.is_absolute() else REPO / path


def lead_header(path: Path) -> dict:
    with path.open() as stream:
        head = stream.readline().rstrip("\n")
    tail = ', "features": ['
    if not head.endswith(tail):
        raise ValueError(f"{path}: not a GeoJSON written by europe_leads")
    return json.loads(head[:-len(tail)] + "}")["earthpv"]


def lead_features(path: Path):
    """Stream the one-feature-per-line GeoJSON without loading its geometry into memory."""
    with path.open() as stream:
        next(stream)
        for line in stream:
            line = line.strip()
            if not line.startswith('{"type"'):
                continue
            yield json.loads(line.rstrip(","))


def read_points(path: Path) -> dict:
    return json.loads(path.read_text())


def write_points(path: Path, iso: str, frame, source: str) -> dict:
    """Write sorted, rounded points; membership, not summed capacity, is all the banner needs."""
    points = sorted({(round(float(row.x), COORDINATE_DECIMALS),
                      round(float(row.y), COORDINATE_DECIMALS))
                     for row in frame.itertuples()})
    payload = {"iso": iso, "source": source, "points": points}
    path.write_text(json.dumps(payload, separators=(",", ":"), ensure_ascii=False) + "\n")
    return payload


def candidate_frame(aoi: str, inp: dict, pd):
    """The priced candidates in manifest and country, including OSM-matched detections."""
    path = resolve(Path(inp["density_dir"]) / "candidate_estimates.parquet")
    if path.exists():
        frame = pd.read_parquet(path, columns=["x", "y", "in_manifest", "in_country"])
        source = source_name(path)
    else:
        # Older density runs predate candidate_estimates.parquet. Use the same function as
        # EuropePV's located items, which prices the raw candidates and checks the grid total.
        from earthpv.combine import country_border
        from earthpv.cutout_layout import detections
        frame = detections(inp, country_border(aoi))
        source = "cutout_layout.detections (candidate_estimates.parquet absent)"
    keep = (frame["in_manifest"].fillna(False).astype(bool)
            & frame["in_country"].fillna(False).astype(bool))
    return frame.loc[keep, ["x", "y"]], source


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--page", type=Path, default=REPO / "docs/assets/interactive"
                    / "europe_pv_evidence_atlas.html")
    ap.add_argument("--leads", type=Path, default=REPO / "data/europepv/page"
                    / "europe_pv_leads.geojson")
    ap.add_argument("--installations", type=Path, default=REPO / "data/europepv/page"
                    / "europepv_installations.parquet")
    ap.add_argument("--europe-config", type=Path, default=REPO / "configs/europepv.yaml")
    ap.add_argument("--points-dir", type=Path, default=REPO / "data/europepv/campaign")
    ap.add_argument("--reuse-points", action="store_true",
                    help="reuse existing per-country point caches without reading candidate data")
    ap.add_argument("--out", type=Path, default=REPO / "configs/europepv_campaign.json")
    args = ap.parse_args()

    import pandas as pd
    import yaml

    sys.path.insert(0, str(REPO / "src"))
    from earthpv.combine import member_inputs

    raw_page = page_block(args.page)
    data = json.loads(raw_page)
    totals = data["totals"]
    members = totals["europe"]["countries"]
    best = sum(float(p["mwp_best"]) for p in data["provinces"])
    verified = sum(float(p["mwp_verified"]) for p in data["provinces"])
    meta = lead_header(args.leads)
    lead_entry = totals["leads"]
    if (meta["made"] != lead_entry["made"] or meta["n"] != lead_entry["n"]
            or args.leads.stat().st_size != lead_entry["size_bytes"]):
        raise ValueError("the lead file does not match the page's release metadata")
    download = next((d for d in totals.get("downloads", [])
                     if d.get("file") == args.installations.name), None)
    if download and args.installations.stat().st_size != download["size_bytes"]:
        raise ValueError("the installations parquet does not match the page's release metadata")

    europe = yaml.safe_load(args.europe_config.read_text())
    combined = yaml.safe_load(resolve(Path(europe["members_from"])).read_text())["members"]
    args.points_dir.mkdir(parents=True, exist_ok=True)
    best_points = set()
    available = set()
    candidate_sources = []
    for member in members:
        iso, aoi = member["iso"], member["aoi"]
        if aoi in europe.get("page_only", []):
            continue
        point_path = args.points_dir / f"{aoi}.json"
        if args.reuse_points and point_path.exists():
            payload = read_points(point_path)
        else:
            spec = {**(combined.get(aoi) or {}),
                    **(europe.get("overrides", {}).get(aoi) or {})}
            inp = member_inputs(aoi, spec)
            frame, source = candidate_frame(aoi, inp, pd)
            payload = write_points(point_path, iso, frame, source)
        available.add(iso)
        best_points.update((iso, x, y) for x, y in payload["points"])
        candidate_sources.append({
            "iso": iso,
            "path": source_name(point_path),
            "sha256": file_sha256(point_path),
            "n_points": len(payload["points"]),
            "source": payload["source"],
        })

    member_isos = {c["iso"] for c in members}
    missing = member_isos - available
    if not missing <= {"SE"}:
        raise ValueError(f"countries without priced Best candidates need review: {sorted(missing)}")

    # The located parquet remains a release provenance input, not the matching population.
    installations = pd.read_parquet(args.installations)
    model = installations[installations["source"] == "model"]
    counts = Counter()
    add_zero_counts = Counter()
    unmatched_counts = Counter()
    held_counts = Counter()
    held_by_country = Counter()
    held_kwp_by_country = Counter()
    lead_points = Counter()
    lead_area_m2 = 0.0
    lead_outline_kwp = 0.0
    add_zero_outline_kwp = 0.0
    unmatched_outline_kwp = 0.0
    held_outline_kwp = 0.0
    for feature in lead_features(args.leads):
        props = feature["properties"]
        kind = props["lead_kind"]
        iso = props["iso"]
        counts[kind] += 1
        area = float(props.get("area_m2") or 0.0)
        placement = props.get("placement")
        if placement == "rooftop":
            kwp_per_m2 = KWP_PER_M2_MODULE
        elif placement in ("no_building", "ground_adjacent") or props.get("oversize"):
            # Sweden's confirmed solar-farm points have no placement property. Their review
            # page and oversize flag identify them as ground, priced at the land constant.
            kwp_per_m2 = KWP_PER_M2_LAND
        else:
            raise ValueError(f"{props.get('lead_id')}: no placement or oversize flag")
        outline_kwp = area * kwp_per_m2
        lead_area_m2 += area
        lead_outline_kwp += outline_kwp
        key = (iso, round(float(props["lon"]), COORDINATE_DECIMALS),
               round(float(props["lat"]), COORDINATE_DECIMALS))
        lead_points[key] += 1
        if iso not in available:
            held_counts[kind] += 1
            held_by_country[iso] += 1
            held_kwp_by_country[iso] += outline_kwp
            held_outline_kwp += outline_kwp
        elif kind == "confirmed" or key in best_points:
            # Full priced candidates include OSM-matched detections omitted from located rows.
            # Confirmed outlines also add zero because Best's judged-solar floor carries them.
            add_zero_counts[kind] += 1
            add_zero_outline_kwp += outline_kwp
        else:
            unmatched_counts[kind] += 1
            unmatched_outline_kwp += outline_kwp

    duplicates = [key for key, n in lead_points.items() if n > 1]
    if duplicates:
        raise ValueError(f"duplicate lead points need review: {duplicates[:3]}")
    if dict(counts) != meta["n_by_kind"]:
        raise ValueError(f"lead counts {dict(counts)} != header {meta['n_by_kind']}")
    if sum(counts.values()) != meta["n"]:
        raise ValueError("lead total does not match its header")

    lead_outline_mwp = lead_outline_kwp / 1000.0
    uncredited_mwp = unmatched_outline_kwp / 1000.0
    reconciled = (add_zero_outline_kwp + unmatched_outline_kwp + held_outline_kwp) / 1000.0
    if abs(reconciled - lead_outline_mwp) > 0.000001:
        raise ValueError("add-zero, unmatched and held-fixed leads do not reconcile")
    relative_uplift = RECALL_AFTER / RECALL_BEFORE - 1.0
    detection_uplift_mwp = uncredited_mwp * relative_uplift
    future_mwp = best + uncredited_mwp + detection_uplift_mwp
    names = {c["iso"]: c["name"] for c in members}
    held_fixed = [{
        "iso": iso,
        "name": names[iso],
        "n_leads": held_by_country[iso],
        "lead_outline_mwp": round(held_kwp_by_country[iso] / 1000.0, 3),
        "reason": "no priced Best-candidate population; current Best and increment held fixed",
    } for iso in sorted(missing)]
    held_names = [c["name"] for c in held_fixed]
    assumptions = [
        "Illustrative detection-limited scenario, not a measured forecast or a new Best.",
        f"Only unmatched, unconfirmed leads in {len(available)} countries with priced Best "
        "candidates add capacity; matched and person-confirmed leads add zero.",
        *([f"{', '.join(held_names)} held fixed: no priced Best-candidate population, so no "
           "lead increment or retrain uplift is added there."] if held_names else []),
        "The retrain uplift applies only to the new unmatched-lead increment, not to existing "
        "recall-corrected or register-priced Best components.",
        "Yemen's installation-count recall gain is assumed to scale capacity proportionally; "
        "this is not a capacity recalibration.",
        "Every released lead is treated as real and mapped; matched and person-confirmed outlines "
        "add zero, while unmatched outlines keep their area and blobs are not redrawn to smaller "
        "traced parks.",
        "Gross level-only register totals remain separate and are not added to Best or this "
        "scenario.",
        "Actual localized retraining can raise or lower detections and differs by country.",
    ]
    out = {
        "generated_at": dt.date.today().isoformat(),
        "base_page_generated_at": totals["generated_at"],
        "page_data_sha256": hashlib.sha256(raw_page.encode()).hexdigest(),
        "base_verified_mwp": round(verified, 3),
        "base_best_mwp": round(best, 3),
        "leads_made": meta["made"],
        "leads_size_bytes": args.leads.stat().st_size,
        "leads_sha256": file_sha256(args.leads),
        "installations_size_bytes": args.installations.stat().st_size,
        "installations_sha256": file_sha256(args.installations),
        "candidate_sources": candidate_sources,
        "n_best_points": len(best_points),
        "n_leads": meta["n"],
        "n_by_kind": meta["n_by_kind"],
        "n_leads_add_zero": sum(add_zero_counts.values()),
        "n_leads_unmatched": sum(unmatched_counts.values()),
        "n_leads_held_fixed": sum(held_counts.values()),
        "countries_with_best_candidates": sorted(available),
        "held_fixed": held_fixed,
        "match_coordinate_decimals": COORDINATE_DECIMALS,
        "lead_area_km2": round(lead_area_m2 / 1e6, 3),
        "lead_outline_mwp": round(lead_outline_mwp, 3),
        "add_zero_lead_outline_mwp": round(add_zero_outline_kwp / 1000.0, 3),
        "uncredited_lead_mwp": round(uncredited_mwp, 3),
        "held_fixed_lead_mwp": round(held_outline_kwp / 1000.0, 3),
        "current_model_outline_mwp": round(float(model["kwp"].sum()) / 1000.0, 3),
        "retrain_recall_before": RECALL_BEFORE,
        "retrain_recall_after": RECALL_AFTER,
        "relative_recall_uplift": relative_uplift,
        "detection_uplift_mwp": round(detection_uplift_mwp, 3),
        "future_mwp": round(future_mwp, 3),
        "formula": ("current Best + unmatched, unconfirmed lead outline capacity absent from "
                    "the full priced Best-candidate population + that increment x (retrain "
                    "recall after / before - 1); matched or confirmed leads and countries "
                    "without that population add zero"),
        "assumptions": assumptions,
        "sources": {
            "page": source_name(args.page),
            "leads": source_name(args.leads),
            "installations": source_name(args.installations),
            "leads_url": lead_entry["url"],
            "installations_url": download["url"] if download else None,
            "retrain": "docs/results/yemen.md#retraining-on-the-mapped-leads-v25-2026-11-02",
        },
    }
    args.out.write_text(json.dumps(out, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps({k: out[k] for k in (
        "base_best_mwp", "n_best_points", "n_leads", "n_leads_add_zero", "n_leads_unmatched",
        "n_leads_held_fixed", "lead_outline_mwp", "add_zero_lead_outline_mwp",
        "uncredited_lead_mwp", "held_fixed_lead_mwp", "detection_uplift_mwp", "future_mwp"
    )}, indent=2))


if __name__ == "__main__":
    main()
