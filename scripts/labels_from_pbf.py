#!/usr/bin/env python
"""A country's OSM solar labels from its Geofabrik extract(s) instead of Overpass.

The United Kingdom's 2026-11-25 run (every Overpass mirror failing or stale for half an hour)
built its labels this way; this is that script made general, so the country queue can take
any AOI's labels from the extract `scripts/prepare_country_vida.sh` already downloaded for
the building fill (queue rows whose seventh field names Geofabrik regions). A daily extract
is fresher than any mirror that lags, needs no tile grid, and cannot come back truncated.

Same output as scripts/overpass_labels_chunked.py: the extract's elements are turned into
the dicts an Overpass `out meta geom` answer holds and parsed by the pipeline's own
`overpass.solar_elements_to_gdf`, then clipped to the geoBoundaries ADM1 union, placed with
`labels.classify_placement` (VIDA) and given geodesic areas, exactly as the chunked pull
does. Selectors are Overpass's (`generator:source=solar`, `plant:source=solar`, nodes, ways
and relations). One difference: Geofabrik's public extracts carry no user names, so
`osm_user` is empty (no `osm_panel_tracers` rule can read it for such an AOI).

Then the solar-thermal drop of scripts/drop_solar_thermal.py with that script's own
`_classify` and `KNOWN_THERMAL`, fed the extract's tags (what its `--by-id` lookup fetches
from Overpass), and its own backup/record/write steps. `--thermal-marker` touches the queue's
`<aoi>_thermal_checked` marker afterwards, since the queue's own Overpass-based check would
only repeat it.

    python scripts/labels_from_pbf.py --aoi austria --iso3 AUT \\
        --pbf /home/tobi/earthpv_data/geofabrik/austria_20261125/austria-261124.osm.pbf
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import logging
import re
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))
log = logging.getLogger("labels_from_pbf")

# The osmium binary prepare_country_vida.sh uses (earthpv's pixi envs do not ship one).
OSMIUM_CANDIDATES = [
    REPO.parent / "subdetect" / ".pixi" / "envs" / "default" / "bin" / "osmium",
    Path("/usr/bin/osmium"),
]
_ESC = re.compile(r"%([0-9a-fA-F]+)%")


def osmium_bin() -> str:
    import os

    # A worktree's REPO.parent is not the drive the sibling project sits on.
    env = os.environ.get("EARTHPV_OSMIUM")
    for p in ([Path(env)] if env else []) + OSMIUM_CANDIDATES:
        if p.exists():
            return str(p)
    raise SystemExit("no osmium binary found (looked in " +
                     ", ".join(map(str, OSMIUM_CANDIDATES)) + ")")


def _unesc(s: str) -> str:
    return _ESC.sub(lambda m: chr(int(m.group(1), 16)), s)


def _tags(field: str) -> dict:
    if not field:
        return {}
    out = {}
    for kv in field.split(","):
        k, _, v = kv.partition("=")
        out[_unesc(k)] = _unesc(v)
    return out


def _loc(s: str):
    """'x-1.23y51.4' -> (lon, lat) or None when the location is missing."""
    m = re.fullmatch(r"x(-?[0-9.]*)y(-?[0-9.]*)", s)
    if not m or not m.group(1) or not m.group(2):
        return None
    return float(m.group(1)), float(m.group(2))


def read_opl(path: Path) -> tuple[list[dict], dict[int, list]]:
    """Every node/way/relation as a field dict, plus every way's coordinate list (member ways
    of a solar relation need theirs even when untagged)."""
    objs, way_coords = [], {}
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            parts = line.rstrip("\n").split(" ")
            head = parts[0]
            if not head:
                continue
            f = {p[0]: p[1:] for p in parts[1:] if p}
            typ, oid = head[0], int(head[1:])
            if typ == "w":
                coords = []
                for ref in (f.get("N") or "").split(","):
                    if not ref:
                        continue
                    i = ref.find("x")
                    pt = _loc(ref[i:]) if i >= 0 else None
                    coords.append(None if pt is None else {"lon": pt[0], "lat": pt[1]})
                way_coords[oid] = coords
            objs.append({"typ": typ, "id": oid, "f": f})
    return objs, way_coords


def is_solar(tags: dict) -> bool:
    return tags.get("generator:source") == "solar" or tags.get("plant:source") == "solar"


def to_elements(objs, way_coords, keep=is_solar) -> list[dict]:
    """Overpass-shaped element dicts for the objects whose tags `keep` accepts (solar by
    default; `scripts/osm_lifecycle.py` passes its own test)."""
    els = []
    for o in objs:
        f = o["f"]
        tags = _tags(f.get("T", ""))
        if not keep(tags):
            continue
        meta = {"timestamp": f.get("t") or None,
                "version": int(f["v"]) if f.get("v") else None,
                "user": _unesc(f["u"]) if f.get("u") else None}
        if o["typ"] == "n":
            pt = _loc("x" + f.get("x", "") + "y" + f.get("y", ""))
            if pt is None:
                continue
            els.append({"type": "node", "id": o["id"], "lon": pt[0], "lat": pt[1],
                        "tags": tags, **meta})
        elif o["typ"] == "w":
            els.append({"type": "way", "id": o["id"], "geometry": way_coords.get(o["id"], []),
                        "tags": tags, **meta})
        elif o["typ"] == "r":
            members = []
            for m in (f.get("M") or "").split(","):
                if not m:
                    continue
                ref, _, role = m.partition("@")
                mt, mid = ref[0], int(ref[1:])
                mem = {"type": {"n": "node", "w": "way", "r": "relation"}[mt], "ref": mid,
                       "role": _unesc(role)}
                if mt == "w":   # overpass._relation_geometry does not skip null points
                    mem["geometry"] = [pt for pt in way_coords.get(mid, []) if pt]
                members.append(mem)
            els.append({"type": "relation", "id": o["id"], "members": members,
                        "tags": tags, **meta})
    return els


SOLAR_FILTERS = ("nwr/generator:source=solar", "nwr/plant:source=solar")


def extract_solar_opl(pbfs: list[Path], work: Path, filters=SOLAR_FILTERS) -> Path:
    """`osmium tags-filter` each extract to its solar objects (referenced nodes and member
    ways kept), merge, and write node locations onto the ways as OPL. `filters` are
    osmium's expressions (the two source tags by default)."""
    osm = osmium_bin()
    parts = []
    for i, pbf in enumerate(pbfs):
        out = work / f"solar_{i}.osm.pbf"
        subprocess.run([osm, "tags-filter", str(pbf), *filters, "-o", str(out), "--overwrite"],
                       check=True)
        parts.append(out)
    merged = parts[0]
    if len(parts) > 1:
        merged = work / "solar_merged.osm.pbf"
        subprocess.run([osm, "merge", *map(str, parts), "-o", str(merged), "--overwrite"],
                       check=True)
    opl = work / "solar_loc.opl"
    subprocess.run([osm, "add-locations-to-ways", str(merged), "-f", "opl", "-o", str(opl),
                    "--overwrite"], check=True)
    return opl


def replication_time(pbf: Path) -> str | None:
    try:
        out = subprocess.run([osmium_bin(), "fileinfo", "-g",
                              "header.option.osmosis_replication_timestamp", str(pbf)],
                             check=True, capture_output=True, text=True).stdout.strip()
        return out or None
    except Exception:  # noqa: BLE001 - provenance only
        return None


def _load_script(name: str):
    spec = importlib.util.spec_from_file_location(name, REPO / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--aoi", required=True)
    ap.add_argument("--iso3", required=True)
    ap.add_argument("--pbf", type=Path, nargs="+", required=True,
                    help="the country's Geofabrik extract(s); several are merged")
    ap.add_argument("--out-dir", type=Path, default=REPO / "data" / "labels")
    ap.add_argument("--thermal-marker", type=Path, default=None,
                    help="file to touch once the solar-thermal drop is done (the queue's "
                         "<aoi>_thermal_checked marker)")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    import shapely
    from earthpv import overture
    from earthpv.config import Settings
    from earthpv.density import fetch_geoboundaries
    from earthpv.labels import classify_placement, geodesic_area_m2
    from earthpv.overpass import solar_elements_to_gdf

    for p in a.pbf:
        if not p.exists():
            raise SystemExit(f"{p}: no such extract")
    with tempfile.TemporaryDirectory(prefix=f"pbf_labels_{a.aoi}_",
                                     dir=REPO / "data" / "labels") as tmp:
        opl = extract_solar_opl(a.pbf, Path(tmp))
        objs, way_coords = read_opl(opl)
    els = to_elements(objs, way_coords)
    n_missing = sum(1 for e in els if e["type"] == "way" and any(p is None for p in e["geometry"]))
    log.info("%d OPL objects, %d solar elements (%s); %d solar ways with a missing node location",
             len(objs), len(els),
             {t: sum(e["type"] == t for e in els) for t in ("node", "way", "relation")}, n_missing)
    if not els:
        raise SystemExit(f"{a.aoi}: the extract holds no solar element; refusing to write labels")

    solar = solar_elements_to_gdf(els)
    before = len(solar)
    solar = solar.drop_duplicates(subset="id").reset_index(drop=True)
    log.info("%d features with a geometry, %d after de-duplicating", before, len(solar))

    adm1 = fetch_geoboundaries(a.iso3, "ADM1")
    if adm1 is None:
        raise SystemExit(f"{a.iso3}: no geoBoundaries ADM1 to clip to")
    country = adm1.to_crs("EPSG:4326").geometry.union_all()
    rep = solar.geometry.representative_point()
    inside = shapely.contains_xy(country, rep.x.values, rep.y.values)
    log.info("clipped to %s: %d of %d features inside the national boundary",
             a.iso3, int(inside.sum()), len(solar))
    solar = solar[inside].reset_index(drop=True)

    settings = Settings.load()
    con = overture.connect()
    solar = classify_placement(solar, con, settings, settings.rooftop_overlap_frac, iso3=a.iso3)
    solar["area_m2"] = [geodesic_area_m2(g) for g in solar.geometry]
    solar["geom_type"] = solar.geom_type

    # ---- solar thermal: drop_solar_thermal.py's rule and write path, tags from the extract
    dst = _load_script("drop_solar_thermal")
    th = dst._classify(els)
    th.update({i: v for i, v in dst.KNOWN_THERMAL.items() if i in set(solar["id"])})
    hit = solar["id"].isin(th)
    print(f"{a.aoi}: {len(th)} solar-thermal elements among the extract's solar elements, "
          f"{int(hit.sum())} of {len(solar)} label features match")
    a.out_dir.mkdir(parents=True, exist_ok=True)
    path = a.out_dir / f"{a.aoi}_overpass_solar.parquet"
    if hit.any():
        dropped = solar[hit]
        area = float(dropped["area_m2"].fillna(0).sum())
        print(f"dropping {int(hit.sum())} features, {area / 1e6:.3f} km2 "
              f"({dict(dropped['placement'].value_counts())})")
        # Named so chips._newest_overpass_path's `<aoi>_overpass_solar*` glob never sees it.
        backup = path.with_name(f"{a.aoi}_solar_labels_with_thermal.parquet")
        if not backup.exists():
            solar.to_parquet(backup)
        record = path.with_name(f"{a.aoi}_solar_thermal_dropped.json")
        prev = json.loads(record.read_text()) if record.exists() else {}
        prev.update({str(i): th[i] for i in dropped["id"]})
        record.write_text(json.dumps(prev, indent=1, ensure_ascii=False))
        solar = solar[~hit].reset_index(drop=True)
    tmp_out = path.with_name(path.name + ".tmp")
    solar.to_parquet(tmp_out)
    tmp_out.replace(path)
    prov = {"source": "geofabrik extract", "extracts": [str(p) for p in a.pbf],
            "replication": [replication_time(p) for p in a.pbf],
            "features": int(len(solar)), "thermal_dropped": int(hit.sum()),
            "script": "scripts/labels_from_pbf.py"}
    path.with_name(f"{a.aoi}_labels_source.json").write_text(json.dumps(prov, indent=1))
    if a.thermal_marker:
        a.thermal_marker.parent.mkdir(parents=True, exist_ok=True)
        a.thermal_marker.touch()
    n_poly = int(((solar.geom_type != "Point") & (solar.area_m2 >= 10)).sum())
    log.info("Wrote %s: %d features | polygons>=10m2: %d | rooftop: %d | ground: %d | unknown: %d",
             path, len(solar), n_poly, int((solar.placement == "rooftop").sum()),
             int((solar.placement == "ground").sum()), int((solar.placement == "unknown").sum()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
